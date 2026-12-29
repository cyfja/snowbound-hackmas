"""Optional, offline festive visual layer for the existing evidence dashboard."""
from __future__ import annotations
import argparse, json, pathlib, datetime as dt
from agent import atomic_write
from coach import analyze
from showcase import view, esc

CSS = """
<style id="festive-theme">
body{padding:clamp(13px,3vw,35px);background:repeating-linear-gradient(45deg,#731b29 0 18px,#8d2435 18px 36px,#10433b 36px 54px,#195246 54px 72px)}
main{background:#10271f;border:8px double #f9d86c;border-radius:28px;padding:clamp(14px,3vw,40px);box-shadow:0 15px 40px #0008}
header.hero{background:#641c2a;border:5px dashed #fbe49a;border-radius:15px;padding:20px}
header.hero h1{font-family:Georgia,serif;color:#fff5c7}
#decoration{display:flex;align-items:center;gap:9px;margin-bottom:14px}
#decoration input{width:22px;height:22px;accent-color:#f5d878}
#decoration label{font-weight:750}
#decoration input:focus-visible,summary:focus-visible,a:focus-visible{outline:3px solid #ffe66a;outline-offset:4px}
.holiday{background:#f8edca;color:#241a17;border:5px dotted #651b2a;padding:clamp(12px,3vw,28px);margin-bottom:18px;border-radius:22px;box-shadow:none}
.holiday h2{color:#591d24;font-family:Georgia,serif;font-size:clamp(26px,4vw,43px);line-height:1.1}
.holiday p{margin:10px 0}.holiday .muted{color:#4e413d}
.holiday .ribbon{color:#fff;background:#782434;padding:7px 12px;border-radius:4px;display:inline-block;font-weight:800}
.patch-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,235px),1fr));gap:12px;margin:15px 0}
.patch-grid article{border:3px double #5d242a;background:#fff9e7;padding:12px;border-radius:9px}
.patch-grid strong{display:block;font-size:29px;color:#57202a}.patches{display:flex;gap:4px;flex-wrap:wrap;margin:12px 0}
.patch{display:inline-flex;align-items:center;justify-content:center;width:30px;height:29px;background:#184c39;color:#fff;border:2px dashed #9ae19b;border-radius:4px;font-weight:800}
.hole{background:#782434;border:2px solid #fff;color:#fff;outline:1px dashed #782434}
.holiday details{background:#fff9e7;border:1px solid #5d242a;box-shadow:none;color:#241a17;border-radius:9px;padding:12px}
.holiday details summary{font-size:1rem}
.garland{display:block;text-align:center;color:#ffe58d;font-weight:900;font-size:20px;letter-spacing:.25em;line-height:1.5}
body:has(#calm:checked){background:#071827}body:has(#calm:checked) main{border:0;box-shadow:none;background:transparent;padding:0}
body:has(#calm:checked) header.hero{background:transparent;border:0;border-bottom:1px solid #335168;border-radius:0;padding:0 0 20px}
body:has(#calm:checked) .garland,body:has(#calm:checked) .patches{display:none}
body:has(#calm:checked) .holiday{border:1px solid #839bad;border-radius:8px}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
@media(forced-colors:active){*{forced-color-adjust:auto}.patch{border:2px solid CanvasText}.holiday{background:Canvas;color:CanvasText}}
</style>
"""

def festive_view(report, previous=None):
    base=view(report,previous)
    a=analyze(report)
    shortage=a['minimum_additional_minutes']
    # Use exact 15-minute units; limit decoration to 16 patches and label remaining units.
    def patches(n,extra=False):
        unit='hole' if extra else ''
        items=''.join(f'<span class="patch {unit}">{ "!" if extra else "✓" }</span>' for _ in range(min(16,n//15)))
        left=n-min(16,n//15)*15
        if left: items+=f'<span class="patch {unit}" style="width:auto;padding:0 5px">+{left}</span>'
        return f'<div class="patches" aria-hidden="true">{items or "—"}</div>'
    # Show most urgent bottleneck's demand and capacity, not generic totals.
    b=a['bottlenecks'][0] if a['bottlenecks'] else None
    if b:
        cap=b['cumulative_capacity']; gap=b['shortfall']; due=b['date']
        total=a['proposed_capacity']
        offset=(dt.date.fromisoformat(due)-dt.date.fromisoformat(a['as_of'])).days
        hypothetical=sum(total[:offset+1])
        statement=f'This deadline has a {cap}-minute capacity window; known work requires {b["cumulative_demand"]} min by {esc(due)}.'
    else:
        cap=sum(report['plan']['capacity']); gap=0; hypothetical=cap
        statement='No known in-horizon deadline gap. Incomplete estimates and overdue work remain separate.'
    status=f'{a["remaining_deadline_shortfall"]} min remaining before known in-horizon deadlines in the hypothetical replan.'
    section=f'''
<div id="decoration"><input type="checkbox" id="calm"><label for="calm">Reduce decoration / plain reading view</label></div>
<div class="garland" aria-hidden="true">✺ ◆ ❄ ◆ ✺ ◆ ❄ ◆ ✺</div>
<section class="holiday" aria-labelledby="holiday-title">
<span class="ribbon">SANTA'S DEADLINE DISASTER</span>
<h2 id="holiday-title">A Christmas sweater with a deadline-shaped hole.</h2>
<p>{statement} The pattern uses one patch per 15 minutes; exact numbers are always shown.</p>
<div class="patch-grid">
<article><span>Capacity through bottleneck</span><strong>{cap} min</strong>{patches(cap)}</article>
<article><span>Unfilled gap at bottleneck</span><strong>{gap} min</strong>{patches(gap,True)}</article>
<article><span>Proposed capacity through bottleneck</span><strong>{hypothetical} min</strong>{patches(hypothetical)}</article>
</div>
<details><summary>Preview only · minimum additional capacity {shortage} min</summary><p>{esc(status)} Nothing has been changed. Confirm the proposed extra time with the student; it may not be realistic.</p><p>Prioritize review of overdue tasks and missing estimates before trusting the whole schedule.</p></details>
<p class="muted">See the original evidence and full change audit below. Decoration is a visual aid, not evidence of live connectivity.</p>
</section>
'''
    return base.replace('</head>',CSS+'</head>').replace('</header>\n<div class="grid metrics">','</header>'+section+'\n<div class="grid metrics">',1).replace('Snowbound | Rescue console','Snowbound | Santa’s Deadline Disaster')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--before',type=pathlib.Path)
    ap.add_argument('--after',type=pathlib.Path,required=True)
    ap.add_argument('--out',type=pathlib.Path,required=True)
    a=ap.parse_args()
    try:
        if a.out.resolve() in {p.resolve() for p in (a.before,a.after) if p is not None}:
            raise ValueError('Output must not replace source report')
        load=lambda p:json.loads(p.read_text(encoding='utf-8'))
        atomic_write(a.out,festive_view(load(a.after),load(a.before) if a.before else None).encode())
        print('Wrote offline festive visual from saved evidence.')
    except (OSError,KeyError,ValueError,TypeError) as e:
        ap.exit(1,f'Festive view not written: {e}\n')

if __name__=='__main__': main()
