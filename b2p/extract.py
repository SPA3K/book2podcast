#!/usr/bin/env python3
"""Extract plain text + chapter structure from epub/pdf.

Usage: python -m b2p.extract <input.epub|input.pdf> <output_dir>

Writes:
  <output_dir>/book.txt       - full text with @@CHAPTER@@ markers
  <output_dir>/chapters.json  - structured chapter list
  metadata JSON to stdout
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def extract_epub(path: Path) -> tuple[dict, str]:
    from ebooklib import epub, ITEM_DOCUMENT
    from bs4 import BeautifulSoup

    book = epub.read_epub(str(path))
    title = (book.get_metadata("DC", "title") or [("Unknown",)])[0][0]
    creator = (book.get_metadata("DC", "creator") or [("Unknown",)])[0][0]

    parts: list[str] = []
    for item in book.get_items_of_type(ITEM_DOCUMENT):
        soup = BeautifulSoup(item.get_content(), "html.parser")
        heading = soup.find(["h1", "h2"])
        if heading:
            parts.append(f"@@CHAPTER@@ {heading.get_text(strip=True)}")
        text = soup.get_text("\n", strip=True)
        if text:
            parts.append(text)

    full = "\n\n".join(parts)
    return {"title": title, "author": creator, "format": "epub"}, full


def extract_pdf(path: Path) -> tuple[dict, str]:
    from pypdf import PdfReader

    src = Path(path)
    reader = PdfReader(str(src))
    info = reader.metadata or {}
    title = info.get("/Title") or src.stem
    author = info.get("/Author") or "Unknown"

    pages = []
    for page in reader.pages:
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        pages.append(txt)
    full = "\n\n".join(pages)
    full = _mark_chapters(full)
    return {"title": str(title), "author": str(author), "format": "pdf"}, full

def extract_txt(path: Path) -> tuple[dict, str]:
    """Extract plain text file."""
    src = Path(path)
    text = src.read_text(encoding="utf-8")
    # Extract title from first line
    lines = text.strip().split("\n")
    title = lines[0].strip() if lines else src.stem
    # Try to find author in second line
    author = lines[1].strip() if len(lines) > 1 else "Unknown"
    if author.startswith("作者") or author.startswith("（"):
        author = author
    else:
        author = "Unknown"
    return {"title": title, "author": author, "format": "txt"}, text

# ─── Chapter detection patterns ────────────────────────────────────

# Chinese chapter patterns (with optional spaces between chars)
CHAPTER_PATTERNS = [
    # "第XX节" — used in biographies like Musk
    re.compile(r"^\s*第\s*\d+\s*节[^\n]*$", re.MULTILINE),
    # "第X章" — standard Chinese chapters
    re.compile(r"^\s*第\s*[一二三四五六七八九十百千\d]+\s*章[^\n]*$", re.MULTILINE),
    # "序章"
    re.compile(r"^\s*序章[^\n]*$", re.MULTILINE),
    # English "Chapter N"
    re.compile(r"^\s*Chapter\s+\d+[\.:]?\s*(.*)$", re.IGNORECASE | re.MULTILINE),
    # English "CHAPTER IV"
    re.compile(r"^\s*CHAPTER\s+[IVXLCM]+[\.:]?\s*(.*)$", re.MULTILINE),
]


def _mark_chapters(text: str) -> str:
    """Insert @@CHAPTER@@ markers before chapter/section headings."""
    # Try each pattern, use the one that finds the most matches
    best_pat = None
    best_count = 0
    for pat in CHAPTER_PATTERNS:
        count = len(pat.findall(text))
        if count > best_count:
            best_count = count
            best_pat = pat

    if best_pat and best_count >= 3:
        return best_pat.sub(lambda m: f"\n@@CHAPTER@@ {m.group(0).strip()}\n", text)

    # Fallback: no chapters detected, treat entire text as one chapter
    return text


def parse_chapters(text: str) -> list[dict]:
    """Split full text into structured chapter list."""
    # Mark chapters first
    text = _mark_chapters(text)
    chunks = re.split(r"@@CHAPTER@@\s*", text)
    chapters = []
    for i, chunk in enumerate(chunks):
        chunk = chunk.strip()
        if not chunk:
            continue
        # First line is the chapter title, rest is content
        lines = chunk.split("\n", 1)
        title = lines[0].strip() if lines else f"Part {i}"
        content = lines[1].strip() if len(lines) > 1 else ""
        if not content and i > 0:
            continue
        chapters.append({
            "index": len(chapters),
            "title": title,
            "content": content,
            "char_count": len(content),
        })
    return chapters


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: python -m b2p.extract <input> <output_dir>", file=sys.stderr)
        return 2

    src = Path(sys.argv[1]).expanduser().resolve()
    out_dir = Path(sys.argv[2]).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if src.suffix.lower() == ".epub":
        meta, text = extract_epub(src)
    elif src.suffix.lower() == ".pdf":
        meta, text = extract_pdf(src)
    else:
        print(f"unsupported format: {src.suffix}", file=sys.stderr)
        return 2

    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    # Write full text
    book_path = out_dir / "book.txt"
    book_path.write_text(text, encoding="utf-8")

    # Parse and write chapters
    chapters = parse_chapters(text)
    chapters_path = out_dir / "chapters.json"
    chapters_path.write_text(json.dumps(chapters, ensure_ascii=False, indent=2), encoding="utf-8")

    meta.update(
        total_chars=len(text),
        chapter_count=len(chapters),
        source_path=str(src),
    )
    print(json.dumps(meta, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
