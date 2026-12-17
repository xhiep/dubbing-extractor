"""Translation with bounded Google HTTP requests."""
import json
import logging
import os
import re
import time
from collections.abc import Mapping
from typing import Optional, Callable, List, Dict, Any

import requests

logger = logging.getLogger(__name__)

from ...config import config
from ...utils.text_utils import ensure_sentence_end, normalize_line
from ...utils.translation_style import VIETNAMESE_STYLE_RULES

_BATCH_SIZE = 50
_REQUEST_INTERVAL_SECONDS = 0.26
_MAX_RATE_LIMIT_RETRIES = 3
_REQUEST_TIMEOUT_SECONDS = 15
_GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_AI_REQUEST_TIMEOUT_SECONDS = 180
_AI_REQUEST_RETRIES = 2
_PACKED_BATCH_MAX_ITEMS = 50
_PACKED_BATCH_MAX_CHARS = 8_000
_PASS1_MAX_CHARS = 60_000
# An unusable AI reply (e.g. JSON cut by the output limit) is retried as two halves, at most this
# many levels deep: 50 -> 25 -> 12 -> 6 lines. A hopeless AI then costs 1 + 3 requests, not one per line.
_AI_SPLIT_MAX_DEPTH = 3
_AI_RETRY_AFTER_MAX_SECONDS = 60
_SEGMENT_SEPARATOR = "\n[[[DUBBING_SEGMENT_SPLIT]]]\n"
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


class RateLimitError(Exception):
    """The unauthenticated Google endpoint declined the current request rate."""


class _UnusableAIReply(ValueError):
    """The AI answered, but the reply cannot be used (broken or cut JSON, no sentences).

    Only this error makes a group worth splitting: network and Google failures are outages,
    and splitting would just multiply the waiting.
    """


# Luật kênh: KHÔNG dịch bằng Google Translate. AI lỗi thì chờ rồi thử lại, hết lượt thì dừng để
# người dùng dịch bằng AI khác (web/subagent); chỉ bật Google khi đã cùng đường.
_AI_OUTAGE_WAITS_SECONDS = (30, 60, 120)
_sleep = time.sleep


class GoogleNotAllowedError(RuntimeError):
    """Google Translate is disabled by policy and the AI translator is unavailable."""


def _google_allowed() -> bool:
    """Google Translate chỉ được dùng khi người dùng bật rõ ràng (đường cùng)."""
    return os.getenv("TRANSLATION_ALLOW_GOOGLE", "false").strip().lower() in ("1", "true", "yes")


def _ai_settings() -> tuple[str, str, str] | None:
    """Return explicitly configured OpenAI-compatible translation settings."""
    if os.getenv("AI_TRANSLATION_ENABLED", "true").lower() in ("0", "false", "no"):
        return None
    base_url = os.getenv("AI_TRANSLATION_BASE_URL", "").strip().rstrip("/")
    api_key = os.getenv("AI_TRANSLATION_API_KEY", "").strip()
    model = os.getenv("AI_TRANSLATION_MODEL", "").strip()
    if not (base_url and api_key and model):
        return None
    return base_url, api_key, model


def _clean_translated_line(text: str, ensure_end_punct: bool = False) -> str:
    """Normalise spacing; optionally force sentence-ending punctuation (AI sentences only)."""
    return ensure_sentence_end(text) if ensure_end_punct else normalize_line(text)


def _word_map_spans(segment: dict, sentences: list[dict]) -> list[tuple[float, float, str]] | None:
    """Return (start, end, original) per sentence, or None when the mapping is unusable."""
    words = segment.get("words")
    if not isinstance(words, list) or not words:
        return None
    seg_start, seg_end = float(segment["start"]), float(segment["end"])
    spans = []
    previous_last = -1
    previous_end = seg_start
    try:
        for position, sentence in enumerate(sentences):
            first, last = sentence.get("src_word_start"), sentence.get("src_word_end")
            if type(first) is not int or type(last) is not int:
                return None
            if not previous_last < first <= last < len(words):
                return None
            # Hai biên ngoài khớp segment gốc; mốc giữa lấy từ words, kẹp trong khung.
            start = seg_start if position == 0 else float(words[first]["start"])
            end = seg_end if position == len(sentences) - 1 else float(words[last]["end"])
            start, end = max(start, seg_start), min(end, seg_end)
            if not previous_end <= start < end:
                return None
            original = "".join(str(word["word"]) for word in words[first:last + 1]).strip()
            spans.append((start, end, original))
            previous_last, previous_end = last, end
    except (KeyError, TypeError, ValueError):
        return None
    return spans


