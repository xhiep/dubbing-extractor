"""Translation with bounded Google HTTP requests."""
import logging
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


class RateLimitError(Exception):
    """The unauthenticated Google endpoint declined the current request rate."""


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


def _translate_batch(batch: list[str], target_lang: str, done_before: int, total: int,
                     log_cb: Optional[Callable[[str], None]]) -> tuple[list[str], int]:
    """Translate sequentially, reporting liveness while honoring the free API limit."""
    results = []
    errors = 0
    for index, text in enumerate(batch, start=1):
        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            try:
                results.append(_translate_text(text, target_lang))
                break
            except RateLimitError:
                if attempt == _MAX_RATE_LIMIT_RETRIES:
                    results.append(text)
                    errors += 1
                    break
                time.sleep(2 ** attempt)
            except (requests.RequestException, ValueError, OSError) as exc:
                logger.error(f"Translation request failed: {exc}")
                results.append(text)
                errors += 1
                break
        # ponytail: capped at ~4 req/s; use an authenticated batch API for higher throughput.
        time.sleep(_REQUEST_INTERVAL_SECONDS)
        if log_cb and (index == 1 or index % 10 == 0 or index == len(batch)):
            log_cb(f"-> Dich {done_before + index}/{total} cau...")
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
