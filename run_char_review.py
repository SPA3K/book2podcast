"""Step 4.5 人设审核 runner — anthropic-ipo-bubble"""
import json, sys, yaml
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

from b2p.character_review import CharacterReviewer

ep = ROOT / 'episodes' / 'anthropic-ipo-bubble'
chunks = json.loads((ep / 'chunks.json').read_text(encoding='utf-8'))
characters = yaml.safe_load((ep / 'characters.yaml').read_text(encoding='utf-8'))

# 用 universe.yaml 的 personality/speaking_style 丰富人设
uni = yaml.safe_load((ROOT / 'characters' / 'universe.yaml').read_text(encoding='utf-8'))
for key, h in characters.get('hosts', {}).items():
    vid = h.get('voice_id')
    u = uni.get('characters', {}).get(vid, {})
    h.setdefault('personality', u.get('personality', ''))
    h.setdefault('speaking_style', u.get('speaking_style', ''))
    # 剥离多行 yaml 块的格式
    for f in ('personality', 'speaking_style'):
        if isinstance(h.get(f), str):
            h[f] = ' '.join(h[f].split())

reviewer = CharacterReviewer(chunks, characters)
reviewed, results = reviewer.run()

print(f'审核角色数: {len(results)}')
must = should = optional = 0
for r in results:
    print(f"\n=== {r.character_name} ({r.character_role}) — 审核 {r.total_lines_reviewed} 句 ===")
    if not r.feedbacks:
        print('  无修改建议')
    for fb in r.feedbacks:
        print(f'  [{fb.severity}] chunk#{fb.chunk_idx}: {fb.reason}')
        print(f'    原: {fb.original_text[:60]}...')
        print(f'    改: {fb.suggested_text[:60]}...')
        if fb.severity == 'must_fix':
            must += 1
        elif fb.severity == 'should_fix':
            should += 1
        else:
            optional += 1

print(f'\n汇总: must_fix={must} should_fix={should} optional={optional}')
(ep / 'character_review_result.json').write_text(
    json.dumps([{'character': r.character_name,
                 'feedbacks': [vars(fb) for fb in r.feedbacks]} for r in results],
               ensure_ascii=False, indent=2, default=str), encoding='utf-8')
print(f'已保存 {ep / "character_review_result.json"}')
