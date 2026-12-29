#!/usr/bin/env python3
"""
三层重复语段检测架构

L1: 字符级 n-gram Jaccard 相似度（零依赖，毫秒级）
L2: TF-IDF + cosine 相似度（轻量语义匹配）
L3: Pro LLM 全文复审（最终仲裁）

用法:
  from b2p.dedup import DedupPipeline
  pipeline = DedupPipeline(chunks)
  candidates = pipeline.run()          # L1 + L2 自动检测
  # → candidates 交给 L3 复审
"""
from __future__ import annotations

import re
import math
import json
import sys
from collections import Counter
from dataclasses import dataclass, field


# ─── 数据结构 ──────────────────────────────────────────────────

@dataclass
class DupCandidate:
    """一对疑似重复的语段"""
    idx_a: int
    idx_b: int
    speaker_a: str
    speaker_b: str
    text_a: str
    text_b: str
    score_l1: float  # L1 字符级相似度
    score_l2: float  # L2 语义相似度
    reason: str      # 触发原因

    @property
    def combined_score(self) -> float:
        """综合分数（L1 权重 0.4 + L2 权重 0.6）"""
        return self.score_l1 * 0.4 + self.score_l2 * 0.6


@dataclass
class DedupReport:
    """检测报告"""
    total_chunks: int
    l1_candidates: list[DupCandidate] = field(default_factory=list)
    l2_candidates: list[DupCandidate] = field(default_factory=list)
    l3_candidates: list[DupCandidate] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"总语段数: {self.total_chunks}",
            f"L1 检出: {len(self.l1_candidates)} 对",
            f"L2 检出: {len(self.l2_candidates)} 对",
            f"L3 复审: {len(self.l3_candidates)} 对",
            f"已移除: {len(self.removed)} 段",
        ]
        return "\n".join(lines)


# ─── 文本预处理 ────────────────────────────────────────────────

def normalize(text: str) -> str:
    """标准化文本：去标点、转小写、压缩空格"""
    text = re.sub(r"[，。！？、；：""''（）【】《》——…\s]+", "", text)
    text = text.lower()
    return text


# ─── L1: 字符级 n-gram Jaccard ───────────────────────────────

def char_ngrams(text: str, n: int = 2) -> set[str]:
    """提取字符级 n-gram"""
    return {text[i:i+n] for i in range(len(text) - n + 1)}


def jaccard_similarity(set_a: set, set_b: set) -> float:
    """Jaccard 相似度"""
    if not set_a or not set_b:
        return 0.0
    intersection = set_a & set_b
    union = set_a | set_b
    return len(intersection) / len(union)


def l1_detect(chunks: list[dict], threshold: float = 0.55) -> list[DupCandidate]:
    """
    L1: 字符级 n-gram Jaccard 相似度检测
    - 用 bigram + trigram 组合
    - 阈值 0.55（宽松，宁可多报不可漏报）
    """
    candidates = []
    n = len(chunks)

    # 预处理：提取 n-gram
    normalized = [normalize(c.get("text", "")) for c in chunks]
    ngrams_2 = [char_ngrams(t, 2) for t in normalized]
    ngrams_3 = [char_ngrams(t, 3) for t in normalized]

    for i in range(n):
        for j in range(i + 1, n):
            # 快速跳过：长度差太大不可能相似
            len_a, len_b = len(normalized[i]), len(normalized[j])
            if len_a == 0 or len_b == 0:
                continue
            if max(len_a, len_b) / min(len_a, len_b) > 2.5:
                continue

            # 组合 bigram + trigram
            ng_a = ngrams_2[i] | ngrams_3[i]
            ng_b = ngrams_2[j] | ngrams_3[j]
            score = jaccard_similarity(ng_a, ng_b)

            if score >= threshold:
                candidates.append(DupCandidate(
                    idx_a=i, idx_b=j,
                    speaker_a=chunks[i].get("speaker", ""),
                    speaker_b=chunks[j].get("speaker", ""),
                    text_a=chunks[i].get("text", ""),
                    text_b=chunks[j].get("text", ""),
                    score_l1=round(score, 4),
                    score_l2=0.0,
                    reason=f"L1 Jaccard={score:.3f} (阈值{threshold})"
                ))

    return candidates


