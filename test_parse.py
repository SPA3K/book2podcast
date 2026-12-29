import re, json, sys

FAREWELL_MARKERS = ['下期见', '再见', '下次见', '拜拜']

def parse_script(script):
    chunks = []
    lines = script.strip().split('\n')
    seen_farewell = False
    for line in lines:
        line = line.strip()
        if not line:
            continue
        m = re.match(r'\[([^\]]+)\]:\s*(.*)', line)
        if not m:
            m = re.match(r'\*\*([^*]+)\*\*[：:]\s*(.*)', line)
        if not m:
            m = re.match(r'\*\*([^*:]+)[：:]\*\*\s*(.*)', line)
        if m:
            speaker = m.group(1).strip()
            text = m.group(2).strip()
            if text and not seen_farewell:
                chunks.append({'speaker': speaker, 'text': text})
            if text and any(k in text for k in FAREWELL_MARKERS):
                seen_farewell = True
    return chunks

s = open(sys.argv[1], encoding='utf-8').read()
c = parse_script(s)
print('parsed chunks:', len(c))
print('parsed chars:', sum(len(x['text']) for x in c))
print('speakers:', sorted(set(x['speaker'] for x in c)))
