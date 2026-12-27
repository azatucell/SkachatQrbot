"""Free-plan-compatible Groq inference, with no paid-provider fallback."""
from __future__ import annotations
import asyncio
import os

import aiohttp

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
HELP_MODEL = "openai/gpt-oss-20b"
BANK_TEXT_MODEL = "openai/gpt-oss-120b"
BANK_IMAGE_MODEL = "qwen/qwen3.8-27b"
FREE_MODELS = {HELP_MODEL, BANK_TEXT_MODEL, BANK_IMAGE_MODEL}


class GroqError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def configured():
    return bool(os.getenv("GROQ_API_KEY", "").strip())


async def chat(session, payload, *, retry_rate=False):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise GroqError("not_configured")
    if payload.get("model") not in FREE_MODELS:
        raise GroqError("model")
    # Requests are only sent to Groq, never OpenAI, hosting AI, or user supplied URLs.
    headers = {"Authorization": "Bearer " + key, "User-Agent": "SkachatQr/1.0"}
    for attempt in range(3 if retry_rate else 1):
        wait = None
        try:
            async with session.post(GROQ_URL, json=payload, headers=headers,
                                    timeout=aiohttp.ClientTimeout(total=75, connect=15),
                                    allow_redirects=False) as response:
                if response.status == 429:
                    retry_header = str(response.headers.get("Retry-After", "")).strip().lower()
                    try:
                        if retry_header.endswith("ms"):
                            wait = float(retry_header[:-2])/1000
                        elif retry_header.endswith("s"):
                            wait = float(retry_header[:-1])
                        else:
                            wait = float(retry_header)
                    except (TypeError, ValueError):
                        wait = None
                    if response.headers.get("x-ratelimit-remaining-requests") == "0":
                        wait = None
                    if not retry_rate or attempt == 2 or wait is None or not 0 <= wait <= 65:
                        raise GroqError("rate")
                elif response.status == 402:
                    raise GroqError("rate")
                elif response.status in (401, 403):
                    raise GroqError("not_configured")
                elif response.status != 200:
                    raise GroqError("api")
                else:
                    data = await response.json(content_type=None)
                    choice = data["choices"][0]
                    message = choice["message"]
                    answer = message.get("content")
                    if not isinstance(answer, str) or not answer.strip():
                        raise GroqError("api")
                    if message.get("refusal") or choice.get("finish_reason") == "content_filter":
                        raise GroqError("unreadable")
                    return answer.strip()
        except GroqError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError, TypeError, ValueError):
            raise GroqError("api") from None
        if wait is not None:
            # Only honor bounded rate-limit waits, not daily exhaustion.
            await asyncio.sleep(max(1.0, wait) + 0.5)
    raise GroqError("rate")


async def help_answer(session, system, text, previous):
    payload = {
        "model": HELP_MODEL,
        "messages": [{"role": "system", "content": system}, *previous,
                     {"role": "user", "content": text}],
        "reasoning_effort": "low",
        "include_reasoning": False,
        "max_completion_tokens": 900,
        "response_format": {"type":"json_object"},
    }
    return (await chat(session, payload))[:3500]
