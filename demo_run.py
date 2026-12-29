import sys, tempfile, subprocess, pathlib, json
root=pathlib.Path(__file__).resolve().parent
dest=pathlib.Path(sys.argv[1]) if len(sys.argv)>1 else root/'demo-output'
dest.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as temp:
    state=pathlib.Path(temp)/'state.json'
    for name in ['before','after']:
        subprocess.run([sys.executable,str(root/'agent.py'),'--fixture',str(root/f'demo/{name}.json'),'--repo','snowbound-demo/study','--today','2026-12-28','--budget','120,60,45,45','--state',str(state),'--out',str(dest/f'{name}.html')],check=True)
        (dest/f'{name}.report.json').write_text(state.read_text(encoding='utf-8'), encoding='utf-8')
    r=json.loads(state.read_text(encoding='utf-8'))
    assert {x['kind'] for x in r['changes']}=={'new','closed','deadline changed'}
    assert sum(x['minutes'] for x in r['plan']['unplanned'])==45
    print('Scenario verified: deadline moved + task closed + new emergency; 45 minutes impossible by deadline.')
