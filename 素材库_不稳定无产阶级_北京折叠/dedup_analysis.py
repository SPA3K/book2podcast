#!/usr/bin/env python3
"""Dedup analysis for Chinese podcast script."""
import re
import math
from collections import Counter, defaultdict

SCRIPT_PATH = "/home/spark/workspace/book-to-podcast/素材库_不稳定无产阶级_北京折叠/script_v1.md"

# Read script
with open(SCRIPT_PATH, "r", encoding="utf-8") as f:
    lines = f.readlines()

# Parse into chunks: each chunk starts with **角色：** or is continuation
chunks = []
current_chunk = None
chunk_idx = 0

for line in lines:
    line = line.rstrip("\n")
    # Match character headers like **老刘：** or **小雨：**
    m = re.match(r'\*\*(.+?)：\*\*', line)
    if m:
        if current_chunk is not None:
            chunks.append(current_chunk)
        chunk_idx = len(chunks)
        current_chunk = {
            "idx": chunk_idx,
            "character": m.group(1),
            "text": "",
            "lines": []
        }
    elif current_chunk is not None and line.strip() and not line.startswith("#") and line.strip() != "---":
        if current_chunk["text"]:
            current_chunk["text"] += " "
        current_chunk["text"] += line.strip()
        current_chunk["lines"].append(line.strip())

if current_chunk is not None:
    chunks.append(current_chunk)

print(f"Total chunks parsed: {len(chunks)}")
for i, c in enumerate(chunks):
    print(f"  Chunk {i}: [{c['character']}] ({len(c['text'])} chars) {c['text'][:60]}...")

# ==================== L1: Repeated phrases (8+ chars) ====================
print("\n" + "="*60)
print("L1: REPEATED PHRASES (8+ characters)")
print("="*60)

# Extract all substrings of length 8+ from each chunk
phrase_to_chunks = defaultdict(set)

for chunk in chunks:
    text = chunk["text"]
    # Remove punctuation for cleaner matching
    clean = re.sub(r'[，。！？、；：""''《》（）\-\s\.\!\?\,\;\"\'\(\)]', '', text)
    idx = chunk["idx"]
    for length in range(8, min(len(clean)+1, 50)):
        for start in range(len(clean) - length + 1):
            phrase = clean[start:start+length]
            phrase_to_chunks[phrase].add(idx)

# Filter to phrases appearing in 2+ chunks
repeated = {}
for phrase, chunk_set in phrase_to_chunks.items():
    if len(chunk_set) >= 2:
        repeated[phrase] = chunk_set

# Deduplicate: if a phrase is a substring of a longer repeated phrase in the same chunk set, skip it
# Sort by length descending
sorted_phrases = sorted(repeated.keys(), key=len, reverse=True)
final_repeated = {}
covered = set()

for phrase in sorted_phrases:
    chunk_set = frozenset(repeated[phrase])
    # Check if this phrase's chunk set is a subset of any already-covered longer phrase with same chunk set
    is_subsumed = False
    for existing_phrase, existing_chunks in final_repeated.items():
        if phrase in existing_phrase and chunk_set == existing_chunks:
            is_subsumed = True
            break
    if not is_subsumed:
        final_repeated[phrase] = repeated[phrase]

# Print results
print(f"\nFound {len(final_repeated)} unique repeated phrases (8+ chars, appearing in 2+ chunks):")
for phrase, chunk_set in sorted(final_repeated.items(), key=lambda x: (-len(x[0]), x[0])):
    chunk_list = sorted(chunk_set)
    print(f"\n  Phrase ({len(phrase)} chars): 「{phrase}」")
    print(f"  Appears in chunks: {chunk_list}")
    for ci in chunk_list:
        c = chunks[ci]
        print(f"    [{ci}] {c['character']}: ...{c['text'][:80]}...")

# ==================== L2: TF-IDF Cosine Similarity ====================
print("\n" + "="*60)
print("L2: TF-IDF COSINE SIMILARITY (threshold > 0.65)")
print("="*60)

