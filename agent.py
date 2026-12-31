"""Snowbound: offline-first, read-only study planning agent."""
from __future__ import annotations
import argparse, datetime as dt, html, json, os, pathlib, re, shutil, subprocess, tempfile
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

def check_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*",repo):
        raise ValueError("Use one explicit OWNER/REPO")
    return repo

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def get_json(url):
    req=Request(url,headers={"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2026-03-10"})
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=15) as r:
        if r.status != 200:
            raise ValueError("Expected a complete HTTP 200 issue response")
        raw=r.read(8_000_001)
        if len(raw)>8_000_000: raise ValueError("Response too large")
        # A bounded HTTPResponse.read can return a short body without raising.
        size=r.headers.get("Content-Length")
        if size is not None and len(raw)!=int(size):
            raise ValueError("Incomplete issue response")
        return json.loads(raw)

class GithubConnector:
    page_size=100
    mode="LIVE GITHUB CONNECTOR (read-only)"
    def __init__(self,gateway,get=get_json):
        u=urlsplit(gateway)
        if u.scheme!="http" or u.netloc!="sprite.internal" or not re.fullmatch(r"/v1/gateway/(?:custom_api/)?[A-Za-z0-9][A-Za-z0-9_-]{0,127}/?",u.path) or u.query or u.fragment:
            raise ValueError("Expected the Sprites 2 internal connector gateway")
        self.gateway=gateway.rstrip("/")
        self.get=get
    @classmethod
    def discover(cls):
        data=json.loads(subprocess.check_output(["sprite-env","connectors","find","github"],text=True,timeout=20))
        if data.get("match")!="connected":
            raise RuntimeError("GitHub connector not connected; review sprite-env connectors find github")
        if len(data.get("candidates") or [])>1:
            raise RuntimeError("Multiple GitHub matches: supply the exact chosen gateway with --gateway")
        return cls(data["connector"]["gateway_base_url"])
    def read(self,repo):
        check_repo(repo)
        records=[]
        for page in range(1,11):
            query=urlencode({"state":"all","per_page":self.page_size,"page":page,"sort":"created","direction":"asc"})
            batch=self.get(f"{self.gateway}/repos/{repo}/issues?{query}")
            if not isinstance(batch,list): raise ValueError("Unexpected issue response")
            records.extend(batch)
            if len(batch)<self.page_size: return records
        raise ValueError("Too many issues for one bounded run; narrow to a dedicated study repo")

class FixtureConnector:
    mode="SYNTHETIC DRY RUN — no external calls"
    def __init__(self,path): self.path=pathlib.Path(path)
    def read(self,repo):
        check_repo(repo)
        data=json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data,list): raise ValueError("Expected issue list")
        return data

def normalize_with_gaps(raw,repo):
    check_repo(repo)
    tasks=[]; warnings=[]; gaps=[]; ids=set()
    for issue in raw:
        if not isinstance(issue,dict): raise ValueError("Malformed issue")
        if "pull_request" in issue: continue
        n=issue.get("number")
        if type(n) is not int or n<=0 or n in ids: raise ValueError("Bad or duplicate issue number")
        ids.add(n)
        state=issue.get("state")
        if state not in ("open","closed"): raise ValueError("Invalid issue state")
        milestone=issue.get("milestone") or {}
        if not isinstance(milestone,dict): raise ValueError("Malformed milestone")
        due=milestone.get("due_on")
        try: day=dt.date.fromisoformat(due[:10]).isoformat()
        except (TypeError,ValueError): day=None
        labels=issue.get("labels",[])
        if not isinstance(labels,list): raise ValueError("Malformed labels")
        names=[x.get("name","") for x in labels if isinstance(x,dict) and isinstance(x.get("name"),str)]
        estimates=[int(x.split(":")[1]) for x in names if re.fullmatch(r"minutes:[1-9][0-9]{0,3}",x)]
        minutes=estimates[0] if len(estimates)==1 and estimates[0]<=1440 else None
        if state=="open" and (day is None or minutes is None):
            warnings.append(f"#{n}: supply milestone due date and exactly one minutes:1–1440 label")
            gaps.append({"id":n,"missing_due":day is None,"missing_minutes":minutes is None})
            continue
        tasks.append({"id":n,"title":str(issue.get("title","Untitled"))[:300],"due":day,"minutes":minutes,
                      "state":state,"source":f"https://github.com/{repo}/issues/{n}"})
    return sorted(tasks,key=lambda t:t["id"]),warnings,sorted(gaps,key=lambda x:x["id"])

