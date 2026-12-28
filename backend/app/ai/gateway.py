"""The one door to the AI for the organizer chat, on Telegram and Messenger (D-68). Email has no AI.

It calls the Vercel AI Gateway, which speaks the same format as OpenAI's chat API. The key and the model come from .env.
The PDF read, the advice, the online check and the drafts do not use this file.
"""
import logging
import threading
import time

import httpx

from app.config import settings

log = logging.getLogger(__name__)

URL = "https://ai-gateway.vercel.sh/v1/chat/completions"
TIMEOUT = httpx.Timeout(8, connect=3)
# The gateway allows about 5 requests a minute, so the last try comes after about one minute
WAITS = (5, 15, 40)
MAX_WAIT = 60
# A waiting question holds one of the server's threads, and the portal needs them too. So only a few can wait at a time
_waiting = threading.BoundedSemaphore(5)


class GatewayError(Exception):
    """The text never holds the key or the question, so it is safe in a log."""


def ready() -> bool:
    return bool(settings().ai_gateway_api_key and settings().ai_gateway_model)


def _wait_seconds(reply: httpx.Response, default: int) -> float:
    """The gateway can say how long to wait. If not, use our own number."""
    try:
        asked = float(reply.headers.get("retry-after", ""))
    except ValueError:
        return default
    return min(max(asked, 1), MAX_WAIT) if asked == asked else default


def ask(rules: str, prompt: str, *, max_tokens: int = 300) -> str:
    """Returns the text of the answer. Raises GatewayError.

    It can wait up to a few minutes when the gateway is busy. Call it only from a background task, after the webhook answered.
    """
    if not ready():
        raise GatewayError("AI_GATEWAY_API_KEY or AI_GATEWAY_MODEL is empty")
    body = {"model": settings().ai_gateway_model, "temperature": 0, "max_tokens": max_tokens, "reasoning": {"enabled": False},
            "messages": [{"role": "system", "content": rules}, {"role": "user", "content": prompt}]}
    headers = {"Authorization": f"Bearer {settings().ai_gateway_api_key}"}
    for wait in (*WAITS, None):
        try:
            reply = httpx.post(URL, json=body, headers=headers, timeout=TIMEOUT)
        except httpx.HTTPError as error:
            raise GatewayError(type(error).__name__) from None
        if reply.status_code != 429:
            break
        if wait is None:
            log.error("AI gateway: still over the rate limit after %s tries", len(WAITS) + 1)
            raise GatewayError("rate limit")
        seconds = _wait_seconds(reply, wait)
        log.warning("AI gateway: rate limit, trying again in %s seconds", seconds)
        if not _waiting.acquire(blocking=False):
            log.error("AI gateway: rate limit, and too many questions are waiting already")
            raise GatewayError("rate limit")
        try:
            time.sleep(seconds)
        finally:
            _waiting.release()
    if reply.status_code != 200:
        raise GatewayError(f"the gateway said {reply.status_code}")
    try:
        text = reply.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise GatewayError("the answer has a strange shape") from None
    if not isinstance(text, str) or not text.strip():
        raise GatewayError("the answer is empty")
    return text
