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
    parser = argparse.ArgumentParser(description="三层重复语段检测")
    parser.add_argument("chunks_json", help="对话数据 JSON")
    parser.add_argument("--l1-threshold", type=float, default=0.55)
    parser.add_argument("--l2-threshold", type=float, default=0.65)
    parser.add_argument("--prompt-only", action="store_true", help="只输出 L3 prompt")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    args = parser.parse_args()

    chunks = json.loads(open(args.chunks_json).read())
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


if __name__ == "__main__":
    main()
