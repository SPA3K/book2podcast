#!/usr/bin/env python3
"""解析奥本海默篇逐字稿，生成TTS chunks"""
import re
import json
from pathlib import Path

def parse_script(script_path):
    """解析逐字稿，提取对话"""
    with open(script_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 匹配对话模式：[角色名]: 对话内容
    pattern = r'\[([^\]]+)\]:\s*(.*?)(?=\n\[|$)'
    matches = re.findall(pattern, content, re.DOTALL)
    
    chunks = []
    for speaker, text in matches:
        text = text.strip()
        if text:
            # 清理文本
            text = re.sub(r'\n+', ' ', text)
            chunks.append({
                "speaker": speaker,
                "text": text
            })
    
    return chunks

def main():
    script_path = Path('output/oppenheimer/逐字稿_奥本海默篇.md')
    output_path = Path('output/oppenheimer/chunks.json')
    
    print(f"解析逐字稿: {script_path}")
    chunks = parse_script(script_path)
    
    print(f"提取到 {len(chunks)} 条对话")
    
    # 保存chunks
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(chunks, f, ensure_ascii=False, indent=2)
    
    print(f"保存到: {output_path}")
    
    # 统计每个角色的对话数
    speaker_counts = {}
    for chunk in chunks:
        speaker = chunk['speaker']
        speaker_counts[speaker] = speaker_counts.get(speaker, 0) + 1
    
    print("\n角色统计:")
    for speaker, count in speaker_counts.items():
        print(f"  {speaker}: {count} 条")

if __name__ == '__main__':
    main()
