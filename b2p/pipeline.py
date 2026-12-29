#!/usr/bin/env python3
"""Book to Podcast — full pipeline.

Usage:
  python -m b2p <book.epub|book.pdf> [--output-dir <dir>] [--episode N]

Pipeline:
  1. extract   — book → chapters.json + book.txt
  2. director  — chapters → characters.yaml + series_plan.yaml
  3. scriptgen — chapter + characters + plan → dialogue scripts
  4. tts       — scripts → audio via mimo TTS
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


UNIVERSE_PATH = Path(__file__).parent.parent / "characters" / "universe.yaml"


def load_universe() -> dict:
    """Load the global character universe from characters/universe.yaml."""
    import yaml
    if UNIVERSE_PATH.exists():
        return yaml.safe_load(UNIVERSE_PATH.read_text(encoding="utf-8"))
    return {"characters": {}, "voices": {}}


def resolve_characters(series_config: dict, universe: dict | None = None) -> dict:
    """Resolve character_id references to full character data.

    If series_config has a 'cast' with character_id entries,
    load those from universe.yaml and merge with series overrides.
    Otherwise, fall back to inline character definitions.
    """
    import yaml

    cast = series_config.get("cast", [])
    if not cast:
        # No cast references — return as-is (old format)
        return series_config

    if universe is None:
        universe = load_universe()

    all_chars = universe.get("characters", {})
    voices = universe.get("voices", {})
    overrides = series_config.get("character_overrides", {})

    resolved_hosts = {}
    for entry in cast:
        cid = entry.get("character_id", "")
        role = entry.get("role", "")
        note = entry.get("series_note", "")
        char = all_chars.get(cid, {})
        if not char:
            print(f"  ⚠️  Character '{cid}' not found in universe", file=sys.stderr)
            continue

        # Merge: universe base + series overrides
        merged = {**char}
        if cid in overrides:
            merged.update(overrides[cid])
        if note:
            merged["series_note"] = note
        # Add voice data for TTS
        voice_data = voices.get(cid, {})
        if voice_data:
            merged["voice_design"] = voice_data.get("style", "")
            merged["mimo_style_tags"] = voice_data.get("style", "")

        # Map role to trio position
        if role == "主持人":
            resolved_hosts["moderator"] = merged
        elif role == "主咖":
            resolved_hosts["expert"] = merged
        elif role == "副咖":
            resolved_hosts["learner"] = merged

    return {
        "hosts": resolved_hosts,
        "chemistry": series_config.get("chemistry", ""),
        "series_tone": series_config.get("series_tone", ""),
        "voices": {k: voices.get(k, {}) for k in [c.get("character_id") for c in cast if c.get("character_id")]},
    }


def _cross_episode_dedup(
    current_chunks: list[dict],
    prev_chunks: list[dict],
    current_ep: int,
    l1_threshold: float = 0.55,
    l2_threshold: float = 0.65,
) -> list[dict]:
    """Compare current episode chunks against all previous episodes.

    Uses L1 (char n-gram Jaccard) + L2 (TF-IDF cosine) from dedup.py.
    Returns a list of flagged chunks that likely repeat earlier content.
    """
    from .dedup import l1_detect, l2_detect, TFIDFModel

    # Combine prev_chunks with current_chunks to compute L2 on the full set
    combined = prev_chunks + current_chunks
    prev_end = len(prev_chunks)

    # L1: char-level n-gram Jaccard between current chunks and prev chunks
    l1_flags = {}
    from .dedup import char_ngrams, jaccard_similarity, normalize
    for i, c_curr in enumerate(current_chunks):
        norm_curr = normalize(c_curr.get("text", ""))
        ng_curr = char_ngrams(norm_curr, 2) | char_ngrams(norm_curr, 3)
        if not ng_curr:
            continue
        for j, c_prev in enumerate(prev_chunks):
            norm_prev = normalize(c_prev.get("text", ""))
            ng_prev = char_ngrams(norm_prev, 2) | char_ngrams(norm_prev, 3)
            if not ng_prev:
                continue
            if max(len(norm_curr), len(norm_prev)) / max(min(len(norm_curr), len(norm_prev)), 1) > 2.5:
                continue
            score = jaccard_similarity(ng_curr, ng_prev)
            if score >= l1_threshold:
                key = i
                if key not in l1_flags or score > l1_flags[key]["score"]:
                    l1_flags[key] = {
                        "idx_current": i,
                        "idx_prev": j,
                        "text_current": c_curr.get("text", ""),
                        "text_prev": c_prev.get("text", ""),
                        "score": round(score, 4),
                        "source_episode": c_prev.get("_episode", "?"),
                        "method": "L1",
                    }

    # L2: TF-IDF cosine on the combined set
    model = TFIDFModel(combined)
    l2_flags = {}
    for i, c_curr in enumerate(current_chunks):
        curr_global_idx = prev_end + i
        for j in range(prev_end):
            score = model.cosine_similarity(model.vectors[curr_global_idx], model.vectors[j])
            if score >= l2_threshold:
                key = i
                if key not in l2_flags or score > l2_flags[key]["score"]:
                    l2_flags[key] = {
                        "idx_current": i,
                        "idx_prev": j,
                        "text_current": c_curr.get("text", ""),
                        "text_prev": prev_chunks[j].get("text", ""),
                        "score": round(score, 4),
                        "source_episode": prev_chunks[j].get("_episode", "?"),
                        "method": "L2",
                    }

    # Merge: use higher score from L1/L2
    all_flags = {}
    for key, v in {**l1_flags, **l2_flags}.items():
        if key in all_flags:
            all_flags[key]["score"] = max(all_flags[key]["score"], v["score"])
            all_flags[key]["method"] = f"L1+L2"
        else:
            all_flags[key] = v

    # Sort by score descending
    results = sorted(all_flags.values(), key=lambda x: x["score"], reverse=True)
    return results


# Patterns that indicate a concept is being "explained" (not just mentioned)
_EXPLAIN_PATTERNS = [
    r"在古希腊", r"在古罗马", r"原文[里中]", r"意思是", r"指的是",
    r"翻译过来", r"词根", r"词源", r"原意", r"本意",
    r"是.*的意思", r"就是.*的意思", r"可以理解为", r"简单来说",
    r"所谓", r"叫作", r"叫做", r"被称为", r"被称为",
    r"概念", r"核心概念", r"关键词",
]


def _concept_regression_check(
    current_chunks: list[dict],
    prev_chunks: list[dict],
    current_ep: int,
) -> list[dict]:
    """Detect when a new episode re-explains concepts already covered.

    Extracts key terms from previous episodes (proper nouns, Greek terms,
    character names, etc.), then checks if the new episode introduces or
    re-defines those same terms.

    This catches topic regression that text-level dedup (L1/L2) misses
    because the wording is different but the concept is the same.
    """
    import re

    # Step 1: Extract key concepts from previous episodes
    # Look for quoted terms, Greek words, character names that were defined
    prev_concepts = set()
    for c in prev_chunks:
        text = c.get("text", "")
        # Extract quoted terms: "nostos"、"卡吕普索"
        for m in re.finditer(r'["\u201c\u201d]([^"\u201c\u201d]{2,20})["\u201c\u201d]', text):
            term = m.group(1).strip()
            if len(term) >= 2:
                prev_concepts.add(term)
        # Extract terms after patterns like "叫X"、"叫作X"、"是X"
        for m in re.finditer(r'(?:叫|叫作|叫做|是|指的是|意思是)["\u201c]?([^"\u201c，。！？]{2,15})["\u201d]?', text):
            term = m.group(1).strip()
            if len(term) >= 2 and not any(skip in term for skip in ["什么", "这个", "那个", "怎么"]):
                prev_concepts.add(term)

    # Also add hardcoded Greek/mythology terms that are commonly re-explained
    GREEK_TERMS = {
        "nostos", "metis", "hubris", "kudos", "timē",
        "nostalgia", "odyssey", "odysseus",
        "卡吕普索", "喀耳刻", "基尔克", "佩涅洛佩", "珀涅罗佩",
        "忒勒马科斯", "波吕斐摩斯", "独眼巨人", "塞壬",
        "斯库拉", "卡律布狄斯", "赫尔墨斯", "波塞冬",
        "赫拉克勒斯", "阿喀琉斯", "阿伽门农",
        "伊塔卡", "伊萨卡", "特洛伊", "奥吉吉亚",
    }
    prev_concepts.update(GREEK_TERMS)

    # Step 2: Check if current episode re-explains these concepts
    flags = []
    explain_re = re.compile("|".join(_EXPLAIN_PATTERNS))

    for i, c in enumerate(current_chunks):
        text = c.get("text", "")
        for concept in prev_concepts:
            if concept in text:
                # Check if this chunk is EXPLAINING the concept (not just mentioning)
                if explain_re.search(text):
                    flags.append({
                        "idx_current": i,
                        "text_current": text,
                        "concept": concept,
                        "source_episode": "prev",
                        "method": "concept",
                        "score": 0.9,  # concept regression is high confidence
                    })
                    break  # one flag per chunk is enough

    return flags


def run_pipeline(
    book_path: Path,
    output_dir: Path,
    episode: int | None = None,
    skip_tts: bool = False,
) -> None:
    """Run the full pipeline."""
    from .extract import extract_epub, extract_pdf, parse_chapters
    from .director import generate_characters, generate_episode_plan
    from .scriptgen import generate_script, parse_script, extract_ending_summary
    from .tts import load_character_voices, synthesize_episode

    output_dir.mkdir(parents=True, exist_ok=True)

    # ─── Step 1: Extract ──────────────────────────────────
    print("\n" + "=" * 50)
    print("📖 Step 1: Extracting book...")
    print("=" * 50)

    if book_path.suffix.lower() == ".epub":
        meta, text = extract_epub(book_path)
    elif book_path.suffix.lower() == ".pdf":
        meta, text = extract_pdf(book_path)
    elif book_path.suffix.lower() == ".txt":
        from .extract import extract_txt
        meta, text = extract_txt(book_path)
    else:
        raise ValueError(f"Unsupported format: {book_path.suffix}")

    import re
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    # Save book.txt
    (output_dir / "book.txt").write_text(text, encoding="utf-8")

    # Parse chapters
    chapters = parse_chapters(text)
    (output_dir / "chapters.json").write_text(
        json.dumps(chapters, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    meta.update(
        total_chars=len(text),
        chapter_count=len(chapters),
        source_path=str(book_path),
    )
    (output_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"  📄 Title: {meta.get('title', '?')}")
    print(f"  📄 Author: {meta.get('author', '?')}")
    print(f"  📄 Chapters: {len(chapters)}")
    print(f"  📄 Total chars: {len(text):,}")

    # ─── Step 2: Director ─────────────────────────────────
    print("\n" + "=" * 50)
    print("🎬 Step 2: Director — character & episode planning...")
    print("=" * 50)

    # Check for series-specific character config
    series_config_path = None
    for series_name in ["greek-tragedy", "achilles", "naval", "odyssey", "default"]:
        candidate = Path(__file__).parent.parent / "characters" / "series" / f"{series_name}.yaml"
        if candidate.exists():
            series_config_path = candidate
            print(f"  📋 Found series config: {series_name}")
            break
    
    if series_config_path:
        import yaml
        series_config = yaml.safe_load(series_config_path.read_text(encoding="utf-8"))
        # Handle nested series.cast or flat cast
        if "series" in series_config and "cast" in series_config["series"]:
            series_config["cast"] = series_config["series"]["cast"]
        characters = resolve_characters(series_config)
        print(f"  🎭 Loaded {len(characters.get('characters', []))} characters from universe")
        # Save characters.yaml for TTS
        import yaml as _yaml
        (output_dir / "characters.yaml").write_text(
            _yaml.dump(characters, allow_unicode=True, default_flow_style=False),
            encoding="utf-8"
        )
    else:
        characters = generate_characters(output_dir, meta, chapters, output_dir / "book.txt")
    plan = generate_episode_plan(output_dir, characters, chapters)

    print(f"  🎭 Characters: {len(characters.get('characters', []))}")
    print(f"  🎬 Episodes planned: {len(plan.get('episodes', []))}")

    # ─── Step 3: Script Generation ────────────────────────
    print("\n" + "=" * 50)
    print("📝 Step 3: Script generation...")
    print("=" * 50)

    import yaml

    scripts_dir = output_dir / "scripts"
    scripts_dir.mkdir(exist_ok=True)

    episodes = plan.get("episodes", [])
    if episode:
        episodes = [e for e in episodes if e.get("episode_number") == episode]

    prev_closing = None
    prev_all_chunks = []  # accumulated chunks from all previous episodes
    core_theme = plan.get("core_theme", "")
    total_episodes = len(episodes)
    for ep_idx, ep in enumerate(episodes):
        ep_num = ep.get("episode_number", 0)
        chapter = next((c for c in chapters if c["index"] == ep_num - 1), None)
        if not chapter:
            print(f"  ⚠️ No chapter for episode {ep_num}, skipping", file=sys.stderr)
            continue

        print(f"  \U0001f4dd Episode {ep_num}: {ep.get('episode_title', '')}...")
        script = generate_script(
            output_dir, ep, characters, chapter,
            core_theme=core_theme,
            is_first=(ep_idx == 0),
            is_last=(ep_idx == total_episodes - 1),
            closing_transition=prev_closing or "",
        )

        # Save script
        script_path = scripts_dir / f"ep{ep_num:02d}_script.md"
        script_path.write_text(script, encoding="utf-8")

        # Parse and save chunks (with farewell truncation)
        chunks = parse_script(script)

        # ─── 人设审核阶段 ─────────────────────────────────────
        try:
            from .character_review import CharacterReviewer
            print(f"    🎭 人设审核...", file=sys.stderr)
            reviewer = CharacterReviewer(chunks, characters)
            chunks, review_results = reviewer.run()
            
            # 保存审核报告
            review_report_path = scripts_dir / f"ep{ep_num:02d}_character_review.md"
            review_report_path.write_text(reviewer.summary(), encoding="utf-8")
            
            # 统计修改
            modified_count = sum(1 for c in chunks if c.get("_original_text"))
            if modified_count > 0:
                print(f"    ✅ 人设审核: 修改了{modified_count}处", file=sys.stderr)
            else:
                print(f"    ✅ 人设审核: 未发现人设问题", file=sys.stderr)
                
        except Exception as e:
            print(f"    ⚠️ 人设审核跳过: {e}", file=sys.stderr)

        # ─── Dedup: remove redundant dialogue within the episode ───
        # 三层检测：L1(n-gram) + L2(TF-IDF) → 自动去重/L3复审 → 过滤
        try:
            from .dedup import DedupPipeline, build_l3_prompt

            dedup = DedupPipeline(chunks)
            candidates = dedup.run()

            if candidates:
                print(f"    🔄 {len(candidates)} potential duplicate pairs detected")

                # 分层处理：score>=0.95自动删除，0.65<=score<0.95交L3复审
                auto_remove = set()    # 高置信度自动删除
                need_review = []       # 需要L3复审

                for c in candidates:
                    if c.combined_score >= 0.95:
                        # 几乎完全相同，保留先出现的，删除后出现的
                        remove_idx = max(c.idx_a, c.idx_b)
                        auto_remove.add(remove_idx)
                    elif c.combined_score >= 0.65:
                        need_review.append(c)

                # L3: Pro LLM 复审（中等置信度的候选对）
                if need_review:
                    print(f"    🔍 {len(need_review)} pairs need L3 review...")
                    try:
                        from .llm import llm_chat
                        l3_prompt = build_l3_prompt(need_review, chunks)
                        l3_response = llm_chat(
                            system="你是播客脚本质量审核专家。只输出JSON数组，不要其他内容。",
                            user=l3_prompt,
                            temperature=0.1,
                            max_tokens=2000,
                        )
                        # 解析L3结果
                        import re
                        json_match = re.search(r'\[.*\]', l3_response, re.DOTALL)
                        if json_match:
                            l3_results = json.loads(json_match.group())
                            for r in l3_results:
                                if r.get("verdict") == "duplicate" and "remove_idx" in r:
                                    auto_remove.add(r["remove_idx"])
                            print(f"    ✅ L3 review: removed {sum(1 for r in l3_results if r.get('verdict') == 'duplicate')} pairs")
                    except Exception as e:
                        print(f"    ⚠️ L3 review failed: {e}", file=sys.stderr)

                # 应用过滤：删除重复chunks
                if auto_remove:
                    original_count = len(chunks)
                    chunks = [c for i, c in enumerate(chunks) if i not in auto_remove]
                    removed = original_count - len(chunks)
                    print(f"    🗑️  Removed {removed} duplicate chunks ({original_count} → {len(chunks)})")

            # Cross-episode dedup: compare against all previous episodes
            if prev_all_chunks and ep_num > 1:
                # Text-level dedup (L1/L2)
                cross_candidates = _cross_episode_dedup(chunks, prev_all_chunks, ep_num)
                if cross_candidates:
                    print(f"    ⚠️  {len(cross_candidates)} chunks may repeat previous episodes (text-level):")
                    for cand in cross_candidates[:5]:
                        src_ep = cand.get("source_episode", "?")
                        score = cand.get("score", 0)
                        text = cand["text_current"][:60]
                        print(f"       [{src_ep}] score={score:.2f} | {text}...")

                # Concept-level regression check
                concept_flags = _concept_regression_check(chunks, prev_all_chunks, ep_num)
                if concept_flags:
                    print(f"    🔬 {len(concept_flags)} chunks re-explain concepts from previous episodes:")
                    seen_concepts = set()
                    for flag in concept_flags[:8]:
                        concept = flag["concept"]
                        if concept not in seen_concepts:
                            seen_concepts.add(concept)
                            text = flag["text_current"][:60]
                            print(f"       '{concept}' | {text}...")
        except Exception as e:
            print(f"    ⚠️ Dedup skipped: {e}", file=sys.stderr)

        # Accumulate chunks for cross-episode comparison
        for c in chunks:
            prev_all_chunks.append({**c, "_episode": ep_num})

        # Get closing_transition from episode plan (for next episode's hook)
        prev_closing = ep.get("closing_transition", "")

        chunks_path = scripts_dir / f"ep{ep_num:02d}_chunks.json"
        chunks_path.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"    ✅ {len(chunks)} dialogue lines")

    # ─── Step 4: TTS ─────────────────────────────────────
    if not skip_tts:
        print("\n" + "=" * 50)
        print("🔊 Step 4: TTS synthesis...")
        print("=" * 50)

        audio_dir = output_dir / "audio"
        audio_dir.mkdir(exist_ok=True)

        character_voices = load_character_voices(output_dir / "characters.yaml")

        for ep in episodes:
            ep_num = ep.get("episode_number", 0)
            chunks_path = scripts_dir / f"ep{ep_num:02d}_chunks.json"
            if not chunks_path.exists():
                continue

            chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
            output_audio = audio_dir / f"ep{ep_num:02d}.mp3"

            print(f"  🔊 Synthesizing Episode {ep_num} ({len(chunks)} chunks)...")
            try:
                result = synthesize_episode(chunks, character_voices, output_audio)
                print(f"    ✅ Duration: {result['duration_seconds']}s, rendered: {result['rendered']}")
            except Exception as e:
                print(f"    ❌ TTS failed: {e}", file=sys.stderr)
    else:
        print("\n  ⏭️ TTS skipped (--skip-tts)")

    # ─── Step 5: 发布准备（转码+发送） ──────────────────────
    print("\n" + "=" * 50)
    print("📤 Step 5: 发布准备...")
    print("=" * 50)

    audio_dir = output_dir / "audio"
    for mp3_file in audio_dir.glob("*.mp3"):
        file_size_mb = mp3_file.stat().st_size / 1024 / 1024
        print(f"  📁 {mp3_file.name}: {file_size_mb:.1f} MB")

        # 如果超过30MB（飞书限制），自动压缩到64k
        if file_size_mb > 30:
            compressed_path = mp3_file.with_name(f"{mp3_file.stem}_64k.mp3")
            print(f"    ⚠️ 超过30MB限制，压缩到64k码率...")
            import subprocess
            subprocess.run([
                "ffmpeg", "-i", str(mp3_file),
                "-codec:a", "libmp3lame", "-b:a", "64k",
                str(compressed_path), "-y"
            ], capture_output=True)
            compressed_size = compressed_path.stat().st_size / 1024 / 1024
            print(f"    ✅ 压缩完成: {compressed_size:.1f} MB")

    # 生成发布模板
    publish_template = """# 播客发布模板

