# -*- coding: utf-8 -*-
"""探针2：点进节目 → 找创建单集按钮"""
import urllib.request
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
    assert target, "no xiaoyuzhou tab"
    print("start url:", target.url)

    # 若不在节目内，点卡片
    if "/podcast/686a" not in target.url:
        card = target.get_by_text("三个人一本书", exact=False).first
        card.click()
        target.wait_for_timeout(3500)
    print("after click url:", target.url)

    # 按钮清单
    btns = target.locator("button, [role=button], a")
    n = btns.count()
    names = []
    for i in range(min(n, 60)):
        try:
            t = btns.nth(i).inner_text(timeout=800).strip().replace("\n", " ")[:30]
            if t:
                names.append(t)
        except Exception:
            pass
    print("clickable:", names)

    body = target.inner_text("body")[:800]
    print("BODY:", body.replace("\n", " | "))
