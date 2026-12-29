#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""TTS 启动器：手动解析 .env（b2p venv 无 dotenv）→ gen_tts 全流程

用法: E:/venvs/b2p/Scripts/python.exe run_tts.py
断点续传: .audio_cache/ 已有段直接复用；改稿后删对应 wav 再跑即增量重渲。
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from b2p.gen_tts import main  # noqa: E402

sys.argv = [
    "gen_tts",
    "episodes/ep_edgerunners-delivery/chunks.json",
    "episodes/ep_edgerunners-delivery/output.mp3",
    "--characters", "episodes/ep_edgerunners-delivery/characters.yaml",
    "--fade-ms", "8",
]
sys.exit(main())
