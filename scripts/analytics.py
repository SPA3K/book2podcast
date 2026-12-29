#!/usr/bin/env python3
"""
小宇宙播客数据统计脚本
用于每天统计所有期播客的数据，分析话题方向
"""

import requests
import re
import json
from datetime import datetime
from pathlib import Path


def fetch_podcast_data(podcast_id: str) -> dict:
    """获取小宇宙播客数据"""
    url = f"https://www.xiaoyuzhoufm.com/podcast/{podcast_id}"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    }
    
    response = requests.get(url, headers=headers)
    html = response.text
    
    # 提取标题
    titles = re.findall(r'"title":"([^"]+)"', html)
    
    # 提取播放量
    play_counts = re.findall(r'"playCount":(\d+)', html)
    
    # 提取单集信息（标题+播放量）
    # 使用更精确的匹配
    episodes = []
    for i in range(0, min(len(titles), len(play_counts))):
        if titles[i] != "三个人一本书":  # 跳过播客名称
            episodes.append({
                "title": titles[i],
                "play_count": int(play_counts[i]) if i < len(play_counts) else 0
            })
    
    # 计算总播放量
    total_plays = sum(ep["play_count"] for ep in episodes)
    
    return {
        "podcast_id": podcast_id,
        "podcast_name": "三一个人一本书",
        "total_episodes": len(episodes),
        "total_plays": total_plays,
        "episodes": episodes,
        "fetched_at": datetime.now().isoformat()
    }


def analyze_trends(data: dict) -> dict:
    """分析话题趋势"""
    episodes = data["episodes"]
    
    # 按播放量排序
    sorted_episodes = sorted(episodes, key=lambda x: x["play_count"], reverse=True)
    
    # 找出热门话题（播放量前5）
    top_episodes = sorted_episodes[:5]
    
    # 分析关键词
    keywords = {}
    for ep in episodes:
        title = ep["title"]
        # 提取关键词
        if "反脆弱" in title:
            keywords["反脆弱"] = keywords.get("反脆弱", 0) + ep["play_count"]
        if "消费" in title:
            keywords["消费"] = keywords.get("消费", 0) + ep["play_count"]
        if "纳瓦尔" in title:
            keywords["纳瓦尔"] = keywords.get("纳瓦尔", 0) + ep["play_count"]
        if "奥德赛" in title:
            keywords["奥德赛"] = keywords.get("奥德赛", 0) + ep["play_count"]
        if "创新" in title:
            keywords["创新"] = keywords.get("创新", 0) + ep["play_count"]
    
    # 按播放量排序关键词
    sorted_keywords = sorted(keywords.items(), key=lambda x: x[1], reverse=True)
    
    return {
        "top_episodes": top_episodes,
        "keyword_trends": sorted_keywords,
        "avg_plays": data["total_plays"] / len(episodes) if episodes else 0
    }


def generate_report(data: dict, analysis: dict) -> str:
    """生成统计报告"""
    report = f"""# 小宇宙播客数据统计报告
生成时间: {data['fetched_at']}

## 概览
- 播客名称: {data['podcast_name']}
- 总单集数: {data['total_episodes']}
- 总播放量: {data['total_plays']}
- 平均播放量: {analysis['avg_plays']:.1f}

## 热门单集（播放量前5）
"""
    for i, ep in enumerate(analysis["top_episodes"], 1):
        report += f"{i}. {ep['title']}: {ep['play_count']} 次播放\n"
    
    report += "\n## 话题趋势（按播放量排序）\n"
    for keyword, plays in analysis["keyword_trends"]:
        report += f"- {keyword}: {plays} 次播放\n"
    
    report += "\n## 话题方向建议\n"
    if analysis["keyword_trends"]:
        top_keyword = analysis["keyword_trends"][0][0]
        report += f"基于数据分析，建议下一期围绕「{top_keyword}」方向选题\n"
    
    return report


def main():
    """主函数"""
    podcast_id = "6a5630e6f52cb7902dc93d03"
    
    print("=== 小宇宙播客数据统计 ===")
    print(f"播客ID: {podcast_id}")
    print(f"统计时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # 获取数据
    print("\n正在获取数据...")
    data = fetch_podcast_data(podcast_id)
    print(f"获取到 {data['total_episodes']} 个单集")
    
    # 分析趋势
    print("\n正在分析趋势...")
    analysis = analyze_trends(data)
    
    # 生成报告
    report = generate_report(data, analysis)
    
    # 保存报告
    output_dir = Path("/home/spark/workspace/book-to-podcast/analytics")
    output_dir.mkdir(exist_ok=True)
    
    report_file = output_dir / f"report_{datetime.now().strftime('%Y%m%d')}.md"
    report_file.write_text(report, encoding='utf-8')
    print(f"\n报告已保存: {report_file}")
    
    # 保存原始数据
    data_file = output_dir / f"data_{datetime.now().strftime('%Y%m%d')}.json"
    data_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"数据已保存: {data_file}")
    
    # 打印报告
    print("\n" + "=" * 60)
    print(report)
    print("=" * 60)
    
    return report


if __name__ == "__main__":
    main()
