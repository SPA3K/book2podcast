#!/usr/bin/env python3
"""逐人TTS - 带交叉淡化过渡"""
import os, sys, json, re, base64, struct, time, requests
import numpy as np
from pathlib import Path

API_KEY = os.environ.get('MIMO_API_KEY') or os.environ.get('SILICONFLOW_API_KEY', '')
API_URL = 'https://api.xiaomimimo.com/v1/chat/completions'
MODEL = 'mimo-v2.5-tts-voicedesign'
SR = 24000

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
    for attempt in range(retries):
        try:
            resp = requests.post(API_URL,
                headers={'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'},
                json={'model': MODEL, 'messages': [
                    {'role': 'user', 'content': f'{voice_design}。风格标签：{style_tags}'},
                    {'role': 'assistant', 'content': text}
                ]},
                timeout=120)
            if resp.status_code == 200:
                audio = resp.json().get('choices', [{}])[0].get('message', {}).get('audio', {}).get('data', '')
                if audio:
                    return base64.b64decode(audio)
            log(f'  API {resp.status_code} (attempt {attempt+1})')
        except Exception as e:
            log(f'  Error: {e} (attempt {attempt+1})')
        time.sleep(2)
    return None

def pcm_bytes_to_float(pcm_bytes):
    """PCM16 bytes → numpy float array [-1, 1]"""
    samples = np.frombuffer(pcm_bytes, dtype=np.int16)
    return samples.astype(np.float32) / 32768.0

def float_to_pcm_bytes(arr):
    """numpy float array → PCM16 bytes"""
    clipped = np.clip(arr, -1.0, 1.0)
    return (clipped * 32767).astype(np.int16).tobytes()

def fade_in_out(arr, fade_samples=1920):
    """给音频加淡入淡出 (80ms @ 24kHz = 1920 samples)"""
    n = len(arr)
    if n < fade_samples * 2:
        return arr
    result = arr.copy()
    # Fade in
    result[:fade_samples] *= np.linspace(0, 1, fade_samples)
    # Fade out
    result[-fade_samples:] *= np.linspace(1, 0, fade_samples)
    return result

def crossfade(seg_a, seg_b, overlap_samples=1920):
    """两段音频交叉淡化拼接 (80ms overlap)"""
    if len(seg_a) < overlap_samples or len(seg_b) < overlap_samples:
        # 太短，直接拼接
        return np.concatenate([seg_a, seg_b])
    
    # seg_a 尾部淡出，seg_b 头部淡入
    a_tail = seg_a[-overlap_samples:].copy()
    b_head = seg_b[:overlap_samples].copy()
    
    a_tail *= np.linspace(1, 0, overlap_samples)
    b_head *= np.linspace(0, 1, overlap_samples)
    
    result = np.concatenate([
        seg_a[:-overlap_samples],
        a_tail + b_head,
        seg_b[overlap_samples:]
    ])
    return result

def gap_silence_ms(ms):
    """生成指定毫秒数的静音"""
    n = int(SR * ms / 1000)
    return np.zeros(n, dtype=np.float32)

def pcm_to_wav(pcm_bytes):
    """PCM16 bytes → 完整WAV文件bytes"""
    n = len(pcm_bytes)
    return struct.pack('<4sI4s', b'RIFF', 36+n, b'WAVE') + \
           struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 1, SR, SR*2, 2, 16) + \
           struct.pack('<4sI', b'data', n) + pcm_bytes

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
    sp_audio = {}
    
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
            if pcm:
                arr = pcm_bytes_to_float(pcm)
                arr = fade_in_out(arr)  # 淡入淡出
                audio_list.append(arr)
                dur = len(arr) / SR
                log(f'  [{i+1}/{len(items)}] {dur:.1f}s')
            else:
                audio_list.append(None)
                log(f'  [{i+1}/{len(items)}] FAILED')
        
        sp_audio[speaker] = audio_list
        ok = sum(1 for a in audio_list if a is not None)
        log(f'  {speaker}: {ok}/{len(items)} ok')
    
    # ── 合并：带交叉淡化过渡 ──
    log(f'\nMerge with crossfade...')
    sp_idx = {sp: 0 for sp in groups}
    all_audio = None  # numpy array
    prev_sp = None
    
    FADE = 1920  # 80ms crossfade overlap
    
    for chunk in chunks:
        sp = chunk['speaker']
        idx = sp_idx[sp]
        audio_list = sp_audio.get(sp, [])
        
        if idx < len(audio_list) and audio_list[idx] is not None:
            seg = audio_list[idx]
            
            if all_audio is None:
                all_audio = seg
            else:
                # 决定间隔
                if sp != prev_sp:
                    # 换人：400ms静音 + 交叉淡化
                    gap = gap_silence_ms(320)  # 320ms静音 + 80ms淡入 = 400ms total
                    all_audio = np.concatenate([all_audio, gap])
                    all_audio = crossfade(all_audio, seg, FADE)
                else:
                    # 同一人：100ms静音 + 交叉淡化
                    gap = gap_silence_ms(20)  # 20ms静音 + 80ms淡入 = 100ms total
                    all_audio = np.concatenate([all_audio, gap])
                    all_audio = crossfade(all_audio, seg, FADE)
            
            prev_sp = sp
        
        sp_idx[sp] = idx + 1
    
    # Write WAV
    wav_path = out_dir / f'ep{ep_num:02d}_raw.wav'
    if all_audio is not None:
        pcm_bytes = float_to_pcm_bytes(all_audio)
        with open(wav_path, 'wb') as f:
            f.write(pcm_to_wav(pcm_bytes))
        
        duration = len(all_audio) / SR
        mb = os.path.getsize(wav_path) / 1024 / 1024
        log(f'WAV: {wav_path.name} ({mb:.1f}MB, {duration/60:.1f}min)')
        
        # Convert to MP3
        mp3_path = out_dir / f'ep{ep_num:02d}.mp3'
        os.system(f'ffmpeg -y -i "{wav_path}" -b:a 128k "{mp3_path}" 2>/dev/null')
        if mp3_path.exists():
            mb = os.path.getsize(mp3_path) / 1024 / 1024
            log(f'MP3: {mp3_path.name} ({mb:.1f}MB)')
        
        return mp3_path
    else:
        log('ERROR: No audio generated')
        return None

if __name__ == '__main__':
    for ep in [1, 2, 3]:
        process_episode(ep)
    log('\nAll done!')
