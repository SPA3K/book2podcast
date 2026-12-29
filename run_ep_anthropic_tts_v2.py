#!/usr/bin/env python3
"""增量 TTS v2 — 按 md5(text) 做缓存键
1) 把 tts/NNN.pcm（v1 按序号命名）迁移成 md5 命名
2) 只合成新增 chunk
3) 按 v2 顺序合并 → wav
"""
import base64, hashlib, json, struct, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
EP = ROOT / 'episodes' / 'anthropic-ipo-bubble'
TTS_DIR = EP / 'tts'
API_URL = 'https://api.xiaomimimo.com/v1/chat/completions'
MODEL = 'mimo-v2.5-tts-voicedesign'
SAMPLE_RATE = 24000

VOICES = {
    '老刘': '沉稳 温和 聊天语气 自然 男性',
    '阿楚': '明亮 活力 快速 洞察 女性',
    '小雨': '知性 温和 学者 女性',
}

API_KEY = None
for envfile in [ROOT / '.env', Path.home() / '.hermes' / '.env']:
    if envfile.exists():
        for line in envfile.read_text(encoding='utf-8').splitlines():
            if line.startswith('MIMO_API_KEY='):
                API_KEY = line.split('=', 1)[1].strip().strip('"').strip("'")
                break
    if API_KEY:
        break
assert API_KEY, 'MIMO_API_KEY not found'

def key(text):
    return hashlib.md5(text.encode('utf-8')).hexdigest()[:16]

v1 = json.loads((EP / 'chunks_v1.json').read_text(encoding='utf-8'))
v2 = json.loads((EP / 'chunks.json').read_text(encoding='utf-8'))

# 1) 迁移 v1 序号命名 → md5 命名
migrated = 0
for i, c in enumerate(v1):
    old = TTS_DIR / f'{i:03d}.pcm'
    new = TTS_DIR / f'{key(c["text"])}.pcm'
    if old.exists() and not new.exists():
        old.rename(new)
        migrated += 1
print(f'migrated: {migrated}', flush=True)

def gen_one(text, style, k, max_retries=4):
    out = TTS_DIR / f'{k}.pcm'
    if out.exists() and out.stat().st_size > 1000:
        return True
    payload = {
        'model': MODEL,
        'messages': [{'role': 'user', 'content': style},
                     {'role': 'assistant', 'content': text}],
        'audio': {'format': 'pcm16', 'sample_rate': SAMPLE_RATE},
    }
    data = json.dumps(payload).encode('utf-8')
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(API_URL, data=data, headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {API_KEY}'})
            with urllib.request.urlopen(req, timeout=90) as resp:
                result = json.loads(resp.read().decode('utf-8'))
            pcm = base64.b64decode(result['choices'][0]['message']['audio']['data'])
            assert len(pcm) > 1000, f'too short: {len(pcm)}'
            out.write_bytes(pcm)
            return True
        except Exception as e:
            print(f'  retry {attempt+1}: {str(e)[:100]}', flush=True)
            time.sleep(2 ** attempt * 3)
    return False

# 2) 合成缺失（新增 7 段）
missing = [c for c in v2 if not (TTS_DIR / f'{key(c["text"])}.pcm').exists()]
print(f'missing: {len(missing)}', flush=True)
fails = []
for i, c in enumerate(missing):
    ok = gen_one(c['text'], VOICES[c['speaker']], key(c['text']))
    print(f'[{i+1}/{len(missing)}] {c["speaker"]} {"ok" if ok else "FAIL"}', flush=True)
    if not ok:
        fails.append(c['text'][:30])
if fails:
    print(f'FAILED: {fails}', flush=True)
    sys.exit(1)

# 3) 按 v2 顺序合并
merged = bytearray()
prev = None
for c in v2:
    pcm = (TTS_DIR / f'{key(c["text"])}.pcm').read_bytes()
    if prev is not None:
        gap_ms = 400 if c['speaker'] != prev else 120
        merged += b'\x00' * (SAMPLE_RATE * 2 * gap_ms // 1000)
    merged += pcm
    prev = c['speaker']

header = struct.pack('<4sI4s4sIHHIIHH4sI',
    b'RIFF', 36 + len(merged), b'WAVE',
    b'fmt ', 16, 1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16,
    b'data', len(merged))
(EP / 'claude越强我越心虚.wav').write_bytes(header + bytes(merged))
print(f'WAV written. duration: {len(merged)/2/SAMPLE_RATE/60:.1f} min', flush=True)