# ─── L2: TF-IDF + Cosine 相似度 ──────────────────────────────

def tokenize_chinese(text: str) -> list[str]:
    """
    中文分词（简易版，无 jieba 依赖）
    用字符级 unigram + bigram 作为 token，兼顾字和词级别
    """
    text = re.sub(r"[，。！？、；：""''（）【】《》——…\s]+", "", text)
    tokens = []
    # 单字
    tokens.extend(list(text))
    # 双字组合（模拟 bigram 词）
    for i in range(len(text) - 1):
        tokens.append(text[i:i+2])
    return tokens


class TFIDFModel:
    """轻量 TF-IDF 模型"""

    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.n = len(chunks)
        self.tokenized = [tokenize_chinese(c.get("text", "")) for c in chunks]
        self.idf = self._compute_idf()
        self.vectors = [self._tfidf_vector(tokens) for tokens in self.tokenized]

    def _compute_idf(self) -> dict[str, float]:
        """计算 IDF"""
        df = Counter()
        for tokens in self.tokenized:
            unique = set(tokens)
            for t in unique:
                df[t] += 1
        return {t: math.log(self.n / (count + 1)) + 1 for t, count in df.items()}

    def _tfidf_vector(self, tokens: list[str]) -> dict[str, float]:
        """计算 TF-IDF 向量"""
        tf = Counter(tokens)
        total = len(tokens) if tokens else 1
        return {t: (count / total) * self.idf.get(t, 1.0)
                for t, count in tf.items()}

    def cosine_similarity(self, vec_a: dict, vec_b: dict) -> float:
        """余弦相似度"""
        if not vec_a or not vec_b:
            return 0.0
        # 交集
        common = set(vec_a.keys()) & set(vec_b.keys())
        if not common:
            return 0.0
        dot = sum(vec_a[k] * vec_b[k] for k in common)
        norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
        norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


def l2_detect(chunks: list[dict], threshold: float = 0.65) -> list[DupCandidate]:
    """
    L2: TF-IDF + cosine 相似度检测
    - 阈值 0.65（语义级别更严格）
    """
    model = TFIDFModel(chunks)
    candidates = []

    for i in range(model.n):
        for j in range(i + 1, model.n):
            score = model.cosine_similarity(model.vectors[i], model.vectors[j])
            if score >= threshold:
                candidates.append(DupCandidate(
                    idx_a=i, idx_b=j,
                    speaker_a=chunks[i].get("speaker", ""),
                    speaker_b=chunks[j].get("speaker", ""),
                    text_a=chunks[i].get("text", ""),
                    text_b=chunks[j].get("text", ""),
                    score_l1=0.0,
                    score_l2=round(score, 4),
                    reason=f"L2 Cosine={score:.3f} (阈值{threshold})"
                ))

    return candidates


# ─── 合并 + 去重 ──────────────────────────────────────────────

def merge_candidates(
    l1_cands: list[DupCandidate],
    l2_cands: list[DupCandidate],
) -> list[DupCandidate]:
    """合并 L1 和 L2 的候选对，去重"""
    seen = set()
    merged = []

    for c in l1_cands + l2_cands:
        key = (min(c.idx_a, c.idx_b), max(c.idx_a, c.idx_b))
        if key in seen:
            # 已存在，更新分数
            for existing in merged:
                if (min(existing.idx_a, existing.idx_b),
                    max(existing.idx_a, existing.idx_b)) == key:
                    existing.score_l1 = max(existing.score_l1, c.score_l1)
                    existing.score_l2 = max(existing.score_l2, c.score_l2)
                    existing.reason = f"L1={existing.score_l1:.3f} L2={existing.score_l2:.3f}"
                    break
        else:
            seen.add(key)
            merged.append(c)

    # 按综合分数排序
    merged.sort(key=lambda c: c.combined_score, reverse=True)
    return merged


# ─── L3: Pro LLM 复审 prompt 生成 ────────────────────────────

