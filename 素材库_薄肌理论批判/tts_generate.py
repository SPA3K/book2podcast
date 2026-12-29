#!/usr/bin/env python3
"""薄肌理论批判 - TTS生成脚本"""
import json, os, sys, time, struct, base64, urllib.request
from pathlib import Path

# Load API key
from dotenv import load_dotenv
load_dotenv(Path.home() / "workspace/book-to-podcast/.env")
API_KEY = os.getenv("MIMO_API_KEY")
if not API_KEY:
    print("ERROR: MIMO_API_KEY not found"); sys.exit(1)

# Voice config - name → voice_id → style
VOICE_MAP = {
    "老刘": {"voice_id": "host-liu", "style": "沉稳 温和 聊天语气 自然 男性"},
    "陈老师": {"voice_id": "expert-chen", "style": "学者气质 沉稳有力 江浙口音 像在给学生讲课 历史厚重感 男性"},
    "阿楚": {"voice_id": "expert-achu", "style": "明亮 活力 快速 洞察 质疑 女性"},
}

# Paths
BASE = Path.home() / "workspace/book-to-podcast/素材库_薄肌理论批判"
CHUNKS_FILE = BASE / "chunks.json"
OUTPUT_DIR = BASE / "tts_output"
OUTPUT_DIR.mkdir(exist_ok=True)

# Load chunks
with open(CHUNKS_FILE) as f:
    chunks = json.load(f)

print(f"Total chunks: {len(chunks)}")

def pcm16_to_wav(pcm_data, sample_rate=24000, channels=1):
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

def generate_tts(text, style, max_retries=3):
    """Generate TTS for a single text chunk."""
    payload = {
        "model": "mimo-v2.5-tts-voicedesign",
        "messages": [
            {"role": "user", "content": style},
            {"role": "assistant", "content": text},
        ],
        "audio": {"format": "pcm16", "sample_rate": 24000},
    }
    data = json.dumps(payload).encode("utf-8")
    
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(
                "https://api.xiaomimimo.com/v1/chat/completions",
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {API_KEY}",
                },
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            
            audio_b64 = result["choices"][0]["message"]["audio"]["data"]
            pcm_data = base64.b64decode(audio_b64)
            return pcm_data
        except Exception as e:
            if attempt < max_retries - 1:
                wait = 2 ** (attempt + 1)
                print(f"    Retry {attempt+1}/{max_retries} after {wait}s: {e}")
                time.sleep(wait)
            else:
                print(f"    FAILED after {max_retries} attempts: {e}")
                return None

# Generate all chunks
silence_300ms = b"\x00" * (24000 * 2 * 300 // 1000)  # 300ms silence
silence_500ms = b"\x00" * (24000 * 2 * 500 // 1000)  # 500ms between speakers

all_pcm = []
prev_speaker = None
failed = []

for i, chunk in enumerate(chunks):
    name = chunk["name"]
    text = chunk["text"]
    voice = VOICE_MAP.get(name)
    
    if not voice:
        print(f"  [{i:03d}] UNKNOWN SPEAKER: {name}, skipping")
        failed.append(i)
        continue
    
    # Add gap between different speakers
    if prev_speaker and prev_speaker != name:
        all_pcm.append(silence_500ms)
    elif prev_speaker:
        all_pcm.append(silence_300ms)
    
    print(f"  [{i:03d}/{len(chunks)}] {name} ({voice['voice_id']}): {text[:40]}...", end=" ", flush=True)
    
    pcm = generate_tts(text, voice["style"])
    if pcm:
        all_pcm.append(pcm)
        # Save individual chunk
        wav = pcm16_to_wav(pcm)
        chunk_file = OUTPUT_DIR / f"chunk_{i:03d}_{voice['voice_id']}.wav"
        with open(chunk_file, "wb") as f:
            f.write(wav)
        duration = len(pcm) / (24000 * 2)
        print(f"✓ {duration:.1f}s")
    else:
        failed.append(i)
        print("✗ FAILED")
    
    prev_speaker = name
    time.sleep(0.3)  # Rate limit

# Concatenate all PCM
print(f"\nConcatenating {len(all_pcm)} chunks...")
combined_pcm = b"".join(all_pcm)
combined_wav = pcm16_to_wav(combined_pcm)

# Save final output
final_wav = OUTPUT_DIR / "薄肌理论批判_full.wav"
with open(final_wav, "wb") as f:
    f.write(combined_wav)

total_duration = len(combined_pcm) / (24000 * 2)
print(f"\n=== Done ===")
print(f"Output: {final_wav}")
print(f"Duration: {total_duration:.1f}s ({total_duration/60:.1f}min)")
print(f"Size: {len(combined_wav) / 1024 / 1024:.1f}MB")
if failed:
    print(f"Failed chunks: {failed}")
else:
    print("All chunks generated successfully!")
