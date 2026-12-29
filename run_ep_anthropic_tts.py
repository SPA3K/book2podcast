#!/usr/bin/env python3
"""TTS runner — episodes/anthropic-ipo-bubble
按角色 voice_design 逐 chunk 合成 PCM，400ms 换人停顿，24kHz，输出 wav + mp3
支持断点续跑：已有 .pcm 的 chunk 跳过
"""
import base64
import json
import os
import struct
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).parent
EP = ROOT / 'episodes' / 'anthropic-ipo-bubble'
TTS_DIR = EP / 'tts'
TTS_DIR.mkdir(exist_ok=True)

API_URL = 'https://api.xiaomimimo.com/v1/chat/completions'
MODEL = 'mimo-v2.5-tts-voicedesign'
SAMPLE_RATE = 24000

# 角色音色（含性别标记；不加语速描述，见 mimo-tts-integration 技能）
VOICES = {
    '老刘': '沉稳 温和 聊天语气 自然 男性',
    '阿楚': '明亮 活力 快速 洞察 女性',
    '小雨': '知性 温和 学者 女性',
}

# API key
API_KEY = None
for envfile in [ROOT / '.env', Path.home() / '.hermes' / '.env']:
    if envfile.exists():
        for line in envfile.read_text(encoding='utf-8').splitlines():
            if line.startswith('MIMO_API_KEY='):
                API_KEY = line.split('=', 1)[1].strip().strip('"').strip("'")
                break
    if API_KEY:
        break
if not API_KEY:
    raise RuntimeError('MIMO_API_KEY not found')

chunks = json.loads((EP / 'chunks.json').read_text(encoding='utf-8'))
print(f'chunks: {len(chunks)}')

def gen_one(idx, text, style, max_retries=4):
    out = TTS_DIR / f'{idx:03d}.pcm'
    if out.exists() and out.stat().st_size > 1000:
        return True
    payload = {
        'model': MODEL,
        'messages': [
            {'role': 'user', 'content': style},
            {'role': 'assistant', 'content': text},
        ],
        'audio': {'format': 'pcm16', 'sample_rate': SAMPLE_RATE},
    }
    data = json.dumps(payload).encode('utf-8')
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(
                API_URL, data=data,
                headers={'Content-Type': 'application/json',
                         'Authorization': f'Bearer {API_KEY}'})
            with urllib.request.urlopen(req, timeout=90) as resp:
                result = json.loads(resp.read().decode('utf-8'))
            audio = result['choices'][0]['message']['audio']['data']
            pcm = base64.b64decode(audio)
            if len(pcm) < 1000:
                raise ValueError(f'too short pcm: {len(pcm)}')
            out.write_bytes(pcm)
            return True
        except Exception as e:
            wait = 2 ** attempt * 3
            print(f'  [{idx}] attempt {attempt+1} failed: {str(e)[:120]} — retry in {wait}s', flush=True)
            time.sleep(wait)
    print(f'  [{idx}] FAILED after {max_retries} attempts', flush=True)
    return False

# 逐 chunk 生成
fails = []
for i, c in enumerate(chunks):
    speaker = c['speaker']
    style = VOICES.get(speaker)
    if not style:
        print(f'  [{i}] unknown speaker {speaker}!', flush=True)
        fails.append(i)
        continue
    if (TTS_DIR / f'{i:03d}.pcm').exists():
        if i % 20 == 0:
            print(f'[{i}/{len(chunks)}] cached, continue...', flush=True)
        continue
    ok = gen_one(i, c['text'], style)
    if not ok:
        fails.append(i)
    if i % 10 == 0:
        print(f'[{i}/{len(chunks)}] done', flush=True)
    time.sleep(0.3)

print(f'generation complete. fails: {fails}', flush=True)
if fails:
    sys.exit(1)

# 合并：同人 120ms，换人 400ms
GAP_MS = {'same': 120, 'change': 400}
merged = bytearray()
prev_speaker = None
for i, c in enumerate(chunks):
    pcm = (TTS_DIR / f'{i:03d}.pcm').read_bytes()
    if prev_speaker is not None:
        gap = GAP_MS['change'] if c['speaker'] != prev_speaker else GAP_MS['same']
        merged += b'\x00' * (SAMPLE_RATE * 2 * gap // 1000)
    merged += pcm
    prev_speaker = c['speaker']

def pcm16_to_wav(pcm_data, sample_rate=24000):
    header = struct.pack(
        '<4sI4s4sIHHIIHH4sI',
        b'RIFF', 36 + len(pcm_data), b'WAVE',
        b'fmt ', 16, 1, 1, sample_rate, sample_rate * 2, 2, 16,
        b'data', len(pcm_data))
    return header + bytes(pcm_data)

wav_path = EP / 'claude越强我越心虚.wav'
wav_path.write_bytes(pcm16_to_wav(merged))
dur = len(merged) / 2 / SAMPLE_RATE
print(f'WAV written: {wav_path}  duration: {dur/60:.1f} min', flush=True)
