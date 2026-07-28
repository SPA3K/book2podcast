#!/usr/bin/env python3
"""EP01 TTS 生成（调用 b2p.gen_tts 统一模块）"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from b2p.gen_tts import generate_episode, load_character_voices
from pathlib import Path
import json

SCRIPT_DIR = Path(__file__).parent
CHAR_FILE = SCRIPT_DIR.parent / "characters.yaml"
CHUNKS_FILE = SCRIPT_DIR / "ep01_chunks.json"
OUTPUT = SCRIPT_DIR / "tts_full" / "ep01_full.mp3"

chunks = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))
voices = load_character_voices(CHAR_FILE)

OUTPUT.parent.mkdir(parents=True, exist_ok=True)
result = generate_episode(chunks, voices, OUTPUT)
print(json.dumps(result, indent=2, ensure_ascii=False))
