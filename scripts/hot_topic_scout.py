#!/usr/bin/env python3
"""
热门话题舆论侦察 — 从知乎热榜筛选播客选题

数据源: 知乎热榜 API (无需认证)
过滤标准: 痛点社会学 (上瘾/讨好/内卷/躺平/消费主义/技术焦虑/制度荒诞)
输出: JSON格式的热门话题选题卡片 (供cron job消费)

用法: python3 hot_topic_scout.py
"""

import json
import sys
import urllib.request
import urllib.error
from datetime import datetime

# ═══════════════════════════════════════════════════════════════
# 痛点关键词 — 命中任意一个就算"有播客潜力"
# ═══════════════════════════════════════════════════════════════
PAIN_KEYWORDS = [
    # 核心痛点
    "内卷", "躺平", "焦虑", "抑郁", "上瘾", "消费", "加班", "996",
    "考研", "考公", "裁员", "失业", "房贷", "租房", "彩礼", "婚姻",
    "育儿", "鸡娃", "教育", "原生家庭", "催婚", "相亲",
    # 技术焦虑
    "AI", "人工智能", "ChatGPT", "机器人", "替代", "失业", "算法",
    "大数据", "隐私", "监控", "短视频", "刷手机", "社媒",
    # 社会结构性问题
    "阶层", "贫富", "公平", "特权", "歧视", "女性", "男性",
    "打工人", "外卖", "骑手", "平台", "资本", "剥削",
    # 存在主义/精神困境
    "意义", "虚无", "孤独", "社交", "人设", "讨好", "自卑",
    "自由", "选择", "迷茫", "三十岁", "中年", "退休",
    # 制度性荒诞
    "形式主义", "官僚", "政策", "荒诞", "讽刺", "魔幻",
]

# ═══════════════════════════════════════════════════════════════
# 书籍/框架映射 — 热点话题可以接入哪些思想框架
# ═══════════════════════════════════════════════════════════════
TOPIC_BOOK_MAP = {
    "内卷": [("《单向度的人》", "马尔库塞"), ("《倦怠社会》", "韩炳哲"), ("《毫无意义的工作》", "格雷伯")],
    "躺平": [("《倦怠社会》", "韩炳哲"), ("《逃避自由》", "弗洛姆"), ("《西西弗神话》", "加缪")],
    "消费": [("《消费社会》", "鲍德里亚"), ("《工作、消费主义和新穷人》", "鲍曼"), ("《美丽新世界》", "赫胥黎")],
    "上瘾": [("《美丽新世界》", "赫胥黎"), ("《贪婪的多巴胺》", "利伯曼"), ("《监控资本主义时代》", "祖博夫")],
    "AI": [("《技术与文明》", "芒福德"), ("《人工不智能》", "布鲁萨德"), ("《生命3.0》", "泰格马克")],
    "算法": [("《监控资本主义时代》", "祖博夫"), ("《技术与文明》", "芒福德")],
    "焦虑": [("《情绪》", "巴瑞特"), ("《思考，快与慢》", "卡尼曼"), ("《逃避自由》", "弗洛姆")],
    "抑郁": [("《情绪》", "巴瑞特"), ("《倦怠社会》", "韩炳哲")],
    "阶层": [("《精英的傲慢》", "桑德尔"), ("《压缩现代性》", "张庆燮")],
    "公平": [("《精英的傲慢》", "桑德尔"), ("《规训与惩罚》", "福柯")],
    "女性": [("《82年生的金智英》", "赵南柱"), ("《第二性》", "波伏娃")],
    "孤独": [("《把自己作为方法》", "项飙"), ("《逃避自由》", "弗洛姆")],
    "育儿": [("《童年的消逝》", "波兹曼"), ("《规训与惩罚》", "福柯")],
    "教育": [("《规训与惩罚》", "福柯"), ("《童年的消逝》", "波兹曼")],
    "加班": [("《毫无意义的工作》", "格雷伯"), ("《倦怠社会》", "韩炳哲")],
    "裁员": [("《工作、消费主义和新穷人》", "鲍曼"), ("《毫无意义的工作》", "格雷伯")],
    "短视频": [("《美丽新世界》", "赫胥黎"), ("《娱乐至死》", "波兹曼"), ("《贪婪的多巴胺》", "利伯曼")],
    "隐私": [("《监控资本主义时代》", "祖博夫"), ("《规训与惩罚》", "福柯")],
    "自由": [("《逃避自由》", "弗洛姆"), ("《有限与无限的游戏》", "卡斯")],
    "意义": [("《西西弗神话》", "加缪"), ("《存在主义是一种人道主义》", "萨特")],
    "外卖": [("《过渡劳动》", "孙萍"), ("《工作、消费主义和新穷人》", "鲍曼")],
    "平台": [("《过渡劳动》", "孙萍"), ("《监控资本主义时代》", "祖博夫")],
    "资本": [("《消费社会》", "鲍德里亚"), ("《景观社会》", "德波")],
}


def fetch_zhihu_hot(limit=50):
    """Fetch Zhihu hot list."""
    url = f"https://api.zhihu.com/topstory/hot-lists/total?limit={limit}"
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, Exception) as e:
        print(f"ERROR: Failed to fetch Zhihu hot list: {e}", file=sys.stderr)
        return None


def filter_podcast_topics(items):
    """Filter hot topics by podcast potential."""
    results = []
    
    for item in items:
        target = item.get("target", {})
        title = target.get("title", "")
        excerpt = target.get("excerpt", "")
        heat = item.get("detail_text", "")
        
        # Check keyword matches
        matched_keywords = []
        for kw in PAIN_KEYWORDS:
            if kw in title or kw in excerpt:
                matched_keywords.append(kw)
        
        if not matched_keywords:
            continue
        
        # Map to books
        related_books = []
        seen = set()
        for kw in matched_keywords[:3]:  # Top 3 keywords
            for book_title, author in TOPIC_BOOK_MAP.get(kw, []):
                if book_title not in seen:
                    seen.add(book_title)
                    related_books.append({"title": book_title, "author": author})
        
        # Score: more keyword matches = higher relevance
        pain_score = len(matched_keywords) * 20
        
        results.append({
            "title": title,
            "excerpt": excerpt[:150] if excerpt else "",
            "heat": heat,
            "matched_keywords": matched_keywords[:5],
            "pain_score": pain_score,
            "related_books": related_books[:3],
        })
    
    # Sort by pain_score
    results.sort(key=lambda x: x["pain_score"], reverse=True)
    return results


def main():
    # Step 1: Fetch hot list
    data = fetch_zhihu_hot(50)
    
    if not data:
        output = {
            "timestamp": datetime.now().isoformat(),
            "status": "error",
            "message": "知乎热榜抓取失败",
            "hot_topics": [],
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return
    
    items = data.get("data", [])
    
    # Step 2: Filter by podcast potential
    topics = filter_podcast_topics(items)
    
    # Step 3: Output
    output = {
        "timestamp": datetime.now().isoformat(),
        "status": "ok",
        "total_fetched": len(items),
        "podcast_potential": len(topics),
        "hot_topics": topics[:8],  # Top 8
    }
    
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
