# -*- coding: utf-8 -*-
"""生成 QuantDesk 版本演进图（线性版本号时间线）→ git_branches.html
每个节点=一次合并，标版本号(v2.2.x/v2.3.x)+批次名；线性连线=先后顺序。"""
import subprocess, html

def git(*a):
    return subprocess.run(['git'] + list(a), capture_output=True, text=True,
                          encoding='utf-8', errors='replace').stdout

log = git('log', '--oneline', '--reverse', 'main')
commits = [l.split(' ', 1) for l in log.strip().splitlines()]
nodes = [(h, m) for h, m in commits]
msg_of = dict(nodes)

def parents(h):
    return git('log', '-1', '--pretty=%P', h).split()

# 主线 merge 链（按时间正序）
merges = []
for h, m in nodes:
    if len(parents(h)) >= 2:
        merges.append((h, m))

# 版本号：初始=v2.2.0，之后每次合并 +1 patch；到 strategy-v23 升 minor
ver = [2, 2, 0]
labels = []
for i, (h, m) in enumerate(merges):
    title = m.replace('merge: ', '').replace('merge ', '')
    # strategy-v23 是 minor 升级
    if 'v2.3' in title or 'strategy-v23' in title:
        ver = [2, 3, 0]
    else:
        ver[2] += 1
    labels.append((h, title, f'v{ver[0]}.{ver[1]}.{ver[2]}'))

W = 120 + len(labels) * 118
H = 300
svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
       f'viewBox="0 0 {W} {H}" font-family="Microsoft YaHei,system-ui">',
       f'<rect width="{W}" height="{H}" fill="#0d1117"/>',
       f'<text x="24" y="40" fill="#e6edf3" font-size="20" font-weight="700">QuantDesk 版本演进</text>',
       f'<text x="24" y="64" fill="#8b949e" font-size="12">每个方块=一个版本（一次合并）；箭头=先后顺序；绿色=当前主线</text>']

y = 170
x = 60
# 初始节点
svg.append(f'<rect x="{x-40}" y="{y-24}" width="80" height="48" rx="10" fill="#161b22" stroke="#8b949e" stroke-width="2"/>')
svg.append(f'<text x="{x}" y="{y-2}" fill="#8b949e" font-size="12" text-anchor="middle">v2.2.0</text>')
svg.append(f'<text x="{x}" y="{y+14}" fill="#8b949e" font-size="10" text-anchor="middle">初始导入</text>')
prev_x = x + 40

for i, (h, title, v) in enumerate(labels):
    x = 60 + (i + 1) * 118
    cur = (i == len(labels) - 1)
    col = '#3fb950' if cur else '#58a6ff'
    svg.append(f'<line x1="{prev_x}" y1="{y}" x2="{x-44}" y2="{y}" stroke="{col}" stroke-width="3" marker-end="url(#a)"/>')
    svg.append(f'<rect x="{x-44}" y="{y-26}" width="88" height="52" rx="10" fill="#161b22" stroke="{col}" stroke-width="2"/>')
    svg.append(f'<text x="{x}" y="{y-4}" fill="{col}" font-size="12" font-weight="700" text-anchor="middle">{v}</text>')
    svg.append(f'<text x="{x}" y="{y+12}" fill="#8b949e" font-size="9" text-anchor="middle">{html.escape(title[:10])}</text>')
    prev_x = x + 44

svg.append('<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
           '<path d="M0,0 L8,4 L0,8 z" fill="#58a6ff"/></marker></defs>')
svg.append('</svg>')
body = '\n'.join(svg)
doc = ('<!doctype html><html><head><meta charset="utf-8"><title>QuantDesk 版本图</title>'
       '<style>body{margin:0;background:#0d1117;overflow-x:auto}svg{display:block}</style>'
       '</head><body>' + body + '</body></html>')
open('git_branches.html', 'w', encoding='utf-8').write(doc)
print('versions:', [v for _, _, v in labels])