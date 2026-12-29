#!/usr/bin/env python3
"""
回填模式：对已有的transcript文件跑质量检测（不需要重新生成）

用法:
  python3 -m b2p.quality_check transcript.md           # 检测单个文件
  python3 -m b2p.quality_check output/book_dir/         # 检测整个目录
  python3 -m b2p.quality_check transcript.md --json      # JSON输出
  python3 -m b2p.quality_check transcript.md --pro-review # Pro模型审核
"""
from __future__ import annotations

import re
import json
import sys
from pathlib import Path


def parse_transcript_to_chunks(filepath: str) -> list[dict]:
    """
    解析transcript markdown文件为chunks格式
    支持多种格式：
    - [老刘]: text
    - **老刘**: text
    - **老刘：**text
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    chunks = []
    current_speaker = None
    current_text = []
    
    for line in lines:
        line = line.rstrip()
        
        # 检测speaker标签（3种格式）
        speaker_match = None
        m = re.match(r'\[([^\]]+)\]:\s*(.*)', line)
        if not m:
            m = re.match(r'\*\*([^*]+)\*\*[：:]\s*(.*)', line)
        if not m:
            m = re.match(r'\*\*([^*:]+)[：:]\*\*\s*(.*)', line)
        
        if m:
            speaker_match = m.group(1)
            remainder = m.group(2).strip()
        
        if speaker_match:
            # 保存上一段
            if current_speaker and current_text:
                text = '\n'.join(current_text).strip()
                if text and len(text) > 5:
                    chunks.append({
                        "speaker": current_speaker,
                        "text": text
                    })
            current_speaker = speaker_match
            current_text = [remainder] if remainder else []
        elif line.startswith('---') or line.startswith('#'):
            # 分隔符，保存当前段
            if current_speaker and current_text:
                text = '\n'.join(current_text).strip()
                if text and len(text) > 5:
                    chunks.append({
                        "speaker": current_speaker,
                        "text": text
                    })
                current_speaker = None
                current_text = []
        elif line.strip() and current_speaker:
            # 去掉markdown标记
            clean = re.sub(r'\*\*', '', line)
            if clean.strip():
                current_text.append(clean.strip())
    
    # 最后一段
    if current_speaker and current_text:
        text = '\n'.join(current_text).strip()
        if text and len(text) > 5:
            chunks.append({
                "speaker": current_speaker,
                "text": text
            })
    
    return chunks


def run_quality_check(chunks: list[dict], 
                      output_dir: Path = None,
                      pro_review: bool = False) -> dict:
    """
    运行完整质量检测
    返回检测结果
    """
    from b2p.dedup import (
        DedupPipeline, ContentQualityPipeline,
        build_l3_prompt
    )
    
    results = {
        "total_chunks": len(chunks),
        "dedup": {},
        "quality": {},
        "pro_review": None,
    }
    
    # 1. 重复检测
    print("\n" + "=" * 60)
    print("📝 重复检测 (L1 + L2)")
    print("=" * 60)
    
    dedup = DedupPipeline(chunks)
    candidates = dedup.run()
    
    results["dedup"] = {
        "l1_count": len(dedup.report.l1_candidates),
        "l2_count": len(dedup.report.l2_candidates),
        "merged_count": len(dedup.report.l3_candidates),
        "candidates": [
            {
                "idx_a": c.idx_a,
                "idx_b": c.idx_b,
                "speaker_a": c.speaker_a,
                "speaker_b": c.speaker_b,
                "text_a": c.text_a[:100],
                "text_b": c.text_b[:100],
                "combined": round(c.combined_score, 3),
            }
            for c in candidates[:20]  # 只保留前20对
        ]
    }
    
    print(f"\nL1 检出: {len(dedup.report.l1_candidates)} 对")
    print(f"L2 检出: {len(dedup.report.l2_candidates)} 对")
    print(f"合并后: {len(dedup.report.l3_candidates)} 对待复审")
    
    # 2. 内容质量检测
    print("\n" + "=" * 60)
    print("📊 内容质量检测")
    print("=" * 60)
    
    quality = ContentQualityPipeline(chunks)
    issues = quality.run()
    
    results["quality"] = {
        "total_issues": len(issues),
        "critical": sum(1 for i in issues if i.severity == "critical"),
        "warning": sum(1 for i in issues if i.severity == "warning"),
        "issues": [
            {
                "type": i.issue_type,
                "severity": i.severity,
                "description": i.description,
                "details": i.details,
                "affected_count": len(i.affected_chunks),
            }
            for i in issues
        ]
    }
    
    print(f"\n{quality.report.summary()}")
    
    if issues:
        print(f"\n发现 {len(issues)} 个问题:")
        for issue in issues:
            severity_icon = "🔴" if issue.severity == "critical" else "🟡"
            print(f"\n{severity_icon} [{issue.severity.upper()}] {issue.description}")
            if issue.details.get("top_entities"):
                print(f"   高频: {issue.details['top_entities']}")
            if issue.details.get("phrase"):
                print(f"   短语: {issue.details['phrase']} ({issue.details['count']}次)")
            if issue.details.get("speaker"):
                print(f"   角色: {issue.details['speaker']} (故事占比: {issue.details['story_ratio']:.0%})")
    
    # 3. Pro模型审核（可选）
    if pro_review:
        print("\n" + "=" * 60)
        print("🤖 Pro模型审核")
        print("=" * 60)
        
        # 生成Pro审核prompt
        dedup_prompt = build_l3_prompt(candidates, chunks) if candidates else ""
        quality_prompt = quality.get_report_prompt() if issues else ""
        
        if dedup_prompt or quality_prompt:
            print("\n生成Pro审核prompt...")
            # 这里可以调用LLM API进行审核
            # 暂时只输出prompt供手动审核
            results["pro_review"] = {
                "dedup_prompt": dedup_prompt[:500] + "..." if len(dedup_prompt) > 500 else dedup_prompt,
                "quality_prompt": quality_prompt[:500] + "..." if len(quality_prompt) > 500 else quality_prompt,
                "note": "Pro审核prompt已生成，可调用LLM API进行审核"
            }
    
    # 保存结果
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        
        # 保存chunks
        chunks_path = output_dir / "chunks.json"
        with open(chunks_path, 'w', encoding='utf-8') as f:
            json.dump(chunks, f, ensure_ascii=False, indent=2)
        print(f"\n✅ Chunks已保存: {chunks_path}")
        
        # 保存检测结果
        results_path = output_dir / "quality_report.json"
        with open(results_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"✅ 检测报告已保存: {results_path}")
    
    return results


def main():
    """命令行入口"""
    import argparse
    
    parser = argparse.ArgumentParser(description="播客脚本质量检测（回填模式）")
    parser.add_argument("input", help="transcript文件或目录")
    parser.add_argument("--json", action="store_true", help="JSON格式输出")
    parser.add_argument("--pro-review", action="store_true", help="生成Pro模型审核prompt")
    parser.add_argument("--output-dir", type=str, help="输出目录")
    args = parser.parse_args()
    
    input_path = Path(args.input)
    
    # 确定输出目录
    if args.output_dir:
        output_dir = Path(args.output_dir)
    elif input_path.is_dir():
        output_dir = input_path / "quality_check"
    else:
        output_dir = input_path.parent / "quality_check"
    
    # 解析chunks
    if input_path.is_file():
        print(f"解析文件: {input_path}")
        chunks = parse_transcript_to_chunks(str(input_path))
    elif input_path.is_dir():
        # 查找目录中的transcript文件
        transcript_files = list(input_path.glob("*transcript*.md")) + list(input_path.glob("*script*.md"))
        if not transcript_files:
            print(f"❌ 在 {input_path} 中未找到transcript文件")
            sys.exit(1)
        print(f"解析文件: {transcript_files[0]}")
        chunks = parse_transcript_to_chunks(str(transcript_files[0]))
    else:
        print(f"❌ 路径不存在: {input_path}")
        sys.exit(1)
    
    print(f"解析得到 {len(chunks)} 个chunks")
    
    # 运行检测
    results = run_quality_check(chunks, output_dir, args.pro_review)
    
    # JSON输出
    if args.json:
        print("\n" + json.dumps(results, ensure_ascii=False, indent=2))
    
    # 返回状态码
    if results["quality"]["critical"] > 0:
        print(f"\n❌ 发现 {results['quality']['critical']} 个Critical问题，需要修复")
        sys.exit(1)
    elif results["dedup"]["merged_count"] > 0:
        print(f"\n⚠️ 发现 {results['dedup']['merged_count']} 对疑似重复，需要审核")
        sys.exit(0)
    else:
        print(f"\n✅ 质量检测通过")
        sys.exit(0)


if __name__ == "__main__":
    main()


def detect_debate_logic_issues(chunks: list[dict], 
                                 debate_start_markers: list[str] = None,
                                 debate_end_markers: list[str] = None) -> list[dict]:
    """
    检测辩论段的逻辑问题
    1. 辩论双方是否只是重复本期已说过的观点
    2. 裁判是否根据辩词内容评判
    3. 辩论是否有真正的交锋
    """
    issues = []
    
    if not debate_start_markers:
        debate_start_markers = ["辩论", "辩题", "我们来辩论", "开始辩论"]
    if not debate_end_markers:
        debate_end_markers = ["总结", "收束", "辩论结束"]
    
    # 找到辩论段的起止位置
    debate_start = None
    debate_end = None
    
    for i, c in enumerate(chunks):
        text = c.get("text", "")
        if any(marker in text for marker in debate_start_markers):
            debate_start = i
        if any(marker in text for marker in debate_end_markers) and debate_start is not None:
            debate_end = i
            break
    
    if debate_start is None or debate_end is None:
        return issues
    
    # 提取辩论段内容
    debate_chunks = chunks[debate_start:debate_end + 1]
    
    # 检测1：辩论双方是否只是重复本期已说过的观点
    pre_debate_chunks = chunks[:debate_start]
    pre_debate_texts = [c.get("text", "") for c in pre_debate_chunks]
    
    for i, c in enumerate(debate_chunks):
        text = c.get("text", "")
        speaker = c.get("speaker", "")
        
        # 检查是否与辩论前的内容重复
        for pre_text in pre_debate_texts:
            if len(text) > 20 and text[:50] in pre_text:
                issues.append({
                    "type": "debate_repetition",
                    "severity": "warning",
                    "description": f"辩论段'{speaker}'的发言与本期已说过的内容重复",
                    "chunk_index": debate_start + i,
                    "speaker": speaker,
                    "text_preview": text[:80],
                })
                break
    
    # 检测2：裁判是否根据辩词内容评判
    judge_speakers = ["老刘", "主持人", "moderator"]
    judge_chunks = [c for c in debate_chunks if c.get("speaker", "") in judge_speakers]
    
    for c in judge_chunks:
        text = c.get("text", "")
        # 检查裁判是否引用了辩词内容
        has_reference = any(word in text for word in ["你说", "他刚才", "根据", "刚才的", "你的观点"])
        if not has_reference and len(text) > 50:
            issues.append({
                "type": "judge_logic_error",
                "severity": "warning",
                "description": f"裁判'{c.get('speaker', '')}'的评判没有引用辩词内容",
                "chunk_index": chunks.index(c),
                "speaker": c.get("speaker", ""),
                "text_preview": text[:80],
            })
    
    return issues