def build_l3_prompt(candidates: list[DupCandidate], chunks: list[dict]) -> str:
    """
    生成给 Pro LLM 的复审 prompt
    """
    pairs_text = ""
    for i, c in enumerate(candidates):
        pairs_text += f"""
---
候选对 {i+1} (综合分: {c.combined_score:.3f}):
  [{c.idx_a}] {c.speaker_a}: {c.text_a[:120]}
  [{c.idx_b}] {c.speaker_b}: {c.text_b[:120]}
  触发原因: {c.reason}
---"""

    # 构建语段摘要（避免 f-string 嵌套 dict comprehension）
    # 显示所有语段，但每段截断到80字
    chunk_summary = json.dumps(
        [{"idx": i, "speaker": c.get("speaker", ""), "text": c.get("text", "")[:80]}
         for i, c in enumerate(chunks)],
        ensure_ascii=False
    )

    return f"""你是播客脚本质量审核专家。以下是自动化检测系统标记的 {len(candidates)} 对疑似重复语段。

请逐对审核，判断是否为：
- **语义重复**: 说的是同一件事，只是换了说法（应删除后出现的）
- **近义但必要**: 虽然相似但各有侧重，保留（如一个总述一个细节）
- **误报**: 完全不同的内容，自动化误判

输出 JSON 数组，每个元素:
{{
  "pair_idx": 候选对编号,
  "verdict": "duplicate" | "keep" | "false_positive",
  "reason": "简要说明",
  "remove_idx": 如果是duplicate，建议删除哪个idx（保留前出现的，删除后出现的）
}}

语段列表:
{chunk_summary}

候选对:
{pairs_text}

请逐对分析，输出 JSON 数组。"""


# ─── Pipeline ─────────────────────────────────────────────────

class DedupPipeline:
    """三层重复检测流水线"""

    def __init__(
        self,
        chunks: list[dict],
        l1_threshold: float = 0.55,
        l2_threshold: float = 0.65,
    ):
        self.chunks = chunks
        self.l1_threshold = l1_threshold
        self.l2_threshold = l2_threshold
        self.report = DedupReport(total_chunks=len(chunks))

    def run(self) -> list[DupCandidate]:
        """
        运行 L1 + L2，返回待 L3 复审的候选对
        """
        print(f"[Dedup] 总语段: {self.chunks.__len__()}", file=sys.stderr)

        # L1
        self.report.l1_candidates = l1_detect(self.chunks, self.l1_threshold)
        print(f"[Dedup] L1 检出: {len(self.report.l1_candidates)} 对", file=sys.stderr)

        # L2
        self.report.l2_candidates = l2_detect(self.chunks, self.l2_threshold)
        print(f"[Dedup] L2 检出: {len(self.report.l2_candidates)} 对", file=sys.stderr)

        # 合并
        self.report.l3_candidates = merge_candidates(
            self.report.l1_candidates,
            self.report.l2_candidates,
        )
        print(f"[Dedup] 合并后: {len(self.report.l3_candidates)} 对待复审", file=sys.stderr)

        return self.report.l3_candidates

    def get_l3_prompt(self) -> str:
        """生成 L3 Pro LLM 复审 prompt"""
        return build_l3_prompt(self.report.l3_candidates, self.chunks)

    def apply_l3_results(self, l3_results: list[dict]) -> list[int]:
        """
        应用 L3 复审结果，返回被移除的 idx 列表
        l3_results 格式: [{"pair_idx": 0, "verdict": "duplicate", "remove_idx": 12}, ...]
        """
        remove_set = set()
        for r in l3_results:
            if r.get("verdict") == "duplicate" and "remove_idx" in r:
                remove_set.add(r["remove_idx"])
        self.report.removed = sorted(remove_set)
        return self.report.removed

    def get_filtered_chunks(self, l3_results: list[dict] | None = None) -> list[dict]:
        """获取去重后的 chunks"""
        if l3_results:
            self.apply_l3_results(l3_results)
        return [c for i, c in enumerate(self.chunks) if i not in self.report.removed]


# ─── CLI 快速检测 ─────────────────────────────────────────────

