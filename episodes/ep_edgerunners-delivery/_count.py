#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""逐字稿体检：按幕统计中文字数 + 口头禅计数 + 连排/繁体检测

用法: py -3 _count.py 逐字稿.md
"""
import re
import sys
from pathlib import Path

CATCHPHRASES = {
    "老刘": ["等会儿等会儿", "这事儿我经历过", "说白了"],
    "陈老师": ["你会发现", "这让我想到", "从这个意义上说"],
    "阿楚": ["这让我想到", "你会发现", "换句话说"],
}
ALL_FILLERS = ["所以", "其实", "特别", "你知道", "就是说", "某种程度上"]
TRAD_RE = re.compile(r"[裡裡們這麼說對時間會後開關個爲當從來還發現實現問題經歷過應該]")
# 常见繁体误字黑名单（单字检查用）
TRAD_BAD = set("裡們這麼說對時間會後開關個爲當從來還發現實現問題經歷過應該並沒著讓點樣種華業萬與")


def main() -> int:
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    # 按幕切分（# / ## 标题）
    sections = []
    cur_title, cur_lines = "（无幕标题）", []
    for line in text.split("\n"):
        if re.match(r"^#{1,3} ", line):
            if cur_lines:
                sections.append((cur_title, cur_lines))
            cur_title, cur_lines = line.strip(), []
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_title, cur_lines))

    total_cn = 0
    total_all = 0
    print("=== 按幕统计 ===")
    for title, lines in sections:
        body = "\n".join(lines)
        cn = len(re.findall(r"[一-鿿]", body))
        total_cn += cn
        total_all += len(re.sub(r"\s", "", body))
        print(f"{cn:>6} 中文字 | {title[:50]}")

    print(f"\nTOTAL 中文字={total_cn}  非空白字符={total_all}  "
          f"预计时长≈{total_cn / 3.7 / 60:.1f}min (3.7字/秒)")

    # 按 speaker 统计
    sp_cur, sp_texts = None, {}
    for line in text.split("\n"):
        m = re.match(r"^\*\*([^*]+)\*\*[：:]", line.strip())
        if m:
            sp_cur = m.group(1)
            sp_texts.setdefault(sp_cur, "")
            sp_texts[sp_cur] += m.string[m.end():]
        elif sp_cur and line.strip():
            sp_texts[sp_cur] += line.strip()
    print("\n=== 按人 ===")
    for sp, t in sp_texts.items():
        cn = len(re.findall(r"[一-鿿]", t))
        ratio = cn / total_cn if total_cn else 0
        print(f"{sp}: {cn} 字 ({ratio:.0%})")
        for ph in CATCHPHRASES.get(sp, []):
            n = t.count(ph)
            if n:
                print(f"    口头禅「{ph}」x{n}")

    print("\n=== 全局口头禅 ===")
    for ph in ALL_FILLERS:
        n = len(re.findall(ph, text))
        flag = " ⚠" if ph in ("你知道",) and n > 4 else ""
        print(f"「{ph}」x{n}{flag}")

    # 连排检测
    print("\n=== 同人连排 ===")
    seq = []
    for line in text.split("\n"):
        m = re.match(r"^\*\*([^*]+)\*\*[：:]", line.strip())
        if m:
            seq.append(m.group(1))
    run, found = 1, False
    for i in range(1, len(seq)):
        if seq[i] == seq[i - 1]:
            run += 1
        else:
            if run > 1:
                print(f"  {seq[i-1]} 连排 x{run}")
                found = True
            run = 1
    if run > 1:
        print(f"  {seq[-1]} 连排 x{run}")
        found = True
    if not found:
        print("  无")

    # 繁体字抽查
    trad_hits = sorted(set(TRAD_RE.findall(text)) & TRAD_BAD)
    print(f"\n=== 繁体误字 === {trad_hits if trad_hits else '无'}")

    # 结尾句检查
    last = [l for l in text.strip().split("\n") if l.strip()][-1]
    print(f"=== 最后一句 === {last[:60]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
