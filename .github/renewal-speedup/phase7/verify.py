"""Measure real completed rounds; no official plan, report or cache is modified."""
import json
import sys
from pathlib import Path
from time import perf_counter
from scoped_raw import scoped_raw_identity

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
import continuous_lab as lab
import raw_racing_research as raw
from core.index_score_cache import raw_snapshot_identity,cache_key,effective_model_config
from core.selection_score_cache import digest
from core.frozen_raw_days import reader
from core.renewal_envelope import read_envelope
from core.renewal_layout import RESEARCH_YEARS
from core.research_runtime import identity
from core.renewal_generation import structure

STORE=ROOT/"data/history_cache/continuous_lab"
def main():
    data=[];by_key={}
    rounds=range(710,719)
    reports={n:json.loads((STORE/"rounds"/str(n)/"report.json").read_text()) for n in rounds}
    for n,report in reports.items():
        days={d["date"]:d["races"] for y in RESEARCH_YEARS for d in lab.read_year(report["sourceCommit"],y)}
        item={"round":n,"source":report["sourceCommit"],"raw":report["rawCommit"],"raceInput":digest(days),
              "broad":raw_snapshot_identity(ROOT,report["rawCommit"],include_grades=True),
              "scope":scoped_raw_identity(ROOT,report["rawCommit"],days)}
        data.append(item);key=(item["raceInput"],item["scope"])
        by_key.setdefault(key,[]).append(item)
        print("PHASE7 SCOPE",json.dumps(item),flush=True)
    pairs=[(a,b) for rows in by_key.values() for a,b in zip(rows,rows[1:]) if a["broad"]!=b["broad"]]
    evidence={"rounds":data,"sameScopedChangedBroadPairs":len(pairs),"verified":[]}
    if pairs:
        a,b=pairs[-1]
        days={d["date"]:d["races"] for y in RESEARCH_YEARS for d in lab.read_year(b["source"],y)}
        assert digest(days)==a["raceInput"]==b["raceInput"]
        plan=read_envelope(STORE/"renewal_sessions"/str(b["round"])/"plan.json.gz")
        assert plan["runtime"]==identity(ROOT),"runtime differs from frozen fixture"
        models=[v["model"] for v in plan["tasks"].values() if structure(v["model"])["family"]=="expanded"]
        configs=[]
        for model in models:
            cfg=model["spec"]["config"]
            if not configs or (cfg.get("raceClassMode") and not configs[0].get("raceClassMode")):
                configs.append(cfg)
            if len(configs)==2:break
        for cfg in configs:
            old=[cache_key(days,cfg,i["broad"],plan["runtime"],raw.MIN_TRAIN_ROWS) for i in (a,b)]
            new=[cache_key(days,cfg,i["scope"],plan["runtime"],raw.MIN_TRAIN_ROWS) for i in (a,b)]
            assert old[0]!=old[1] and new[0]==new[1]
            results=[]
            for i in (a,b):
                started=perf_counter()
                rows=list(raw.walk_forward_index_scores(cfg,days,reader(ROOT,i["raw"])))
                results.append({"digest":digest(rows),"races":len(rows),"seconds":round(perf_counter()-started,3)})
            assert results[0]["digest"]==results[1]["digest"] and results[0]["races"]==results[1]["races"]>0,"predicted scores changed"
            evidence["verified"].append({"rounds":[a["round"],b["round"]],"config":effective_model_config(cfg),"scores":results,
                                         "reusableSeconds":results[1]["seconds"]})
    print("PHASE7 RESULT",json.dumps(evidence,sort_keys=True),flush=True)
    Path(sys.argv[1]).write_text(json.dumps(evidence,indent=2))
    # No automatically activated optimization on insufficient evidence.
if __name__=="__main__":main()