def main():
    """命令行快速检测"""
    import argparse
    parser = argparse.ArgumentParser(description="三层重复语段检测 + 内容质量分析")
    parser.add_argument("chunks_json", help="对话数据 JSON")
    parser.add_argument("--l1-threshold", type=float, default=0.55)
    parser.add_argument("--l2-threshold", type=float, default=0.65)
    parser.add_argument("--prompt-only", action="store_true", help="只输出 L3 prompt")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    parser.add_argument("--quality", action="store_true", help="运行内容质量检测")
    parser.add_argument("--quality-only", action="store_true", help="只运行内容质量检测（跳过去重）")
    parser.add_argument("--example-threshold", type=float, default=0.3, help="例子单一性阈值")
    parser.add_argument("--pattern-min-count", type=int, default=5, help="模式化回应最小次数")
    parser.add_argument("--story-min-ratio", type=float, default=0.2, help="人设故事最小占比")
    args = parser.parse_args()

    chunks = json.loads(open(args.chunks_json).read())
    
    # 内容质量检测
    if args.quality or args.quality_only:
        print(f"\n{'='*60}")
        print("内容质量检测")
        print(f"{'='*60}")
        
        quality_pipeline = ContentQualityPipeline(
            chunks,
            example_threshold=args.example_threshold,
            pattern_min_count=args.pattern_min_count,
            story_min_ratio=args.story_min_ratio,
        )
        issues = quality_pipeline.run()
        
        print(f"\n{quality_pipeline.report.summary()}")
        
        if issues:
            print(f"\n发现 {len(issues)} 个问题:")
            for issue in issues:
                severity_icon = "🔴" if issue.severity == "critical" else "🟡"
                print(f"\n{severity_icon} [{issue.severity.upper()}] {issue.description}")
                if issue.details.get("top_entities"):
                    print(f"   高频: {issue.details['top_entities']}")
                if issue.details.get("phrase"):
                    print(f"   短语: {issue.details['phrase']}")
                if issue.details.get("speaker"):
                    print(f"   角色: {issue.details['speaker']}")
        
        if args.quality_only:
            return
    
    # 重复检测（原有逻辑）
    if not args.quality_only:
        pipeline = DedupPipeline(chunks, args.l1_threshold, args.l2_threshold)
        candidates = pipeline.run()

        if args.prompt_only:
            print(pipeline.get_l3_prompt())
        elif args.json:
            output = []
            for c in candidates:
                output.append({
                    "idx_a": c.idx_a, "idx_b": c.idx_b,
                    "speaker_a": c.speaker_a, "speaker_b": c.speaker_b,
                    "text_a": c.text_a[:100], "text_b": c.text_b[:100],
                    "score_l1": c.score_l1, "score_l2": c.score_l2,
                    "combined": round(c.combined_score, 4),
                    "reason": c.reason,
                })
            print(json.dumps(output, ensure_ascii=False, indent=2))
        else:
            print(f"\n{'='*60}")
            print(pipeline.report.summary())
            print(f"{'='*60}")
            for c in candidates:
                print(f"\n  [{c.idx_a}] {c.speaker_a}: {c.text_a[:80]}")
                print(f"  [{c.idx_b}] {c.speaker_b}: {c.text_b[:80]}")
                print(f"  → L1={c.score_l1:.3f} L2={c.score_l2:.3f} 综合={c.combined_score:.3f}")


# ─── 内容质量检测 (Content Quality Analysis) ─────────────────

@dataclass
class ContentQualityIssue:
    """内容质量问题"""
    issue_type: str  # "example_monotony", "patterned_response", "character_inactivation"
    severity: str  # "critical", "warning", "info"
    description: str
    details: dict = field(default_factory=dict)
    affected_chunks: list[int] = field(default_factory=list)


@dataclass 
class ContentQualityReport:
    """内容质量检测报告"""
    total_chunks: int
    issues: list[ContentQualityIssue] = field(default_factory=list)
    
    def summary(self) -> str:
        critical = sum(1 for i in self.issues if i.severity == "critical")
        warning = sum(1 for i in self.issues if i.severity == "warning")
        lines = [
            f"总语段数: {self.total_chunks}",
            f"Critical Issues: {critical}",
            f"Warnings: {warning}",
        ]
        return "\n".join(lines)


# 高频例子实体词典
EXAMPLE_ENTITIES = {
    "career": ["体制内", "考公", "考编", "体制", "公务员", "铁饭碗", "大厂", "裁员", "被优化", "被裁", "35岁", "中年危机"],
    "finance": ["房贷", "车贷", "理财", "投资", "股票", "基金", "收入", "工资"],
    "startup": ["创业", "辞职", "自由职业", "副业", "兼职"],
    "education": ["学历", "985", "211", "考研", "考博", "留学"],
}

