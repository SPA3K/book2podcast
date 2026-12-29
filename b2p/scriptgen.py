#!/usr/bin/env python3
"""Script generator: chapter + character + plan -> dialogue script.

Usage: python -m b2p.scriptgen <book_dir> [--episode N]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from .llm import llm_chat


# --- Script Generation Prompts -----------------------------------------------

SCRIPT_SYSTEM = """\
你是一个专业的播客脚本编剧。你的任务是把书籍内容变成三人对谈播客脚本。

三个角色（严格遵循）：
- 主持人（moderator）：控场、翻译术语、推进节奏、替听众问好问题
- 主咖（expert）：深度信息源，讲故事、提供行业洞察、讲细节
- 副咖（learner）：听众视角，追问、反应、总结方法论、联想到自己的创业

核心原则：
1. 角色一致性：严格遵循角色卡片（性格、说话风格、口头禅、立场）
2. 内容准确性：忠实于原书内容，引用要准确
3. 对话自然感：像三个朋友在聊天，不是在念稿
4. 每轮对话控制在40-120字，避免长篇大论
5. 不要AI味：不要"值得注意的是""首先其次最后""不仅而且"

内容扩充方法论（2026-08-19验证，效果极好）：
- **新闻事件扩充**：引用真实的、可查证的近期新闻事件来佐证观点（如"抖音用户日均使用时长120分钟"）
- **学术研究扩充**：引用真实的学术论文、心理学实验、fMRI研究等增加专业深度（如"有研究用fMRI扫描发现..."）
- **双轨结合**：新闻提供生活感和时效性，论文提供权威性和深度，两者结合让内容既有烟火气又有学术厚度
- **避免**：纯虚构案例、无法查证的数据、空泛的"有研究表明"（必须具体到研究者/机构/年份）

对话节奏（最重要）：
- 不要每次都是"主持人→主咖→副咖"轮流发言
- 主持人和主咖可以连续对话多轮（3-5轮），副咖不一定要每次都接话
- 副咖的介入时机：
  a) 讨论出现分歧时，副咖从创业者视角追问
  b) 一个话题聊得差不多了，副咖主动跳出来说"所以你们的意思是..."做总结
  c) 聊到跟创业/做事相关的内容时，副咖自然联想到自己的经历
  d) 主持人点名副咖："小鱼你怎么看？"
- 副咖不是每轮都说话，可能连续5-8轮只有主持人和主咖在聊
- 真实播客里，副咖的角色是"在关键时刻出现"，不是"每轮都出场"

格式要求：
- 每行以 [角色名]: 开头（角色名必须与characters.yaml中的name一致）
- 不要舞台指示、括号注释
- 不要"欢迎收听""感谢收听"等套话
- 数字100以内用汉字
- 适当加入自然的停顿/反应标记（轻笑、停顿等）

结构约束（最重要）：
- 脚本只能有一个结尾段落，结构为：总结 → 下集预告 → 告别（每人一句话）
- 总结和告别之间不要插入任何新讨论
- 告别（出现"下期见"/"再见"）之后绝对不要有任何对话
- 如果你写完告别后想补充内容，必须把它放到总结之前
- 结尾不要重复之前已经讨论过的内容
- 结尾最后一句必须是主持人说的固定ending：「今天这些故事，如果你觉得值得分享给朋友，点个订阅「三个人一本书」。我们每周都有新故事。下期见。」
- 固定ending之后绝对不要再有任何对话

自我介绍规则：
- 第一集：每人做完整的自我介绍（姓名+身份+研究方向，2-3句）
- 中间集/最后一集：脚本开头由主持人用一两句话简短介绍三位（如"我是老刘，跟我一起的还是研究古希腊的小雨和研究心理学的阿楚"），不需要每人单独介绍"""


SCRIPT_PROMPT = """\
请为以下内容生成三人播客对话脚本。

## 角色设定
{characters_section}

## 本集信息
- 集数：第{episode_number}集
- 播客标题：{episode_title}
- 覆盖章节：{source_chapters}
- 情绪曲线：{emotional_arc}
- 开场hook：{hook}
- 结尾设计：{closing}

## 本集故事清单（必须按顺序覆盖）
以下是导演分配给本集的故事，按讲述顺序排列。每个故事都要在脚本中体现。
{stories_section}

## 原文参考（用于补充细节）
{chapter_content}