def _map_sentences_to_timing(segment: dict, sentences: list[dict]) -> list[dict]:
    """Split one segment into timed sentences; never fails on bad word indices.

    Args:
        segment: Whisper segment with 'start', 'end', 'text' and optionally 'words'
        sentences: Non-empty list of {"text", "src_word_start", "src_word_end"},
            every 'text' being a non-blank translated sentence

    Returns:
        Child segments with 'start', 'end', 'original', 'text' and 'timing_source'
    """
    texts = [_clean_translated_line(item["text"], ensure_end_punct=True) for item in sentences]
    spans = _word_map_spans(segment, sentences)
    source = "word_map"
    if spans is None:
        # Chia khung gốc theo tỉ lệ số ký tự của câu dịch.
        source = "ratio_fallback"
        seg_start, seg_end = float(segment["start"]), float(segment["end"])
        total_chars = sum(len(text) for text in texts) or 1
        original = (segment.get("text") or "").strip()
        spans, used = [], 0
        for text in texts:
            start = seg_start + (seg_end - seg_start) * used / total_chars
            used += len(text)
            end = seg_start + (seg_end - seg_start) * used / total_chars
            spans.append((start, end, original))
    return [
        {"start": start, "end": end, "original": original, "text": text, "timing_source": source}
        for (start, end, original), text in zip(spans, texts)
    ]


def _build_ai_system_prompt(target_lang: str) -> str:
    vietnamese = target_lang.strip().lower().startswith("vi")
    style_block = f"{VIETNAMESE_STYLE_RULES}\n\n" if vietnamese else ""
    return (
        f"Bạn là biên dịch viên chuyên nghiệp cho phụ đề và lồng tiếng video sang ngôn ngữ '{target_lang}'.\n"
        f"{style_block}"
        "Quy tắc bắt buộc:\n"
        "1. Đọc toàn bộ các câu liên tiếp để nắm mạch truyện, sắc thái cảm xúc và mối quan hệ giữa các nhân vật.\n"
        "2. XƯNG HÔ NHẤT QUÁN: Chọn cặp đại từ xưng hô tự nhiên và đúng ngữ cảnh (ví dụ: tôi/bạn, anh/em, "
        "cậu/tớ, con/bố mẹ, cháu/ông bà, ngài/tôi...) và giữ đồng bộ xuyên suốt giữa các câu liên tiếp, không nhảy ngôi. "
        "Nếu có phần ngữ cảnh các câu trước, tiếp tục đúng cặp xưng hô đã dùng ở đó, trừ khi rõ ràng là sai.\n"
        "3. NGẮT NGHỈ & DẤU CÂU CHUẨN LỒNG TIẾNG: Đặt dấu phẩy (,), dấu chấm (.), dấu hỏi (?), dấu chấm than (!) "
        "hợp lý theo nhịp nói và từng cụm ý trong mỗi câu để TTS đọc có nhịp thở tự nhiên, không nuốt chữ, không ngắt gãy giữa cụm từ.\n"
        "4. ĐỌC KỊP THỜI LƯỢNG (bắt buộc, vì bản dịch được máy đọc lồng tiếng): mỗi khối ghi thời lượng gốc và "
        "'tối đa ~N tiếng' (N = số âm tiết tiếng Việt, máy đọc khoảng 4 tiếng mỗi giây). Tổng số tiếng của mọi câu "
        "trong khối KHÔNG vượt N nhưng phải giữ đủ ý chính (ai làm gì). Dài quá thì nói lại gọn hơn: bỏ chủ ngữ hiển nhiên, bỏ từ đệm, chọn từ ngắn đồng nghĩa; "
        "giữ đủ ý chính, không cắt cụt làm câu sai ngữ pháp. Khối rất ngắn thì dịch thật gọn, có thể một hai từ.\n"
        "5. Đầu vào gồm các khối '### SEGMENT <id> | <giây>s | tối đa ~N tiếng'; mỗi từ gốc được đánh số dạng [0]từ [1]từ, "
        "đánh số lại từ 0 ở mỗi khối.\n"
        "6. Trong mỗi khối, tách bản dịch thành từng câu trọn ý. Mỗi câu kết thúc bằng dấu . ! hoặc ?; tuyệt đối không dùng dấu ba chấm (... hoặc …).\n"
        "7. src_word_start và src_word_end là số của từ gốc đầu tiên và cuối cùng mà câu đó dịch; "
        "các câu theo đúng thứ tự, không chồng nhau.\n"
        "8. ĐỊNH DẠNG ĐẦU RA: chỉ trả về JSON, không giải thích, không lặp lại ngữ cảnh tham khảo, đủ mọi id:\n"
        '{"segments":[{"id":0,"sentences":[{"text":"...","src_word_start":0,"src_word_end":3}]}]}'
    )


