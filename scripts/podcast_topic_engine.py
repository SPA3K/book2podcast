#!/usr/bin/env python3
"""
数据驱动的播客选题引擎 v2
读取历史数据，分析趋势，推荐下一期选题。

v2 更新 (2026-08-27):
- 书目池从"畅销心理学"换成"认知颠覆型"
- 新增 novelty_score: 书名陌生感 = 求知欲触发器
- 评分权重调整: novelty > keyword_match > difficulty

用法: python3 podcast_topic_engine.py
输出: JSON格式的选题推荐（供cron job消费）
"""

import json
import sys
from datetime import datetime
from pathlib import Path

DATA_DIR = Path.home() / "workspace" / "book-to-podcast" / "data"
TRACKING_FILE = DATA_DIR / "tracking_history.json"
TOPIC_STATE_FILE = DATA_DIR / "topic_engine_state.json"

# ═══════════════════════════════════════════════════════════════
# 选题原则（2026-08-27 用户修正）:
# ❌ 太大众的不要：《亲密关系》《原生家庭》《非暴力沟通》
#    → 听众一看书名就知道要说什么，没有求知欲
# ✅ 要"认知颠覆型"：书名本身带冲击感，听之前不知道这是什么
# ✅ 已验证爆款pattern: 反脆弱/倦怠社会/狗屁工作
#    → 共性：哲学纵深 + 反常识 + 社会痛点映射
# ═══════════════════════════════════════════════════════════════

BOOK_POOL = {
    # ── 认知颠覆: 你以为你知道，其实不知道 ──
    "cognitive_disruption": [
        {"title": "《美丽新世界》", "author": "赫胥黎", "angle": "快乐比痛苦更危险——当娱乐变成终极控制", "difficulty": "low", "trend": "hot", "novelty": 4},
        {"title": "《规训与惩罚》", "author": "福柯", "angle": "监狱、学校、工厂是同一个系统——你从来没逃出去过", "difficulty": "mid", "trend": "hot", "novelty": 5},
        {"title": "《逃避自由》", "author": "弗洛姆", "angle": "人不是渴望自由，而是恐惧自由", "difficulty": "mid", "trend": "hot", "novelty": 5},
        {"title": "《景观社会》", "author": "德波", "angle": "你不是在生活，你是在观看别人表演生活", "difficulty": "high", "trend": "hot", "novelty": 5},
        {"title": "《单向度的人》", "author": "马尔库塞", "angle": "为什么你觉得不自由但说不出哪里不自由", "difficulty": "mid", "trend": "stable", "novelty": 5},
        {"title": "《消费社会》", "author": "鲍德里亚", "angle": "你买的不是东西，是符号——消费主义的终极解剖", "difficulty": "mid", "trend": "hot", "novelty": 4},
    ],

    # ── 痛点社会学: 时代的暗面 ──
    "pain_sociology": [
        {"title": "《把自己作为方法》", "author": "项飙", "angle": "附近消失了——为什么我们关心世界却不关心邻居", "difficulty": "low", "trend": "hot", "novelty": 4},
        {"title": "《精英的傲慢》", "author": "迈克尔·桑德尔", "angle": "优绩制的谎言——成功者凭什么觉得是自己努力的", "difficulty": "low", "trend": "hot", "novelty": 4},
        {"title": "《工作、消费主义和新穷人》", "author": "鲍曼", "angle": "穷人不是没有钱的人，是'不消费'的人", "difficulty": "mid", "trend": "hot", "novelty": 5},
        {"title": "《过渡劳动》", "author": "孙萍", "angle": "外卖骑手被困在算法里——平台经济的劳动真相", "difficulty": "low", "trend": "hot", "novelty": 4},
        {"title": "《压缩现代性》", "author": "张庆燮", "angle": "韩国用30年走完别人100年的路，代价是什么", "difficulty": "mid", "trend": "hot", "novelty": 5},
    ],

    # ── 存在主义: 人到底在干嘛 ──
    "existential": [
        {"title": "《西西弗神话》", "author": "加缪", "angle": "人生就是推石头上山——但加缪说这很幸福", "difficulty": "mid", "trend": "hot", "novelty": 4},
        {"title": "《存在主义是一种人道主义》", "author": "萨特", "angle": "你不是被生出来的，你是被抛入世界的", "difficulty": "mid", "trend": "stable", "novelty": 4},
        {"title": "《人的境况》", "author": "汉娜·阿伦特", "angle": "劳动、工作、行动——三种人生，你活在哪一种", "difficulty": "high", "trend": "stable", "novelty": 5},
        {"title": "《有限与无限的游戏》", "author": "詹姆斯·卡斯", "angle": "世界上只有两种游戏：赢的和玩下去的", "difficulty": "low", "trend": "hot", "novelty": 5},
    ],

    # ── 技术与人性: AI时代的焦虑 ──
    "tech_humanity": [
        {"title": "《技术与文明》", "author": "芒福德", "angle": "不是你用技术，是技术在用你", "difficulty": "mid", "trend": "hot", "novelty": 4},
        {"title": "《人工不智能》", "author": "布鲁萨德", "angle": "AI没有你以为的那么聪明——但人类也没聪明到哪去", "difficulty": "low", "trend": "hot", "novelty": 4},
        {"title": "《监控资本主义时代》", "author": "祖博夫", "angle": "你的行为数据是原料，注意力是产品", "difficulty": "mid", "trend": "hot", "novelty": 5},
    ],

    # ── 反直觉心理: 你以为的不是你以为的 ──
    "counter_intuitive": [
        {"title": "《情绪》", "author": "莉莎·巴瑞特", "angle": "情绪不是被触发的，是被建构的——你的愤怒是大脑编出来的", "difficulty": "mid", "trend": "hot", "novelty": 4},
        {"title": "《思考，快与慢》", "author": "卡尼曼", "angle": "你99%的决定都不是你做的", "difficulty": "low", "trend": "stable", "novelty": 3},
        {"title": "《社会性动物》", "author": "阿伦森", "angle": "人不是理性动物，是合理化动物", "difficulty": "low", "trend": "stable", "novelty": 3},
        {"title": "《贪婪的多巴胺》", "author": "利伯曼", "angle": "让你快乐的不是得到，是'快要得到'", "difficulty": "low", "trend": "hot", "novelty": 4},
    ],
}