## 脚本要求
1. **第一集开场必须有完整的三人自我介绍（姓名+身份+背景，每人2-3句），这是硬性要求，不能省略**
2. 自我介绍之后，再用hook切入话题，不要铺垫
3. **严格按照故事清单的顺序讲述，不要跳过任何故事**
4. 每个故事讲完后自然过渡到下一个故事
5. 主持人和主咖的对话是主体，可以连续多轮
6. 副咖只在话题转换、出现分歧、或有感悟时自然插入
7. 在关键转折处加入自然停顿/反应
8. 结尾自然收束，呼应hook
9. 目标字数：{target_words}字（约{duration}分钟）
{prev_closing_section}
请直接输出对话脚本，格式为 [角色名]: 对话内容"""


# --- Functions --------------------------------------------------------------

DURATION_WORDS = {
    "short": (15, 2300),
    "medium": (25, 3900),
    "long": (40, 6200),
}

FAREWELL_MARKERS = ["下期见", "下期再见", "期待下期再见", "期待下期"]


def generate_script(
    book_dir: Path,
    episode: dict,
    characters: dict,
    chapter: dict,
    core_theme: str = "",
    is_first: bool = False,
    is_last: bool = False,
    closing_transition: str = "",
) -> str:
    """Generate a dialogue script for one episode.

    Input scope strategy (minimizes cross-episode repetition):
    - First/last episodes: include core_theme for series-level coherence
    - Middle episodes: only include a 1-sentence transition from previous episode
    - Never pass previous episodes' stories/quotes to the model
    """
    # Build characters section from trio format
    hosts = characters.get("hosts", {})
    chars_section = ""
    for role_key, role_label in [("moderator", "主持人"), ("expert", "主咖"), ("learner", "副咖")]:
        c = hosts.get(role_key, {})
        if not c:
            continue
        chars_section += f"""
