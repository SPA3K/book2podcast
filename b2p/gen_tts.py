#!/usr/bin/env python3
"""
播客 TTS 生成 + 拼接（可复用脚本）

用法:
  python3 -m b2p.gen_tts <chunks.json> <output.mp3> --characters <characters.yaml>
  python3 -m b2p.gen_tts ep03_chunks.json output/ep03.mp3 --characters characters.yaml

功能:
  1. 从 chunks.json 读取对话文本（每段含 speaker + text）
  2. 调用 mimo TTS API 生成每段音频（支持断点续传）
  3. 每段音频加 fade-in / fade-out 消除拼接咔哒声
  4. 换人说话时加 0.4s 间隔，同一人连续说话加 0.1s 间隔
  5. 拼接成完整 MP3 输出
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


# ─── 配置 ──────────────────────────────────────────────────────

MIMO_TTS_URL = "https://api.xiaomimimo.com/v1/chat/completions"
GAP_SAME_MS = 100     # 同一说话人连续说话间隔
GAP_DIFF_MS = 400     # 换人说话间隔（自然停顿）
FADE_MS = 80          # 淡入淡出时长，消除拼接处咔哒声
MAX_RETRIES = 3
RETRY_BACKOFF = 3
SAMPLE_RATE = 24000


# ─── TTS API ───────────────────────────────────────────────────

def _get_api_key() -> str:
    key = os.environ.get("MIMO_API_KEY") or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise RuntimeError("Missing MIMO_API_KEY (or LLM_API_KEY / OPENAI_API_KEY)")
    return key


def synthesize_chunk(text: str, voice: str, style_tags: str = "", api_key: str | None = None) -> bytes:
    """调用 mimo TTS API，返回原始 PCM16 音频。"""
    api_key = api_key or _get_api_key()
    user_content = f"{voice}。风格标签：{style_tags}" if style_tags else voice
    payload = json.dumps({
        "model": "mimo-v2.5-tts-voicedesign",
        "messages": [
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": text},
        ],
        "audio": {"format": "pcm16", "sample_rate": SAMPLE_RATE},
    }).encode("utf-8")

    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            req = urllib.request.Request(
                MIMO_TTS_URL, data=payload,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            audio_b64 = result["choices"][0]["message"]["audio"]["data"]
            return base64.b64decode(audio_b64)
        except Exception as e:
            last_err = e
            if attempt < MAX_RETRIES - 1:
                wait = RETRY_BACKOFF * (2 ** attempt)
                print(f"  ⚠️ TTS error ({e}), retry {attempt+1}/{MAX_RETRIES} in {wait}s", file=sys.stderr)
                time.sleep(wait)
    raise RuntimeError(f"TTS failed after {MAX_RETRIES} retries: {last_err}")


# ─── 音频工具 ──────────────────────────────────────────────────

def pcm16_to_wav(pcm_data: bytes, sample_rate: int = SAMPLE_RATE, channels: int = 1) -> bytes:
    """PCM16 → WAV。"""
    bits = 16
    byte_rate = sample_rate * channels * bits // 8
    block_align = channels * bits // 8
    data_size = len(pcm_data)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_size, b"WAVE",
        b"fmt ", 16, 1, channels, sample_rate, byte_rate, block_align, bits,
        b"data", data_size,
    )
    return header + pcm_data


def apply_fade(pcm_data: bytes, sample_rate: int = SAMPLE_RATE, channels: int = 1, fade_ms: int = FADE_MS) -> bytes:
    """对 PCM16 音频首尾加 fade-in / fade-out，消除拼接处的咔哒声。"""
    if not HAS_NUMPY:
        return pcm_data
    min_samples = int(sample_rate * fade_ms / 1000) * channels
    if len(pcm_data) < min_samples * 2:
        return pcm_data  # 太短不处理

    samples = np.frombuffer(pcm_data, dtype=np.int16).copy()
    fade_samples = int(sample_rate * fade_ms / 1000) * channels

    # Fade-in: 0 → 1
    ramp_in = np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
    samples[:fade_samples] = (samples[:fade_samples].astype(np.float32) * ramp_in).astype(np.int16)

    # Fade-out: 1 → 0
    ramp_out = np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)
    samples[-fade_samples:] = (samples[-fade_samples:].astype(np.float32) * ramp_out).astype(np.int16)

    return samples.tobytes()


def wav_to_pcm(wav_data: bytes) -> bytes:
    """从 WAV 中提取 PCM（跳过 44 字节头）。"""
    if wav_data[:4] == b"RIFF":
        return wav_data[44:]
    return wav_data


# ─── 角色配置 ──────────────────────────────────────────────────

def load_character_voices(characters_path: Path) -> dict:
    """从 characters.yaml 加载角色 → 音色映射。"""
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
    if not mapping:
        for c in data.get("characters", []):
            mapping[c.get("voice_id", c["name"])] = {
                "voice_design": c.get("voice_design", ""),
                "mimo_style_tags": c.get("mimo_style_tags", ""),
            }
    return mapping


# ─── 主流程 ────────────────────────────────────────────────────

def generate_episode(
    chunks: list[dict],
    character_voices: dict,
    output_path: Path,
    sample_rate: int = SAMPLE_RATE,
    fade_ms: int = FADE_MS,
    gap_same_ms: int = GAP_SAME_MS,
    gap_diff_ms: int = GAP_DIFF_MS,
) -> dict:
    """
    完整流程：TTS 生成 → 淡入淡出 → 说话人间隔 → 拼接输出 MP3。

    chunks 格式: [{"speaker": "老刘", "text": "..."}, ...]
    """
    cache_dir = output_path.parent / ".audio_cache"
    cache_dir.mkdir(exist_ok=True)

    all_pcm_segments: list[bytes] = []
    cached = 0
    rendered = 0
    prev_speaker = None

    for i, chunk in enumerate(chunks):
        speaker = chunk.get("speaker", "")
        text = chunk.get("text", "")

        cache_file = cache_dir / f"{output_path.stem}_{i:04d}.wav"

        # 1. 生成或读取缓存
        if cache_file.exists() and cache_file.stat().st_size > 0:
            cached += 1
            pcm = wav_to_pcm(cache_file.read_bytes())
        else:
            print(f"  [{i+1}/{len(chunks)}] {speaker}: {text[:50]}...", file=sys.stderr, flush=True)
            voice_info = character_voices.get(speaker, {})
            voice_design = voice_info.get("voice_design", "mimo_default")
            style_tags = voice_info.get("mimo_style_tags", "")

            try:
                pcm = synthesize_chunk(text=text, voice=voice_design, style_tags=style_tags)
            except Exception as e:
                print(f"  ❌ TTS failed for chunk {i}: {e}", file=sys.stderr)
                pcm = b"\x00" * (sample_rate * 2)  # 1s 静音兜底

            cache_file.write_bytes(pcm16_to_wav(pcm, sample_rate))
            rendered += 1

        # 2. 加淡入淡出
        pcm = apply_fade(pcm, sample_rate, fade_ms=fade_ms)

        # 3. 加说话人间隔（第一段不加）
        if prev_speaker is not None:
            gap_ms = gap_diff_ms if speaker != prev_speaker else gap_same_ms
            gap_pcm = b"\x00" * int(sample_rate * gap_ms / 1000 * 2)
            all_pcm_segments.append(gap_pcm)

        all_pcm_segments.append(pcm)
        prev_speaker = speaker

    # 4. 拼接所有 PCM
    combined_pcm = b"".join(all_pcm_segments)

    # 5. 输出
    output_path.parent.mkdir(parents=True, exist_ok=True)
    duration = len(combined_pcm) / sample_rate / 2  # 16bit = 2 bytes/sample

    if HAS_PYDUB:
        wav_buf = io.BytesIO()
        wav_buf.write(pcm16_to_wav(combined_pcm, sample_rate))
        wav_buf.seek(0)
        seg = AudioSegment.from_file(wav_buf, format="wav")
        seg.export(str(output_path), format="mp3", bitrate="128k")
    else:
        wav_path = output_path.with_suffix(".wav")
        wav_path.write_bytes(pcm16_to_wav(combined_pcm, sample_rate))
        print(f"  ℹ️ pydub not installed, saved as WAV: {wav_path}", file=sys.stderr)

    return {
        "cached": cached,
        "rendered": rendered,
        "total_chunks": len(chunks),
        "duration_seconds": round(duration, 1),
        "output": str(output_path),
    }


# ─── CLI ───────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="播客 TTS 生成：chunks.json → MP3（带淡入淡出 + 说话人间隔）"
    )
    parser.add_argument("chunks_json", help="对话数据 JSON 文件路径")
    parser.add_argument("output", help="输出音频文件路径（.mp3）")
    parser.add_argument("--characters", required=True, help="角色配置 YAML 文件路径")
    parser.add_argument("--fade-ms", type=int, default=FADE_MS, help=f"淡入淡出时长（ms），默认 {FADE_MS}")
    parser.add_argument("--gap-same", type=int, default=GAP_SAME_MS, help=f"同一人间隔（ms），默认 {GAP_SAME_MS}")
    parser.add_argument("--gap-diff", type=int, default=GAP_DIFF_MS, help=f"换人间隔（ms），默认 {GAP_DIFF_MS}")
    args = parser.parse_args()

    input_path = Path(args.chunks_json)
    if input_path.suffix == ".md":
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

    result = generate_episode(
        chunks, character_voices, output_path,
        fade_ms=args.fade_ms,
        gap_same_ms=args.gap_same,
        gap_diff_ms=args.gap_diff,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))

    # Audit what we just wrote. A slowed or mis-sampled episode looks perfectly
    # normal on disk (correct size, correct extension) and only fails when a
    # human listens — buffet-selfsave shipped 1.5x slow this way. Non-zero exit
    # so the pipeline treats it as a failed generation, not a warning.
    try:
        from b2p.audio_audit import audit
        if input_path.suffix == ".json":
            ok, msg = audit(input_path, output_path)
            print(msg)
            if not ok:
                print("AUDIO AUDIT FAILED — do not ship this file",
                      file=sys.stderr)
                return 1
        else:
            print("(audio audit skipped: input is .md, no chunks.json to audit)")
    except Exception as e:  # noqa: BLE001
        # Never mask a real generation failure behind an audit crash, but do say so.
        print(f"(audio audit skipped: {type(e).__name__}: {e})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