## 标题选项
A. [待填写]
B. [待填写]
C. [待填写]

## Shownote
[待填写]

## 时间线
00:00 开场
[待填写]

## 标签
#播客 #书籍
"""
    (output_dir / "publish_template.md").write_text(publish_template, encoding="utf-8")
    print(f"  📝 发布模板已生成: publish_template.md")

    # ─── Done ─────────────────────────────────────────────
    print("\n" + "=" * 50)
    print("🎉 Pipeline complete!")
    print(f"📁 Output: {output_dir}")
    print("=" * 50)

    # Print summary
    for f in sorted(output_dir.rglob("*")):
        if f.is_file():
            rel = f.relative_to(output_dir)
            size = f.stat().st_size
            if size > 1024 * 1024:
                print(f"  {rel} ({size / 1024 / 1024:.1f} MB)")
            elif size > 1024:
                print(f"  {rel} ({size / 1024:.1f} KB)")
            else:
                print(f"  {rel}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Book to Podcast — full pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m b2p my-book.epub
  python -m b2p my-book.pdf --output-dir ./podcast-output
  python -m b2p my-book.epub --episode 3 --skip-tts
        """,
    )
    parser.add_argument("book", help="Book file path (.epub or .pdf)")
    parser.add_argument("--output-dir", "-o", help="Output directory (default: ./output/<book-name>)")
    parser.add_argument("--episode", type=int, help="Process specific episode only")
    parser.add_argument("--skip-tts", action="store_true", help="Skip TTS synthesis (text only)")

    args = parser.parse_args()

    book_path = Path(args.book).expanduser().resolve()
    if not book_path.exists():
        print(f"Error: {book_path} not found", file=sys.stderr)
        return 1

    if args.output_dir:
        output_dir = Path(args.output_dir).expanduser().resolve()
    else:
        output_dir = Path.cwd() / "output" / book_path.stem

    try:
        run_pipeline(book_path, output_dir, args.episode, args.skip_tts)
    except Exception as e:
        print(f"\n❌ Pipeline failed: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
