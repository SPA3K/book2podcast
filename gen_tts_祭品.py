#!/usr/bin/env python3
"""gen_tts for 播客「当社会需要一个祭品」"""
import json, os, struct, time, urllib.request, urllib.error

# Config
CHUNKS_FILE = '/home/spark/workspace/book-to-podcast/chunks_祭品.json'
OUTPUT_DIR = '/home/spark/workspace/book-to-podcast/audio_祭品'
FINAL_OUTPUT = '/home/spark/workspace/book-to-podcast/当社会需要一个祭品.wav'
API_URL = 'https://api.xiaomimimo.com/v1/chat/completions'
MODEL = 'mimo-v2.5-tts-voicedesign'
SAMPLE_RATE = 24000
GAP_MS = 400  # gap between speakers in ms

# Load API key
API_KEY = None
with open('/home/spark/.hermes/.env') as f:
    for line in f:
        if 'MIMO_API_KEY' in line and '=' in line:
            API_KEY = line.split('=', 1)[1].strip().strip('"').strip("'")
            break

if not API_KEY:
    raise RuntimeError("MIMO_API_KEY not found")

# Load chunks
with open(CHUNKS_FILE, 'r') as f:
    chunks = json.load(f)

# Create output dir
os.makedirs(OUTPUT_DIR, exist_ok=True)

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

def generate_tts(text, style, output_path, max_retries=3):
    """Generate TTS for a single chunk with retry."""
    for attempt in range(max_retries):
        try:
            payload = {
                "model": MODEL,
                "messages": [
                    {"role": "user", "content": style},
                    {"role": "assistant", "content": text},
                ],
                "audio": {"format": "pcm16", "sample_rate": SAMPLE_RATE},
            }
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                API_URL, data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {API_KEY}",
                },
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            
            audio_b64 = result["choices"][0]["message"]["audio"]["data"]
            pcm_data = __import__("base64").b64decode(audio_b64)
            wav_data = pcm16_to_wav(pcm_data, SAMPLE_RATE)
            
            with open(output_path, 'wb') as f:
                f.write(wav_data)
            
            return len(pcm_data) / (SAMPLE_RATE * 2)  # duration in seconds
        except Exception as e:
            if attempt < max_retries - 1:
                wait = 2 ** (attempt + 1)
                print(f"    Retry {attempt+1}/{max_retries} after {wait}s: {e}")
                time.sleep(wait)
            else:
                print(f"    FAILED after {max_retries} attempts: {e}")
                return None

# Process chunks
print(f"Starting TTS generation: {len(chunks)} chunks")
print(f"Output: {OUTPUT_DIR}")
print()

total_duration = 0
failed = []
skipped = 0

for i, chunk in enumerate(chunks):
    chunk_id = chunk['id']
    output_path = os.path.join(OUTPUT_DIR, f"{chunk_id:03d}_{chunk['speaker']}.wav")
    
    # Skip if already exists
    if os.path.exists(output_path) and os.path.getsize(output_path) > 100:
        skipped += 1
        continue
    
    text = chunk['text']
    style = chunk['voice_style']
    
    # Truncate if too long (mimo has ~500 char limit per request)
    if len(text) > 450:
        # Split at sentence boundary
        sentences = text.replace('。', '。\n').replace('！', '！\n').replace('？', '？\n').split('\n')
        text = ''
        for s in sentences:
            if len(text) + len(s) > 450:
                break
            text += s
        text = text.strip()
    
    print(f"[{chunk_id}/{len(chunks)}] {chunk['speaker']}: {text[:40]}...")
    duration = generate_tts(text, style, output_path)
    
    if duration:
        total_duration += duration
        print(f"  -> {duration:.1f}s")
    else:
        failed.append(chunk_id)
        print(f"  -> FAILED")
    
    # Rate limiting: pause between requests
    time.sleep(0.3)

print(f"\nDone!")
print(f"  Total chunks: {len(chunks)}")
print(f"  Skipped (already exists): {skipped}")
print(f"  Failed: {len(failed)}")
if failed:
    print(f"  Failed IDs: {failed}")
print(f"  Total audio duration: {total_duration:.0f}s ({total_duration/60:.1f}min)")
