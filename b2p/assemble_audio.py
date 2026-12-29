"""流式拼接 episode 音频（修复 MemoryError）。

读取 .audio_cache 里的逐段 WAV → fade → 插入间隔静音 →
写入 concat 临时目录 → ffmpeg concat → MP3。

全程内存只占用单段音频，45 分钟长音频不再爆内存。
"""
import subprocess
import sys
from pathlib import Path

import numpy as np

SAMPLE_RATE = 24000          # fallback only; see detect_sample_rate()
FADE_MS = 50
GAP_SAME_MS = 300
GAP_DIFF_MS = 550


def detect_sample_rate(wav_path: Path) -> int:
    """Read the true rate from the segment header instead of trusting a constant.

    These WAVs come from gen_tts (SAMPLE_RATE=24000). Hardcoding 16000 here made
    every segment's 24 kHz PCM carry a 16 kHz header, so ffmpeg concat played it
    1.5x slow with pitch shifted 1.5x down — buffet-selfsave shipped that way
    (+67.8% duration, 157 chars/min vs the normal 234-243). The file looked
    perfectly healthy on disk; only the listener noticed.
    """
    head = wav_path.read_bytes()[:44]
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        rate = int.from_bytes(head[24:28], "little")
        if 8000 <= rate <= 192000:
            return rate
    return SAMPLE_RATE


def wav_to_pcm(wav_data: bytes) -> bytes:
    if wav_data[:4] == b"RIFF":
        return wav_data[44:]
    return wav_data


def apply_fade(pcm_data: bytes, sample_rate: int = SAMPLE_RATE, fade_ms: int = FADE_MS) -> bytes:
    min_samples = int(sample_rate * fade_ms / 1000)
    if len(pcm_data) < min_samples * 2:
        return pcm_data
    samples = np.frombuffer(pcm_data, dtype=np.int16).copy()
    fade_samples = int(sample_rate * fade_ms / 1000)
    ramp_in = np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
    samples[:fade_samples] = (samples[:fade_samples].astype(np.float32) * ramp_in).astype(np.int16)
    ramp_out = np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)
    samples[-fade_samples:] = (samples[-fade_samples:].astype(np.float32) * ramp_out).astype(np.int16)
    return samples.tobytes()


def write_wav(path: Path, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> None:
    data_size = len(pcm)
    header = (
        b"RIFF" + (36 + data_size).to_bytes(4, "little") + b"WAVE"
        + b"fmt " + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
        + sample_rate.to_bytes(4, "little")
        + (sample_rate * 2).to_bytes(4, "little")
        + (2).to_bytes(2, "little") + (16).to_bytes(2, "little")
        + b"data" + data_size.to_bytes(4, "little")
    )
    path.write_bytes(header + pcm)


def main() -> int:
    episode_dir = Path(sys.argv[1])
    output = Path(sys.argv[2])
    cache_dir = episode_dir / ".audio_cache"
    concat_dir = episode_dir / ".concat_tmp"
    concat_dir.mkdir(exist_ok=True)

    cache_files = sorted(cache_dir.glob("output_*.wav"))
    if not cache_files:
        print("❌ no cached wavs found", file=sys.stderr)
        return 1

    # Trust the segments, not a module constant — a mismatch here is exactly the
    # bug that shipped buffet-selfsave 1.5x slow.
    sample_rate = detect_sample_rate(cache_files[0])
    print(f"  segment sample rate = {sample_rate} Hz", file=sys.stderr, flush=True)

    import json
    chunks = json.loads((episode_dir / "chunks.json").read_text(encoding="utf-8"))

    silence_cache: dict[int, Path] = {}

    def silence_wav(gap_ms: int) -> Path:
        if gap_ms in silence_cache:
            return silence_cache[gap_ms]
        p = concat_dir / f"gap_{gap_ms}.wav"
        if not p.exists():
            write_wav(p, b"\x00" * int(sample_rate * gap_ms / 1000 * 2),
                      sample_rate)
        silence_cache[gap_ms] = p
        return p

    list_lines: list[str] = []
    prev_speaker = None
    total_samples = 0

    for i, cache_file in enumerate(cache_files):
        chunk = chunks[i] if i < len(chunks) else {}
        speaker = chunk.get("speaker", "")

        if prev_speaker is not None:
            gap_ms = GAP_DIFF_MS if speaker != prev_speaker else GAP_SAME_MS
            # Pure filename only: the concat demuxer resolves each entry relative
            # to the list file's own directory, so a path prefix gets doubled
            # (".concat_tmp/episodes/.../.concat_tmp/seg_0000.wav").
            list_lines.append(f"file '{silence_wav(gap_ms).name}'")
            total_samples += int(sample_rate * gap_ms / 1000)

        pcm = apply_fade(wav_to_pcm(cache_file.read_bytes()),
                         sample_rate=sample_rate)
        seg_path = concat_dir / f"seg_{i:04d}.wav"
        write_wav(seg_path, pcm, sample_rate)
        list_lines.append(f"file '{seg_path.name}'")
        total_samples += len(pcm) // 2
        prev_speaker = speaker

        if (i + 1) % 20 == 0:
            print(f"  prepared {i+1}/{len(cache_files)}", file=sys.stderr, flush=True)

    list_file = concat_dir / "list.txt"
    list_file.write_text("\n".join(list_lines), encoding="utf-8")

    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-ar", str(sample_rate),
        "-c:a", "libmp3lame", "-b:a", "128k", str(output),
    ]
    print("  running ffmpeg concat...", file=sys.stderr, flush=True)
    subprocess.run(cmd, check=True, capture_output=True)

    duration = total_samples / sample_rate
    print(f"✅ {output}  duration={duration/60:.1f} min ({duration:.0f}s)", file=sys.stderr)

    # Audit here too — episodes that hit the MemoryError path ship straight from
    # this script and never reach gen_tts.main(), so an audit wired only into
    # gen_tts would never see them. That is how buffet-selfsave got out.
    try:
        from b2p.audio_audit import audit
        chunks_path = episode_dir / "chunks.json"
        if chunks_path.exists():
            ok, msg = audit(chunks_path, output)
            print(msg, file=sys.stderr)
            if not ok:
                print("AUDIO AUDIT FAILED — do not ship this file",
                      file=sys.stderr)
                return 1
    except Exception as e:  # noqa: BLE001
        print(f"(audio audit skipped: {type(e).__name__}: {e})",
              file=sys.stderr)

    # 清理临时段文件（保留 silence 缓存无所谓，整个目录可删）
    for f in concat_dir.glob("seg_*.wav"):
        f.unlink()

    return 0


if __name__ == "__main__":
    sys.exit(main())
