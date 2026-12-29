#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""发布第一段：喂音频 + 标题 + shownotes（然后停下等人工 vision 核验）

模板来源: xiaoyuzhou-publish-cdp skill（anthropic-ipo-bubble / france 实战流程）
用法: /c/Users/shiel/miniconda3/python _publish.py
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
PID = "6a5630e6f52cb7902dc93d03"  # 2026-12-14 实测：旧686a会重定向到列表页
AUDIO = HERE / "output_pub.mp3"          # 压缩版（<50MB 才能 set_input_files）
TITLE = Path(HERE / "title.txt").read_text(encoding="utf-8").strip() if (HERE / "title.txt").exists() else ""
SHOWNOTES = HERE / "shownotes.txt"
CDP = "http://127.0.0.1:9222"


def ensure_chrome():
    try:
        urllib.request.urlopen(CDP + "/json/version", timeout=3)
        return
    except Exception:
        pass
    import subprocess
    subprocess.Popen([
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "--remote-debugging-port=9222", r"--user-data-dir=E:\chromelink",
        "--remote-allow-origins=*", "--no-first-run",
    ])
    for _ in range(30):
        time.sleep(1)
        try:
            urllib.request.urlopen(CDP + "/json/version", timeout=3)
            return
        except Exception:
            continue
    raise RuntimeError("Chrome CDP 起不来")


def clean_browser_ui():
    """browser_ui 残留会卡死 connect_over_cdp（skill 记载），紧贴连接前清理"""
    try:
        import websocket
        ver = json.load(urllib.request.urlopen(CDP + "/json/version", timeout=3))
        ws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=10)
        lst = json.load(urllib.request.urlopen(CDP + "/json/list", timeout=5))
        i = 10
        n = 0
        for t in lst:
            if t.get("type") == "browser_ui":
                ws.send(json.dumps({"id": i, "method": "Target.closeTarget",
                                    "params": {"targetId": t["id"]}}))
                ws.recv()
                i += 1
                n += 1
        ws.close()
        print(f"cleaned {n} browser_ui targets")
    except Exception as e:
        print(f"browser_ui clean skipped: {e}")


def main() -> int:
    if not TITLE:
        print("FAIL: title.txt 不存在")
        return 1
    if not AUDIO.exists():
        print(f"FAIL: {AUDIO} 不存在")
        return 1
    print(f"audio={AUDIO.name} {AUDIO.stat().st_size/1e6:.1f}MB title={TITLE}")

    ensure_chrome()
    clean_browser_ui()

    with sync_playwright() as p:
        ctx = p.chromium.connect_over_cdp(CDP, timeout=120000)
        # 复用已有小宇宙标签（新标签在 CDP 下偶发空白页）
        page = None
        for c in ctx.contexts:
            for pg in c.pages:
                if "xiaoyuzhoufm.com" in pg.url:
                    page = pg
                    break
        if page is None:
            page = ctx.new_page()
        # 2026-12-14 实测：直接 goto /episode 是空白 SPA，必须走应用内导航
        page.goto(f"https://podcaster.xiaoyuzhoufm.com/podcast/{PID}", timeout=60000)
        # 等 SPA 就绪（body 有内容）
        ready = False
        for _ in range(15):
            page.wait_for_timeout(2000)
            if len(page.inner_text("body")) > 200:
                ready = True
                break
        print(f"dashboard ready={ready} url={page.url}")
        if not ready:
            page.screenshot(path=str(HERE / "fail_nav.png"), timeout=15000)
            print("FAIL_NAV -> fail_nav.png")
            return 3
        # 关公告弹窗（可能多次）
        for _ in range(5):
            btn = page.get_by_role("button", name="我知道了")
            if btn.count() and btn.first.is_visible():
                btn.first.click()
                page.wait_for_timeout(500)
            else:
                break
        # 应用内导航：内容管理 → 创建单集
        page.get_by_text("内容管理", exact=True).first.click()
        page.wait_for_timeout(4000)
        print("nav url:", page.url)
        page.get_by_role("button", name="创建单集").first.click()
        page.wait_for_timeout(2500)
        print("step1 create page:", page.url)

        # ── 音频 ──
        page.get_by_text("点击上传播客").first.click()
        page.wait_for_timeout(800)
        try:
            page.set_input_files('input[type=file][accept*="audio"]', str(AUDIO),
                                 timeout=30000)
        except Exception as e:
            print(f"set_input_files raised (tolerated): {e}")
        # 轮询「音频 · mm:ss」
        ok = False
        for _ in range(120):
            page.wait_for_timeout(2500)
            body = page.inner_text("body")
            if re.search(r"音频\s*·\s*\d{1,2}:\d{2}", body) and "上传中" not in body:
                ok = True
                break
        print("step2 audio:", "OK" if ok else "TIMEOUT")
        if not ok:
            page.screenshot(path=str(HERE / "fail_audio.png"))
            print("FAIL_AUDIO -> fail_audio.png，写续传脚本，别重跑")
            return 2
        # 收起上传面板
        try:
            page.get_by_text("收起").first.click()
            page.wait_for_timeout(500)
        except Exception:
            pass

        # ── 标题 ──
        page.fill('input[name=title]', TITLE)
        page.wait_for_timeout(500)
        print("step3 title filled")

        # ── shownotes（逐行 insert_text + Enter）──
        lines = SHOWNOTES.read_text(encoding="utf-8").rstrip("\n").split("\n")
        editor = page.locator(".tiptap, [contenteditable=true]").first
        editor.click()
        page.wait_for_timeout(300)
        for i, line in enumerate(lines):
            if line.strip():
                page.keyboard.insert_text(line)
            if i < len(lines) - 1:
                page.keyboard.press("Enter")
        page.wait_for_timeout(800)
        print(f"step4 shownotes {len(lines)} lines inserted")

        page.screenshot(path=str(HERE / "publish_stage1.png"))
        print("STAGE1 DONE -> publish_stage1.png；下一步跑 _finish.py")
        # 不关 page，留给 _finish.py 复用
    return 0


if __name__ == "__main__":
    sys.exit(main())
