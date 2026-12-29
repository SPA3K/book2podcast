#!/usr/bin/env python3
"""TTS module using mimo-v2.5-tts-voicedesign.

Usage: python -m b2p.tts <chunks.json> <output.mp3> --characters <characters.yaml>
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import struct
import sys
import time
import urllib.request
from pathlib import Path

import yaml

try:
    from pydub import AudioSegment
    HAS_PYDUB = True
except ImportError:
    HAS_PYDUB = False

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass


# ─── mimo TTS API ──────────────────────────────────────────────────

MIMO_TTS_URL = "https://api.xiaomimimo.com/v1/chat/completions"
GAP_SAME_MS = 100     # Gap between consecutive lines from same speaker
GAP_DIFF_MS = 400     # Gap when switching to a different speaker (natural pause)
FADE_MS = 80          # Fade-in / fade-out duration to eliminate click at splice points
MAX_RETRIES = 3
RETRY_BACKOFF = 3


def _get_api_key() -> str:
    key = os.environ.get("MIMO_API_KEY") or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise RuntimeError("Missing MIMO_API_KEY (or LLM_API_KEY / OPENAI_API_KEY)")
    return key


def synthesize_chunk(
    text: str,
    voice: str,
    style_tags: str = "",
    api_key: str | None = None,
) -> bytes:
    """Synthesize a single text chunk using mimo-v2.5-tts-voicedesign.
    Returns raw PCM16 audio bytes.
    """
    api_key = api_key or _get_api_key()

    # voice_design goes in user message (API only accepts it there)
    user_content = f"{voice}。风格标签：{style_tags}" if style_tags else voice

    payload = {
        "model": "mimo-v2.5-tts-voicedesign",
        "messages": [
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": text},
        ],
        "audio": {
            "format": "pcm16",
            "sample_rate": 24000,
        },
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        MIMO_TTS_URL,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )

    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            # Extract audio from choices[0].message.audio.data
            choices = result.get("choices", [])
            if not choices:
                raise RuntimeError(f"No choices in response")

            message = choices[0].get("message", {})
            audio_obj = message.get("audio", {})
            if not audio_obj:
                raise RuntimeError(f"No audio in message: {json.dumps(message)[:200]}")

            audio_b64 = audio_obj.get("data", "")
            if not audio_b64:
                raise RuntimeError("No audio data in audio object")

            return base64.b64decode(audio_b64)

        except Exception as e:
            last_err = e
            if attempt < MAX_RETRIES - 1:
                wait = RETRY_BACKOFF * (2 ** attempt)
                print(f"  ⚠️ TTS error ({e}), retry {attempt+1}/{MAX_RETRIES} in {wait}s", file=sys.stderr)
                time.sleep(wait)

    raise RuntimeError(f"TTS failed after {MAX_RETRIES} retries: {last_err}")


def pcm16_to_wav(pcm_data: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """Wrap raw PCM16 data in a WAV header."""
    bits_per_sample = 16
    byte_rate = sample_rate * channels * bits_per_sample // 8
    block_align = channels * bits_per_sample // 8
    data_size = len(pcm_data)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_size, b"WAVE",
        b"fmt ", 16, 1, channels, sample_rate, byte_rate, block_align, bits_per_sample,
        b"data", data_size,
    )
    return header + pcm_data


def apply_fade(pcm_data: bytes, sample_rate: int = 24000, channels: int = 1, fade_ms: int = FADE_MS) -> bytes:
    """Apply fade-in and fade-out to raw PCM16 data to eliminate clicks at splice points."""
    if not HAS_NUMPY or len(pcm_data) < fade_ms * sample_rate // 1000 * channels * 2:
        return pcm_data  # Too short to fade, return as-is

    samples = np.frombuffer(pcm_data, dtype=np.int16).copy()
    fade_samples = int(sample_rate * fade_ms / 1000) * channels

    # Fade-in: ramp from 0 to 1
    ramp_in = np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
    samples[:fade_samples] = (samples[:fade_samples].astype(np.float32) * ramp_in).astype(np.int16)

    # Fade-out: ramp from 1 to 0
    ramp_out = np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)
    samples[-fade_samples:] = (samples[-fade_samples:].astype(np.float32) * ramp_out).astype(np.int16)

    return samples.tobytes()


def load_character_voices(characters_path: Path) -> dict:
    """Load character → voice mapping from characters.yaml."""
    data = yaml.safe_load(characters_path.read_text(encoding="utf-8"))
    mapping = {}
    hosts = data.get("hosts", {})
    for role_key in ["moderator", "expert", "learner"]:
        c = hosts.get(role_key, {})
        if c and "name" in c:
            # 用 voice_id 做 key（chunks 里用的是 voice_id）
            voice_id = c.get("voice_id", c["name"])
            mapping[voice_id] = {
                "voice_design": c.get("voice_design", ""),
                "mimo_style_tags": c.get("mimo_style_tags", ""),
            }
    # Fallback: old format
    if not mapping:
        for c in data.get("characters", []):
            mapping[c.get("voice_id", c["name"])] = {
                "voice_design": c.get("voice_design", ""),
                "mimo_style_tags": c.get("mimo_style_tags", ""),
            }
    return mapping


def synthesize_episode(
    chunks: list[dict],
    character_voices: dict,
    output_path: Path,
    sample_rate: int = 24000,
) -> dict:
    """Synthesize all chunks and combine into one audio file."""
    cache_dir = output_path.parent / ".audio_cache"
    cache_dir.mkdir(exist_ok=True)

    all_segments: list[bytes] = []
    cached = 0
    rendered = 0

    prev_speaker = None
    for i, chunk in enumerate(chunks):
        speaker = chunk.get("speaker", "")
        text = chunk.get("text", "")

        cache_file = cache_dir / f"{output_path.stem}_{i:04d}.wav"

        if cache_file.exists() and cache_file.stat().st_size > 0:
            cached += 1
            all_segments.append(cache_file.read_bytes())
        else:
            print(f"  [{i+1}/{len(chunks)}] {speaker}: {text[:50]}...", file=sys.stderr, flush=True)

            voice_info = character_voices.get(speaker, {})
            voice_design = voice_info.get("voice_design", "mimo_default")
            style_tags = voice_info.get("mimo_style_tags", "")

            try:
                pcm_data = synthesize_chunk(text=text, voice=voice_design, style_tags=style_tags)
            except Exception as e:
                print(f"  ❌ TTS failed for chunk {i}: {e}", file=sys.stderr)
                pcm_data = b"\x00" * (sample_rate * 2)  # 1s silence

            wav_data = pcm16_to_wav(pcm_data, sample_rate)
            cache_file.write_bytes(wav_data)
            all_segments.append(wav_data)
            rendered += 1

        # Speaker-aware gap: different speaker = longer pause, same speaker = short pause
        if prev_speaker is not None:
            gap_ms = GAP_DIFF_MS if speaker != prev_speaker else GAP_SAME_MS
            gap_pcm = b"\x00" * int(sample_rate * gap_ms / 1000 * 2)
            all_segments.append(pcm16_to_wav(gap_pcm, sample_rate))
        prev_speaker = speaker

    # Combine all WAV segments by extracting PCM, applying fade, and concatenating
    all_pcm = b""
    for seg in all_segments:
        # Skip WAV header (44 bytes) if present
        if seg[:4] == b"RIFF":
            pcm = seg[44:]
        else:
            pcm = seg
        # Apply fade-in/fade-out to eliminate clicks at splice points
        pcm = apply_fade(pcm, sample_rate)
        all_pcm += pcm

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if HAS_PYDUB:
        wav_buf = io.BytesIO()
        wav_buf.write(pcm16_to_wav(all_pcm, sample_rate))
        wav_buf.seek(0)
        seg = AudioSegment.from_file(wav_buf, format="wav")
        seg.export(str(output_path), format="mp3", bitrate="128k")
    else:
        wav_path = output_path.with_suffix(".wav")
        wav_path.write_bytes(pcm16_to_wav(all_pcm, sample_rate))
        print(f"  ℹ️ pydub not installed, saved as WAV: {wav_path}", file=sys.stderr)

    duration = len(all_pcm) / sample_rate / 2  # 16bit = 2 bytes per sample
    return {
        "cached": cached,
        "rendered": rendered,
        "total_chunks": len(chunks),
        "duration_seconds": round(duration, 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="TTS: chunks → audio via mimo")
    parser.add_argument("chunks_json", help="Path to chunks.json or script.md")
    parser.add_argument("output", help="Output audio file path")
    parser.add_argument("--characters", required=True, help="Path to characters.yaml")
    args = parser.parse_args()

    input_path = Path(args.chunks_json)
    if input_path.suffix == ".md":
        # Parse script.md
        import re
        script = input_path.read_text(encoding="utf-8")
        chunks = []
        for line in script.strip().split("\n"):
            line = line.strip()
            if not line:
                continue
            m = re.match(r"\[([^\]]+)\]:\s*(.*)", line)
            if m:
                speaker, text = m.group(1).strip(), m.group(2).strip()
                if text:
                    chunks.append({"speaker": speaker, "text": text})
    else:
        chunks = json.loads(input_path.read_text(encoding="utf-8"))

    character_voices = load_character_voices(Path(args.characters))
    output_path = Path(args.output).expanduser().resolve()

    result = synthesize_episode(chunks, character_voices, output_path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
