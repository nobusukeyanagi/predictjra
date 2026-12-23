"""R631 phase 4/5 experiments. Never modify the production research store.

Run either mode against the original R631 Actions artifacts. The experiments
use the existing frozen runtime and temporary checkpoints; only JSON reports
are exported. A measured improvement is not an activation authorization.
"""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
import json
import os
import re
import sys

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
from core.renewal_envelope import read_envelope, read_envelope_bytes, write_envelope
from core.renewal_generation import structure
from core.renewal_layout import fingerprint
from core.renewal_novelty_prefetch import parallel_capacity
from core.renewal_round import worker, merge
from core.renewal_session import Session, check_worker
from core.research_runtime import identity

ROUND=631
STORE=ROOT/"data/history_cache/continuous_lab"


def fixture():
    state=json.loads((STORE/"state.json").read_text())
    assert state["round"]>ROUND,"R631 has not completed"
    session=STORE/"renewal_sessions"/str(ROUND)
    plan=read_envelope(session/"plan.json.gz")
    boundary=read_envelope(session/"boundary.json.gz")
    report=json.loads((STORE/"rounds"/str(ROUND)/"report.json").read_text())
    assert plan["round"]==ROUND and boundary["planIdentity"]==plan["identity"]
    assert boundary["planDigest"]==fingerprint(plan)
    assert report["planIdentity"]==plan["identity"] and report["candidateCount"]==144
    assert plan["runtime"]==identity(ROOT),"not the exact frozen R631 numerical runtime"
    return plan,boundary,report


def paths(folder,plan):
    found={}
    for path in sorted(folder.rglob("*.json.gz")):
        mid=path.name.removesuffix(".json.gz")
        if mid not in plan["tasks"] or mid in found:
            raise ValueError("unexpected or duplicate R631 worker artifact: "+path.name)
        found[mid]=path
    if set(found)!=set(plan["tasks"]):
        raise ValueError("complete R631 worker artifacts required")
    return found


def control_input(folder,plan):
    from renewal_operational import check_control
    files=sorted(folder.rglob("*.json.gz"))
    if len(files)!=1:raise ValueError("one exact incumbent artifact required")
    return check_control(plan,plan["incumbentEvent"],read_envelope(files[0]))


def job_seconds(jobs,mid):
    for job in jobs:
        if job["name"]=="worker ("+mid+")":
            for step in job.get("steps",[]):
                if step["name"]=="Check live stop switch and compute missing model" and step.get("completed_at"):
                    from datetime import datetime
                    parse=lambda s:datetime.fromisoformat(s.replace("Z","+00:00"))
                    return (parse(step["completed_at"])-parse(step["started_at"])).total_seconds()
    return 0


def concurrent_logistic_fit(raw,original,config,x,wins,places,*,parallel=None):
    """Worker-only candidate: same separate estimators, data and thread env."""
    if config.get("algorithm","histogram")!="logistic" or parallel is False:
        return original(config,x,wins,places,parallel=parallel)
    w,p=raw.index_estimators(config)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(w.fit,x,wins)
        b=pool.submit(p.fit,x,places)
        a.result();b.result()
    return w,p


def phase4(plan,worker_paths,jobs,work):
    import raw_racing_research as raw
    eligible=[mid for mid,task in plan["tasks"].items()
              if structure(task["model"])["family"]=="expanded"
              and task["model"]["spec"]["config"].get("algorithm")=="logistic"]
    if not eligible:return {"status":"not-applicable","reason":"no expanded logistic model in R631"}
    if not parallel_capacity() or not raw.parallel_fit_available():
        return {"status":"not-applicable","reason":"runner capacity inadequate"}
    mid=max(eligible,key=lambda m:(job_seconds(jobs,m),m))
    reference=check_worker(plan,mid,read_envelope(worker_paths[mid]))
    original=raw.fit_index_pair

    def run(label,use_candidate):
        calls=0;fit_seconds=0.0
        def measured(config,x,wins,places,*,parallel=None):
            nonlocal calls,fit_seconds
            tick=perf_counter()
            if use_candidate:
                result=concurrent_logistic_fit(raw,original,config,x,wins,places,parallel=parallel)
            else:result=original(config,x,wins,places,parallel=parallel)
            fit_seconds+=perf_counter()-tick;calls+=1
            return result
        cache=work/label
        cache.mkdir()
        start=perf_counter()
        with patch.object(raw,"fit_index_pair",measured):
            actual=worker(plan,mid,ROOT,cache)
        elapsed=perf_counter()-start
        check_worker(plan,mid,actual)
        assert actual==reference,label+" differs from the complete frozen worker result"
        assert calls>0,"must exercise real model fits"
        return {"seconds":round(elapsed,3),"fitSeconds":round(fit_seconds,3),"fitCalls":calls}

    baseline=run("serial",False)
    candidate=run("concurrent",True)
    assert baseline["fitCalls"]==candidate["fitCalls"]
    records=reference["result"]["records"]
    return {"status":"exact-match","model":mid,"modelCountEligible":len(eligible),
            "workerProductionSeconds":job_seconds(jobs,mid),"theories":len(records),
            "races":sum(map(len,reference["result"]["coverage"].values())),
            "baseline":baseline,"candidate":candidate,
            "secondsSaved":round(baseline["seconds"]-candidate["seconds"],3)}


