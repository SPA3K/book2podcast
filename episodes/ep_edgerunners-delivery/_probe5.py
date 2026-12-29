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
    target.goto("https://podcaster.xiaoyuzhoufm.com/podcast/6a5630e6f52cb7902dc93d03", timeout=60000)
    target.wait_for_timeout(4000)
    print("url:", target.url, "body:", len(target.inner_text("body")))
    # 点内容管理
    target.get_by_text("内容管理", exact=True).first.click()
    target.wait_for_timeout(4000)
    print("after 内容管理 url:", target.url)
    body = target.inner_text("body")
    print("BODY:", body[:600].replace("\n", " | "))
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
