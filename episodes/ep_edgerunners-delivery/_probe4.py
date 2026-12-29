# -*- coding: utf-8 -*-
import time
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
    print("url:", target.url)
    for k in range(6):
        time.sleep(3)
        body = target.inner_text("body")
        print(f"[{k}] body len={len(body)}")
        if len(body) > 100:
            break
    print("BODY:", target.inner_text("body")[:700].replace("\n", " | "))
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
    try:
        target.screenshot(path="episode_page.png", timeout=10000, animations="disabled")
        print("shot ok")
    except Exception as e:
        print("shot fail:", str(e)[:80])