def normalize(raw,repo):
    tasks,warnings,_=normalize_with_gaps(raw,repo)
    return tasks,warnings

def plan(tasks,today,capacities):
    if not 1<=len(capacities)<=31 or any(type(v) is not int or not 0<=v<=960 for v in capacities):
        raise ValueError("Supply 1–31 daily budgets of 0–960 minutes")
    remaining=list(capacities); blocks=[]; unplanned=[]
    for task in sorted((t for t in tasks if t["state"]=="open"),key=lambda t:(t["due"],t["id"])):
        outstanding=task["minutes"]
        for i,capacity in enumerate(remaining):
            day=today+dt.timedelta(days=i)
            if day.isoformat()>task["due"]: break
            used=min(outstanding,capacity)
            if used:
                blocks.append({"id":task["id"],"date":day.isoformat(),"minutes":used})
                remaining[i]-=used; outstanding-=used
            if not outstanding: break
        if outstanding:
            reason = ("overdue (deadline already passed)" if task["due"] < today.isoformat()
                      else "insufficient time before deadline" if task["due"] <= (today+dt.timedelta(days=len(capacities)-1)).isoformat()
                      else "outside planning horizon")
            unplanned.append({"id":task["id"],"minutes":outstanding,"reason":reason})
    return {"blocks":blocks,"unplanned":unplanned,"capacity":capacities,"remaining":remaining}

def changes(before,after,before_gaps=(),after_gaps=()):
    old={x["id"]:x for x in before}; new={x["id"]:x for x in after}
    bg={x["id"] for x in before_gaps}; ag={x["id"] for x in after_gaps}
    result=[]
    def add(i,kind,detail): result.append({"id":i,"kind":kind,"detail":detail})
    for i,a in sorted(new.items()):
        b=old.get(i)
        if not b:
            if i in bg and a["state"]=="closed": add(i,"closed","previously incomplete open issue closed")
            elif i in bg: add(i,"metadata restored","task metadata now sufficient to plan")
            elif a["state"]=="open": add(i,"new","new open issue")
            continue
        if a["state"]!=b["state"]: add(i,"closed" if a["state"]=="closed" else "reopened",f"{b['state']} → {a['state']}")
        if a["state"]=="open" and a["due"]!=b["due"]: add(i,"deadline changed",f"{b['due']} → {a['due']}")
        if a["state"]=="open" and a["minutes"]!=b["minutes"]: add(i,"effort changed",f"{b['minutes']} → {a['minutes']} min")
        if a["title"]!=b["title"]: add(i,"title changed","issue title updated")
    for i,b in sorted(old.items()):
        if i not in new:
            if i in ag and b["state"]=="closed":
                add(i,"reopened","previously closed issue reopened with incomplete metadata")
                add(i,"metadata incomplete","supply a deadline or estimate")
            elif b["state"]=="open":
                if i in ag: add(i,"metadata incomplete","issue still open; supply a deadline or estimate")
                else: add(i,"not returned (unknown)","not assumed completed; review data")
    for i in sorted(ag-bg-set(old)): add(i,"metadata incomplete","new open issue cannot yet be planned")
    for i in sorted(bg-ag-set(new)): add(i,"not returned (unknown)","previously incomplete issue not returned; review data")
    return result

def atomic_write(path,data):
    path=pathlib.Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            name=f.name
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
        name=None
    finally:
        if name is not None:
            try: os.unlink(name)
            except OSError: pass

def _publish(state_path,encoded,out_path,result):
    if out_path is None:
        return atomic_write(state_path,encoded)
    out_path.parent.mkdir(parents=True,exist_ok=True)
    # Keep a same-filesystem backup until the state replacement succeeds.
    with tempfile.TemporaryDirectory(dir=out_path.parent) as folder:
        backup=pathlib.Path(folder)/"previous"
        if os.path.lexists(out_path):
            shutil.copy2(out_path,backup,follow_symlinks=False)
        atomic_write(out_path,render_html(result).encode())
        try:
            atomic_write(state_path,encoded)
        except OSError:
            if os.path.lexists(backup):
                os.replace(backup,out_path)
            else:
                out_path.unlink()
            raise

