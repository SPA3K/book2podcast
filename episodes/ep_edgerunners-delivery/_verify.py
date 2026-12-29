# -*- coding: utf-8 -*-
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
    target.goto("https://podcaster.xiaoyuzhoufm.com/podcast/6a5630e6f52cb7902dc93d03/episode?keyword=&tab=all", timeout=60000)
    target.wait_for_timeout(5000)
    body = target.inner_text("body")
    i = body.find("单集列表")
    print("LIST SNIPPET:", body[i:i+300].replace("\n", " | "))
