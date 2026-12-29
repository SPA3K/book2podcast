# -*- coding: utf-8 -*-
"""Step 5: Pro 模型审查 — mimo-v2.6-pro 全稿终审"""
import sys, json
sys.path.insert(0, r"C:\Users\shiel\workspace\book-to-podcast")
from b2p.llm import llm_chat

BASE = r"C:\Users\shiel\workspace\book-to-podcast\素材库_AI对抗数学家"
script = open(BASE + r"\逐字稿_v1.md", encoding="utf-8").read()

system = """你是播客逐字稿的资深制作人，负责上线前终审。审核维度：
1. 事实性：明显的事实错误、日期/数字前后矛盾、引用张冠李戴
2. 人设一致性：老刘（务实自嘲的前大厂创业者）、顾淮（克制精确的数论副教授）、Alex（直接数据癖的硅谷创始人）——有没有角色说出越界的话
3. 口语化：书面腔、拗口长句、不适合TTS朗读的表达（公式、特殊符号读法）
4. 结构节奏：段落失衡、重复论点、冷场处
5. 敏感风险：对真实公司/人物的表述是否可能构成事实性指控失实

输出格式（严格JSON）：
{"verdict": "pass|fix", "score": 1-10, "must_fix": [{"quote": "原文片段", "issue": "问题", "fix": "建议改法"}], "should_fix": [...], "comments": "总体评语"}
must_fix只放真会导致事实错误或播出事故的问题，宁缺毋滥。"""

user = f"请终审以下逐字稿：\n\n{script}"
out = llm_chat(system, user, temperature=0.3, max_tokens=4000, model="mimo-v2.6-pro")
print(out)
open(BASE + r"\pro_review_raw.txt", "w", encoding="utf-8").write(out)
