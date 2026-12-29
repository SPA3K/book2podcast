#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""shownotes 时间轴：ffprobe 缓存分段实测时长 × 关键句定位章节点

用法: py -3 _shownotes.py
输入: chunks.json + .audio_cache/<stem>_NNNN.wav（gen_tts 产物）+ CHAPTERS 定义
输出: shownotes.txt（逐行 "MM:SS 标题"，供 _publish.py insert_text）
规则: 每个章节点必须有唯一 key 子串，找不到 -> sys.exit(1) MISSING（防假时间轴）
"""
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ── 章节点：(在 chunks 文本里搜的唯一 key, 标题)  ← 写完逐字稿后回填 ──
CHAPTERS = [
    ("九号电动车被改得花里胡哨", "01 · 刷到那条 AI 短片"),
    ("最烂的垃圾梗", "02 · 这波二创到底是什么"),
    ("红灯停表", "03 · 根因解剖（上）：等红灯的账"),
    ("上面不让解", "04 · 解限速：给车装义体"),
    ("梁杰财", "05 · 梁厨师：当苦难拒绝当梗"),
    ("三百三十一万", "06 · 苦难的可见性门槛"),
    ("预言提前到了", "07 · 收束：预言的警钟"),
]


def ffprobe(p: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(p)],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def main() -> int:
    chunks = json.loads((HERE / "chunks.json").read_text(encoding="utf-8"))
    # 缓存 wav（gen_tts 断点续传文件）
    caches = sorted((HERE / ".audio_cache").glob("*.wav"))
    if len(caches) != len(chunks):
        print(f"MISSING: cache {len(caches)} != chunks {len(chunks)}")
        return 1
    durs = [ffprobe(c) for c in caches]
    # 说话人间隔（gen_tts 同人 0.1s / 换人 0.4s）
    gaps = [0.0]
    for i in range(1, len(chunks)):
        gaps.append(0.1 if chunks[i]["speaker"] == chunks[i - 1]["speaker"] else 0.4)
    # 每个 chunk 结束时刻（含间隔）
    ends, t = [], 0.0
    for d, g in zip(durs, gaps):
        t += g + d
        ends.append(t)
    total = ends[-1]
    print(f"total = {total:.1f}s = {int(total // 60):02d}:{int(total % 60):02d}")

    lines = []
    for key, title in CHAPTERS:
        hit = None
        for i, c in enumerate(chunks):
            if key in c["text"]:
                hit = ends[i]
                break
        if hit is None:
            print(f"MISSING key: {key}")
            return 1
        lines.append(f"{int(hit // 60):02d}:{int(hit % 60):02d} {title}")
        print(f"  {lines[-1]}   <- {key!r} @chunk{i}")

    # 头部简介（首行 00:00）
    body = "00:00 夜之城没有活着的单王 | 赛博朋克×外卖小哥 × 梁厨师\n" + "\n".join(lines)
    (HERE / "shownotes.txt").write_text(body + "\n", encoding="utf-8")
    print(f"-> shownotes.txt ({len(lines)} 章节点)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