def load_tracking():
    """Load tracking history."""
    if not TRACKING_FILE.exists():
        return []
    return json.loads(TRACKING_FILE.read_text())


def analyze_episode_performance(history):
    """Analyze which episodes performed best and why."""
    if len(history) < 2:
        return None

    latest = history[-1]
    episodes = latest.get("episodes", [])

    # Sort by play count
    ranked = sorted(episodes, key=lambda x: x.get("playCount", 0), reverse=True)

    # Identify patterns in top performers
    top3 = ranked[:3]
    bottom3 = ranked[-3:]

    # Extract keywords from titles
    def extract_keywords(eps):
        keywords = []
        for ep in eps:
            title = ep.get("title", "")
            for kw in ["反脆弱", "倦怠", "躺平", "卷", "消费", "AI", "创新", "奥德赛", "置身事内", "纳瓦尔", "规训", "惩罚", "美丽新世界", "多巴胺", "监控"]:
                if kw in title:
                    keywords.append(kw)
        return keywords

    top_keywords = extract_keywords(top3)
    bottom_keywords = extract_keywords(bottom3)

    # Calculate deltas if available
    deltas = {}
    if len(history) >= 2:
        prev = history[-2]
        for ep in episodes:
            eid = ep["eid"]
            prev_ep = next((e for e in prev["episodes"] if e["eid"] == eid), None)
            if prev_ep:
                inc = ep["playCount"] - prev_ep["playCount"]
                deltas[eid] = inc

    return {
        "top3": [{"title": ep["title"][:40], "plays": ep["playCount"]} for ep in top3],
        "bottom3": [{"title": ep["title"][:40], "plays": ep["playCount"]} for ep in bottom3],
        "top_keywords": top_keywords,
        "total_plays": sum(ep["playCount"] for ep in episodes),
        "avg_plays": sum(ep["playCount"] for ep in episodes) / max(len(episodes), 1),
        "best_delta_eid": max(deltas, key=deltas.get) if deltas else None,
        "best_delta": max(deltas.values()) if deltas else 0,
    }


def score_topic(topic, analysis, existing_titles):
    """Score a topic based on historical performance data.
    
    v2 权重:
    - novelty (书名陌生感): 0-5, 每点 +6分 → 最高+30
    - keyword_match (历史爆款关键词): 每个 +12
    - trend=hot: +8
    - difficulty low: +3, high: -5
    - 已做过: -30
    """
    score = 50  # Base score

    title = topic["title"]
    angle = topic["angle"]

    # Novelty bonus: 陌生书名 = 求知欲触发器
    novelty = topic.get("novelty", 3)
    score += novelty * 6  # max +30

    # Boost if keywords match top performers
    if analysis:
        for kw in analysis.get("top_keywords", []):
            if kw in angle or kw in title:
                score += 12

        # Trend bonus
        if topic.get("trend") == "hot":
            score += 8

        # Difficulty adjustment
        if topic.get("difficulty") == "low":
            score += 3
        elif topic.get("difficulty") == "high":
            score -= 5

    # Penalty if similar title already done
    for existing in existing_titles:
        clean_title = title.replace("《", "").replace("》", "")
        if any(kw in existing for kw in clean_title[:4]):
            score -= 30

    return score


def recommend_topics(analysis, history):
    """Recommend next episode topics based on data."""
    # Get existing episode titles
    existing_titles = []
    if history:
        for ep in history[-1].get("episodes", []):
            existing_titles.append(ep.get("title", ""))

    # Score all candidates
    candidates = []
    for category, topics in BOOK_POOL.items():
        for topic in topics:
            score = score_topic(topic, analysis, existing_titles)
            candidates.append({
                **topic,
                "category": category,
                "score": score,
            })

    # Sort by score
    candidates.sort(key=lambda x: x["score"], reverse=True)

    return candidates[:5]


def main():
    history = load_tracking()
    analysis = analyze_episode_performance(history)
    recommendations = recommend_topics(analysis, history)

    # Load or create state
    state = {}
    if TOPIC_STATE_FILE.exists():
        state = json.loads(TOPIC_STATE_FILE.read_text())

    state["last_run"] = datetime.now().isoformat()
    state["analysis"] = analysis
    state["recommendations"] = recommendations

    TOPIC_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2))

    # Output for cron consumption
    output = {
        "timestamp": datetime.now().isoformat(),
        "analysis_summary": {
            "total_plays": analysis["total_plays"] if analysis else 0,
            "avg_plays": round(analysis["avg_plays"], 1) if analysis else 0,
            "top_performer": analysis["top3"][0]["title"] if analysis and analysis["top3"] else "N/A",
            "top_keywords": analysis.get("top_keywords", []) if analysis else [],
        },
        "top5_recommendations": [
            {
                "rank": i + 1,
                "book": r["title"],
                "author": r["author"],
                "angle": r["angle"],
                "score": r["score"],
                "category": r["category"],
                "trend": r.get("trend", "stable"),
                "novelty": r.get("novelty", 3),
            }
            for i, r in enumerate(recommendations)
        ],
        "hil_needed": True,
        "next_action": "请用户从以上5个选题中选择，或提出自己的想法",
    }

    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
