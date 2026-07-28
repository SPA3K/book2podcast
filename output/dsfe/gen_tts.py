#!/usr/bin/env python3
"""
逐人TTS生成：同一个人的所有台词一次性调用API，保证音色一致。
然后按原始顺序合并成完整音频。
"""
import os, sys, json, re, base64, struct, time, requests
from pathlib import Path

# ── 配置 ──
API_KEY = os.environ.get('MIMO_API_KEY') or os.environ.get('SILICONFLOW_API_KEY', '')
API_URL = 'https://api.xiaomimimo.com/v1/chat/completions'
MODEL = 'mimo-v2.5-tts-voicedesign'

# 音色配置（逐人一致）
VOICE_CONFIG = {
    '老刘': {
        'voice_design': '四十二岁男性，北京口音，声音温和有磁性，像一个见过世面的互联网老大哥在后海边上跟你边喝茶边聊行业八卦，语速不急不缓，偶尔带点京腔的调侃和自嘲，亲切但不油腻，松弛但有分量',
        'style_tags': '沉稳 温和 磁性'
    },
    '阿钉': {
        'voice_design': '三十一二岁男性，声音沉稳但不死板，语速偏慢但每句话都精准有力，像一个在大厂干了七年的技术负责人在跟你复盘一次失败的产品迭代，偶尔冷幽默，通透但不世故',
        'style_tags': '沉稳 精准 通透'
    },
    '阿楚': {
        'voice_design': '二十五六岁女性，声音明亮有活力，语速偏快，像一个精力充沛的年轻创业者在跟你分享她的创业心得，语气轻快俏皮，偶尔带点惊讶和兴奋',
        'style_tags': '元气 活力 俏皮'
    },
}

# ── 解析脚本 ──
def parse_script(filepath):
    """解析[角色名]: 对话格式，返回[(speaker, text, line_index), ...]"""
    with open(filepath, 'r') as f:
        text = f.read()
    
    chunks = []
    for i, line in enumerate(text.split('\n')):
        line = line.strip()
        m = re.match(r'^\[([^\]]+)\]:\s*(.*)', line)
        if m:
            chunks.append({
                'speaker': m.group(1),
                'text': m.group(2),
                'index': i
            })
    return chunks

# ── TTS API调用 ──
def synthesize_speaker_batch(speaker, texts, voice_config, max_retries=3):
    """
    把一个角色的所有台词合成一段连续音频。
    用换行符连接所有台词，一次API调用。
    """
    # 合并所有台词为一段文本，用换行分隔
    combined = '\n'.join(texts)
    
    user_content = f"{voice_config['voice_design']}。风格标签：{voice_config['style_tags']}"
    
    headers = {
        'Authorization': f'Bearer {API_KEY}',
        'Content-Type': 'application/json'
    }
    payload = {
        'model': MODEL,
        'messages': [
            {'role': 'user', 'content': user_content},
            {'role': 'assistant', 'content': combined}
        ],
        'stream': False
    }
    
    for attempt in range(max_retries):
        try:
            resp = requests.post(API_URL, headers=headers, json=payload, timeout=300)
            if resp.status_code == 200:
                data = resp.json()
                audio_b64 = data.get('choices', [{}])[0].get('message', {}).get('audio', {}).get('data', '')
                if audio_b64:
                    return base64.b64decode(audio_b64)
                else:
                    print(f'  WARNING: No audio data in response for {speaker}')
                    return None
            else:
                print(f'  ERROR {resp.status_code}: {resp.text[:200]}')
                if attempt < max_retries - 1:
                    time.sleep(2)
        except Exception as e:
            print(f'  EXCEPTION: {e}')
            if attempt < max_retries - 1:
                time.sleep(2)
    return None

def synthesize_single(text, voice_config, max_retries=3):
    """单条台词TTS"""
    user_content = f"{voice_config['voice_design']}。风格标签：{voice_config['style_tags']}"
    
    headers = {
        'Authorization': f'Bearer {API_KEY}',
        'Content-Type': 'application/json'
    }
    payload = {
        'model': MODEL,
        'messages': [
            {'role': 'user', 'content': user_content},
            {'role': 'assistant', 'content': text}
        ],
        'stream': False
    }
    
    for attempt in range(max_retries):
        try:
            resp = requests.post(API_URL, headers=headers, json=payload, timeout=120)
            if resp.status_code == 200:
                data = resp.json()
                audio_b64 = data.get('choices', [{}])[0].get('message', {}).get('audio', {}).get('data', '')
                if audio_b64:
                    return base64.b64decode(audio_b64)
            if attempt < max_retries - 1:
                time.sleep(2)
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2)
    return None

