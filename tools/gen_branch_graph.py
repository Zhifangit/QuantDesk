# -*- coding: utf-8 -*-
"""生成 QuantDesk git 分支连线图（ComfyUI 风格节点图）→ git_branches.html"""
import subprocess, html

def git(*a):
    return subprocess.run(['git'] + list(a), capture_output=True, text=True,
                          encoding='utf-8', errors='replace').stdout

# 取主线顺序：从 initial 到 HEAD 的 merge 链
log = git('log', '--oneline', '--reverse', 'main')
commits = [l.split(' ', 1) for l in log.strip().splitlines()]
# commits: [hash, msg] 顺序=时间正序
nodes = []
for h, m in commits:
    nodes.append((h, m))

# 识别 merge 节点（有第二个父）与 feature 节点
def parents(h):
    out = git('log', '-1', '--pretty=%P', h).split()
    return out

trunk = []      # (merge_hash, msg, feature_hash, feature_msg)
feat_only = []
for h, m in nodes:
    p = parents(h)
    if len(p) >= 2:
        # merge：第二父是 feature 顶点
        fh = p[1]
        fm = dict((x, y) for x, y in nodes).get(fh, '')
        trunk.append((h, m, fh, fm))
    else:
        feat_only.append((h, m))

# 布局
W, H = 1500, 620
trunk_y = 400
feat_y = 150
x0, dx = 90, 108
svg = []
svg.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}" font-family="Microsoft YaHei,system-ui">')
svg.append(f'<rect width="{W}" height="{H}" fill="#0d1117"/>')
svg.append(f'<text x="30" y="46" fill="#e6edf3" font-size="22" font-weight="700">'
           f'QuantDesk 分支演进图</text>')
svg.append(f'<text x="30" y="72" fill="#8b949e" font-size="13">'
           f'主线(main)为横向干道；每个圆角方块=一次 --no-ff 合并；上方节点=被合入的 feature 分支顶点；连线=父子关系</text>')

# 图例
legend = [('#3fb950', 'merge 合并节点'), ('#58a6ff', 'feat 功能'), ('#d29922', 'fix 修复'),
          ('#8b949e', 'docs/chore')]
lx = 30
for c, t in legend:
    svg.append(f'<rect x="{lx}" y="{H-46}" width="14" height="14" rx="3" fill="{c}"/>')
    svg.append(f'<text x="{lx+20}" y="{H-34}" fill="#8b949e" font-size="12">{t}</text>')
    lx += 150

def color_of(msg):
    if msg.startswith('merge'):
        return '#3fb950'
    if msg.startswith('feat'):
        return '#58a6ff'
    if msg.startswith('fix'):
        return '#d29922'
    return '#8b949e'

# 干线连线（相邻 merge 之间）
prev_x = x0 - 60
for i, (mh, mm, fh, fm) in enumerate(trunk):
    x = x0 + i * dx
    svg.append(f'<line x1="{prev_x}" y1="{trunk_y}" x2="{x}" y2="{trunk_y}" '
               f'stroke="#30363d" stroke-width="3"/>')
    prev_x = x
# initial 节点
svg.append(f'<line x1="{x0-60}" y1="{trunk_y}" x2="{x0}" y2="{trunk_y}" stroke="#30363d" stroke-width="3"/>')

for i, (mh, mm, fh, fm) in enumerate(trunk):
    x = x0 + i * dx
    fc = color_of(fm)
    # feature 节点（上方）
    svg.append(f'<path d="M {x} {feat_y+26} C {x} {feat_y+70}, {x} {trunk_y-70}, {x} {trunk_y-26}" '
               f'fill="none" stroke="{fc}" stroke-width="2" opacity="0.7"/>')
    svg.append(f'<rect x="{x-46}" y="{feat_y-26}" width="92" height="52" rx="10" '
               f'fill="#161b22" stroke="{fc}" stroke-width="2"/>')
    svg.append(f'<text x="{x}" y="{feat_y-6}" fill="{fc}" font-size="11" '
               f'text-anchor="middle">{html.escape(fm[:14])}</text>')
    svg.append(f'<text x="{x}" y="{feat_y+10}" fill="#8b949e" font-size="10" '
               f'text-anchor="middle">{fh[:7]}</text>')
    # merge 节点（干线）
    svg.append(f'<circle cx="{x}" cy="{trunk_y}" r="16" fill="#3fb950" stroke="#0d1117" stroke-width="3"/>')
    svg.append(f'<text x="{x}" y="{trunk_y+34}" fill="#3fb950" font-size="10" '
               f'text-anchor="middle">{mh[:7]}</text>')
    svg.append(f'<text x="{x}" y="{trunk_y+50}" fill="#8b949e" font-size="9" '
               f'text-anchor="middle">{html.escape(mm.replace("merge: ","")[:16])}</text>')

# initial
svg.append(f'<circle cx="{x0-60}" cy="{trunk_y}" r="12" fill="#8b949e"/>')
svg.append(f'<text x="{x0-60}" y="{trunk_y+30}" fill="#8b949e" font-size="10" '
           f'text-anchor="middle">初始导入</text>')

svg.append('</svg>')
body = '\n'.join(svg)
doc = ('<!doctype html><html><head><meta charset="utf-8"><title>QuantDesk 分支图</title>'
       '<style>body{margin:0;background:#0d1117;display:flex;justify-content:center}'
       'svg{max-width:100%}</style></head><body>' + body + '</body></html>')
open('git_branches.html', 'w', encoding='utf-8').write(doc)
print('wrote git_branches.html, merges=', len(trunk))