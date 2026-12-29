# -*- coding: utf-8 -*-
"""探针：看小宇宙创建页实际状态（按钮清单/截图/登录态）"""
import urllib.request
from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
try:
    urllib.request.urlopen(CDP + "/json/version", timeout=3)
    print("CDP up")
except Exception as e:
    print("CDP down:", e)
    raise SystemExit(1)

with sync_playwright() as p:
    ctx = p.chromium.connect_over_cdp(CDP, timeout=60000)
    pages = []
    for c in ctx.contexts:
        pages.extend(c.pages)
    print("tabs:", [pg.url[:90] for pg in pages])
    target = None
    for pg in pages:
        if "xiaoyuzhoufm.com" in pg.url:
            target = pg
    if target is None:
        target = ctx.new_page()
        target.goto("https://podcaster.xiaoyuzhoufm.com/podcast/686a3921e305bbd9f067c1c6/episode",
                    timeout=60000)
        target.wait_for_timeout(4000)
    print("target url:", target.url)
    try:
        target.screenshot(path="probe_page.png", full_page=False, timeout=8000, animations="disabled")
        print("shot ok")
    except Exception as e:
        print("shot fail (tolerated):", str(e)[:100])
    btns = target.locator("button, [role=button], a")
    n = btns.count()
    print("clickable count:", n)
    names = []
    for i in range(min(n, 50)):
        try:
            t = btns.nth(i).inner_text(timeout=1000).strip().replace("\n", " ")[:30]
            if t:
                names.append(t)
        except Exception:
            pass
    print("names:", names)
    body = target.inner_text("body")[:500]
    print("BODY:", body.replace("\n", " | "))
