"""Read-only synthetic Git tree fixtures for exact historical input scope."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import check_output, DEVNULL
import json
from scoped_raw import scoped_raw_identity,INDEX

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    def git(*a):return check_output(["git",*a],cwd=root,text=True,stderr=DEVNULL).strip()
    git("init");git("config","user.name","fixture");git("config","user.email","fixture@example.invalid")
    def put(p,v):
        path=root/p;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(v)
    def commit(msg):
        git("add",".");git("commit","-m",msg);return git("rev-parse","HEAD")
    raw="data/history_cache/raw_racing/days/"
    grade="data/history_cache/race_grades/"
    ext="data/history_cache/research_extension/"
    prior=ext+"prior/pairs/2019-01-01.json"
    day="2020-01-01";days={day:[], "2024-01-01":[]}
    put(INDEX,json.dumps({"fixedStart":2020,"activatedAt":"verified","priorHistory":{"files":[prior]}}))
    put(prior,"prior");put(raw+"2020/"+day+".json.gz","raw");put(grade+"2020.json","grade")
    a=commit("initial");base=scoped_raw_identity(root,a,days)
    put(raw+"2026/2026-12-25.json.gz","future");put(grade+"2026.json","future");put(raw+"2024/2024-12-25.json.gz","unused date")
    b=commit("irrelevant change");assert scoped_raw_identity(root,b,days)==base
    put(raw+"2024/2024-01-01.json.gz","now present");c=commit("relevant missing file added")
    assert scoped_raw_identity(root,c,days)!=base
    put(grade+"2020.json","changed grade");d=commit("relevant grade changed")
    assert scoped_raw_identity(root,d,days)!=scoped_raw_identity(root,c,days)
    put(prior,"prior correction");e=commit("warmup changed")
    assert scoped_raw_identity(root,e,days)!=scoped_raw_identity(root,d,days)
    put(ext+"2020/pairs/"+day+".json","fallback");f=commit("fallback changed")
    assert scoped_raw_identity(root,f,days)!=scoped_raw_identity(root,e,days)
    put(raw+"2020/"+day+".json.gz","corrected");g=commit("raw changed")
    assert scoped_raw_identity(root,g,days)!=scoped_raw_identity(root,f,days)
    put(INDEX,json.dumps({"fixedStart":2020,"activatedAt":"verified","priorHistory":{"files":[]}}));h=commit("warmup list changed")
    assert scoped_raw_identity(root,h,days)!=scoped_raw_identity(root,g,days)
print("PASS scoped raw identity ignores unrelated dates and invalidates every relevant input class")
