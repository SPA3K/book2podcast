import sys, json, yaml, io, time
from pathlib import Path
sys.path.insert(0, '.')
from b2p.tts import synthesize_chunk, pcm16_to_wav, load_character_voices
from pydub import AudioSegment

chars = load_character_voices(Path('output/musk/characters.yaml'))
with open('output/musk/scripts/ep03_chunks.json') as f:
    chunks = json.load(f)

print(f'Loaded {len(chunks)} chunks. Starting synthesis...', flush=True)

silence = AudioSegment.silent(duration=180)
final = AudioSegment.empty()

for i, chunk in enumerate(chunks):
    speaker = chunk.get('speaker', '')
    text = chunk.get('text', '')
    voice_info = chars.get(speaker, {})
    print(f'  [{i:02d}/{len(chunks)}] {speaker}', flush=True)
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

final.export('output/musk/audio/ep03.mp3', format='mp3', bitrate='192k')
dur = len(final) / 1000
print(f'\nDone! ep03.mp3: {dur:.0f}s ({dur/60:.1f}min)')
