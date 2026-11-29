"""Translation with bounded Google HTTP requests."""
import logging
import os
import time
from typing import Optional, Callable, List, Dict, Any

import requests

logger = logging.getLogger(__name__)

from ...config import config

_BATCH_SIZE = 50
_REQUEST_INTERVAL_SECONDS = 0.26
_MAX_RATE_LIMIT_RETRIES = 3
_REQUEST_TIMEOUT_SECONDS = 15
_GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_AI_REQUEST_TIMEOUT_SECONDS = 90
_PACKED_BATCH_MAX_ITEMS = 25
_PACKED_BATCH_MAX_CHARS = 4_500
_SEGMENT_SEPARATOR = "\n[[[DUBBING_SEGMENT_SPLIT]]]\n"


class RateLimitError(Exception):
    """The unauthenticated Google endpoint declined the current request rate."""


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


def _translate_with_ai(text: str, target_lang: str, settings: tuple[str, str, str]) -> str:
    """Translate one packed request through an OpenAI-compatible chat endpoint."""
    base_url, api_key, model = settings
    separator_rule = _SEGMENT_SEPARATOR.strip()
    response = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"Translate subtitles into {target_lang}. Preserve timestamps implicitly by "
                        f"returning exactly one translation per input segment. Keep the exact separator "
                        f"`{separator_rule}` unchanged. Return only translated text and separators. "
                        "Make Vietnamese natural, concise, and context-aware."
                    ),
                },
                {"role": "user", "content": text},
            ],
        },
        timeout=_AI_REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    content = payload["choices"][0]["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        raise ValueError("AI translation response has no text")
    return content.strip()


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


def _translate_batch(batch: list[str], target_lang: str, done_before: int, total: int,
                     log_cb: Optional[Callable[[str], None]]) -> tuple[list[str], int]:
    """Translate packed subtitle requests while preserving one result per segment."""
    results = []
    errors = 0
    translated_count = 0
    ai_settings = _ai_settings()
    for packed in _packed_batches(batch):
        source = _SEGMENT_SEPARATOR.join(packed)
        failed = False
        if ai_settings:
            try:
                translated = _translate_with_ai(source, target_lang, ai_settings)
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
                logger.warning("AI translation failed; falling back to Google: %s", exc)
                if log_cb:
                    log_cb("! Dich AI loi; chuyen sang Google cho nhom hien tai.")
                translated, failed = _translate_with_retry(source, target_lang)
        else:
            translated, failed = _translate_with_retry(source, target_lang)
        split = translated.split(_SEGMENT_SEPARATOR)
        if failed or len(split) != len(packed):
            # ponytail: use an authenticated translation API if its batch contract is required.
            split = []
            for text in packed:
                item, item_failed = _translate_with_retry(text, target_lang)
                split.append(item)
                errors += item_failed
                time.sleep(_REQUEST_INTERVAL_SECONDS)
        results.extend(split)
        errors += failed
        translated_count += len(packed)
        # ponytail: capped at ~4 packed requests/s; use an authenticated API for higher throughput.
        time.sleep(_REQUEST_INTERVAL_SECONDS)
        if log_cb:
            log_cb(f"-> Dich {done_before + translated_count}/{total} cau...")
    return results, errors


def translate(segments: list, log_cb: Optional[Callable[[str], None]] = None) -> List[Dict[str, Any]]:
    """Translate text segments to target language using Google Translate.

    Throttles individual requests to stay below the unauthenticated Google rate limit.
    Preserves original timing information while translating text content.

    Args:
        segments: List of segments with 'text', 'start', and 'end' fields
        log_cb: Optional callback function for logging progress

    Returns:
        List of translated segments, each containing:
            - start: Original start time in seconds
            - end: Original end time in seconds
            - text: Translated text
            - original: Original text before translation

    Raises:
        ConnectionError: If translation API is unreachable
        ValueError: If API returns invalid response
    """
    def _log(m): log_cb and log_cb(m)

    target_lang = config["target_language"]
    total = len(segments)
    engine = "AI" if _ai_settings() else "Google"
    _log(f"->  Dich {total} cau qua {engine} (batch {_BATCH_SIZE})...")

    texts = [seg["text"].strip() for seg in segments]
    translated: list[str] = []
    errors = 0

    batches = [texts[i:i + _BATCH_SIZE] for i in range(0, total, _BATCH_SIZE)]
    done = 0
    for batch in batches:
        try:
            results, batch_errors = _translate_batch(batch, target_lang, done, total, log_cb)
            errors += batch_errors
        except (requests.RequestException, ValueError, OSError) as exc:
            logger.error(f"Translation batch failed: {exc}")
            results = list(batch)
            errors += len(batch)
        translated.extend(results)
        done += len(batch)
        _log(f"-> Dich [{done}/{total}]")

    out = []
    for seg, orig, vi in zip(segments, texts, translated):
        out.append({
            "start": seg["start"],
            "end": seg["end"],
            "original": orig,
            "text": vi or orig,
        })

    _log(f"✓  Dich xong ({errors} loi)")
    return out

# ─── CORE: XUẤT FILE ─────────────────────────────────────────────────────────