# 模式化回应用语
PATTERNED_RESPONSES = {
    "agreement": ["我同意", "说得好", "说得对", "有道理", "深有体会", "精准", "太妙了", "这个比喻"],
    "filler": ["嗯嗯", "对对对", "没错", "是的", "确实"],
    "transition": ["好，欢迎回来", "现在我们聊聊", "接下来", "下一个", "我们继续"],
}

# 人设激活度关键词
CHARACTER_STORY_INDICATORS = {
    "startup_founder": ["我创业", "我当年", "我那时候", "第一次创业", "公司", "融资", "投资人", "产品", "用户"],
    "big_company": ["我在阿里", "我在腾讯", "我在字节", "大厂", "P8", "P9", "晋升", "述职", "周报"],
    "academic": ["研究", "论文", "实验", "数据", "理论", "假设", "验证"],
}


def detect_example_monotony(chunks: list[dict], threshold: float = 0.3) -> list[ContentQualityIssue]:
    """
    检测例子单一性问题
    如果某个实体类别出现频率超过阈值，标记为问题
    """
    issues = []
    total = len(chunks)
    
    for category, entities in EXAMPLE_ENTITIES.items():
        # 统计每个实体的出现次数
        entity_counts = {}
        affected_indices = []
        
        for i, c in enumerate(chunks):
            text = c.get("text", "")
            for entity in entities:
                if entity in text:
                    entity_counts[entity] = entity_counts.get(entity, 0) + 1
                    if i not in affected_indices:
                        affected_indices.append(i)
        
        # 计算该类别的总出现次数
        total_mentions = sum(entity_counts.values())
        ratio = total_mentions / total if total > 0 else 0
        
        if ratio > threshold:
            # 找出最高频的实体
            top_entities = sorted(entity_counts.items(), key=lambda x: -x[1])[:3]
            top_str = ", ".join([f"{e}({c}次)" for e, c in top_entities])
            
            issues.append(ContentQualityIssue(
                issue_type="example_monotony",
                severity="critical" if ratio > 0.5 else "warning",
                description=f"例子单一：'{category}'类实体出现{total_mentions}次({ratio:.0%})，占比过高",
                details={
                    "category": category,
                    "total_mentions": total_mentions,
                    "ratio": round(ratio, 3),
                    "top_entities": top_str,
                },
                affected_chunks=affected_indices[:10],  # 只保留前10个
            ))
    
    return issues


def detect_patterned_responses(chunks: list[dict], min_count: int = 5) -> list[ContentQualityIssue]:
    """
    检测模式化回应问题
    如果某个短语出现次数超过阈值，标记为问题
    """
    issues = []
    
    for category, phrases in PATTERNED_RESPONSES.items():
        for phrase in phrases:
            # 统计该短语出现的次数和位置
            occurrences = []
            for i, c in enumerate(chunks):
                if phrase in c.get("text", ""):
                    occurrences.append(i)
            
            if len(occurrences) >= min_count:
                issues.append(ContentQualityIssue(
                    issue_type="patterned_response",
                    severity="critical" if len(occurrences) >= 10 else "warning",
                    description=f"模式化回应：'{phrase}'出现{len(occurrences)}次",
                    details={
                        "phrase": phrase,
                        "category": category,
                        "count": len(occurrences),
                    },
                    affected_chunks=occurrences,
                ))
    
    return issues