def run_cycle(connector,repo,state_path,today,capacities,*,out_path=None):
    state_path=pathlib.Path(state_path)
    if out_path is not None:
        out_path=pathlib.Path(out_path)
        if out_path.resolve()==state_path.resolve():
            raise ValueError("state and HTML output must be different")
    if isinstance(connector,FixtureConnector):
        fixture=connector.path.resolve()
        for target in (state_path,out_path):
            if target is None: continue
            target=pathlib.Path(target).resolve()
            if target==fixture or (target.exists() and fixture.exists() and os.path.samefile(target,fixture)):
                raise ValueError("state or HTML output cannot overwrite the input fixture")
    # Keep the lock file stable across replacements. Closing it releases the
    # OS lock even after a crash. Never unlink it while other writers may open it.
    lock=state_path.with_name("."+state_path.name+".lock")
    if out_path is not None and out_path.resolve().is_relative_to(lock.resolve()):
        raise ValueError("HTML output conflicts with the state lock")
    lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open("ab") as handle:
        try:
            if os.name=="nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (BlockingIOError,PermissionError) as exc:
            raise RuntimeError(f"State locked: {lock}; check for another refresh") from exc
        return _run_locked(connector,repo,state_path,today,capacities,out_path)

def _run_locked(connector,repo,state_path,today,capacities,out_path):
    mode=getattr(connector,"mode","TEST MOCK")
    previous=json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else None
    if previous and (previous.get("repo")!=repo or previous.get("mode")!=mode):
        raise ValueError("Separate state file required for different repo or mode")
    records=connector.read(repo)
    tasks,warnings,gaps=normalize_with_gaps(records,repo)
    if isinstance(connector,GithubConnector) and len(records)>=connector.page_size:
        # Offset pagination can silently skip an issue after an earlier deletion.
        # Compare only planner inputs, ignoring unrelated issue fields.
        if normalize_with_gaps(connector.read(repo),repo)!=(tasks,warnings,gaps):
            raise ValueError("Issues changed during pagination; retry the refresh")
    p=plan(tasks,today,capacities)
    result={"mode":mode,"repo":repo,"as_of":today.isoformat(),"tasks":tasks,"warnings":warnings,"data_gaps":gaps,
            "changes":changes(previous["tasks"],tasks,previous.get("data_gaps",[]),gaps) if previous else [],"initial":previous is None,"plan":p}
    encoded=json.dumps(result,ensure_ascii=False,indent=2).encode()
    _publish(state_path,encoded,out_path,result)
    return result