def tokenize_chinese(text):
    """Simple character bigram + word-level tokenization for Chinese."""
    # Remove punctuation
    clean = re.sub(r'[，。！？、；：""''《》（）\-\s\.\!\?\,\;\"\'\(\)…—]', '', text)
    # Use character unigrams + bigrams as tokens
    tokens = []
    for i in range(len(clean)):
        tokens.append(clean[i])
        if i + 1 < len(clean):
            tokens.append(clean[i:i+2])
    return tokens

# Tokenize all chunks
chunk_tokens = []
for chunk in chunks:
    tokens = tokenize_chinese(chunk["text"])
    chunk_tokens.append(tokens)

# Build vocabulary and IDF
N = len(chunk_tokens)
df = Counter()  # document frequency
for tokens in chunk_tokens:
    unique = set(tokens)
    for t in unique:
        df[t] += 1

idf = {}
for t, freq in df.items():
    idf[t] = math.log(N / (1 + freq)) + 1

# Compute TF-IDF vectors
def tfidf_vector(tokens):
    tf = Counter(tokens)
    total = len(tokens)
    vec = {}
    for t, count in tf.items():
        vec[t] = (count / total) * idf.get(t, 0)
    return vec

vectors = [tfidf_vector(tokens) for tokens in chunk_tokens]

def cosine_sim(v1, v2):
    # Dot product
    dot = 0
    for t in v1:
        if t in v2:
            dot += v1[t] * v2[t]
    # Norms
    norm1 = math.sqrt(sum(x**2 for x in v1.values()))
    norm2 = math.sqrt(sum(x**2 for x in v2.values()))
    if norm1 == 0 or norm2 == 0:
        return 0
    return dot / (norm1 * norm2)

# Compare all pairs
similar_pairs = []
for i in range(N):
    for j in range(i+1, N):
        sim = cosine_sim(vectors[i], vectors[j])
        if sim > 0.65:
            similar_pairs.append((i, j, sim))

similar_pairs.sort(key=lambda x: -x[2])

print(f"\nFound {len(similar_pairs)} chunk pairs with cosine similarity > 0.65:")
for i, j, sim in similar_pairs:
    c1 = chunks[i]
    c2 = chunks[j]
    print(f"\n  [{i}] vs [{j}] — similarity: {sim:.4f}")
    print(f"    [{i}] {c1['character']}: {c1['text'][:120]}...")
    print(f"    [{j}] {c2['character']}: {c2['text'][:120]}...")

# ==================== Generate Report ====================
report_lines = []
report_lines.append("# Dedup 检测报告：不稳定无产阶级 × 北京折叠")
report_lines.append("")
report_lines.append(f"**脚本路径**: `script_v1.md`")
report_lines.append(f"**总chunks数**: {len(chunks)}")
report_lines.append(f"**检测日期**: 2026-09-14")
report_lines.append("")
report_lines.append("---")
report_lines.append("")

# L1 Section
report_lines.append("## L1: 重复短语检测（8+ 字符，出现 2 次以上）")
report_lines.append("")
report_lines.append(f"共发现 **{len(final_repeated)}** 个重复短语。")
report_lines.append("")

# Sort: longest phrases first, then by chunk count
sorted_report = sorted(final_repeated.items(), key=lambda x: (-len(x[0]), -len(x[1])))

for rank, (phrase, chunk_set) in enumerate(sorted_report, 1):
    chunk_list = sorted(chunk_set)
    report_lines.append(f"### L1-{rank}: 「{phrase}」（{len(phrase)}字符，出现在 {len(chunk_list)} 个chunks中）")
    report_lines.append("")
    report_lines.append(f"**出现位置**: chunks {chunk_list}")
    report_lines.append("")
    for ci in chunk_list:
        c = chunks[ci]
        report_lines.append(f"- **Chunk {ci}** [{c['character']}]: {c['text'][:200]}{'...' if len(c['text']) > 200 else ''}")
    report_lines.append("")
    # Recommendation
    if len(chunk_list) == 2 and len(phrase) >= 15:
        report_lines.append(f"⚠️ **建议**: 高度重复，建议保留一处，另一处改写或删除。")
    elif len(chunk_list) >= 3:
        report_lines.append(f"⚠️ **建议**: 多处重复同一表述，建议只保留最自然的一处，其余改用不同说法。")
    elif len(chunk_set) == 2:
        report_lines.append(f"💡 **建议**: 检查是否为有意强调；如非必要，建议改写其中一处。")
    report_lines.append("")

