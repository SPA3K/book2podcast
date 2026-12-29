#!/usr/bin/env python3
"""奥本海默篇TTS生成"""
import sys, json, yaml, io, time
from pathlib import Path
sys.path.insert(0, '.')
from b2p.tts import synthesize_chunk, pcm16_to_wav, load_character_voices
from pydub import AudioSegment

# 加载角色配置
chars = load_character_voices(Path('output/oppenheimer/characters.yaml'))

# 加载chunks
with open('output/oppenheimer/chunks.json', 'r', encoding='utf-8') as f:
    chunks = json.load(f)

print(f'加载 {len(chunks)} 条对话，开始合成...', flush=True)

silence = AudioSegment.silent(duration=180)
final = AudioSegment.empty()

# 确保输出目录存在
output_dir = Path('output/oppenheimer/audio')
output_dir.mkdir(parents=True, exist_ok=True)

for i, chunk in enumerate(chunks):
    speaker = chunk.get('speaker', '')
    text = chunk.get('text', '')
    voice_info = chars.get(speaker, {})
    
    if not voice_info:
        print(f'  [{i:03d}/{len(chunks)}] 跳过 {speaker} (无语音配置)', flush=True)
        continue
    
    print(f'  [{i:03d}/{len(chunks)}] {speaker}: {text[:30]}...', flush=True)
    
    try:
        pcm = synthesize_chunk(
            text=text,
            voice=voice_info.get('voice_design', ''),
            style_tags=voice_info.get('mimo_style_tags', '')
        )
        wav = pcm16_to_wav(pcm)
        buf = io.BytesIO(wav)
        seg = AudioSegment.from_file(buf, format='wav')
        final += seg
        if i < len(chunks) - 1:
            final += silence
        time.sleep(0.2)
    except Exception as e:
        print(f'  [{i:03d}/{len(chunks)}] 错误: {e}', flush=True)
        continue

# 保存音频
output_file = output_dir / 'oppenheimer.mp3'
final.export(str(output_file), format='mp3', bitrate='192k')

dur = len(final) / 1000
print(f'\n完成! oppenheimer.mp3: {dur:.0f}s ({dur/60:.1f}min)')
print(f'保存位置: {output_file}')
