"""Exact combined speedup verification; never write canonical round data."""
import hashlib
import importlib.util
import json
import os
import pickle
import shutil
import sys
from pathlib import Path
from contextlib import nullcontext
from time import perf_counter
from unittest.mock import patch

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
from core.renewal_envelope import read_envelope
from core.renewal_layout import fingerprint
from core import research_runtime
from core.renewal_generation import structure
from core.renewal_round import worker
from core.renewal_session import Session,check_worker
from core.renewal_coevolution_plan import Novelty,previous_rows
import raw_racing_research as raw

STAGE=ROOT/".github/renewal-speedup/phase345-next"
ROUND=642
STORE=ROOT/"data/history_cache/continuous_lab"

def helper(name):
    p=ROOT/".github/renewal-speedup"/name/"verify.py"
    s=importlib.util.spec_from_file_location("verify_"+name,p)
    mod=importlib.util.module_from_spec(s)
    s.loader.exec_module(mod)
    mod.ROUND=ROUND
    return mod

def fixture():
    plan=read_envelope(STORE/"renewal_sessions"/str(ROUND)/"plan.json.gz")
    boundary=read_envelope(STORE/"renewal_sessions"/str(ROUND)/"boundary.json.gz")
    report=json.loads((STORE/"rounds"/str(ROUND)/"report.json").read_text())
    assert plan["round"]==ROUND and report["planIdentity"]==plan["identity"]
    assert report["candidateCount"]==144 and boundary["planDigest"]==fingerprint(plan)
    assert json.loads((STORE/"state.json").read_text())["round"]>ROUND
    return plan,boundary

def novelty(mode,plan,boundary,work):
    h=helper("phase3")
    previous=read_envelope(STORE/"renewal_sessions"/str(ROUND-1)/"boundary.json.gz")
    previous_plan=read_envelope(STORE/"renewal_sessions"/str(ROUND-1)/"plan.json.gz")
    prior,common=previous_rows(previous,previous_plan)
    models=[{k:v for k,v in m.items() if k!="theories"} for m in plan["layout"]["models"]]
    seed=work/"seed"
    if mode=="baseline":
        warm=ROOT/".ci-renewal-cache"/"generation"
        if warm.is_dir():shutil.copytree(warm,seed)
        else:seed.mkdir(parents=True)
        n=Novelty(models,plan["sourceCommit"],plan["rawCommit"],ROOT,seed,strict_common=True)
        started=perf_counter()
        assert n.prime_samples(),"parallel sample preparation unavailable"
        print("PREFETCH SECONDS",round(perf_counter()-started,3),flush=True)
        # This is an internally generated, same-run file, never external input.
        with (work/"samples.pkl").open("wb") as f:
            pickle.dump((n.coverage,n.prefetched_samples),f,protocol=pickle.HIGHEST_PROTOCOL)
        del n
    with (work/"samples.pkl").open("rb") as f:
        coverage,samples=pickle.load(f)
    cache=work/(mode+"-generation")
    shutil.copytree(seed,cache)
    metrics,vectors=h.evaluate(h.ObservedNovelty,models,plan,boundary,prior,common,coverage,samples,cache)
    if mode=="candidate":
        assert Novelty.sample_contexts.cache_info().hits>0
        metrics["contextCache"]=dict(Novelty.sample_contexts.cache_info()._asdict())
        Novelty.sample_contexts.cache_clear()
    return {"metrics":metrics,"vectors":[[list(k),v] for k,v in sorted(vectors.items())],
            "novelty":plan["generationEvidence"]["novelty"],"theories":144}

def fit_worker(mode,plan,paths,jobs,work):
    h=helper("phase45")
    eligible=[mid for mid,t in plan["tasks"].items()
              if structure(t["model"])["family"]=="expanded"
              and t["model"]["spec"]["config"].get("algorithm")=="logistic"]
    assert eligible and raw.parallel_fit_available() and h.parallel_capacity()
    mid=max(eligible,key=lambda m:(h.job_seconds(jobs,m),m))
    expected=check_worker(plan,mid,read_envelope(paths[mid]))
    calls=0;parallel_calls=0;fit_seconds=0.0
    original=raw.fit_index_pair
    def measured(config,x,wins,places,**kw):
        nonlocal calls,parallel_calls,fit_seconds
        start=perf_counter()
        result=original(config,x,wins,places,**kw)
        if config.get("algorithm")=="logistic":
            calls+=1;parallel_calls+=int(kw.get("worker_logistic",False))
            fit_seconds+=perf_counter()-start
        return result
    cache=work/(mode+"-worker-cache")
    cache.mkdir()
    start=perf_counter()
    with patch.object(raw,"fit_index_pair",measured):
        actual=worker(plan,mid,ROOT,cache)
    elapsed=perf_counter()-start
    assert check_worker(plan,mid,actual)==expected,"worker differs from complete frozen result"
    assert calls>0 and parallel_calls==(calls if mode=="candidate" else 0)
    return {"model":mid,"seconds":round(elapsed,3),"fitSeconds":round(fit_seconds,3),
            "fits":calls,"parallelFits":parallel_calls,"theories":len(actual["result"]["records"]),
            "races":sum(map(len,actual["result"]["coverage"].values())),"digest":fingerprint(actual)}

