"""Index the generated mirrored Blender projects. No source cache is needed."""

import csv
import html
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
from pipeline_paths import blend_ids, output_paths, read_json, write_json


def project(dest, g):
    file = dest / f'Parmon_{g}.blend'
    path = dest / 'reports' / f'{g}.json'
    if not path.is_file():
        raise ValueError(f'{file.name}: no validated project index')
    report = read_json(path)
    stats = file.stat()
    if (report['id'] != g or report['version'] != 54 or report['fps'] != 120
            or report['size'] != stats.st_size or report['blend_mtime_ns'] != stats.st_mtime_ns
            or report['root_motion'] not in ('keep', 'xz')
            or not 0 <= report['mirror_error'] <= .002):
        raise ValueError(f'{file.name}: project index is stale or invalid')
    actions, labels = set(), set()
    for action, first, last, curves, start, end, label in report['clips']:
        if (first != 1 or last <= first or curves <= 0 or end < start
                or not math.isfinite(start) or not math.isfinite(end)
                or action in actions or label in labels):
            raise ValueError(f'{file.name}: invalid clip: {action!r}')
        actions.add(action)
        labels.add(label)
    if not 0 <= report['tested'] <= len(actions):
        raise ValueError(f'{file.name}: invalid sample count')
    return file.name, report


PAGE = '''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Parmon · 120 fps</title>
<style>body{max-width:960px;margin:40px auto;padding:0 20px;background:#101d27;color:#e1edf2;font:16px/1.7 system-ui}
a{color:#7de1cc}input{border:1px solid #456673;border-radius:6px;background:#1d3040;color:inherit;padding:12px;width:260px}
summary{padding:10px 12px;background:#1c3241;margin-top:6px;border-radius:6px;cursor:pointer}
td,th{text-align:left;padding:4px 14px}table{font-variant-numeric:tabular-nums;width:100%}tr:nth-child(even){background:#162934}</style>
<small>ANIIMO / BLENDER 4.5 / NLA / MIRROR X</small>
<h1>Parmon · 120 fps · 每个动作独立 NLA 轨道</h1><p>%%TOTAL%%</p>
<p>展开编号查看动作的起止帧，点击编号可打开对应的工程。播放前，先静音当前轨道，再启用目标轨道，回到第 1 帧。</p>
<p><input type="search" placeholder="搜索编号或动作" id="search" aria-label="搜索编号或动作">　<a href="Actions.csv">动作清单</a></p>
%%ROWS%%
<script>
const q=document.querySelector('#search');q.oninput=()=>{const t=q.value.trim().toLowerCase();
for(const d of document.querySelectorAll('details')){const id=d.querySelector('a').textContent.includes(t);let n=0;
for(const row of d.querySelectorAll('tbody tr')){row.hidden=!id&&!row.cells[0].textContent.toLowerCase().includes(t);if(!row.hidden)n++}
d.hidden=!id&&!n;d.open=!!t&&!d.hidden;}};
</script></html>'''


def main():
    if sys.argv[1:] in (['--help'], ['-h']):
        print(__doc__ + ' Set ANIIMO_OUTPUT to the absolute project path; no arguments are required.')
        return
    if sys.argv[1:]:
        raise SystemExit('Indexing accepts no arguments. Use --help for usage.')
    _, dest = output_paths()
    ids = sorted(blend_ids(dest))
    if not ids:
        raise SystemExit(f'No mirrored Parmon projects found in {dest}')
    projects = [project(dest, g) for g in ids]
    totals = dict(files=len(ids), animated=0, actions=0, sampled=0, bytes=0, frames=0)
    details, no_clips, not_sampled = [], [], []
    with (dest / 'Actions.csv').open('w', encoding='utf-8-sig', newline='') as fp:
        csv_out = csv.writer(fp)
        csv_out.writerow(['角色 ID','工程','序号','Action','开始帧','结束帧（含）','曲线数','动作本地起点',
                          '动作本地终点','轨道','时长（秒）','根运动','默认启用'])
        for filename, p in projects:
            g, mode, clips = p['id'], p['root_motion'], p['clips']
            last = max((c[2] for c in clips), default=0)
            totals['animated'] += bool(clips)
            totals['actions'] += len(clips)
            totals['sampled'] += p['tested']
            totals['bytes'] += p['size']
            totals['frames'] += last
            if not clips:
                no_clips.append(g)
            if p['tested'] != len(clips):
                not_sampled.append([g, len(clips), p['tested']])
            clip_rows = []
            for i, clip in enumerate(clips, 1):
                name, lo, hi, _, start, end, label = clip
                seconds = (end - start) / 120
                csv_out.writerow([g, filename, i, *clip, round(seconds, 6), mode, i == 1])
                clip_rows.append(f'<tr><td><b>{html.escape(label)}</b><br>{html.escape(name)}</td>'
                                 f'<td>{lo}–{hi}</td><td>{seconds:.3f}</td></tr>')
            details.append(f'<details><summary><a href="{filename}">{g}</a>　{len(clips)} 个动作 · 最长 {last} 帧 · {mode}'
                           '</summary><table><thead><tr><th>轨道 / Action</th><th>起止帧</th><th>秒</th></tr></thead>'
                           '<tbody>' + ''.join(clip_rows) + '</tbody></table></details>')
    summary = f'{totals["animated"]} 个有动画的工程 · {totals["actions"]:,} 个片段（含跨工程复用）'
    (dest / 'index.html').write_text(PAGE.replace('%%TOTAL%%', summary).replace('%%ROWS%%', ''.join(details)),
                                    encoding='utf-8')
    write_json(dest / 'audit.json', dict(totals=totals, no_clips=no_clips, not_sampled=not_sampled))
    print('INDEX', totals, flush=True)


if __name__ == '__main__':
    main()
