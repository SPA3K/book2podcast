# -*- coding: utf-8 -*-
"""Audio quality audit for TTS output — catches slowed/padded/mis-sampled episodes.

Why this exists: an episode (buffet-selfsave) came out 67.8% too long because 24 kHz
PCM was written into a 16 kHz WAV header, so it played 1.5x slow with pitch shifted
1.5x down. Silent failure — nothing looked broken until someone listened.

Checks (all three must pass):
  1. sample rate matches what gen_tts is configured to write
  2. speech rate inside the normal band for the language
  3. duration drift vs the char-count expectation inside tolerance

Usage:
    python -m b2p.audio_audit <chunks.json> <audio.mp3> [--lang zh|en] [--strict]
Exit codes: 0 = pass, 1 = FAIL (message on stdout), 2 = could not measure.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# gen_tts.SAMPLE_RATE — kept in sync manually; the audit must match what was written.
EXPECTED_SAMPLE_RATE = 24000

# chars per minute of delivered speech, and the allowed band around it
LANG_PROFILE = {
    "zh": {"cpm": 264, "band": 0.25},   # measured across healthy zh episodes: 234-243
    "en": {"cpm": 850, "band": 0.30},   # en episodes run 866-1025 chars/min
}
MAX_SILENCE_RATIO = 0.45                # healthy episodes sit at 22-27%


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=sample_rate,channels:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=90, check=True)
    return json.loads(out.stdout)


def detect_lang(chunks: list) -> str:
    text = "".join(c.get("text", "") for c in chunks)
    if not text:
        return "zh"
    ascii_ratio = sum(1 for ch in text if ord(ch) < 128) / len(text)
    return "en" if ascii_ratio > 0.85 else "zh"


def silence_ratio(path: Path) -> float | None:
    try:
        p = subprocess.run(
            ["ffmpeg", "-i", str(path), "-af",
             "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-"],
            capture_output=True, text=True, timeout=600)
    except Exception:
        return None
    total = sum(float(x) for x in re.findall(r"silence_duration: ([\d.]+)", p.stderr))
    m = re.search(r'"duration": "([\d.]+)"', _json_duration(path))
    if not m:
        return None
    dur = float(m.group(1))
    return total / dur if dur else None


def _json_duration(path: Path) -> str:
    return subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=90, check=True).stdout


def audit(chunks_path: Path, audio_path: Path, lang: str | None = None,
          strict: bool = False) -> tuple[bool, str]:
    if not audio_path.exists():
        return False, f"FAIL: audio missing: {audio_path}"
    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    chars = sum(len(c.get("text", "")) for c in chunks)
    if not chars:
        return False, "FAIL: no text in chunks"

    lang = lang or detect_lang(chunks)
    prof = LANG_PROFILE[lang]
    info = _probe(audio_path)
    stream = (info.get("streams") or [{}])[0]
    fmt = info.get("format") or {}

    rate = int(stream.get("sample_rate") or 0)
    dur = float(fmt.get("duration") or 0)
    if not dur:
        return False, "FAIL: ffprobe returned no duration"

    mins = dur / 60.0
    expected_min = chars / prof["cpm"]
    drift = (mins - expected_min) / expected_min
    cpm = chars / mins

    problems = []
    if rate != EXPECTED_SAMPLE_RATE:
        ratio = EXPECTED_SAMPLE_RATE / rate if rate else 0.0
        note = (f" -> audio plays {ratio:.2f}x {'slow' if ratio > 1 else 'fast'} "
                f"with pitch shifted {ratio:.2f}x" if rate else "")
        problems.append(
            f"sample_rate={rate}Hz but gen_tts writes {EXPECTED_SAMPLE_RATE}Hz{note}")
    if abs(drift) > prof["band"]:
        problems.append(
            f"duration {mins:.1f}min vs expected {expected_min:.1f}min "
            f"({drift:+.0%}, band ±{prof['band']:.0%}) — speech rate {cpm:.0f} "
            f"chars/min (target {prof['cpm']})")

    sil = silence_ratio(audio_path)
    if sil is not None and sil > MAX_SILENCE_RATIO:
        problems.append(f"silence {sil:.0%} of runtime (> {MAX_SILENCE_RATIO:.0%}) — padding/gap bug")

    head = (f"lang={lang} chars={chars} dur={mins:.1f}min cpm={cpm:.0f} "
            f"sr={rate}Hz sil={'n/a' if sil is None else f'{sil:.0%}'}")
    if problems:
        return False, "FAIL: " + head + "\n  - " + "\n  - ".join(problems)
    if strict and sil is None:
        return False, "FAIL: could not measure silence (" + head + ")"
    return True, "PASS: " + head


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Audit TTS audio against its script")
    ap.add_argument("chunks_json")
    ap.add_argument("audio")
    ap.add_argument("--lang", choices=["zh", "en"], default=None)
    ap.add_argument("--strict", action="store_true",
                    help="fail when silence cannot be measured")
    a = ap.parse_args(argv)
    try:
        ok, msg = audit(Path(a.chunks_json), Path(a.audio), a.lang, a.strict)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: ffprobe/ffmpeg failed: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