def combine(mode,plan,boundary,paths,control,work):
    session=Session(work/(mode+"-merge"),plan)
    start=perf_counter()
    for _,f in sorted(paths.items()):session.accept_file(f)
    if mode=="candidate":
        # No previously authenticated, byte-identical checkpoint may be
        # decompressed a second time. Merge's own checks remain in place.
        with patch("core.renewal_session.read_envelope_bytes",side_effect=AssertionError("redundant checkpoint decoding")):
            actual=session.finish(control)
    else:actual=session.finish(control)
    elapsed=perf_counter()-start
    for k in ("ranked","selected","parents","raceCounts","planIdentity","planDigest"):
        assert actual[k]==boundary[k],"boundary differs: "+k
    return {"seconds":round(elapsed,3),"digest":fingerprint(actual),
            "models":len(paths),"theories":len(actual["ranked"])}

def run(mode,work,artifact,incumbent,jobsfile):
    plan,boundary=fixture()
    actual_runtime=research_runtime.identity(ROOT)
    if mode=="baseline":
        assert actual_runtime==plan["runtime"],"baseline is not exact R642 runtime"
    else:
        expected=json.loads((work/"baseline.json").read_text())
        assert expected["runtime"]==plan["runtime"]
        assert actual_runtime["code"]!=plan["runtime"]["code"]
        assert {k:v for k,v in actual_runtime.items() if k!="code"}=={k:v for k,v in plan["runtime"].items() if k!="code"}
    h=helper("phase45")
    paths=h.paths(artifact,plan)
    control=h.control_input(incumbent,plan)
    jobs=json.loads(jobsfile.read_text())["jobs"]
    # In the isolated candidate process only, keep the frozen provenance and
    # cache keys for an apples-to-apples comparison. Production guards and
    # runtime identity computation are never changed or bypassed.
    with patch.object(research_runtime,"identity",return_value=plan["runtime"]) if mode=="candidate" else nullcontext():
        a=novelty(mode,plan,boundary,work)
        b=fit_worker(mode,plan,paths,jobs,work)
        c=combine(mode,plan,boundary,paths,control,work)
    result={"round":ROUND,"plan":plan["identity"],"runtime":actual_runtime,"novelty":a,"worker":b,"merge":c}
    (work/(mode+".json")).write_text(json.dumps(result,indent=2)+"\n")
    print(mode,"PASS exact plan generation, real worker and full boundary",flush=True)

def proof(work):
    b,c=[json.loads((work/(m+".json")).read_text()) for m in ("baseline","candidate")]
    assert b["plan"]==c["plan"] and b["round"]==c["round"]==ROUND
    for k in ("vectors","novelty","theories"):assert b["novelty"][k]==c["novelty"][k],k
    assert b["worker"]["digest"]==c["worker"]["digest"] and b["worker"]["fits"]==c["worker"]["fits"]
    assert b["merge"]["digest"]==c["merge"]["digest"] and c["merge"]["theories"]==144 and c["merge"]["models"]==12
    proof={"status":"exact-match","round":ROUND,"run":os.environ["GITHUB_RUN_ID"],"plan":b["plan"],
        "patch":hashlib.sha256((STAGE/"combined.patch").read_bytes()).hexdigest(),
        "verifier":hashlib.sha256((STAGE/"verify.py").read_bytes()).hexdigest(),
        "baselineRuntime":fingerprint(b["runtime"]),"candidateRuntime":fingerprint(c["runtime"]),
        "equalVectors":len(b["novelty"]["vectors"]),"theories":144,"models":12,
        "worker":{k:v for k,v in c["worker"].items() if k!="digest"},
        "timing":{"novelty":[b["novelty"]["metrics"]["seconds"],c["novelty"]["metrics"]["seconds"]],
                  "worker":[b["worker"]["seconds"],c["worker"]["seconds"]],
                  "fit":[b["worker"]["fitSeconds"],c["worker"]["fitSeconds"]],
                  "merge":[b["merge"]["seconds"],c["merge"]["seconds"]]}}
    (work/"verified.json").write_text(json.dumps(proof,indent=2)+"\n")
    print(json.dumps(proof,indent=2),flush=True)
    phases=("novelty","worker","merge")
    assert sum(proof["timing"][p][1] for p in phases)<sum(proof["timing"][p][0] for p in phases),"combined candidate did not reduce elapsed time; do not activate"

if __name__=="__main__":
    os.environ.pop("GITHUB_OUTPUT",None)
    mode=sys.argv[1];work=Path(sys.argv[2])
    if mode=="proof":proof(work)
    else:run(mode,work,*map(Path,sys.argv[3:]))
