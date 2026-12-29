# -*- coding: utf-8 -*-
"""探针3：/podcast/{真实id}/episode 直达"""
from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
with sync_playwright() as p:
    ctx = p.chromium.connect_over_cdp(CDP, timeout=60000)
    pages = []
    for c in ctx.contexts:
        pages.extend(c.pages)
    target = None
    for pg in pages:
        if "xiaoyuzhoufm.com" in pg.url:
            target = pg
    assert target, "no tab"
    target.goto("https://podcaster.xiaoyuzhoufm.com/podcast/6a5630e6f52cb7902dc93d03/episode", timeout=60000)
    target.wait_for_timeout(4000)
    print("url:", target.url)
    btns = target.locator("button, [role=button], a")
    n = btns.count()
    names = []
    for i in range(min(n, 70)):
        try:
            t = btns.nth(i).inner_text(timeout=800).strip().replace("\n", " ")[:30]
            if t:
                names.append(t)
        except Exception:
            pass
    print("clickable:", names)
    print("BODY:", target.inner_text("body")[:500].replace("\n", " | "))
