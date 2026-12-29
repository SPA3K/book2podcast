import sys, json, yaml, io, time
from pathlib import Path
sys.path.insert(0, '.')
from b2p.tts import synthesize_chunk, pcm16_to_wav
from pydub import AudioSegment

# 加载角色音色
with open('drafts/医疗崩溃_characters.yaml') as f:
    char_data = yaml.safe_load(f)
chars = {}
for voice_id, voice_info in char_data.get('voices', {}).items():
    chars[voice_id] = {
        'voice_design': voice_info.get('style', ''),
        'mimo_style_tags': voice_info.get('style', ''),
    }

# 加载chunks
with open('drafts/医疗崩溃_chunks.json') as f:
    chunks = json.load(f)

print(f'Loaded {len(chunks)} chunks. Starting synthesis...', flush=True)

silence = AudioSegment.silent(duration=180)
final = AudioSegment.empty()

for i, chunk in enumerate(chunks):
    speaker = chunk.get('speaker', '')
    voice_id = chunk.get('voice_id', speaker)  # 优先用voice_id
    text = chunk.get('text', '')
    voice_info = chars.get(voice_id, {})
    print(f'  [{i:03d}/{len(chunks)}] {speaker} ({voice_id})', flush=True)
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

final.export('drafts/医疗崩溃_完整版.mp3', format='mp3', bitrate='192k')
dur = len(final) / 1000
print(f'\nDone! 医疗崩溃_完整版.mp3: {dur:.0f}s ({dur/60:.1f}min)')
