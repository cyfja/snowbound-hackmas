"""Render a self-contained, read-only Snowbound evidence dashboard."""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import pathlib
from agent import atomic_write
from coach import analyze


def esc(value):
    return html.escape(str(value), quote=True)


def counts(report):
    return (sum(b['minutes'] for b in report['plan']['blocks']),
            sum(b['minutes'] for b in report['plan']['unplanned']))


def view(report, previous=None):
    if previous and (previous['repo'] != report['repo'] or previous['mode'] != report['mode']):
        raise ValueError('Before and after must use the same repository and observation mode')
    a=analyze(report)
    tasks={t['id']:t for t in report['tasks']}
    p=report['plan']
    today=dt.date.fromisoformat(report['as_of'])
    planned, unplaced=counts(report)
    old_planned,old_unplaced=counts(previous) if previous else (0,0)
    comparison=f'<span class="muted">Before: {old_planned} planned · {old_unplaced} unplaced</span>' if previous else '<span class="muted">Current observation</span>'
    def title(i):
        if i not in tasks:return f'#{i}'
        # Build canonical URL from structured repo + numeric issue ID, never use issue-supplied URL.
        from agent import check_repo
        if type(i) is not int or i<=0: raise ValueError('Bad task ID')
        label=f'#{i} {esc(tasks[i]["title"])}'
        if report['mode'].startswith('LIVE'):
            return f'<a href="https://github.com/{esc(check_repo(report["repo"]))}/issues/{i}" rel="noreferrer noopener">{label}</a>'
        return label
    timeline=[]
    for i,c in enumerate(p['capacity']):
        day=(today+dt.timedelta(days=i)).isoformat()
        booked=c-p['remaining'][i]
        blocks=''.join(f'<li><span>{title(b["id"])}</span><b>{b["minutes"]} min</b></li>' for b in p['blocks'] if b['date']==day) or '<li class="muted">No work allocated</li>'
        timeline.append(f'<article class="day"><header><strong>{day}</strong><span>{booked}/{c} min</span></header><progress aria-label="Minutes booked" max="{max(1,c)}" value="{booked}"></progress><ul>{blocks}</ul></article>')
    changed=''.join(f'<li><span class="tag">{esc(x["kind"])}</span> {title(x["id"])}<small>{esc(x["detail"])}</small></li>' for x in report['changes']) or '<li>No changes since the previous observation.</li>'
    warnings=''.join(f'<li>{esc(x)}</li>' for x in report['warnings']) or '<li>No incomplete metadata.</li>'
    risks=''.join(f'<li>{title(x["id"])} <strong>{x["minutes"]} min</strong><small>{esc(x["reason"])}</small></li>' for x in p['unplanned']) or '<li>No unplaced work in this horizon.</li>'
    repair_rows=''.join(f'<li><span>{day}: <b>+{n} min</b></span><span>{a["proposed_capacity"][(dt.date.fromisoformat(day)-today).days]} min total</span></li>' for day,n in a['extra_by_date'].items()) or '<li>No added capacity suggested.</li>'
    next_block=a['next_action']
    next_action=(f'{title(next_block["id"])}<br><strong>{next_block["minutes"]} min</strong> · {esc(next_block["date"])}' if next_block else 'No schedulable task yet; confirm metadata and available time.')
    status='All in-horizon deadline deficits could be repaired by the proposed capacity.' if a['all_in_horizon_deadlines_repairable'] else f'{a["remaining_deadline_shortfall"]} min would remain in deadline deficit even at the configured daily ceiling.'
    overdue=('Overdue: ' + ', '.join('#'+str(i) for i in a['overdue_task_ids']) + '. Renegotiate; added future time cannot meet a past deadline.') if a['overdue_task_ids'] else 'No known overdue tasks.'
    diff=f'<details><summary>Prior snapshot · {esc(previous["as_of"])}</summary><p>{old_planned} min planned, {old_unplaced} min unplaced.</p><ul>'+''.join(f'<li>#{t["id"]} {esc(t["title"])} · {esc(t["due"])} · {esc(t["minutes"])} min · {esc(t["state"])}</li>' for t in previous['tasks'])+'</ul></details>' if previous else ''
    mode=esc(report['mode'])
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Snowbound | Rescue console</title>
<style>
:root{{--ink:#eff7ff;--muted:#aac0d1;--blue:#82dce4;--panel:#122c43;--line:#335168;--warn:#ffb781;--bg:#071827;--shadow:0 12px 30px #00111b66}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at 90% 0%,#1a4c5f 0%,var(--bg) 45%);color:var(--ink);font:16px/1.6 system-ui, sans-serif;padding:clamp(16px,4vw,48px);overflow-wrap:anywhere}}
main{{max-width:1120px;margin:auto}}a{{color:#b7ebff}}header.hero{{border-bottom:1px solid var(--line);padding-bottom:25px;margin-bottom:24px}}h1{{font-size:clamp(33px,6vw,62px);line-height:1.03;letter-spacing:-.04em;margin:10px 0 14px}}h2{{font-size:clamp(19px,3vw,24px);margin:0 0 12px;color:var(--blue)}}span.kicker{{font-weight:800;text-transform:uppercase;letter-spacing:.17em;font-size:.77rem;color:#9fe3e8}}.pill{{display:inline-block;border:1px solid #a9f2ed66;border-radius:50px;padding:4px 12px;color:#baf5f3;background:#123b48;font-size:.82rem}}.metric{{font-size:clamp(23px,4vw,42px);font-weight:750;line-height:1.2}}.muted{{color:var(--muted)}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:16px}}section,article.metric-card,details{{background:var(--panel);border:1px solid var(--line);box-shadow:var(--shadow);border-radius:18px;padding:20px;min-width:0}}.metrics{{margin-bottom:16px}}.metrics article:last-child{{border-color:#a4673f}}.risk h2,.warning{{color:var(--warn)}}.repair{{border-color:#4ca3a7;background:#143745}}.repair ul,.day ul{{list-style:none;padding:0;margin:0}}.repair li,.day li{{display:flex;justify-content:space-between;gap:10px;border-top:1px solid var(--line);padding:8px 0}}.repair li span,.day li span{{min-width:0}}.repair li span:last-child,.day li b{{flex-shrink:0;text-align:right}}ul{{padding-left:19px}}li{{margin-bottom:8px}}li small{{display:block;color:var(--muted)}}.tag{{display:inline-block;color:#acd9e2;background:#24495e;padding:1px 6px;border-radius:5px;font-size:.79rem;margin-right:4px}}.days{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:12px}}.day{{border:1px solid var(--line);border-radius:13px;background:#0e2438;padding:14px;min-width:0}}.day header{{display:flex;justify-content:space-between;gap:10px}}progress{{display:block;width:100%;accent-color:#79dce1;margin:10px 0 15px;height:12px}}.wide{{grid-column:1/-1}}details{{margin-top:16px}}summary{{cursor:pointer;font-weight:700}}footer{{color:var(--muted);font-size:.86rem;padding:16px 0}}.badge{{display:inline-block;border-radius:9px;background:#204d59;color:#dcfbfa;padding:3px 10px;font-weight:700}}.section-label{{color:var(--muted);font-weight:600;font-size:.85rem}}
@media(max-width:380px){{section,article.metric-card,details{{padding:14px}}.day header,.day li,.repair li{{flex-wrap:wrap}}}}
</style></head><body><main>
<header class="hero"><span class="kicker">❄ Snowbound · Study Rescue</span><h1>When deadlines move,<br> your plan moves too.</h1>
<p class="pill">{mode}</p> <span class="muted">As of {today.isoformat()} · {esc(report['repo'])}</span>
<p>Observe your tasks, remember changes, calculate a feasible schedule, and ask before changing your plan.</p></header>
<div class="grid metrics">
<article class="metric-card"><div class="section-label">Planned now</div><div class="metric">{planned} min</div>{comparison}</article>
<article class="metric-card"><div class="section-label">Cannot fit / outside horizon</div><div class="metric warning">{unplaced} min</div><span class="muted">Not silently ignored</span></article>
<article class="metric-card"><div class="section-label">Minimum extra capacity before deadlines</div><div class="metric warning">{a['minimum_additional_minutes']} min</div><span class="muted">Known, non-overdue tasks only</span></article>
</div>
<div class="grid">
<section><h2>01 · Next action</h2><p class="metric" style="font-size:23px">{next_action}</p><p class="muted">This is based on current time budget and earliest due date.</p></section>
<section class="repair"><h2>02 · Rescue option</h2><span class="badge">COUNTERFACTUAL ONLY</span><p>{esc(status)} Nothing has been changed.</p><ul>{repair_rows}</ul><p>Confirm extra time before using this plan.</p></section>
<section class="risk"><h2>03 · Attention needed</h2><ul>{risks}</ul><p>{esc(overdue)}</p><ul>{warnings}</ul></section>
<section class="wide"><h2>04 · Daily schedule</h2><div class="days">{''.join(timeline)}</div></section>
<section class="wide"><h2>05 · Change log</h2><ul>{changed}</ul>{diff}</section>
</div><footer>Read-only observations; no tasks, deadlines, or messages are edited. Minute planning does not assign exact time-of-day slots. Model coaching is a separate, explicitly authorized optional step.</footer></main></body></html>'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before',type=pathlib.Path)
    parser.add_argument('--after',type=pathlib.Path,required=True)
    parser.add_argument('--out',type=pathlib.Path,required=True)
    args=parser.parse_args()
    try:
        if args.out.resolve() in {x.resolve() for x in [args.before,args.after] if x is not None}:
            raise ValueError('Output must not replace the source report')
        after=json.loads(args.after.read_text(encoding='utf-8'))
        before=json.loads(args.before.read_text(encoding='utf-8')) if args.before else None
        atomic_write(args.out,view(after,before).encode())
        print('Wrote dashboard from saved evidence.')
    except (OSError,KeyError,ValueError,TypeError) as exc:
        parser.exit(1,f'Dashboard not written: {exc}\n')


if __name__=='__main__': main()