# L2 Section
report_lines.append("---")
report_lines.append("")
report_lines.append("## L2: TF-IDF 余弦相似度检测（阈值 > 0.65）")
report_lines.append("")
report_lines.append(f"共发现 **{len(similar_pairs)}** 对高相似度chunk。")
report_lines.append("")

for rank, (i, j, sim) in enumerate(similar_pairs, 1):
    c1 = chunks[i]
    c2 = chunks[j]
    report_lines.append(f"### L2-{rank}: Chunk {i} vs Chunk {j}（相似度: {sim:.4f}）")
    report_lines.append("")
    report_lines.append(f"- **Chunk {i}** [{c1['character']}]: {c1['text']}")
    report_lines.append("")
    report_lines.append(f"- **Chunk {j}** [{c2['character']}]: {c2['text']}")
    report_lines.append("")
    # Recommendation
    if sim > 0.85:
        report_lines.append(f"⚠️ **建议**: 相似度极高（>{sim:.2f}），强烈建议合并或删除其中一处。")
    elif sim > 0.75:
        report_lines.append(f"⚠️ **建议**: 相似度较高（>{sim:.2f}），建议改写以增加差异。")
    else:
        report_lines.append(f"💡 **建议**: 中等相似度，检查是否为有意的呼应/总结；如非必要可改写。")
    report_lines.append("")

# Summary
report_lines.append("---")
report_lines.append("")
report_lines.append("## 总结与修改建议")
report_lines.append("")
report_lines.append("### 高优先级（建议立即修改）")
report_lines.append("")

high_priority = []
medium_priority = []

# Identify high-priority L1 issues
for phrase, chunk_set in sorted_report:
    if len(phrase) >= 12 and len(chunk_set) >= 2:
        high_priority.append(f"- L1: 短语「{phrase}」在 chunks {sorted(chunk_set)} 中重复出现（{len(phrase)}字符）")

# Identify high-priority L2 issues
for i, j, sim in similar_pairs:
    if sim > 0.75:
        high_priority.append(f"- L2: Chunk {i} 与 Chunk {j} 相似度 {sim:.4f}，内容高度重叠")
    elif sim > 0.65:
        medium_priority.append(f"- L2: Chunk {i} 与 Chunk {j} 相似度 {sim:.4f}，存在内容重叠")

if high_priority:
    for item in high_priority:
        report_lines.append(item)
else:
    report_lines.append("无高优先级问题。")

report_lines.append("")
report_lines.append("### 中优先级（建议检查）")
report_lines.append("")
if medium_priority:
    for item in medium_priority:
        report_lines.append(item)
else:
    report_lines.append("无中优先级问题。")

report_lines.append("")
report_lines.append("### 一般建议")
report_lines.append("")
report_lines.append("1. **同一角色的自我重复**: 检查同一角色是否在不同段落中重复了相同的论点或例子。")
report_lines.append("2. **跨角色重复**: 检查不同角色是否在表达相同观点时使用了过于相似的措辞。")
report_lines.append("3. **强调性重复 vs 冗余重复**: 播客中适当的呼应和总结是好的，但逐字重复会让听众觉得\"又来了\"。")
report_lines.append("4. **结构性重复**: 检查是否存在多个chunk采用了相同的\"观点→例子→结论\"结构，可以变换叙事节奏。")

# Write report
report_path = "/home/spark/workspace/book-to-podcast/素材库_不稳定无产阶级_北京折叠/dedup_report.md"
with open(report_path, "w", encoding="utf-8") as f:
    f.write("\n".join(report_lines))

print(f"\n\nReport saved to: {report_path}")
print(f"High priority issues: {len(high_priority)}")
print(f"Medium priority issues: {len(medium_priority)}")
