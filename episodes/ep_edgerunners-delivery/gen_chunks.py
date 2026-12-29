#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""逐字稿.md -> chunks.json

支持格式（一人一段、空行分隔）:
    **老刘**：text
    **老刘**: text
    [老刘]: text

speaker 用中文名（characters.yaml 未设 voice_id，load_character_voices 以 name 为 key）。
"""
import json
import re
import sys
from pathlib import Path

SPEAKERS = ("老刘", "陈老师", "阿楚")

LINE_RE = re.compile(r"^\*\*([^*]+)\*\*[：:]\s*(.+)$")
BRACKET_RE = re.compile(r"^\[([^\]]+)\][：:]\s*(.+)$")


def parse(md_text: str) -> list[dict]:
    chunks = []
    cur_sp, cur_buf = None, []
    for raw in md_text.split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            if cur_sp and cur_buf:
                chunks.append({"speaker": cur_sp, "text": "".join(cur_buf)})
                cur_sp, cur_buf = None, []
            continue
        m = LINE_RE.match(line) or BRACKET_RE.match(line)
        if m:
            if cur_sp and cur_buf:
                chunks.append({"speaker": cur_sp, "text": "".join(cur_buf)})
            cur_sp, cur_buf = m.group(1).strip(), [m.group(2).strip().replace("**", "")]
        elif cur_sp:
            # 续行（同段落拼接），行内粗体不进 TTS
            cur_buf.append(line.replace("**", ""))
        else:
            raise ValueError(f"无 speaker 的游离行: {line[:50]}")
    if cur_sp and cur_buf:
        chunks.append({"speaker": cur_sp, "text": "".join(cur_buf)})
    return chunks


def main() -> int:
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "逐字稿.md")
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else "chunks.json")
    chunks = parse(src.read_text(encoding="utf-8"))
    bad = [c for c in chunks if c["speaker"] not in SPEAKERS]
    if bad:
        print(f"!! 未知 speaker: {set(c['speaker'] for c in bad)}")
        return 1
    total = sum(len(c["text"]) for c in chunks)
    dst.write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"OK {len(chunks)} chunks, {total} chars -> {dst}")
    # 同说话人连排检测
    runs, run = [], 1
    for i in range(1, len(chunks)):
        if chunks[i]["speaker"] == chunks[i - 1]["speaker"]:
            run += 1
        else:
            if run > 1:
                runs.append((i - run, run, chunks[i - 1]["speaker"]))
            run = 1
    if run > 1:
        runs.append((len(chunks) - run, run, chunks[-1]["speaker"]))
    for idx, n, sp in runs:
        print(f"  连排 x{n} {sp} @chunk{idx}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