def _retry_delay_seconds(exc: BaseException, attempt: int) -> float:
    """Seconds to wait before the next AI request: 1s, 2s, 4s... or the server's Retry-After.

    Only a 429/503 answer's ``Retry-After`` given in seconds counts (an HTTP-date is ignored).
    The wait is never shorter than our own backoff and never longer than
    ``_AI_RETRY_AFTER_MAX_SECONDS``, so a bad header cannot stall a whole video.
    """
    backoff = 2 ** attempt
    response = getattr(exc, "response", None)
    if not isinstance(exc, requests.HTTPError) or getattr(response, "status_code", None) not in (429, 503):
        return backoff
    try:
        asked = float((response.headers or {}).get("Retry-After", ""))
    except (AttributeError, TypeError, ValueError):
        return backoff
    return min(max(backoff, asked), _AI_RETRY_AFTER_MAX_SECONDS)


def _format_ai_error(exc: BaseException) -> str:
    """Short, user-readable AI failure reason without leaking headers or keys."""
    if isinstance(exc, requests.Timeout):
        return f"timeout {_AI_REQUEST_TIMEOUT_SECONDS}s"
    if isinstance(exc, requests.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return f"HTTP {status}" if status is not None else "HTTP error"
    if isinstance(exc, requests.exceptions.JSONDecodeError):
        return "phan hoi khong phai JSON"
    if isinstance(exc, requests.RequestException):
        return f"loi ket noi ({type(exc).__name__})"
    detail = str(exc).strip()
    return f"{type(exc).__name__}: {detail[:120]}" if detail else type(exc).__name__


def _post_ai_chat(
    system_prompt: str,
    user_content: str,
    settings: tuple[str, str, str],
    retries: int = _AI_REQUEST_RETRIES,
) -> str:
    """Call an OpenAI-compatible chat endpoint with bounded retries.

    Retries wait for the server's ``Retry-After`` when it sends one. A reply cut by the
    output limit (``finish_reason == "length"``) is logged and still returned: the caller
    decides whether the broken JSON can be used.
    """
    base_url, api_key, model = settings
    for attempt in range(retries + 1):
        try:
            response = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.2,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_content},
                    ],
                },
                timeout=(10, _AI_REQUEST_TIMEOUT_SECONDS),
            )
            response.raise_for_status()
            headers = getattr(response, "headers", None)
            content_type = (
                next((v for k, v in headers.items() if str(k).lower() == "content-type"), "")
                if isinstance(headers, Mapping)
                else ""
            )
            if isinstance(content_type, str) and "text/event-stream" in content_type.lower():
                raise ValueError("AI endpoint returned text/event-stream instead of JSON")
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("AI translation response has no text")
            if isinstance(choice, dict) and choice.get("finish_reason") == "length":
                logger.warning(
                    "AI reply was cut by the output limit (finish_reason=length, model %s); "
                    "the JSON is probably incomplete", model,
                )
            return content.strip()
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            if attempt == retries:
                raise
            time.sleep(_retry_delay_seconds(exc, attempt))
    raise RuntimeError("AI translation retry exhausted")


