# b2p — Book to Podcast 📖→🎙️

把一本书变成系列播客节目。像短剧导演一样：先设计人设、规划话题，再系统性生成内容。

## 架构

```
📖 书籍 (.epub/.pdf)
    │
    ▼
┌─────────────────┐
│  📖 extract     │  提取章节结构
└────────┬────────┘
         ▼
┌─────────────────┐
│  🎬 director    │  人设卡片 + 剧集规划
│  · 角色性格/声线 │  ← mimo voicedesign
│  · 每集话题/分镜 │
│  · 情绪曲线     │
└────────┬────────┘
         ▼
┌─────────────────┐
│  📝 scriptgen   │  基于人设生成对话脚本
│  · 角色一致性    │  ← LLM驱动
│  · 内容准确性    │
│  · 自然对话感    │
└────────┬────────┘
         ▼
┌─────────────────┐
│  🔊 tts         │  mimo TTS多角色语音合成
│  · 音色设计      │  ← mimo-v2.5-tts-voicedesign
│  · 风格标签控制  │
│  · 音频拼接      │
└─────────────────┘
```

## 快速开始

```bash
# 安装依赖
pip install -r requirements.txt

# 配置API
cp .env.example .env
# 编辑 .env 填入你的 mimo API key

# 一键生成
python -m b2p your-book.epub

# 只生成第3集
python -m b2p your-book.epub --episode 3

# 跳过TTS（只生成文本）
python -m b2p your-book.epub --skip-tts
```

## 输出结构

```
output/your-book/
├── meta.json            # 书籍元信息
├── book.txt             # 提取的全文
├── chapters.json        # 章节结构
├── characters.yaml      # 角色卡片（人设、声线、口头禅）
├── series_plan.yaml     # 剧集规划（话题、情绪曲线、分镜）
├── scripts/
│   ├── ep01_script.md   # 对话脚本
│   ├── ep01_chunks.json # 结构化对话
│   └── ...
└── audio/
    ├── ep01.mp3         # 最终音频
    └── ...
```

## 核心设计

### 角色一致性

每个角色有完整的「人设卡片」，包括：
- **性格/说话风格**：LLM生成脚本时严格遵循
- **口头禅/立场**：跨集保持一致
- **mimo音色描述**：TTS生成时保持声音一致
- **风格标签**：控制语速、情绪、语气

### 内容统一性

- **series_plan.yaml** 贯穿全系列：话题线索、角色弧线、情绪节奏
- **cross_episode_threads**：集与集之间的承接线索
- **开场hook** 和 **结尾设计**：每集有独立的起承转合

## 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `LLM_API_KEY` | LLM API密钥 | - |
| `LLM_BASE_URL` | LLM API地址 | `https://api.mimo.xiaomi.com/v1` |
| `LLM_MODEL` | LLM模型名 | `mimo-v2.5` |
| `MIMO_API_KEY` | TTS API密钥 | 同LLM_API_KEY |
