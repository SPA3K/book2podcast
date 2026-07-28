"""LLM abstraction layer — OpenAI-compatible API."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

# Auto-load .env from project root
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass


def llm_chat(
    system: str,
    user: str,
    temperature: float = 0.7,
    max_tokens: int = 4000,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> str:
    """Call an OpenAI-compatible chat completion API."""
    api_key = api_key or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
    base_url = (base_url or os.environ.get("LLM_BASE_URL", "")).rstrip("/")
    model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")

    if not base_url:
        # Default to mimo API
        base_url = "https://api.mimo.xiaomi.com/v1"

    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "B2P/1.0",
        },
    )

    with urllib.request.urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read().decode("utf-8"))

    return result["choices"][0]["message"]["content"]
