"""Validate the R676 transition from its immutable completed evidence."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
from core.renewal_envelope import read_envelope
from core.renewal_coevolution_plan import previous_rows,MigrationDistance
from core.renewal_coevolution import select_retained,generate_models
from core.renewal_cultivation import turnover_result,turnover_candidates
from core.renewal_layout import fingerprint
from core import research_runtime
STORE=ROOT/"data/history_cache/continuous_lab"
p=read_envelope(STORE/"renewal_sessions/676/plan.json.gz")
b=read_envelope(STORE/"renewal_sessions/676/boundary.json.gz")
assert p["round"]==b["round"]==676 and b["planDigest"]==fingerprint(p)
rows,_=previous_rows(b,p)
runtime=research_runtime.identity(ROOT)
assert {k:v for k,v in runtime.items() if k!="code"}=={k:v for k,v in p["runtime"].items() if k!="code"}, "numerical runtime changed"
with TemporaryDirectory() as tmp:
    d=MigrationDistance(p,b,ROOT,Path(tmp)/"generation")
    parents=select_retained(rows,d,stable=True,boundary_round=676)
    choices,loser=turnover_result(676,parents,rows)
    eligible=turnover_candidates(676,rows)
    assert len(eligible)==7 and {r["modelId"] for g in parents.values() for r in g}<=eligible
    models=generate_models(677,parents,choices,seen_models={r["modelId"] for r in rows})
    assert [m["group"] for m in models]==["maintain"]*6+["cultivate"]*5+["explore"]
    assert models[-1]["parentId"] is None and models[-1]["origin"]=="new"
    assert len({m["modelIdentity"] for m in models})==12
    print("PASS R676 exact research-evidence selection; groups 6/5/1; one retirement",loser["id"],flush=True)
