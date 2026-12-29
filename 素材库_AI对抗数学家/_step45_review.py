# -*- coding: utf-8 -*-
"""Step 4.5: 人设审核 — 三个角色各自独立审核台词"""
import json, sys, io
sys.path.insert(0, r"C:\Users\shiel\workspace\book-to-podcast")
import yaml
from b2p.character_review import CharacterReviewer

BASE = r"C:\Users\shiel\workspace\book-to-podcast"
chunks = json.load(open(BASE + r"\素材库_AI对抗数学家\chunks.json", encoding="utf-8"))
uni = yaml.safe_load(open(BASE + r"\characters\universe.yaml", encoding="utf-8"))
chars = uni["characters"]
voices = uni.get("voices", {})

def block(cid, extra_stance=None):
    c = chars[cid]
    return {
        "name": c["name"], "role": c["role"],
        "personality": c.get("personality", ""),
        "speaking_style": c.get("speaking_style", ""),
        "stance": extra_stance or c.get("stance", ""),
        "catchphrase": "、".join(c.get("catchphrases", [])[:5]),
    }

characters = {"hosts": {
    "liu": block("host-liu"),
    "shuxue": block("expert-shuxue"),
    "alex": block("expert-alex"),
}}

reviewer = CharacterReviewer(chunks, characters)
reviewed, results = reviewer.run()

report = []
for r in results:
    print(f"\n=== {r.character_name} ({r.character_role}) === "
          f"lines={r.total_lines_reviewed} issues={r.issues_found}")
    for fb in r.feedbacks:
        line = (f"  [{fb.severity}] chunk#{fb.chunk_idx}\n"
                f"    原: {fb.original_text[:80]}\n"
                f"    建: {fb.suggested_text[:80]}\n"
                f"    因: {fb.reason}")
        print(line)
        report.append({"char": r.character_name, "idx": fb.chunk_idx,
                       "severity": fb.severity, "original": fb.original_text,
                       "suggested": fb.suggested_text, "reason": fb.reason})

json.dump(report, open(BASE + r"\素材库_AI对抗数学家\character_review.json", "w",
                       encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"\ntotal feedbacks: {len(report)} -> character_review.json")
