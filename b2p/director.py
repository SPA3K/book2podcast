#!/usr/bin/env python3
"""Director system: character design + episode planning.

Usage: python -m b2p.director <book_dir> [--book-text <path>]

Reads chapters.json, generates:
  <book_dir>/characters.yaml   - character cards with voice design
  <book_dir>/series_plan.yaml  - overall series arc + per-episode outlines
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import yaml

from .llm import llm_chat


# ─── Director Prompts ─────────────────────────────────────────────

TRIO_DIRECTOR_SYSTEM = """\
你是一个播客制片人/导演。你的任务是把一本书变成三人对谈播客系列。

## 角色设计原则

根据系列配置确定角色组合。每个角色有固定的人设（来自人设库），
你需要做的是：
1. 理解每个角色的核心特质和说话风格
2. 根据本书内容，为每个角色设计本系列的特殊立场和关注点
3. 设计三人之间的化学反应——谁跟谁有共鸣、谁跟谁有冲突

三人间的化学反应设计要点：
- 主持人抛问题 → 主咖展开 → 副咖追问或总结
- 角色之间的"张力点"是节目的灵魂（比如：创业者vs打工人、理想vs现实）
- 每个角色都应该有"我不同意你这一点"的时刻

导演原则：
- 每集有独立的故事弧线，但整体有连贯性
- 角色要有人设一致性——老刘永远务实自嘲，Alex永远数据驱动
- 深度和轻松交替，不要每集都沉重
- 反对AI味套话，用真实具体的表达"""


TRIO_CHARACTER_PROMPT = """\
根据以下传记书籍信息，设计三人播客的角色卡片。

书籍信息：
- 书名：{title}
- 作者：{author}
- 总字数：{total_chars}
- 章节数：{chapter_count}
- 目录：{chapter_titles}

设计要求：
设计3个角色，严格按以下定位：

角色A — 主持人（控场者）：
  - 泛科技领域有充分行业经验
  - 对书中马斯克的细节经历不熟悉
  - 职责：把控整体进度、翻译专业关键词为人话、替听众问出好问题
  - 说话风格：稳重但不死板，善于追问和总结，偶尔自嘲

角色B — 主咖（深度信息源）：
  - 马斯克的强烈追随者和研究者
  - 掌握书内内容+推特动态+其他采访的马斯克相关信息
  - 非常了解Tesla、X、Grok、SpaceX等产品，专业级开发者和相关行业从业者
  - 职责：提供深度信息、行业洞察、延伸故事
  - 说话风格：热情、信息密度高、爱讲细节、偶尔激动

角色C — 副咖（听众视角/创业者）：
  - 年轻的硅谷创业者（或有创业想法的人）
  - 不太熟悉马斯克，更贴近普通听众
  - 职责：从对话中总结泛化经验和方法论，用于自己的事业
  - 说话风格：好奇、追问多、爱总结、经常联想到自己的创业场景

每个角色需要输出：
  - name: 名字（简短好记，中文2-3字）
  - role: 角色定位（一句话）
  - personality: 性格特征（3-4个关键词）
  - speaking_style: 说话风格（语速、语气、习惯用语）
  - voice_design: mimo TTS音色描述（一句话，具体到性别/年龄/音色质感）
  - mimo_style_tags: mimo TTS风格标签
  - stance: 对马斯克的基本立场/态度
  - catchphrase: 口头禅（2-3句，日常真实的）

输出严格JSON格式（不要markdown代码块）：
{{
  "hosts": {{
    "moderator": {{
      "name": "string",
      "role": "string",
      "personality": "string",
      "speaking_style": "string",
      "voice_design": "string",
      "mimo_style_tags": "string",
      "stance": "string",
      "catchphrase": "string"
    }},
    "expert": {{
      "name": "string",
      "role": "string",
      "personality": "string",
      "speaking_style": "string",
      "voice_design": "string",
      "mimo_style_tags": "string",
      "stance": "string",
      "catchphrase": "string"
    }},
    "learner": {{
      "name": "string",
      "role": "string",
      "personality": "string",
      "speaking_style": "string",
      "voice_design": "string",
      "mimo_style_tags": "string",
      "stance": "string",
      "catchphrase": "string"
    }}
  }},
  "chemistry": "三人之间的互动模式描述",
  "series_tone": "整个系列的基调"
}}"""


EPISODE_PLAN_PROMPT = """\
你是播客导演。根据书籍内容和三人角色设定，规划播客系列。

角色设定：
{characters_yaml}

书籍章节：
{chapters_summary}

## 规划步骤

### 第一步：提取关键故事
从每个章节中提取2-4个值得在播客里讲的"关键故事"。
每个故事必须包含：
- story_title: 故事标题（简短）
- chapter_source: 来自第几章
- summary: 故事梗概（50-100字）
- key_quote: 原文金句（如果有的话）
- emotional_weight: 情感强度（高/中/低）

### 第二步：按顺序分配集数
将提取的故事按**原文顺序**分配到各集。
分配规则：
- 每集包含3-8个故事，按书中出现顺序排列
- 同一主题的故事放在一起，不要分散到不同集
- 相邻章节的故事可以合并到同一集（如果主题相关）
- 第一集要建立三人关系和系列基调
- 最后一集要有总结和升华

## 每集必须包含

- episode_number: 集数
- episode_title: 播客标题（吸引人的，不是章节标题的复述）
- source_chapters: 本集覆盖的章节范围
- stories: 本集要讲的故事列表（按讲述顺序）
  - story_title: 故事标题
  - chapter_source: 来自第几章
  - summary: 故事梗概
  - key_quote: 原文金句
