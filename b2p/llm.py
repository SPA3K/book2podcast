"""LLM abstraction layer — OpenAI-compatible API."""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

# Auto-load .env from project root
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass

# Some OpenAI-compatible providers (e.g. MiMo) reject the *generated*
# completion with finish_reason=content_filter and a placeholder string like
# "The request was rejected because it was considered high risk". The trigger
# is non-deterministic — a retry usually passes — so detect and retry here
# instead of returning the placeholder as if it were real content.
_FILTER_PLACEHOLDER = "considered high risk"
_MAX_ATTEMPTS = 3


def _is_filtered(text: str, result: dict) -> bool:
    if (
        text
        and "The request was rejected because it was considered high risk" in text
        and len(text.strip()) < 300
    ):
        return True
    try:
        if result["choices"][0].get("finish_reason") == "content_filter":
            return True
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    return False


def llm_chat(
    system: str,
    user: str,
    temperature: float = 0.7,
    max_tokens: int = 4000,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> str:
    """Call an OpenAI-compatible chat completion API.

    Retries up to _MAX_ATTEMPTS times when the provider's output-safety
    filter rejects the completion, then raises RuntimeError instead of
    returning the opaque placeholder text.
    """
    api_key = api_key or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
    base_url = (base_url or os.environ.get("LLM_BASE_URL", "")).rstrip("/")
    model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")

    if not api_key or not base_url:
        # Fall back to the Hermes config's custom provider (name=mimo).
        # NOTE: the previous hardcoded default (api.mimo.xiaomi.com) does not
        # exist and made every call die in getaddrinfo.
        try:
            import re as _re
            from pathlib import Path as _Path
            _homes = []
            if os.environ.get("HERMES_HOME"):
                _homes.append(_Path(os.environ["HERMES_HOME"]))
            _homes.append(_Path.home() / ".hermes")
            _cfg = None
            for _h in _homes:
                _p = _h / "config.yaml"
                if _p.is_file():
                    _cfg = _p.read_text(encoding="utf-8")
                    break
            if _cfg:
                _blk = _re.search(r"- name: mimo\b(.*?)(?=\n\s*- name: |\Z)", _cfg, _re.S)
                if _blk:
                    _body = _blk.group(1)
                    if not base_url:
                        _u = _re.search(r"base_url:\s*(\S+)", _body)
                        if _u:
                            base_url = _u.group(1).rstrip("/")
                    if not api_key:
                        _k = _re.search(r"api_key:\s*(\S+)", _body)
                        if _k and _k.group(1) not in ("''", '""'):
                            api_key = _k.group(1)
        except Exception:
            pass

    if not base_url:
        base_url = "https://api.xiaomimimo.com/v1"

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

    last_err = None
    for attempt in range(_MAX_ATTEMPTS):
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "B2P/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # network / HTTP errors: not our concern here
            raise

        content = result["choices"][0]["message"].get("content") or ""
        if not _is_filtered(content, result):
            return content

        last_err = RuntimeError(
            f"Provider content filter rejected the response "
            f"(model={model}) after {_MAX_ATTEMPTS} attempts — "
            f"provider-side false positive, retry later."
        )
        if attempt < _MAX_ATTEMPTS - 1:
            wait = 1.5 * (attempt + 1)
            print(
                f"[b2p.llm] content_filter hit, retrying "
                f"({attempt + 1}/{_MAX_ATTEMPTS}) in {wait:.1f}s",
                flush=True,
            )
            time.sleep(wait)

    raise last_err
