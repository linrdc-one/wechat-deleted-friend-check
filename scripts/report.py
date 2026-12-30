#!/usr/bin/env python3
"""把 summary.csv 渲染成一个可直接双击打开的静态 HTML 报告（无第三方依赖）。

用法: python3 scripts/report.py --work run [--out run/report.html]
scan / summarize 结束时也会自动调用本脚本生成同样的 report.html。
"""
import argparse
import csv
import html
import os


def load_summary(work):
    p = os.path.join(work, "summary.csv")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if r.get("联系人")]


def render(rows, title="微信好友查删报告"):
    cats = ["已删除", "未删除", "待复核", "本人", "未跑"]
    counts = {c: sum(1 for r in rows if r.get("分类") == c) for c in cats}
    cards = "".join(
        f'<div class="card"><div class="num">{counts[c]}</div><div class="lab">{c}</div></div>'
        for c in cats)
    deleted = [r for r in rows if r.get("分类") == "已删除"]
    unknown = [r for r in rows if r.get("分类") == "待复核"]
    body_rows = "\n".join(
        f'<tr><td class="n">{i}</td><td>{html.escape(r.get("联系人", ""))}</td>'
        f'<td class="wx">{html.escape(r.get("微信号", ""))}</td>'
        f'<td class="why">{html.escape(r.get("依据", ""))}</td></tr>'
        for i, r in enumerate(deleted, 1))
    unk_rows = "\n".join(
        f'<tr><td class="n">{i}</td><td>{html.escape(r.get("联系人", ""))}</td>'
        f'<td class="wx">{html.escape(r.get("微信号", ""))}</td>'
        f'<td class="why">{html.escape(r.get("依据", ""))}</td></tr>'
        for i, r in enumerate(unknown, 1))
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root{{color-scheme:light dark}}
body{{font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;margin:0;padding:24px;background:#f5f5f7;color:#1d1d1f}}
@media(prefers-color-scheme:dark){{body{{background:#161617;color:#f5f5f7}} table{{background:#1e1e20}} th{{background:#2a2a2d}} tr:nth-child(even) td{{background:#232326}} input{{background:#2a2a2d;color:#f5f5f7;border-color:#3a3a3d}}}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:16px;margin:22px 0 8px}} .sub{{color:#86868b;margin:0 0 14px}}
.cards{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:16px}}
.card{{background:#fff;border-radius:8px;padding:10px 16px;min-width:88px;box-shadow:0 1px 2px rgba(0,0,0,.06)}}
@media(prefers-color-scheme:dark){{.card{{background:#1e1e20}}}}
.card .num{{font-size:22px;font-weight:600}} .card .lab{{color:#86868b;font-size:12px}}
input{{width:100%;max-width:420px;padding:8px 12px;border:1px solid #d2d2d7;border-radius:8px;font-size:14px;margin-bottom:12px}}
table{{border-collapse:collapse;width:100%;background:#fff;border-radius:8px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.06)}}
th,td{{text-align:left;padding:7px 12px;border-bottom:1px solid rgba(128,128,128,.15)}}
th{{background:#f0f0f2;font-weight:600;position:sticky;top:0}}
td.n{{color:#86868b;width:48px;text-align:right}} td.wx{{font-family:ui-monospace,Menlo,monospace;color:#86868b}} td.why{{color:#86868b;font-size:12px}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p class="sub">0.01 元转账探测结果 · 绝不输入密码 · 数据来源 summary.csv</p>
<div class="cards">{cards}</div>
<input id="q" placeholder="搜索已删除名单（名字 / 微信号）…">
<h2>已删除好友（{len(deleted)}）</h2>
<table><thead><tr><th>#</th><th>联系人</th><th>微信号</th><th>依据</th></tr></thead>
<tbody id="tb">{body_rows}</tbody></table>
{('<h2>待复核（' + str(len(unknown)) + '）</h2><table><thead><tr><th>#</th><th>联系人</th><th>微信号</th><th>依据</th></tr></thead><tbody>' + unk_rows + '</tbody></table>') if unknown else ''}
<script>
const q=document.getElementById('q'),tb=document.getElementById('tb');
q.addEventListener('input',()=>{{const v=q.value.trim().toLowerCase();for(const tr of tb.rows)tr.style.display=(!v||tr.textContent.toLowerCase().includes(v))?'':'none';}});
</script></body></html>'''


def generate_report(work, out=None):
    rows = load_summary(work)
    out = out or os.path.join(work, "report.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(render(rows))
    return out


def main():
    ap = argparse.ArgumentParser(description="把 summary.csv 渲染成静态 HTML 报告")
    ap.add_argument("--work", default="wxcheck_run")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    print("报告:", generate_report(a.work, a.out or None))


if __name__ == "__main__":
    main()
