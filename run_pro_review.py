"""Step 5: Pro 模型 14 维审查 — anthropic-ipo-bubble 单集"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

from b2p.llm import llm_chat
from b2p.review import REVIEW_SYSTEM

ep = ROOT / 'episodes' / 'anthropic-ipo-bubble'
chunks = json.loads((ep / 'chunks.json').read_text(encoding='utf-8'))

lines = []
for i, c in enumerate(chunks):
    lines.append(f"[{i}] {c['speaker']}: {c['text']}")
script_text = '\n\n'.join(lines)

user = f"""请审查以下三人对谈播客逐字稿（本期为热点单集，非书转播客；思想骨架为三本书：麦基《非同寻常的大众幻想与群众性癫狂》、加尔布雷思《1929大崩盘》、泰格马克《生命3.0》，"原文忠实度"维度按这三本书的内容与本期援引的招股书数据是否准确来评）。

逐字稿如下：

{script_text}"""

review = llm_chat(system=REVIEW_SYSTEM, user=user, temperature=0.3, max_tokens=4000)
(ep / 'pro_review.md').write_text(review, encoding='utf-8')
print(review)
print(f'\n已保存 {ep / "pro_review.md"}')