### {c.get('name', '?')}（{role_label}）
- 定位：{c.get('role', '')}
- 性格：{c.get('personality', '')}
- 说话风格：{c.get('speaking_style', '')}
- 立场：{c.get('stance', '')}
- 口头禅：{c.get('catchphrase', '')}
"""
    chars_section += f"\n系列基调：{characters.get('series_tone', '深度对话')}"
    chars_section += f"\n三人互动模式：{characters.get('chemistry', '')}"

    duration = episode.get("duration_hint", "medium")
    _, target_words = DURATION_WORDS.get(duration, (25, 3900))

    # Build stories section from episode plan
    stories = episode.get("stories", [])
    if stories:
        stories_lines = []
        for i, s in enumerate(stories, 1):
            title = s.get("story_title", f"故事{i}")
            summary = s.get("summary", "")
            quote = s.get("key_quote", "")
            chapter_source = s.get("chapter_source", "?")
            line = f"{i}. 【{title}】(第{chapter_source}章) {summary}"
            if quote:
                line += f'\n   金句: "{quote}"'
            stories_lines.append(line)
        stories_section = "\n".join(stories_lines)
    else:
        # Fallback: no stories field, use core_topics
        stories_section = "\n".join(
            f"- {t}" for t in episode.get("core_topics", [])
        )

    # Build context section based on episode position
    context_lines = []
    if is_first and core_theme:
        context_lines.append(f"## 系列核心思想\n{core_theme}\n\n本集是系列第一集，需要建立三人关系和系列基调，让听众理解这个系列要讲什么。\n\n## 开场要求\n- 三人分别做完整自我介绍（姓名+身份+研究方向）")
    elif is_last and core_theme:
        context_lines.append(f"## 系列核心思想\n{core_theme}\n\n本集是系列最后一集，需要呼应核心思想，给系列一个有力的收束。\n\n## 开场要求\n- 主持人用一两句话简短介绍三位（不需要每人单独介绍）")
    elif closing_transition:
        context_lines.append(f"## 上一集过渡\n上集结尾：{closing_transition}\n\n用1-2句话自然衔接，然后直接进入本集内容。不要回顾上一集讲了什么。\n\n## 开场要求\n- 主持人用一两句话简短介绍三位（不需要每人单独介绍）")

    context_section = "\n".join(context_lines)

    prompt = SCRIPT_PROMPT.format(
        characters_section=chars_section,
        episode_number=episode.get("episode_number", 1),
        source_chapters=episode.get("source_chapters", episode.get("chapter_title", "")),
        episode_title=episode.get("episode_title", ""),
        emotional_arc=episode.get("emotional_arc", ""),
        stories_section=stories_section,
        hook=episode.get("hook", ""),
        closing=episode.get("closing", ""),
        chapter_content=chapter["content"][:8000],
        target_words=target_words,
        duration=DURATION_WORDS.get(duration, (25, 3900))[0],
        prev_closing_section=context_section,
    )

    script = llm_chat(
        system=SCRIPT_SYSTEM,
        user=prompt,
        temperature=0.75,
        max_tokens=8000,
    )

    return script.strip()


def extract_ending_summary(script: str, max_chars: int = 300) -> str:
    """Extract ending summary from script for next episode context.

    Takes the last N dialogue lines (summary + preview + farewell),
    so the next episode knows what was covered and what was teased.
    """
    chunks = parse_script(script)
    if not chunks:
        return ""

    summary_parts = []
    char_count = 0
    for c in reversed(chunks):
        text = c["text"]
        if char_count + len(text) > max_chars:
            break
        summary_parts.append(f'{c["speaker"]}\uff1a{text}')
        char_count += len(text)
    summary_parts.reverse()
    return "\n".join(summary_parts)


def parse_script(script: str) -> list[dict]:
    """Parse dialogue script into structured chunks.

    Truncates after the first farewell marker (下期见/再见) to prevent
    double-endings where extra content follows the goodbye.
    """
    chunks = []
    lines = script.strip().split("\n")
    seen_farewell = False

    for line in lines:
        line = line.strip()
        if not line:
            continue
        # Match all known formats:
        #   [角色名]: text     (bracket format from scriptgen)
        #   **角色名**：text   (markdown bold, colon outside **)
        #   **角色名：**text   (markdown bold, colon inside **)
        m = re.match(r"\[([^\]]+)\]:\s*(.*)", line)
        if not m:
            m = re.match(r"\*\*([^*]+)\*\*[：:]\s*(.*)", line)
        if not m:
            m = re.match(r"\*\*([^*:]+)[：:]\*\*\s*(.*)", line)
        if m:
            speaker = m.group(1).strip()
            text = m.group(2).strip()
            if text and not seen_farewell:
                chunks.append({"speaker": speaker, "text": text})
            # Detect farewell: keep this line, truncate everything after
            if text and any(marker in text for marker in FAREWELL_MARKERS):
                seen_farewell = True

    return chunks


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate podcast script")
    parser.add_argument("book_dir", help="Directory with characters.yaml, series_plan.yaml, chapters.json")
    parser.add_argument("--episode", type=int, help="Generate specific episode number (default: all)")
    args = parser.parse_args()

    book_dir = Path(args.book_dir).expanduser().resolve()
    characters = yaml.safe_load((book_dir / "characters.yaml").read_text(encoding="utf-8"))
    plan = yaml.safe_load((book_dir / "series_plan.yaml").read_text(encoding="utf-8"))
    chapters = json.loads((book_dir / "chapters.json").read_text(encoding="utf-8"))

    scripts_dir = book_dir / "scripts"
    scripts_dir.mkdir(exist_ok=True)

    episodes = plan.get("episodes", [])
    if args.episode:
        episodes = [e for e in episodes if e.get("episode_number") == args.episode]

    prev_closing = None
    for ep in episodes:
        ep_num = ep.get("episode_number", 0)
        chapter = next((c for c in chapters if c["index"] == ep_num - 1), None)
        if not chapter:
            print(f"\u26a0\ufe0f  No chapter found for episode {ep_num}, skipping", file=sys.stderr)
            continue

        print(f"\U0001f4dd Generating script for Episode {ep_num}: {ep.get('episode_title', '')}...", file=sys.stderr)
        script = generate_script(book_dir, ep, characters, chapter, prev_closing=prev_closing)

        script_path = scripts_dir / f"ep{ep_num:02d}_script.md"
        script_path.write_text(script, encoding="utf-8")

        chunks = parse_script(script)
        chunks_path = scripts_dir / f"ep{ep_num:02d}_chunks.json"
        chunks_path.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"  \u2705 Saved: {script_path.name} ({len(chunks)} lines)", file=sys.stderr)

        # Extract ending summary for next episode
        prev_closing = extract_ending_summary(script)

    print("\u2705 Script generation complete!", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
