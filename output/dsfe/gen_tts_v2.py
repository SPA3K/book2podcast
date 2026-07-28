#!/usr/bin/env python3
"""逐人TTS - 健壮版，带进度输出和错误处理"""
import os, sys, json, re, base64, struct, time, requests
from pathlib import Path

API_KEY = os.environ.get('MIMO_API_KEY') or os.environ.get('SILICONFLOW_API_KEY', '')
API_URL = 'https://api.xiaomimimo.com/v1/chat/completions'
MODEL = 'mimo-v2.5-tts-voicedesign'

VOICES = {
    '老刘': ('四十二岁男性，北京口音，声音温和有磁性，像一个见过世面的互联网老大哥在后海边上跟你边喝茶边聊行业八卦，语速不急不缓，偶尔带点京腔的调侃和自嘲，亲切但不油腻，松弛但有分量', '沉稳 温和 磁性'),
    '阿钉': ('三十一二岁男性，声音沉稳但不死板，语速偏慢但每句话都精准有力，像一个在大厂干了七年的技术负责人在跟你复盘一次失败的产品迭代，偶尔冷幽默，通透但不世故', '沉稳 精准 通透'),
    '阿楚': ('二十五六岁女性，声音明亮有活力，语速偏快，像一个精力充沛的年轻创业者在跟你分享她的创业心得，语气轻快俏皮，偶尔带点惊讶和兴奋', '元气 活力 俏皮'),
}

def log(msg):
    print(msg, flush=True)

def parse_script(path):
    chunks = []
    with open(path) as f:
        for i, line in enumerate(f):
            m = re.match(r'^\[([^\]]+)\]:\s*(.*)', line.strip())
            if m:
                chunks.append({'speaker': m.group(1), 'text': m.group(2), 'idx': i})
    return chunks

def tts(text, voice_design, style_tags, retries=3):
    """单条TTS，返回PCM bytes or None"""
    for attempt in range(retries):
        try:
            resp = requests.post(API_URL, 
                headers={'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'},
                json={
                    'model': MODEL,
                    'messages': [
                        {'role': 'user', 'content': f'{voice_design}。风格标签：{style_tags}'},
                        {'role': 'assistant', 'content': text}
                    ]
                },
                timeout=120)
            if resp.status_code == 200:
                data = resp.json()
                audio = data.get('choices', [{}])[0].get('message', {}).get('audio', {}).get('data', '')
                if audio:
                    return base64.b64decode(audio)
            log(f'  API {resp.status_code} (attempt {attempt+1})')
        except Exception as e:
            log(f'  Error: {e} (attempt {attempt+1})')
        time.sleep(2)
    return None

def pcm_to_wav(pcm, sr=24000):
    n = len(pcm)
    return struct.pack('<4sI4s', b'RIFF', 36+n, b'WAVE') + \
           struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 1, sr, sr*2, 2, 16) + \
           struct.pack('<4sI', b'data', n) + pcm

def silence(ms, sr=24000):
    return pcm_to_wav(b'\x00\x00' * int(sr * ms / 1000), sr)

def process_episode(ep_num):
    base = Path('/home/spark/workspace/book-to-podcast/output/dsfe')
    script = base / f'ep{ep_num:02d}_script.md'
    out_dir = base / 'tts'
    out_dir.mkdir(exist_ok=True)
    
    log(f'\n{"="*50}')
    log(f'EP{ep_num:02d}')
    log(f'{"="*50}')
    
    chunks = parse_script(script)
    log(f'Chunks: {len(chunks)}')
    
    # Group by speaker
    groups = {}
    for c in chunks:
        sp = c['speaker']
        if sp not in groups:
            groups[sp] = []
        groups[sp].append(c)
    
    for sp, g in groups.items():
        log(f'  {sp}: {len(g)} lines')
    
    # Generate audio per speaker
    sp_audio = {}  # {speaker: [pcm_bytes, ...]}
    
    for speaker, items in groups.items():
        if speaker not in VOICES:
            log(f'No voice for {speaker}, skip')
            continue
        
        vd, st = VOICES[speaker]
        log(f'\nGenerate {speaker} ({len(items)} lines)...')
        audio_list = []
        
        for i, item in enumerate(items):
            text = item['text'].strip()
            if not text:
                audio_list.append(None)
                continue
            
            pcm = tts(text, vd, st)
            audio_list.append(pcm)
            
            if pcm:
                dur = len(pcm) / 24000 / 2
                log(f'  [{i+1}/{len(items)}] {dur:.1f}s')
            else:
                log(f'  [{i+1}/{len(items)}] FAILED')
        
        sp_audio[speaker] = audio_list
        ok = sum(1 for a in audio_list if a is not None)
        log(f'  {speaker}: {ok}/{len(items)} ok')
    
    # Merge in order - concatenate RAW PCM first, then add single WAV header
    log(f'\nMerge...')
    sp_idx = {sp: 0 for sp in groups}
    all_pcm = bytearray()
    prev_sp = None
    sr = 24000
    
    for chunk in chunks:
        sp = chunk['speaker']
        idx = sp_idx[sp]
        audio_list = sp_audio.get(sp, [])
        
        if idx < len(audio_list) and audio_list[idx] is not None:
            # Gap: 400ms if speaker changed, 100ms if same
            gap_ms = 400 if sp != prev_sp else 100
            gap_samples = int(sr * gap_ms / 1000)
            all_pcm.extend(b'\x00\x00' * gap_samples)
            all_pcm.extend(audio_list[idx])
            prev_sp = sp
        
        sp_idx[sp] = idx + 1
    
    # Write single WAV with correct header
    wav_path = out_dir / f'ep{ep_num:02d}_raw.wav'
    with open(wav_path, 'wb') as f:
        f.write(pcm_to_wav(bytes(all_pcm), sr))
    
    mb = os.path.getsize(wav_path) / 1024 / 1024
    log(f'WAV: {wav_path.name} ({mb:.1f}MB)')
    
    # Convert to MP3
    mp3_path = out_dir / f'ep{ep_num:02d}.mp3'
    os.system(f'ffmpeg -y -i "{wav_path}" -b:a 128k "{mp3_path}" 2>/dev/null')
    if mp3_path.exists():
        mb = os.path.getsize(mp3_path) / 1024 / 1024
        log(f'MP3: {mp3_path.name} ({mb:.1f}MB)')
    
    return mp3_path

if __name__ == '__main__':
    for ep in [1, 2, 3]:
        process_episode(ep)
    log('\nAll done!')