def _compact_transcript_for_context(segments: list[dict], max_chars: int = _PASS1_MAX_CHARS) -> str:
    """Render compact 'id: text' lines (no word indices or timestamps) for Pass 1."""
    lines = [
        f"{index}: {normalize_line(str(seg.get('text') or ''))}"
        for index, seg in enumerate(segments, start=1)
        if normalize_line(str(seg.get("text") or ""))
    ]
    joined = "\n".join(lines)
    if len(joined) <= max_chars:
        return joined
    half = max_chars // 2 - 20
    return f"{joined[:half].rstrip()}\n... (cắt bớt đoạn giữa) ...\n{joined[-half:].lstrip()}"


def _extract_global_context(
    segments: list[dict],
    target_lang: str,
    settings: tuple[str, str, str],
    log_cb: Optional[Callable[[str], None]] = None,
) -> str:
    """Pass 1: read the compact full transcript once and summarize characters, pronouns and terms."""
    compact = _compact_transcript_for_context(segments)
    if not compact:
        return ""
    system_prompt = (
        f"Bạn là trợ lý phân tích ngữ cảnh trước khi dịch phụ đề sang '{target_lang}'.\n"
        "Đọc toàn bộ lời thoại được đánh số và tóm tắt NGẮN GỌN (tối đa 15 dòng gạch đầu dòng, "
        "không dịch lại từng câu, không giải thích dài):\n"
        "- Chủ đề, bối cảnh, sắc thái chung của video.\n"
        "- Các nhân vật / người nói và cặp xưng hô cố định giữa họ.\n"
        "- Tên riêng (viết âm Hán Việt nếu là tiếng Trung), thuật ngữ lặp lại cần dịch thống nhất."
    )
    try:
        summary = _post_ai_chat(system_prompt, compact, settings, retries=1)
        if log_cb:
            log_cb("->  Pass 1: da rut trich ngu canh toan video cho AI.")
        return summary
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        logger.warning("Pass 1 global context failed; continuing without it: %s", exc)
        if log_cb:
            log_cb(f"! Pass 1 lay ngu canh toan video loi ({_format_ai_error(exc)}); van tiep tuc dich tung nhom.")
        return ""


def _translate_with_ai(
    text: str,
    target_lang: str,
    settings: tuple[str, str, str],
    context_lines: list[tuple[str, str]] | None = None,
    global_context: str = "",
) -> str:
    """Translate one packed request through an OpenAI-compatible chat endpoint."""
    sections: list[str] = []
    if global_context:
        sections.append(
            "[NGỮ CẢNH TOÀN VIDEO — CHỈ THAM KHẢO XƯNG HÔ & MẠCH CHUYỆN, KHÔNG DỊCH LẠI]\n"
            f"{global_context}"
        )
    if context_lines:
        ctx_block = "\n".join(f"- Gốc: {src} => Đã dịch: {vi}" for src, vi in context_lines[-4:])
        sections.append(
            "[NGỮ CẢNH CÁC CÂU TRƯỚC — CHỈ THAM KHẢO XƯNG HÔ & MẠCH CHUYỆN, KHÔNG DỊCH LẠI]\n"
            f"{ctx_block}"
        )
    user_content = (
        "\n\n".join(sections) + f"\n\n[NỘI DUNG CẦN DỊCH]\n{text}"
        if sections
        else text
    )
    return _post_ai_chat(_build_ai_system_prompt(target_lang), user_content, settings)


