# -*- coding: utf-8 -*-
"""QuantDesk 版本演进图（总分总：主干+侧分支合回）→ git_branches.html
主干=总；每个版本一个侧分支节点(分)，弧线离开主干再合回；侧节点标版本号+批次名。"""
import subprocess, html

def git(*a):
    return subprocess.run(['git'] + list(a), capture_output=True, text=True,
                          encoding='utf-8', errors='replace').stdout

log = git('log', '--oneline', '--reverse', 'main')
nodes = [l.split(' ', 1) for l in log.strip().splitlines()]
def parents(h):
    return git('log', '-1', '--pretty=%P', h).split()
merges = [(h, m) for h, m in nodes if len(parents(h)) >= 2]

ver = [2, 2, 0]
labels = []
for h, m in merges:
    title = m.replace('merge: ', '').replace('merge ', '')
    if 'v2.3' in title or 'strategy-v23' in title:
        ver = [2, 3, 0]
    else:
        ver[2] += 1
    labels.append((h, title, f'v{ver[0]}.{ver[1]}.{ver[2]}'))

N = len(labels)
dx = 150
W = 120 + N * dx
trunk_y = 250
feat_y = 90
svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="360" '
       f'viewBox="0 0 {W} 360" font-family="Microsoft YaHei,system-ui">',
       f'<rect width="{W}" height="360" fill="#0d1117"/>',
       f'<text x="24" y="40" fill="#e6edf3" font-size="20" font-weight="700">QuantDesk 版本演进（总分总）</text>',
       f'<text x="24" y="64" fill="#8b949e" font-size="12">主干=主线；上方方块=侧分支(分)，弧线离开主干再合回(总)；方块标版本号</text>',
       '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
       '<path d="M0,0 L8,4 L0,8 z" fill="#3fb950"/></marker></defs>']

# 初始节点 + 主干
x_prev = 60
svg.append(f'<circle cx="{x_prev}" cy="{trunk_y}" r="12" fill="#8b949e"/>')
svg.append(f'<text x="{x_prev}" y="{trunk_y+30}" fill="#8b949e" font-size="10" text-anchor="middle">v2.2.0 初始</text>')

for i, (h, title, v) in enumerate(labels):
    x = 60 + (i + 1) * dx
    fx = (x_prev + x) // 2
    cur = (i == N - 1)
    col = '#3fb950' if cur else '#58a6ff'
    # 侧分支弧线：主干→侧节点→主干
    svg.append(f'<path d="M {x_prev} {trunk_y} C {x_prev} {feat_y}, {fx} {feat_y}, {fx} {feat_y}" '
               f'fill="none" stroke="{col}" stroke-width="2" opacity="0.8"/>')
    svg.append(f'<path d="M {fx} {feat_y} C {x} {feat_y}, {x} {trunk_y-40}, {x} {trunk_y-14}" '
               f'fill="none" stroke="{col}" stroke-width="2" opacity="0.8" marker-end="url(#a)"/>')
    # 侧分支节点
    svg.append(f'<rect x="{fx-52}" y="{feat_y-24}" width="104" height="48" rx="10" '
               f'fill="#161b22" stroke="{col}" stroke-width="2"/>')
    svg.append(f'<text x="{fx}" y="{feat_y-4}" fill="{col}" font-size="12" font-weight="700" text-anchor="middle">{v}</text>')
    svg.append(f'<text x="{fx}" y="{feat_y+12}" fill="#8b949e" font-size="9" text-anchor="middle">{html.escape(title[:12])}</text>')
    # 主干段
    svg.append(f'<line x1="{x_prev}" y1="{trunk_y}" x2="{x}" y2="{trunk_y}" stroke="#3fb950" stroke-width="3"/>')
    svg.append(f'<circle cx="{x}" cy="{trunk_y}" r="10" fill="{col}"/>')
    x_prev = x

svg.append('</svg>')
body = '\n'.join(svg)
doc = ('<!doctype html><html><head><meta charset="utf-8"><title>QuantDesk 版本图</title>'
       '<style>body{margin:0;background:#0d1117;overflow-x:auto}svg{display:block}</style>'
       '</head><body>' + body + '</body></html>')
open('git_branches.html', 'w', encoding='utf-8').write(doc)
print('ok, N=', N)