def detect_character_inactivation(chunks: list[dict], 
                                   character_types: dict[str, str] = None,
                                   min_story_ratio: float = 0.2) -> list[ContentQualityIssue]:
    """
    检测人设激活度问题
    如果某个角色的故事/经历占比过低，标记为问题
    
    character_types: {speaker_name: character_type}
        character_type: "startup_founder", "big_company", "academic"
    """
    issues = []
    
    if not character_types:
        # 默认角色类型映射
        character_types = {
            "Alex": "startup_founder",
            "阿钉": "big_company", 
            "老刘": "startup_founder",
            "老陈": "startup_founder",
            "小林": "startup_founder",
        }
    
    # 按角色分组
    speaker_chunks = {}
    for i, c in enumerate(chunks):
        speaker = c.get("speaker", "unknown")
        if speaker not in speaker_chunks:
            speaker_chunks[speaker] = []
        speaker_chunks[speaker].append((i, c.get("text", "")))
    
    # 分析每个角色
    for speaker, speaker_data in speaker_chunks.items():
        if speaker not in character_types:
            continue
        
        char_type = character_types[speaker]
        story_indicators = CHARACTER_STORY_INDICATORS.get(char_type, [])
        
        # 统计包含故事/经历的chunks
        story_count = 0
        story_indices = []
        
        for i, text in speaker_data:
            has_story = any(indicator in text for indicator in story_indicators)
            if has_story and len(text) > 50:  # 故事通常较长
                story_count += 1
                story_indices.append(i)
        
        total = len(speaker_data)
        story_ratio = story_count / total if total > 0 else 0
        
        if story_ratio < min_story_ratio and total >= 5:  # 至少5段对话才检测
            issues.append(ContentQualityIssue(
                issue_type="character_inactivation",
                severity="critical" if story_ratio < 0.1 else "warning",
                description=f"人设未激活：'{speaker}'的故事/经历占比仅{story_ratio:.0%}({story_count}/{total})",
                details={
                    "speaker": speaker,
                    "character_type": char_type,
                    "story_count": story_count,
                    "total_chunks": total,
                    "story_ratio": round(story_ratio, 3),
                },
                affected_chunks=story_indices,
            ))
    
    return issues


class ContentQualityPipeline:
    """内容质量检测流水线"""
    
    def __init__(self, chunks: list[dict], 
                 example_threshold: float = 0.3,
                 pattern_min_count: int = 5,
                 story_min_ratio: float = 0.2,
                 character_types: dict[str, str] = None):
        self.chunks = chunks
        self.example_threshold = example_threshold
        self.pattern_min_count = pattern_min_count
        self.story_min_ratio = story_min_ratio
        self.character_types = character_types
        self.report = ContentQualityReport(total_chunks=len(chunks))
    
    def run(self) -> list[ContentQualityIssue]:
        """运行所有内容质量检测"""
        print(f"[ContentQuality] 总语段: {len(self.chunks)}", file=sys.stderr)
        
        # 1. 例子单一性检测
        example_issues = detect_example_monotony(self.chunks, self.example_threshold)
        self.report.issues.extend(example_issues)
        print(f"[ContentQuality] 例子单一性: {len(example_issues)} 个问题", file=sys.stderr)
        
        # 2. 模式化回应检测
        pattern_issues = detect_patterned_responses(self.chunks, self.pattern_min_count)
        self.report.issues.extend(pattern_issues)
        print(f"[ContentQuality] 模式化回应: {len(pattern_issues)} 个问题", file=sys.stderr)
        
        # 3. 人设激活度检测
        character_issues = detect_character_inactivation(
            self.chunks, self.character_types, self.story_min_ratio
        )
        self.report.issues.extend(character_issues)
        print(f"[ContentQuality] 人设激活度: {len(character_issues)} 个问题", file=sys.stderr)
        
        # 按严重程度排序
        self.report.issues.sort(key=lambda x: 0 if x.severity == "critical" else 1)
        
        return self.report.issues
    
    def get_report_prompt(self) -> str:
        """生成给Pro模型的质量审核prompt"""
        issues_text = ""
        for i, issue in enumerate(self.report.issues):
            issues_text += f"""
---
问题 {i+1} [{issue.severity.upper()}]:
类型: {issue.issue_type}
描述: {issue.description}
详情: {issue.details}
影响语段: {issue.affected_chunks[:5]}...
---"""
        
        return f"""你是播客脚本质量审核专家。以下是自动化检测系统发现的内容质量问题。

请审核以下问题，并给出修复建议：
1. 对于Critical级别问题，必须修复
2. 对于Warning级别问题，建议修复
3. 对于每个问题，给出具体的修复方案

检测报告摘要:
{self.report.summary()}

发现的问题:
{issues_text}

请给出：
1. 整体质量评分 (1-10)
2. 必须修复的Critical问题清单
3. 每个问题的具体修复建议
4. 修复优先级排序"""


if __name__ == "__main__":
    main()
