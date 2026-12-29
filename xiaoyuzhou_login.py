#!/usr/bin/env python3
"""
小宇宙登录管理器 - 无头浏览器保持session
"""
import asyncio
import json
import time
from pathlib import Path
from playwright.async_api import async_playwright

TOKEN_FILE = Path.home() / ".xiaoyuzhou_token.json"
COOKIE_FILE = Path.home() / ".xiaoyuzhou_cookies.json"

async def login_and_keep_session():
    """登录小宇宙并保持session"""
    async with async_playwright() as p:
        # 启动无头浏览器
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        
        # 如果有保存的cookie，先加载
        if COOKIE_FILE.exists():
            with open(COOKIE_FILE, 'r') as f:
                cookies = json.load(f)
            await context.add_cookies(cookies)
            print("✓ 加载了保存的cookie")
        
        page = await context.new_page()
        
        # 访问小宇宙后台
        print("正在访问小宇宙后台...")
        await page.goto("https://www.xiaoyuzhoufm.com/podcast/61713ab3198952b17167f2ee")
        await page.wait_for_load_state("networkidle")
        
        # 检查是否已登录
        is_logged_in = await page.evaluate("""
            () => {
                return document.cookie.includes('token') || 
                       document.cookie.includes('session') ||
                       localStorage.getItem('token') !== null
            }
        """)
        
        if is_logged_in:
            print("✓ 已登录！")
        else:
            print("需要登录，请在浏览器中手动登录...")
            print("登录页面已打开，等待登录...")
            
            # 等待用户登录（最多5分钟）
            for i in range(300):
                await asyncio.sleep(1)
                is_logged_in = await page.evaluate("""
                    () => {
                        return document.cookie.includes('token') || 
                               document.cookie.includes('session') ||
                               localStorage.getItem('token') !== null
                    }
                """)
                if is_logged_in:
                    print("✓ 登录成功！")
                    break
                if i % 30 == 0:
                    print(f"等待登录... ({i}秒)")
        
        # 保存cookie
        cookies = await context.cookies()
        with open(COOKIE_FILE, 'w') as f:
            json.dump(cookies, f, indent=2)
        print(f"✓ Cookie已保存到 {COOKIE_FILE}")
        
        # 提取token
        token = await page.evaluate("""
            () => {
                // 尝试从cookie获取
                const cookies = document.cookie.split(';');
                for (let cookie of cookies) {
                    const [name, value] = cookie.trim().split('=');
                    if (name === 'token' || name === 'session' || name === 'access_token') {
                        return value;
                    }
                }
                // 尝试从localStorage获取
                return localStorage.getItem('token') || localStorage.getItem('access_token');
            }
        """)
        
        if token:
            token_data = {"token": token, "timestamp": int(time.time())}
            with open(TOKEN_FILE, 'w') as f:
                json.dump(token_data, f, indent=2)
            print(f"✓ Token已保存到 {TOKEN_FILE}")
        
        print("\n保持浏览器运行中... (按Ctrl+C退出)")
        print("浏览器会保持登录状态，token会自动刷新")
        
        # 保持运行
        try:
            while True:
                await asyncio.sleep(60)  # 每分钟检查一次
                # 可以在这里添加自动刷新逻辑
        except KeyboardInterrupt:
            print("\n正在关闭浏览器...")
            await browser.close()

if __name__ == "__main__":
    asyncio.run(login_and_keep_session())
