#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""发布第二段：勾选（AI 声明 + 服务协议）→ 创建 → 终判

前置: _publish.py 已完成（/episode/create 标签里音频/标题/shownotes 就位）
模板来源: xiaoyuzhou-publish-cdp skill（france 精准勾选 + URL 轮询 + 截图 fallback）
用法: /c/Users/shiel/miniconda3/python _finish.py
"""
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
CDP = "http://127.0.0.1:9222"


def main() -> int:
    ver = json.load(urllib.request.urlopen(CDP + "/json/version", timeout=3))
    with sync_playwright() as p:
        ctx = p.chromium.connect_over_cdp(CDP, timeout=120000)
        # 找 _publish.py 留下的 create 标签（复用现场，不重传）
        page = None
        _pages = []
        for c in ctx.contexts:
            _pages.extend(c.pages)
        for pg in _pages:
            if "/episode/create" in pg.url:
                page = pg
                break
        if page is None:
            print("FAIL: 没有 /episode/create 标签（_publish.py 没跑完？）")
            return 1
        page.bring_to_front()
        page.wait_for_timeout(800)
        print("attached:", page.url)

        posts = []
        page.on("response", lambda r: posts.append(r.url) if r.request.method == "POST" else None)

        # ── 探查 checkbox：y 坐标 + 祖先文本 ──
        cbs = page.locator('input[type=checkbox]')
        n = cbs.count()
        print(f"checkboxes: {n}")
        ai_box = None
        tos_box = None
        for i in range(n):
            box = cbs.nth(i)
            try:
                info = box.evaluate("""el => {
                    const r = el.getBoundingClientRect();
                    let txt = '';
                    let p = el.closest('label');
                    if (p) txt = p.innerText || '';
                    if (!txt || txt.length > 100) {
                        let q = el.parentElement;
                        for (let k = 0; k < 3 && q; k++) {
                            const t = (q.innerText || '').trim();
                            if (t && t.length < 100) { txt = t; break; }
                            q = q.parentElement;
                        }
                    }
                    return {y: Math.round(r.top + r.height/2), txt: txt.slice(0, 60),
                            checked: el.checked};
                }""")
            except Exception:
                continue
            print(f"  cb[{i}] y={info['y']} checked={info['checked']} txt={info['txt']!r}")
            if info["y"] in range(650, 810) or "AI" in info["txt"]:
                ai_box = box
            if "阅读并同意" in info["txt"] or "协议" in info["txt"]:
                tos_box = box
        if ai_box is None or tos_box is None:
            # 几何兜底：y 区间锁 AI（650-800），协议取 y 最大
            ys = []
            for i in range(n):
                y = cbs.nth(i).evaluate("el => Math.round(el.getBoundingClientRect().top + el.getBoundingClientRect().height/2)")
                ys.append((y, i))
            if ai_box is None:
                cand = [y for y in ys if 650 <= y[0] <= 800]
                if cand:
                    ai_box = cbs.nth(cand[0][1])
            if tos_box is None and ys:
                tos_box = cbs.nth(max(ys)[1])
        if ai_box is None or tos_box is None:
            print("FAIL: 定位不到两个必勾项")
            page.screenshot(path=str(HERE / "fail_cb.png"))
            return 2

        def ensure_checked(box, name):
            state = box.is_checked()
            if state:
                print(f"{name} already checked")
                return
            # Mantine Switch：点容器
            handle = box.evaluate_handle(
                "el => el.closest('label') || el.closest('.mantine-Switch-root') || el.parentElement")
            try:
                handle.as_element().click()
            except Exception:
                box.click(force=True)
            page.wait_for_timeout(1200)
            print(f"{name} -> {box.is_checked()}")

        ensure_checked(ai_box, "AI声明")
        ensure_checked(tos_box, "服务协议")
        page.wait_for_timeout(800)
        page.screenshot(path=str(HERE / "publish_before_create.png"))

        # ── 创建 ──
        btn = page.get_by_role("button", name="创建", exact=True)
        if not btn.is_enabled():
            print("FAIL: 创建 disabled（表单无效，看截图）")
            page.screenshot(path=str(HERE / "fail_disabled.png"))
            return 3
        btn.click()
        print("clicked 创建")

        # ── URL 轮询（≥15s）+ 截图 fallback ──
        eid = None
        for _ in range(24):
            page.wait_for_timeout(2500)
            m = re.search(r"/episode/([0-9a-f]{24})", page.url)
            if m:
                eid = m.group(1)
                break
        page.screenshot(path=str(HERE / "publish_result.png"))
        if eid is None:
            # SPA 跳转假阴性：截图已留，开列表页查
            print("URL 轮询未命中 -> 列表页终判")
            pg2 = ctx.new_page()
            pg2.goto("https://podcaster.xiaoyuzhoufm.com/podcast/6a5630e6f52cb7902dc93d03/episode",
                     timeout=60000)
            pg2.wait_for_timeout(4000)
            body = pg2.inner_text("body")
            title = ""
            tf = HERE / "title.txt"
            if tf.exists():
                title = tf.read_text(encoding="utf-8").strip()
            hits = body.count(title[:12]) if title else -1
            print(f"title hits on list page: {hits}")
            m2 = re.search(r"/episode/([0-9a-f]{24})", pg2.url)
            pg2.screenshot(path=str(HERE / "list_check.png"))
            if hits == 1 or m2:
                print("SUCCESS(列表页终判)")
                return 0
            print("FAIL: 列表页也没命中 -> list_check.png")
            return 4
        print(f"SUCCESS eid={eid} -> {page.url}")
        return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