- hook: 开场hook（前30秒要抓住听众的具体场景/问题/数字）
- emotional_arc: 情绪曲线（如：好奇→震惊→反思→轻松）
- closing: 结尾设计（悬念/思考/行动建议）
- duration_hint: 预估时长（短15min/中25min/长40min）

## 重要约束

- 故事必须按原文顺序讲述，不要跳跃
- 同一个故事只出现在一集中，不要跨集重复
- 每集的stories列表就是脚本编剧必须覆盖的内容清单
- 不要在不同集中重复讲解同一个概念或背景知识

输出严格JSON格式：
{{
  "series_title": "播客系列名",
  "series_description": "一句话描述",
  "core_theme": "整本书的核心思想（一句话，20字以内，用于第一集和最后一集的串联）",
  "all_stories": [
    {{
      "story_title": "string",
      "chapter_source": 1,
      "summary": "string",
      "key_quote": "string (optional)",
      "emotional_weight": "high|medium|low"
    }}
  ],
  "episodes": [
    {{
      "episode_number": 1,
      "episode_title": "string",
      "source_chapters": "string (e.g. '第1-3章')",
      "stories": [
        {{
          "story_title": "string",
          "chapter_source": 1,
          "summary": "string",
          "key_quote": "string (optional)"
        }}
      ],
      "hook": "string",
      "emotional_arc": "string",
      "closing": "string（结尾告别语）",
      "closing_transition": "string（1句话，给下一集开头用的过渡钩子，如：离开岛之后，噩梦才刚开始）",
      "duration_hint": "short|medium|long"
    }}
  ],
  "cross_episode_threads": ["贯穿全系列的讨论线索1"]
}}"""


# ─── Functions ─────────────────────────────────────────────────────

def load_chapters(book_dir: Path) -> list[dict]:
    chapters_path = book_dir / "chapters.json"
    return json.loads(chapters_path.read_text(encoding="utf-8"))


def build_chapters_summary(chapters: list[dict], max_chars_per_chapter: int = 500) -> str:
    """Build a compact summary of all chapters for the director."""
    lines = []
    for ch in chapters:
        content_preview = ch["content"][:max_chars_per_chapter]
        if len(ch["content"]) > max_chars_per_chapter:
            content_preview += "..."
        lines.append(f"第{ch['index']+1}章: {ch['title']}\n{content_preview}")
    return "\n\n".join(lines)


def generate_characters(book_dir: Path, meta: dict, chapters: list[dict], book_text_path: Path | None = None) -> dict:
    """Generate trio character cards for the podcast."""
    chapter_titles = "\n".join(f"  {ch['index']+1}. {ch['title']}" for ch in chapters)

    prompt = TRIO_CHARACTER_PROMPT.format(
        title=meta.get("title", "Unknown"),
        author=meta.get("author", "Unknown"),
        total_chars=meta.get("total_chars", sum(c["char_count"] for c in chapters)),
        chapter_count=len(chapters),
        chapter_titles=chapter_titles,
    )

    if book_text_path and book_text_path.exists():
        text = book_text_path.read_text(encoding="utf-8")
        sample = text[:3000]
        prompt += f"\n\n书籍内容片段（用于理解风格）：\n{sample}"

    response = llm_chat(
        system=TRIO_DIRECTOR_SYSTEM,
        user=prompt,
        temperature=0.8,
        max_tokens=4000,
    )

    characters = _parse_json(response)

    chars_path = book_dir / "characters.yaml"
    with open(chars_path, "w", encoding="utf-8") as f:
        yaml.dump(characters, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
    print(f"✅ 角色卡片已生成: {chars_path}", file=sys.stderr)
    return characters


def generate_episode_plan(book_dir: Path, characters: dict, chapters: list[dict]) -> dict:
    """Generate per-episode outlines."""
    characters_yaml = yaml.dump(characters, allow_unicode=True, default_flow_style=False, sort_keys=False)
    chapters_summary = build_chapters_summary(chapters)

    prompt = EPISODE_PLAN_PROMPT.format(
        characters_yaml=characters_yaml,
        chapters_summary=chapters_summary,
    )

    response = llm_chat(
        system=TRIO_DIRECTOR_SYSTEM,
        user=prompt,
        temperature=0.7,
        max_tokens=6000,
    )

    plan = _parse_json(response)

    plan_path = book_dir / "series_plan.yaml"
    with open(plan_path, "w", encoding="utf-8") as f:
        yaml.dump(plan, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
    print(f"✅ 剧集规划已生成: {plan_path}", file=sys.stderr)
    return plan


def _parse_json(text: str) -> dict:
    """Extract JSON from LLM response, handling markdown code blocks."""
    m = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        for start_char, end_char in [('{', '}'), ('[', ']')]:
            start = text.find(start_char)
            end = text.rfind(end_char)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start:end+1])
                except json.JSONDecodeError:
                    continue
        raise ValueError(f"Failed to parse JSON from LLM response:\n{text[:500]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Director: character + episode planning")
    parser.add_argument("book_dir", help="Directory with chapters.json")
    parser.add_argument("--book-text", help="Path to book.txt for style reference")
    args = parser.parse_args()

    book_dir = Path(args.book_dir).expanduser().resolve()
    if not (book_dir / "chapters.json").exists():
        print(f"Error: {book_dir}/chapters.json not found", file=sys.stderr)
        return 1

    meta_path = book_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    chapters = load_chapters(book_dir)
    book_text = Path(args.book_text) if args.book_text else book_dir / "book.txt"

    print(f"📖 Generating characters for {meta.get('title', 'Unknown')}...", file=sys.stderr)
    characters = generate_characters(book_dir, meta, chapters, book_text)

    print(f"🎬 Generating episode plan ({len(chapters)} episodes)...", file=sys.stderr)
    generate_episode_plan(book_dir, characters, chapters)

    print("✅ Director phase complete!", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
