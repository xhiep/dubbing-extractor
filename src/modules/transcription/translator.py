"""Translation using deep-translator (batch mode)."""
import logging
import time
from typing import Optional, Callable, List, Dict, Any

from deep_translator import GoogleTranslator
from deep_translator.exceptions import TooManyRequests

logger = logging.getLogger(__name__)

from ...config import config

_BATCH_SIZE = 50
_REQUEST_INTERVAL_SECONDS = 0.26
_MAX_RATE_LIMIT_RETRIES = 3


def _translate_batch(translator, batch: list[str]) -> tuple[list[str], int]:
    """Translate one request at a time because deep-translator has no real batch API."""
    results = []
    errors = 0
    for text in batch:
        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            try:
                results.append(translator.translate(text) or text)
                break
            except TooManyRequests:
                if attempt == _MAX_RATE_LIMIT_RETRIES:
                    results.append(text)
                    errors += 1
                    break
                time.sleep(2 ** attempt)
            except (ConnectionError, ValueError, OSError) as exc:
                logger.error(f"Translation request failed: {exc}")
                results.append(text)
                errors += 1
                break
        # ponytail: capped at ~4 req/s; use an authenticated batch API for higher throughput.
        time.sleep(_REQUEST_INTERVAL_SECONDS)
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
    _log(f"->  Dich {total} cau (batch {_BATCH_SIZE})...")

    texts = [seg["text"].strip() for seg in segments]
    translated: list[str] = []
    errors = 0

    batches = [texts[i:i + _BATCH_SIZE] for i in range(0, total, _BATCH_SIZE)]
    done = 0
    for batch in batches:
        tr = GoogleTranslator(source="auto", target=target_lang)
        try:
            results, batch_errors = _translate_batch(tr, batch)
            errors += batch_errors
        except (ConnectionError, ValueError, OSError) as exc:
            logger.error(f"Translation batch failed: {exc}")
            results = list(batch)
            errors += len(batch)
        translated.extend(results)
        done += len(batch)
        if log_cb:
            try:
                log_cb(f"__PROGRESS__{done/total*100:.1f}",
                       f"  Dich [{done}/{total}]")
            except TypeError:
                log_cb(f"  Dich [{done}/{total}]")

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