def render_html(r):
    e=lambda x:html.escape(str(x),quote=True)
    ts={t["id"]:t for t in r["tasks"]}
    p=r["plan"]
    def link(i):
        t=ts.get(i)
        if not t:return f"#{i}"
        return f'<a href="{e(t["source"])}" rel="noreferrer">#{i} {e(t["title"])}</a>' if r["mode"].startswith("LIVE") else f'#{i} {e(t["title"])}'
    rows="".join(f'<li>{link(b["id"])} <b>{b["minutes"]} min</b> · {e(b["date"])}</li>' for b in p["blocks"]) or "<li>No scheduled work.</li>"
    risk="".join(f'<li>{link(b["id"])} <b>{b["minutes"]} min</b> · {e(b["reason"])}</li>' for b in p["unplanned"]) or "<li>Nothing unplaced.</li>"
    delta="".join(f'<li>#{c["id"]} <b>{e(c["kind"])}</b> · {e(c["detail"])}</li>' for c in r["changes"]) or ("<li>First observation; no prior run.</li>" if r["initial"] else "<li>No metadata changes.</li>")
    warnings="".join(f"<li>{e(w)}</li>" for w in r["warnings"]) or "<li>No incomplete open issues.</li>"
    caps="".join(f'<li><span>{dt.date.fromisoformat(r["as_of"])+dt.timedelta(days=i)}</span> <progress max="{max(1,c)}" value="{c-p["remaining"][i]}"></progress> {c-p["remaining"][i]}/{c} min booked</li>' for i,c in enumerate(p["capacity"]))
    total=sum(b["minutes"] for b in p["blocks"])
    un=sum(b["minutes"] for b in p["unplanned"])
    deficit=sum(b["minutes"] for b in p["unplanned"] if b["reason"]=="insufficient time before deadline")
    overdue=sum(b["minutes"] for b in p["unplanned"] if b["reason"].startswith("overdue"))
    deferred=sum(b["minutes"] for b in p["unplanned"] if b["reason"]=="outside planning horizon")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Snowbound / Your study rescue plan</title><style>
    *{{box-sizing:border-box}}body{{background:#0c1930;color:#e7f2ff;font:16px/1.6 system-ui;margin:0;padding:28px}}main{{max-width:1000px;margin:auto}}header{{border-bottom:1px solid #39516d;margin-bottom:25px}}h1{{font-size:44px;line-height:1.1;margin:12px 0}}small{{color:#9adce2}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:16px}}section{{background:#162a43;border:1px solid #39516d;border-radius:15px;padding:22px}}h2{{font-size:20px;margin:0 0 10px;color:#a8edf0}}ul{{padding-left:20px}}a{{color:#abe2ff}}.risk h2{{color:#ffb586}}.metrics{{font-size:25px;font-weight:700;color:#d7faff}}progress{{width:90px;accent-color:#75d5dd}}footer{{margin-top:24px;color:#bacee0}} </style></head><body><main><header><small>❄ SNOWBOUND / STUDY RESCUE AGENT</small><h1>When deadlines move,<br>your plan moves too.</h1><p>{e(r["mode"])} · {e(r["as_of"])} · {e(r["repo"])}</p><p class="metrics">{total} min planned / {un} min unplaced</p><p>{deficit} min before-deadline shortfall · {overdue} min overdue · {deferred} min outside horizon</p></header>
    <div class="grid"><section><h2>01 / What changed</h2><ul>{delta}</ul></section><section><h2>02 / Rescue schedule</h2><ul>{rows}</ul></section><section class="risk"><h2>03 / Capacity warnings</h2><ul>{risk}</ul></section><section><h2>04 / Daily capacity</h2><ul>{caps}</ul></section><section><h2>05 / Needs your input</h2><ul>{warnings}</ul></section></div><footer>Deadlines and estimates are user-provided GitHub metadata. No messages, edits, or submissions are made. This plan budgets minutes, not exact time-of-day slots; it is deterministic, not a model-generated answer.</footer></main></body></html>"""

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture"); source.add_argument("--live",action="store_true")
    parser.add_argument("--gateway",help="Explicit internal GitHub gateway URL if multiple matches")
    parser.add_argument("--repo",required=True)
    parser.add_argument("--state",type=pathlib.Path,required=True)
    parser.add_argument("--out",type=pathlib.Path,required=True)
    parser.add_argument("--today",type=dt.date.fromisoformat,default=dt.date.today())
    parser.add_argument("--budget",required=True,help="Comma-separated daily available minutes")
    args=parser.parse_args()
    if args.fixture is not None and not args.fixture.strip(): parser.error("--fixture cannot be blank")
    if args.gateway is not None and not args.gateway.strip(): parser.error("--gateway cannot be blank")
    if args.fixture is not None and args.gateway is not None: parser.error("--gateway requires --live")
    if args.state.resolve()==args.out.resolve(): parser.error("state and HTML output must be different")
    try:
        c=FixtureConnector(args.fixture) if args.fixture is not None else GithubConnector(args.gateway) if args.gateway is not None else GithubConnector.discover()
        result=run_cycle(c,args.repo,args.state,args.today,[int(x) for x in args.budget.split(",")],out_path=args.out)
        print(f"{result['mode']}: {len(result['tasks'])} tasks. {len(result['changes'])} changes. Open {args.out}")
    except (ValueError,RuntimeError,OSError,HTTPException,subprocess.SubprocessError,KeyError) as exc:
        parser.exit(1,f"Stopped without claiming a successful refresh: {exc}\n")
if __name__=="__main__":main()
