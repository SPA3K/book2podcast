#!/usr/bin/env python3
"""Pro model review for podcast scripts — 10-dimensional quality check."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from b2p.llm import llm_chat

REVIEW_SYSTEM = """你是一个专业的播客脚本审查员。你的任务是审查三人对谈播客脚本的质量。

审查维度（每项1-10分）：
1. 结构完整性：起承转合是否清晰，情绪弧线是否完整
2. 角色一致性：每个角色是否保持了自己的身份和说话风格
3. 对话自然度：是否像真实对话，还是像在念稿
4. 信息密度：是否有重复内容、废话、空洞的过渡
5. 原文忠实度：是否忠实于原书内容，引用是否准确
6. 现代关联：现代分析是否贴切，是否生硬
7. 金句质量：是否有记忆点，是否足够有力
8. 节奏把控：主持人提问→历史讲解→心理分析→真实故事的节奏是否流畅
9. AI味检测：是否有明显的AI生成痕迹（破折号、套话、模式化表达）
10. 整体可听性：作为听众，你愿意听完这一集吗？

额外审核重点（2026-08新增）：
11. **争论度**：是否有观点碰撞？是否对书中的理论提出了质疑或反对？还是所有人都在附和"说得好"？
12. **人设激活度**：嘉宾是否讲述了自己的真实经历/故事？还是只是复述书中的理论？
13. **例子多样性**：每个理论是否有独特的、贴切的例子？还是所有理论都用同一个例子？
14. **理论与现实**：每个理论是否讨论了在当下社会的适用性和局限性？

输出格式：
## 总评
[一句话总结]

## 评分
| 维度 | 分数 | 说明 |
|------|------|------|
| 结构完整性 | X/10 | ... |
| 角色一致性 | X/10 | ... |
| 对话自然度 | X/10 | ... |
| 信息密度 | X/10 | ... |
| 原文忠实度 | X/10 | ... |
| 现代关联 | X/10 | ... |
| 金句质量 | X/10 | ... |
| 节奏把控 | X/10 | ... |
| AI味检测 | X/10 | ... |
| 整体可听性 | X/10 | ... |
| **综合分** | **X/10** | |

## 严重问题（必须修复）
- [行号] 问题描述 → 修复建议

## 应该修复（提升质量）
- [行号] 问题描述 → 修复建议

## 锦上添花（可选优化）
- 建议内容"""

REVIEW_USER = """请审查以下播客脚本。

## 系列信息
- 系列名：{series_title}
- 集数：第{episode_number}集
- 标题：{episode_title}
- 角色：老刘（主持人）、小雨（西方史专家）、阿楚（社会心理学专家）
- 节奏：主持人提问→历史学家讲解原文→心理学家现代分析→主持人真实故事佐证→下一问题

## 脚本内容
{script_content}"""


def review_episode(book_dir: Path, ep_num: int) -> str:
    """Review one episode with Pro model."""
    scripts_dir = book_dir / "scripts"
    
    # Read script
    script_path = scripts_dir / f"ep{ep_num:02d}_script.md"
    if not script_path.exists():
        # Try reading from chunks
        chunks_path = scripts_dir / f"ep{ep_num:02d}_chunks.json"
        chunks = json.load(open(chunks_path))
        script_content = "\n\n".join(f"[{c['speaker']}]: {c['text']}" for c in chunks)
    else:
        script_content = script_path.read_text(encoding="utf-8")
    
    # Episode titles (hardcoded to avoid YAML quoting issues)
    ep_titles = {
        1: "出发：所有漂泊都有一个起点",
        2: "试炼：每一种舒服都是陷阱",
        3: "回家：所有漂泊的意义在于归来",
    }
    
    user_prompt = REVIEW_USER.format(
        series_title="三个人一本书 · 奥德赛篇",
        episode_number=ep_num,
        episode_title=ep_titles[ep_num],
        script_content=script_content,
    )
    
    print(f"🔍 Reviewing EP{ep_num:02d} with Pro model...", file=sys.stderr)
    review = llm_chat(
        system=REVIEW_SYSTEM,
        user=user_prompt,
        temperature=0.3,
        max_tokens=4000,
        model="mimo-v2.5-pro",
    )
    
    # Save review
    review_path = scripts_dir / f"ep{ep_num:02d}_review.md"
    review_path.write_text(review, encoding="utf-8")
    print(f"  ✅ Saved: {review_path.name}", file=sys.stderr)
    
    return review


def main() -> int:
    book_dir = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else Path("output/odyssey")
    
    for ep_num in [1, 2, 3]:
        review = review_episode(book_dir, ep_num)
        print(f"\n{'='*60}")
        print(f"EP{ep_num:02d} Review")
        print(f"{'='*60}")
        print(review)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