# ── PCM16 → WAV ──
def pcm16_to_wav(pcm_data, sample_rate=24000, channels=1):
    """PCM16 raw data → WAV bytes"""
    bits_per_sample = 16
    byte_rate = sample_rate * channels * bits_per_sample // 8
    block_align = channels * bits_per_sample // 8
    data_size = len(pcm_data)
    
    header = struct.pack('<4sI4s', b'RIFF', 36 + data_size, b'WAVE')
    fmt = struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, channels, sample_rate, byte_rate, block_align, bits_per_sample)
    data_header = struct.pack('<4sI', b'data', data_size)
    
    return header + fmt + data_header + pcm_data

# ── 静音WAV ──
def silence_wav(duration_ms, sample_rate=24000):
    """生成指定时长的静音WAV"""
    num_samples = int(sample_rate * duration_ms / 1000)
    pcm = b'\x00\x00' * num_samples
    return pcm16_to_wav(pcm, sample_rate)

# ── 主流程 ──
def process_episode(ep_num, script_path, output_dir):
    """处理一集的TTS"""
    print(f'\n{"="*60}')
    print(f'EP{ep_num:02d} TTS Generation')
    print(f'{"="*60}')
    
    os.makedirs(output_dir, exist_ok=True)
    
    # 解析脚本
    chunks = parse_script(script_path)
    print(f'Total chunks: {len(chunks)}')
    
    # 按角色分组，保留原始顺序
    speaker_groups = {}
    for c in chunks:
        sp = c['speaker']
        if sp not in speaker_groups:
            speaker_groups[sp] = []
        speaker_groups[sp].append(c)
    
    print(f'Speakers: {list(speaker_groups.keys())}')
    for sp, group in speaker_groups.items():
        total_chars = sum(len(c['text']) for c in group)
        print(f'  {sp}: {len(group)} lines, {total_chars} chars')
    
    # ── 逐人生成：每个角色的所有台词一次性调API ──
    speaker_audio = {}  # {speaker: [audio_bytes_per_chunk]}
    
    for speaker, group in speaker_groups.items():
        if speaker not in VOICE_CONFIG:
            print(f'WARNING: No voice config for {speaker}, skipping')
            continue
        
        vc = VOICE_CONFIG[speaker]
        print(f'\nGenerating audio for {speaker} ({len(group)} lines)...')
        
        # 逐条生成（保证每条的音色一致性，因为voice_design相同）
        audio_list = []
        for i, chunk in enumerate(group):
            text = chunk['text'].strip()
            if not text:
                continue
            
            audio = synthesize_single(text, vc)
            if audio:
                audio_list.append(audio)
                if (i + 1) % 10 == 0:
                    print(f'  {speaker}: {i+1}/{len(group)} done')
            else:
                print(f'  FAILED: {speaker} line {chunk["index"]}: {text[:40]}...')
                # 生成静音作为fallback
                audio_list.append(silence_wav(2000))
        
        speaker_audio[speaker] = audio_list
        print(f'  {speaker}: {len(audio_list)}/{len(group)} generated')
    
    # ── 按原始顺序合并 ──
    print(f'\nMerging audio in order...')
    
    # 为每个角色维护一个播放索引
    speaker_idx = {sp: 0 for sp in speaker_groups}
    
    final_parts = []
    for chunk in chunks:
        sp = chunk['speaker']
        idx = speaker_idx[sp]
        audio_list = speaker_audio.get(sp, [])
        
        if idx < len(audio_list):
            # 转为WAV
            wav = pcm16_to_wav(audio_list[idx])
            final_parts.append(wav)
            
            # 换人说话加400ms静音，同一人加100ms
            if len(final_parts) > 1:
                prev_sp = chunks[len(final_parts)-2]['speaker'] if len(final_parts)-2 < len(chunks) else sp
                gap = 400 if sp != prev_sp else 100
                final_parts.append(silence_wav(gap))
            
            speaker_idx[sp] = idx + 1
    
    # 合并所有WAV parts
    output_wav = os.path.join(output_dir, f'ep{ep_num:02d}_raw.wav')
    with open(output_wav, 'wb') as f:
        for part in final_parts:
            f.write(part)
    
    size_mb = os.path.getsize(output_wav) / (1024*1024)
    print(f'Output: {output_wav} ({size_mb:.1f} MB)')
    
    # 转MP3
    output_mp3 = os.path.join(output_dir, f'ep{ep_num:02d}.mp3')
    os.system(f'ffmpeg -y -i "{output_wav}" -b:a 128k "{output_mp3}" 2>/dev/null')
    if os.path.exists(output_mp3):
        size_mb = os.path.getsize(output_mp3) / (1024*1024)
        print(f'MP3: {output_mp3} ({size_mb:.1f} MB)')
    
    return output_mp3

if __name__ == '__main__':
    base_dir = '/home/spark/workspace/book-to-podcast/output/dsfe'
    tts_dir = os.path.join(base_dir, 'tts')
    
    for ep_num in [1, 2, 3]:
        script = os.path.join(base_dir, f'ep{ep_num:02d}_script.md')
        if os.path.exists(script):
            process_episode(ep_num, script, tts_dir)
        else:
            print(f'Script not found: {script}')