def merge_variant(plan,worker_paths,control,directory,reuse):
    session=Session(directory,plan)
    start=perf_counter()
    if not reuse:
        for mid,path in sorted(worker_paths.items()):
            session.accept_file(path)
        result=session.finish(control)
    else:
        # Same authentication and checkpoint persistence. Within this same
        # invocation, keep the verified envelopes in memory for merge.
        verified={}
        for mid,path in sorted(worker_paths.items()):
            data=path.read_bytes()
            envelope=check_worker(plan,mid,read_envelope_bytes(data))
            session._accept_verified(mid,envelope,data)
            verified[mid]=envelope
        if set(verified)!=set(plan["tasks"]):raise ValueError("incomplete verified workers")
        result=merge(plan,[verified[mid] for mid in sorted(verified)],control)
        write_envelope(directory/"boundary.json.gz",result)
    return result,round(perf_counter()-start,3)


def replay_three(model,rule,days,read_day=None):
    """Finalize-only candidate: three independent annual replay processes.

    No changed numerical thread environment, no cached research predictions,
    no splitting of the chronology of an expanded model.
    """
    import continuous_lab as lab
    from core.renewal_inference import _replay_annual
    assert structure(model)["family"]!="expanded"
    assert len({d["date"] for d in days})==len(days)
    assert all(lab.complete_day(d) for d in days)
    annual={}
    for d in sorted(days,key=lambda d:d["date"]):
        annual.setdefault(d["date"][:4],[]).append(d)
    assert len(annual)>=3
    batches=sorted(annual.values(),key=lambda ds:(-sum(len(d["races"]) for d in ds),ds[0]["date"]))
    result={}
    with ProcessPoolExecutor(max_workers=3,mp_context=get_context("spawn")) as pool:
        futures=[pool.submit(_replay_annual,model,rule,batch) for batch in batches]
        for f in futures:
            rows=f.result()
            if result.keys() & rows.keys():raise ValueError("duplicate annual replay race")
            result.update(rows)
    expected={r["raceId"] for d in days for r in d["races"] if not lab.excluded(r)}
    if set(result)!=expected:raise ValueError("incomplete independent replay")
    return result


def phase5(plan,boundary,report,worker_paths,control,work):
    import continuous_lab as lab
    from core import renewal_inference as inference
    from core.frozen_raw_days import reader
    baseline,base_sec=merge_variant(plan,worker_paths,control,work/"merge-baseline",False)
    candidate,cand_sec=merge_variant(plan,worker_paths,control,work/"merge-candidate",True)
    assert candidate==baseline,"merge differs from ordinary checkpoint validation"
    for key in ("ranked","selected","parents","raceCounts","planIdentity","planDigest"):
        assert baseline[key]==boundary[key],"merge differs from recorded R631: "+key
    result={"status":"exact-match","merge":{"baselineSeconds":base_sec,
            "candidateSeconds":cand_sec,"secondsSaved":round(base_sec-cand_sec,3),
            "theories":len(baseline["ranked"]),"models":len(worker_paths)}}
    ranked=report["ranked"]
    entry=next((r for r in ranked if structure(plan["tasks"][r["modelId"]]["model"])["family"]!="expanded"),None)
    if entry is None or not parallel_capacity():
        result["replay"]={"status":"not-applicable","reason":"no selection model or runner capacity inadequate"}
        return result
    mid=entry["modelId"];task=plan["tasks"][mid]
    rule=next(t["policy"] for t in task["theories"] if t["id"]==entry["id"])
    expected=check_worker(plan,mid,read_envelope(worker_paths[mid]))["result"]["records"][entry["id"]]
    days=[d for y in plan["years"] for d in lab.read_year(plan["sourceCommit"],y)]
    if len(plan["years"])<3 or any(not lab.complete_day(d) for d in days):
        result["replay"]={"status":"not-applicable","reason":"incomplete annual data"}
        return result
    tick=perf_counter()
    proof=inference.verify_replay(task["model"],rule,days,expected,reader(ROOT,plan["rawCommit"]),parallel=True)
    base_sec=round(perf_counter()-tick,3)
    tick=perf_counter()
    with patch.object(inference,"parallel_replay",replay_three):
        alternative=inference.verify_replay(task["model"],rule,days,expected,reader(ROOT,plan["rawCommit"]),parallel=True)
    cand_sec=round(perf_counter()-tick,3)
    assert alternative==proof,"independent replay proof differs"
    selected=entry["id"]==boundary["selected"]["id"]
    if selected:
        recorded=boundary["independentReplay"]
        assert all(recorded[k]==v for k,v in proof.items()),"replay differs from confirmed selected theory"
    result["replay"]={"status":"exact-match","model":mid,"theory":entry["id"],
        "isSelectedTheory":selected,"races":proof["exactPicksVerified"],
        "baselineSeconds":base_sec,"candidateSeconds":cand_sec,"secondsSaved":round(base_sec-cand_sec,3),
        "baselineProcesses":2,"candidateProcesses":3}
    return result


def main():
    os.environ.pop("GITHUB_OUTPUT",None)
    mode,artifact,incumbent,jobs_file,work_path,out_path=sys.argv[1:]
    plan,boundary,report=fixture()
    work=Path(work_path)
    work.mkdir(parents=True,exist_ok=False)
    worker_paths=paths(Path(artifact),plan)
    jobs=json.loads(Path(jobs_file).read_text())["jobs"]
    if mode=="phase4":
        result=phase4(plan,worker_paths,jobs,work)
    elif mode=="phase5":
        result=phase5(plan,boundary,report,worker_paths,control_input(Path(incumbent),plan),work)
    else:raise ValueError("unknown phase")
    result.update(phase=mode,round=ROUND,plan=plan["identity"],runtime=fingerprint(plan["runtime"]))
    Path(out_path).write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2),flush=True)


if __name__=="__main__":
    main()