def _translate_text(text: str, target_lang: str) -> str:
    """Translate one string with a finite network timeout."""
    response = requests.get(
        _GOOGLE_TRANSLATE_URL,
        params={"client": "gtx", "sl": "auto", "tl": target_lang, "dt": "t", "q": text},
        timeout=_REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code == 429:
        raise RateLimitError()
    response.raise_for_status()
    payload = response.json()
    return "".join(part[0] for part in payload[0] if part and part[0]) or text


def _packed_batches(texts: list[str]) -> list[list[str]]:
    """Group subtitle text below Google's undocumented request size limit."""
    batches: list[list[str]] = []
    current: list[str] = []
    current_size = 0
    for text in texts:
        separator_size = len(_SEGMENT_SEPARATOR) if current else 0
        if current and (
            len(current) >= _PACKED_BATCH_MAX_ITEMS
            or current_size + separator_size + len(text) > _PACKED_BATCH_MAX_CHARS
        ):
            batches.append(current)
            current, current_size = [], 0
        current.append(text)
        current_size += separator_size + len(text)
    if current:
        batches.append(current)
    return batches


def _translate_with_retry(text: str, target_lang: str) -> tuple[str, bool]:
    """Translate one request, returning its source text after bounded failures."""
    for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
        try:
            return _translate_text(text, target_lang), False
        except RateLimitError:
            if attempt == _MAX_RATE_LIMIT_RETRIES:
                return text, True
            time.sleep(2 ** attempt)
        except (requests.RequestException, ValueError, OSError) as exc:
            logger.error(f"Translation request failed: {exc}")
            return text, True
    return text, True


def _indexed_source(segments: list[dict]) -> str:
    """Render segments for the AI with every source word numbered."""
    blocks = []
    for number, segment in enumerate(segments):
        try:
            body = " ".join(f"[{i}]{str(word['word']).strip()}" for i, word in enumerate(segment.get("words") or []))
        except (KeyError, TypeError):
            body = ""
        blocks.append(f"### SEGMENT {number}{_syllable_budget_label(segment)}\n{body or (segment.get('text') or '').strip()}")
    return "\n".join(blocks)


# VoiceStudio đọc tiếng Việt ~4 tiếng/giây (đo trên 4433 clip thật). Ngân sách 5 tiếng/giây
# để giọng chỉ cần tua ~1.0-1.25x (4,5 làm mất ý câu ngắn), vẫn dưới trần 1.30x.
_DUB_SYLLABLES_PER_SECOND = 5.0
_MIN_SYLLABLE_BUDGET = 2


def _syllable_budget_label(segment: dict) -> str:
    """Header suffix ' | 2.4s | tối đa ~11 tiếng'; empty when the segment has no usable timing."""
    try:
        duration = float(segment["end"]) - float(segment["start"])
    except (KeyError, TypeError, ValueError):
        return ""
    if duration <= 0:
        return ""
    budget = max(_MIN_SYLLABLE_BUDGET, int(duration * _DUB_SYLLABLES_PER_SECOND))
    return f" | {duration:.1f}s | tối đa ~{budget} tiếng"


def _parse_ai_sentences(content: str) -> dict[int, list[dict]]:
    """Read the AI JSON reply; segments without any usable sentence are left out.

    Raises:
        ValueError: If the reply is not the expected JSON object
    """
    start, end = content.find("{"), content.rfind("}")
    payload = json.loads(content[start:end + 1])
    if not isinstance(payload, dict) or not isinstance(payload.get("segments"), list):
        raise ValueError("AI translation response has no 'segments' list")
    parsed: dict[int, list[dict]] = {}
    for entry in payload["segments"]:
        if not isinstance(entry, dict) or type(entry.get("id")) is not int:
            continue
        raw = entry.get("sentences")
        sentences = []
        for item in raw if isinstance(raw, list) else []:
            text = item.get("text") if isinstance(item, dict) else None
            cleaned = _clean_translated_line(text, ensure_end_punct=True) if isinstance(text, str) else ""
            if cleaned:
                sentences.append({
                    "text": cleaned,
                    "src_word_start": item.get("src_word_start"),
                    "src_word_end": item.get("src_word_end"),
                })
        if sentences:
            parsed[entry["id"]] = sentences
    return parsed


def _joined_text(item: str | list[dict]) -> str:
    """Flatten one translation result (plain string or AI sentence list)."""
    return item if isinstance(item, str) else " ".join(sentence["text"] for sentence in item)


def _translate_batch_with_ai(
    segments: list[dict],
    target_lang: str,
    settings: tuple[str, str, str],
    context_lines: list[tuple[str, str]],
    global_context: str = "",
) -> list[str | list[dict]]:
    """Translate one group into sentence lists; segments the AI skipped go to Google if allowed.

    Raises:
        _UnusableAIReply: If the reply is unusable as a whole (a ValueError), or the AI skipped
            a segment while Google is not allowed (the group is then retried in halves)
        ValueError: If the AI skipped a segment and Google could not translate it
    """
    source = _indexed_source(segments)
    content = _translate_with_ai(
        source, target_lang, settings,
        context_lines=context_lines or None,
        global_context=global_context,
    )
    try:
        parsed = _parse_ai_sentences(content)
    except ValueError as exc:
        raise _UnusableAIReply(str(exc)) from exc
    if not parsed:
        exc = _UnusableAIReply("AI translation response has no sentences")
        if not _google_allowed():
            exc.partial = [None] * len(segments)  # AI bỏ cả nhóm (thường toàn chữ rác OCR)
        raise exc
    results: list[str | list[dict]] = []
    for number, segment in enumerate(segments):
        if number in parsed:
            results.append(parsed[number])
            continue
        if not _google_allowed():
            exc = _UnusableAIReply(f"AI skipped segment {number}")
            exc.partial = [parsed.get(n) for n in range(len(segments))]  # câu AI bỏ qua = None
            raise exc
        text, failed = _translate_with_retry((segment.get("text") or "").strip(), target_lang)
        if failed:
            raise ValueError("AI skipped a segment and Google could not translate it")
        results.append(_clean_translated_line(text))
        time.sleep(_REQUEST_INTERVAL_SECONDS)
    return results


def _translate_group_adaptive(
    segments: list[dict],
    target_lang: str,
    settings: tuple[str, str, str],
    context_lines: list[tuple[str, str]],
    global_context: str = "",
    log_cb: Optional[Callable[[str], None]] = None,
    depth: int = 0,
) -> list[str | list[dict]]:
    """Translate a group with AI; if the reply is unusable, retry it as two halves.

    A long reply is often cut by the model's output limit, which breaks the JSON of the whole
    group. Two shorter replies usually fit, so the group stays AI-translated instead of
    falling back to Google. The second half sees the first half's translation as context so
    pronouns stay consistent. Splitting stops at ``_AI_SPLIT_MAX_DEPTH`` levels or one segment.

    Raises:
        _UnusableAIReply: If a piece is still unusable when splitting stops
        requests.RequestException, ValueError: Network/Google failures, passed through unsplit
    """
    try:
        return _translate_batch_with_ai(
            segments, target_lang, settings, context_lines, global_context=global_context
        )
    except _UnusableAIReply as exc:
        if len(segments) < 2 or depth >= _AI_SPLIT_MAX_DEPTH:
            partial = getattr(exc, "partial", None)
            if partial is None:
                raise
            # Chia hết cỡ mà AI vẫn bỏ câu: thường là câu rác (chữ OCR lẫn), để trống thay vì dừng cả phim.
            for seg, item in zip(segments, partial):
                if item is None:
                    logger.warning("AI keeps skipping segment, left untranslated: %s", (seg.get("text") or "")[:60])
                    if log_cb:
                        log_cb(f"! AI bo qua cau: {(seg.get('text') or '')[:40]} -> bo cau nay")
            return [item if item is not None else [] for item in partial]  # danh sách rỗng = bỏ câu
        logger.warning("AI reply unusable for %d segments (%s); retrying as two halves", len(segments), exc)
        if log_cb:
            log_cb(f"! AI tra ve JSON loi/cat voi {len(segments)} cau; chia doi nhom de thu lai.")
        middle = len(segments) // 2
        first = _translate_group_adaptive(
            segments[:middle], target_lang, settings, context_lines,
            global_context=global_context, log_cb=log_cb, depth=depth + 1,
        )
        learned = [((seg.get("text") or "").strip(), _joined_text(item)) for seg, item in zip(segments[:middle], first)]
        second = _translate_group_adaptive(
            segments[middle:], target_lang, settings, (list(context_lines) + learned)[-4:],
            global_context=global_context, log_cb=log_cb, depth=depth + 1,
        )
        return first + second


def _translate_group_with_ai_retries(
    group: list[dict],
    target_lang: str,
    ai_settings: tuple[str, str, str],
    context_window: list[tuple[str, str]],
    global_context: str,
    log_cb: Optional[Callable[[str], None]],
) -> list[str | list[dict]] | None:
    """Dịch một nhóm bằng AI; Google bị cấm thì chờ rồi thử lại AI vài lần trước khi bỏ cuộc.

    Trả ``None`` khi AI vẫn lỗi (người gọi quyết định dùng Google hay dừng).
    """
    waits = () if _google_allowed() else _AI_OUTAGE_WAITS_SECONDS
    for attempt in range(len(waits) + 1):
        try:
            return _translate_group_adaptive(
                group, target_lang, ai_settings, context_window,
                global_context=global_context, log_cb=log_cb,
            )
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            if attempt < len(waits):
                logger.warning("AI translation failed; retrying in %ss: %s", waits[attempt], exc)
                if log_cb:
                    log_cb(f"! Dich AI loi ({_format_ai_error(exc)}); cho {waits[attempt]}s roi thu lai AI "
                           f"(lan {attempt + 1}/{len(waits)}).")
                _sleep(waits[attempt])
                continue
            if _google_allowed():
                logger.warning("AI translation failed; falling back to Google: %s", exc)
                if log_cb:
                    log_cb(f"! Dich AI loi ({_format_ai_error(exc)}); chuyen sang Google cho nhom hien tai.")
            else:
                logger.error("AI translation failed after retries: %s", exc)
    return None


def _translate_batch(batch: list[str], target_lang: str, done_before: int, total: int,
                     log_cb: Optional[Callable[[str], None]],
                     prior_context: list[tuple[str, str]] | None = None,
                     segments: list[dict] | None = None,
                     global_context: str = "") -> tuple[list[str | list[dict]], int, bool]:
    """Translate packed subtitle requests while preserving one result per segment."""
    results = []
    errors = 0
    translated_count = 0
    ai_settings = _ai_settings()
    context_window = list(prior_context or [])
    offset = 0
    for packed in _packed_batches(batch):
        source = _SEGMENT_SEPARATOR.join(packed)
        group = segments[offset:offset + len(packed)] if segments else [{"text": text} for text in packed]
        offset += len(packed)
        failed = False
        split = None
        if ai_settings:
            split = _translate_group_with_ai_retries(group, target_lang, ai_settings, context_window,
                                                     global_context, log_cb)
        from_ai = split is not None
        if split is None and not _google_allowed():
            errors += len(packed)
            if log_cb:
                log_cb("! Dich AI that bai sau nhieu lan thu; KHONG dung Google (luat kenh). "
                       "Dung lai: kiem tra dich vu AI hoac xuat file de dich bang AI khac, roi bam Xu ly de tiep tuc.")
            return results, errors, True
        if split is None:
            translated, failed = _translate_with_retry(source, target_lang)
            split = [_clean_translated_line(item) for item in translated.split(_SEGMENT_SEPARATOR)]
        if not failed and any(_CJK_RE.search(_joined_text(item)) for item in split):
            failed = True
            if log_cb:
                log_cb("! AI tra ve chu Trung; khong luu batch nay de tranh TTS doc sai ngon ngu.")
        if failed:
            # A failed packed request means the translation service is offline;
            # retrying every subtitle turns a short outage into an hour-long wait.
            errors += len(packed)
            if log_cb:
                log_cb("! Dich batch loi; dung truoc batch nay de co the thu lai.")
            return results, errors, True
        elif len(split) != len(packed):
            # ponytail: use an authenticated translation API if its batch contract is required.
            split = []
            for text in packed:
                item, item_failed = _translate_with_retry(text, target_lang)
                split.append(_clean_translated_line(item))
                errors += item_failed
                time.sleep(_REQUEST_INTERVAL_SECONDS)
        results.extend(split)
        context_window = (context_window + list(zip(packed, map(_joined_text, split))))[-4:]
        translated_count += len(packed)
        if not from_ai:
            # ponytail: capped at ~4 packed requests/s; use an authenticated API for higher throughput.
            time.sleep(_REQUEST_INTERVAL_SECONDS)  # chỉ Google bị giới hạn tốc độ; AI không cần chờ
        if log_cb:
            log_cb(f"-> Dich {done_before + translated_count}/{total} cau...")
    return results, errors, False


def translate(
    segments: list,
    log_cb: Optional[Callable[[str], None]] = None,
    initial_translations: list[str | list[dict]] | None = None,
    progress_cb: Optional[Callable[[list[str | list[dict]]], None]] = None,
) -> List[Dict[str, Any]]:
    """Translate segments with the configured AI service, or Google Translate.

    Throttles individual requests to stay below the unauthenticated Google rate limit.
    Google keeps one output per segment; AI may split a segment into timed sentences.
    Progress items are a string (Google) or a list of sentence dicts (AI).

    Args:
        segments: List of segments with 'text', 'start', and 'end' fields
        log_cb: Optional callback function for logging progress

    Returns:
        List of translated segments, each containing:
            - start: Start time in seconds
            - end: End time in seconds
            - text: Translated text
            - original: Original text before translation
            - timing_source: "word_map" or "ratio_fallback" (AI sentences only)

    Raises:
        ConnectionError: If translation API is unreachable
        ValueError: If API returns invalid response
    """
    def _log(m): log_cb and log_cb(m)

    target_lang = config["target_language"]
    total = len(segments)
    if not _ai_settings() and not _google_allowed():
        raise GoogleNotAllowedError(
            "Chua cau hinh dich AI va app khong dung Google Dich (luat kenh). "
            "Bat 'Dung API AI' (Endpoint, API key, Model) hoac xuat file de dich bang AI khac."
        )
    engine = "AI" if _ai_settings() else "Google"
    _log(f"->  Dich {total} cau qua {engine} (toi da {_PACKED_BATCH_MAX_ITEMS} cau/request)...")

    texts = [seg["text"].strip() for seg in segments]
    translated = list(initial_translations or [])[:total]
    for index, value in enumerate(translated):
        if value == texts[index] or _CJK_RE.search(_joined_text(value)):
            translated = translated[:index]
            break
    if translated:
        _log(f"↻  Tiep tuc dich tu cau {len(translated) + 1}/{total}...")
    errors = 0
    service_failed = False

    batches = [texts[i:i + _BATCH_SIZE] for i in range(len(translated), total, _BATCH_SIZE)]
    global_context = ""
    ai_settings = _ai_settings()
    if ai_settings and batches and len(_packed_batches(texts)) > 1:
        _log(f"->  Pass 1: doc luot {total} cau de lay ngu canh ca video...")
        global_context = _extract_global_context(segments, target_lang, ai_settings, log_cb)

    done = len(translated)
    for batch in batches:
        batch_errors = 0
        prior_context = list(zip(texts[max(0, done - 4):done], map(_joined_text, translated[max(0, done - 4):done]))) if done else None
        try:
            results, batch_errors, service_failed = _translate_batch(
                batch, target_lang, done, total, log_cb, prior_context=prior_context,
                segments=segments[done:done + len(batch)], global_context=global_context,
            )
            errors += batch_errors
        except (requests.RequestException, ValueError, OSError) as exc:
            logger.error(f"Translation batch failed: {exc}")
            results = list(batch)
            errors += len(batch)
            service_failed = True
        translated.extend(results)
        done += len(results)
        _log(f"-> Dich [{done}/{total}]")
        if progress_cb:
            progress_cb(translated)
        if service_failed:
            _log("! Dich khong phan hoi; dung de co the thu lai sau.")
            break

    if service_failed:
        raise RuntimeError("Dich khong ket noi duoc. Kiem tra dich vu AI/Internet, roi bam Xu ly de tiep tuc.")

    out = []
    for seg, orig, vi in zip(segments, texts, translated):
        if isinstance(vi, list):
            out.extend(_map_sentences_to_timing(seg, vi))
            continue
        out.append({
            "start": seg["start"],
            "end": seg["end"],
            "original": orig,
            "text": vi or orig,
        })

    fallbacks = sum(item.get("timing_source") == "ratio_fallback" for item in out)
    if fallbacks:
        _log(f"! {fallbacks} cau chia thoi gian theo ti le ky tu; nen kiem tra lai.")
    _log(f"✓  Dich xong ({errors} loi)")
    return out

# ─── CORE: XUẤT FILE ─────────────────────────────────────────────────────────
