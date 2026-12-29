"""Character Consistency Review — 人设审核模块

为每个角色创建独立的审核视角，检查：
1. 自己说的台词是否符合人设
2. 对别人台词的反应是否符合人设
3. 输出微调建议

Usage:
  from b2p.character_review import CharacterReviewer
  reviewer = CharacterReviewer(chunks, characters)
  reviewed_chunks = reviewer.run()
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Optional

from .llm import llm_chat


@dataclass
class ReviewFeedback:
    """单条审核反馈"""
    chunk_idx: int           # 要修改的chunk索引
    speaker: str             # 原始speaker
    original_text: str       # 原始台词
    suggested_text: str      # 建议修改后的台词
    reason: str              # 修改原因
    severity: str            # "must_fix" | "should_fix" | "optional"


@dataclass
class CharacterReviewResult:
    """单个角色的审核结果"""
    character_name: str
    character_role: str
    feedbacks: list[ReviewFeedback]
    total_lines_reviewed: int
    issues_found: int


class CharacterReviewer:
    """人设审核器"""

    def __init__(self, chunks: list[dict], characters: dict):
        self.chunks = chunks
        self.characters = characters
        self.hosts = characters.get("hosts", {})
        self.results: list[CharacterReviewResult] = []

    def _build_character_system_prompt(self, char_key: str, char_info: dict) -> str:
        """为角色构建审核system prompt"""
        name = char_info.get("name", "?")
        role = char_info.get("role", "")
        personality = char_info.get("personality", "")
        speaking_style = char_info.get("speaking_style", "")
        stance = char_info.get("stance", "")
        catchphrase = char_info.get("catchphrase", "")

        return f"""你是{name}，{role}。

## 你的人设
- 性格：{personality}
- 说话风格：{speaking_style}
- 立场：{stance}
- 口头禅：{catchphrase}

## 你的任务
你现在要以{name}的身份，审核一个播客对话脚本中你说的所有台词，以及你对其他人台词的反应。

## 审核标准
1. **台词一致性**：你说的每句话是否符合你的性格、说话风格、立场？
2. **反应合理性**：当其他人说完后，你的反应是否符合你的人设？
3. **口头禅使用**：你是否恰当地使用了你的口头禅？是否过度使用？
4. **语气连贯性**：你的语气是否在整篇脚本中保持一致？

## 重要原则
- **数据引用是合理的**：任何角色都可以引用官方数据、学术研究来支撑论点，这不会违反人设
- **关注核心风格**：只修改严重偏离人设的内容，不要过度纠正轻微的表达差异
- **保留角色多样性**：同一角色在不同场景下可以有不同的表达方式

## 输出格式
输出一个JSON数组，每个元素是一个修改建议：
- chunk_idx: 要修改的chunk索引
- original_text: 原台词
- suggested_text: 修改后的台词
- reason: 修改原因
- severity: "must_fix" | "should_fix" | "optional"

如果没有问题，输出空数组 []。

注意：
- 只修改你说的台词，不要修改其他人说的
- 修改要尽量小，只调整严重偏离人设的部分
- 只有在严重违反人设时才设为"must_fix"或"should_fix"
- 轻微的表达差异设为"optional"或不修改
"""

    def _extract_character_lines(self, char_name: str) -> list[dict]:
        """提取某个角色的所有台词及其上下文"""
        lines = []
        for i, chunk in enumerate(self.chunks):
            if chunk.get("speaker") == char_name:
                # 获取前一句作为上下文
                prev_text = ""
                if i > 0:
                    prev_chunk = self.chunks[i - 1]
                    prev_text = f"[{prev_chunk.get('speaker', '?')}]: {prev_chunk.get('text', '')}"
                
                lines.append({
                    "chunk_idx": i,
                    "text": chunk.get("text", ""),
                    "prev_context": prev_text,
                })
        return lines

    def _build_review_prompt(self, char_name: str, char_lines: list[dict]) -> str:
        """构建审核prompt"""
        # 格式化角色的台词
        lines_text = ""
        for line in char_lines:
            lines_text += f"\n--- 第{line['chunk_idx']}段 ---\n"
            if line["prev_context"]:
                lines_text += f"前一句：{line['prev_context']}\n"
            lines_text += f"[{char_name}]: {line['text']}\n"

        return f"""请审核以下脚本中{char_name}说的所有台词。

## 脚本中{char_name}的台词
{lines_text}

## 审核要求
1. 检查每段台词是否符合{char_name}的人设
2. 检查对前一句的反应是否符合{char_name}的性格和立场
3. 如果有问题，输出修改建议（JSON数组）
4. 如果没问题，输出空数组 []

请直接输出JSON数组，不要其他内容。
"""

    def review_character(self, char_key: str) -> CharacterReviewResult:
        """审核单个角色"""
        char_info = self.hosts.get(char_key, {})
        char_name = char_info.get("name", "")
        char_role = char_info.get("role", "")

        if not char_name:
            return CharacterReviewResult(
                character_name=char_key,
                character_role=char_role,
                feedbacks=[],
                total_lines_reviewed=0,
                issues_found=0,
            )

        # 提取该角色的台词
        char_lines = self._extract_character_lines(char_name)
        
        if not char_lines:
            return CharacterReviewResult(
                character_name=char_name,
                character_role=char_role,
                feedbacks=[],
                total_lines_reviewed=0,
                issues_found=0,
            )

        print(f"  🔍 审核 {char_name} ({char_role}) — {len(char_lines)}句台词", file=sys.stderr)

        # 构建prompt
        system_prompt = self._build_character_system_prompt(char_key, char_info)
        user_prompt = self._build_review_prompt(char_name, char_lines)

        # 调用LLM审核
        try:
            response = llm_chat(
                system=system_prompt,
                user=user_prompt,
                temperature=0.2,  # 低温度，确保一致性
                max_tokens=3000,
            )

            # 解析JSON结果
            import re
            json_match = re.search(r'\[.*\]', response, re.DOTALL)
            if json_match:
                feedbacks_raw = json.loads(json_match.group())
                feedbacks = [
                    ReviewFeedback(
                        chunk_idx=f.get("chunk_idx", -1),
                        speaker=char_name,
                        original_text=f.get("original_text", ""),
                        suggested_text=f.get("suggested_text", ""),
                        reason=f.get("reason", ""),
                        severity=f.get("severity", "optional"),
                    )
                    for f in feedbacks_raw
                    if f.get("suggested_text")  # 过滤掉无效的
                ]
            else:
                feedbacks = []

        except Exception as e:
            print(f"  ⚠️ {char_name} 审核失败: {e}", file=sys.stderr)
            feedbacks = []

        return CharacterReviewResult(
            character_name=char_name,
            character_role=char_role,
            feedbacks=feedbacks,
            total_lines_reviewed=len(char_lines),
            issues_found=len(feedbacks),
        )

    def run(self) -> tuple[list[dict], list[CharacterReviewResult]]:
        """运行人设审核，返回(审核后的chunks, 审核结果)"""
        print("\n" + "=" * 60, file=sys.stderr)
        print("🎭 人设审核阶段", file=sys.stderr)
        print("=" * 60, file=sys.stderr)

        results = []
        
        # 为每个角色创建独立审核
        for char_key in self.hosts:
            result = self.review_character(char_key)
            results.append(result)

        # 统计
        total_issues = sum(r.issues_found for r in results)
        total_reviewed = sum(r.total_lines_reviewed for r in results)
        
        print(f"\n📊 审核统计:", file=sys.stderr)
        print(f"   - 审核台词数: {total_reviewed}", file=sys.stderr)
        print(f"   - 发现问题数: {total_issues}", file=sys.stderr)

        if total_issues > 0:
            print(f"\n🔧 应用修改...", file=sys.stderr)
            
            # 收集所有修改建议，按chunk_idx分组
            all_feedbacks: dict[int, list[ReviewFeedback]] = {}
            for result in results:
                for fb in result.feedbacks:
                    if fb.chunk_idx not in all_feedbacks:
                        all_feedbacks[fb.chunk_idx] = []
                    all_feedbacks[fb.chunk_idx].append(fb)

            # 应用修改（只应用severity为must_fix或should_fix的）
            modified_chunks = self.chunks.copy()
            applied_count = 0
            
            for idx, feedbacks in all_feedbacks.items():
                if idx < 0 or idx >= len(modified_chunks):
                    continue
                
                # 优先使用must_fix的建议
                priority_feedbacks = [f for f in feedbacks if f.severity in ("must_fix", "should_fix")]
                if not priority_feedbacks:
                    priority_feedbacks = feedbacks  # 如果没有must_fix/should_fix，使用所有
                
                # 使用第一个建议（如果有多个，取最严重的）
                fb = priority_feedbacks[0]
                
                original = modified_chunks[idx].get("text", "")
                if fb.suggested_text and fb.suggested_text != original:
                    modified_chunks[idx] = {
                        **modified_chunks[idx],
                        "text": fb.suggested_text,
                        "_original_text": original,
                        "_review_reason": fb.reason,
                        "_review_severity": fb.severity,
                    }
                    applied_count += 1
                    
                    severity_icon = "🔴" if fb.severity == "must_fix" else "🟡" if fb.severity == "should_fix" else "🟢"
                    print(f"\n   {severity_icon} [{fb.severity}] Chunk {fb.chunk_idx}:", file=sys.stderr)
                    print(f"      原文: {original[:60]}...", file=sys.stderr)
                    print(f"      修改: {fb.suggested_text[:60]}...", file=sys.stderr)
                    print(f"      原因: {fb.reason}", file=sys.stderr)

            print(f"\n   ✅ 应用了 {applied_count} 处修改", file=sys.stderr)
            self.results = results
            return modified_chunks, results
        
        else:
            print(f"\n   ✅ 未发现人设问题", file=sys.stderr)
            self.results = results
            return self.chunks, results

    def summary(self) -> str:
        """生成审核摘要"""
        lines = ["# 人设审核报告\n"]
        
        for result in self.results:
            lines.append(f"## {result.character_name} ({result.character_role})")
            lines.append(f"- 审核台词: {result.total_lines_reviewed}句")
            lines.append(f"- 发现问题: {result.issues_found}个")
            
            if result.feedbacks:
                lines.append("\n### 修改建议")
                for fb in result.feedbacks:
                    severity_icon = "🔴" if fb.severity == "must_fix" else "🟡" if fb.severity == "should_fix" else "🟢"
                    lines.append(f"\n{severity_icon} **[{fb.severity}]** Chunk {fb.chunk_idx}")
                    lines.append(f"- 原文: {fb.original_text[:80]}...")
                    lines.append(f"- 建议: {fb.suggested_text[:80]}...")
                    lines.append(f"- 原因: {fb.reason}")
            
            lines.append("")
        
        return "\n".join(lines)
