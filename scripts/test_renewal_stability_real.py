"""Isolated R606 real-data acceptance test.

Uses R605's frozen source/raw commits, actual incumbent, and the exact R606
planner/workers/merge/independent replay. All generated files go to a temporary
directory outside the checkout. Never dispatch operational work, persist into
the canonical store, publish a page, or change production/adoption state.
"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from core.json_io import read_json,write_json
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_layout import fingerprint,ROLES
from core.renewal_coevolution_plan import previous_rows
from core.renewal_layout import STABILITY_LAYOUT
from core.renewal_coevolution import validate_parents,common_sources
from core.renewal_operational_v2 import make_plan,with_replay,check_handoff,next_inputs
from core.renewal_round import validate_plan
from core.renewal_session import Session,incumbent_control
from core.research_runtime import identity
from core.renewal_report import prepare_records
from core.renewal_rule_public_v2 import candidate_slots

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
ROUND=606

def verify_hold():
    config=read_json(ROOT/"scripts/research_maintenance.json")
    state=read_json(STORE/"state.json")
    if config.get("pauseAfterRound")!=605 or config.get("renewalStabilityPolicyReady") is True or config.get("renewalStabilityPolicyStartRound")!=606 or state["round"]!=ROUND:
        raise RuntimeError("acceptance test must run on the unactivated R605 boundary")
    if (STORE/"renewal_sessions"/str(ROUND)).exists() or (STORE/"rounds"/str(ROUND)).exists():
        raise RuntimeError("canonical R606 must not exist")
    changed=subprocess.check_output(["git","status","--porcelain","--untracked-files=all","--","data/history_cache/continuous_lab","scripts/research_maintenance.json"],cwd=ROOT,text=True)
    if changed:raise RuntimeError("canonical state/config changed: "+changed)
    return state,config

def held_workspace(path):
    path=Path(path).resolve()
    if path==ROOT or ROOT in path.parents:
        raise ValueError("verification output must be outside checkout")
    path.mkdir(parents=True,exist_ok=True)
    return path

def frozen():
    previous=read_envelope(STORE/"renewal_sessions"/"605"/"boundary.json.gz")
    prior=Session(STORE/"renewal_sessions"/"605").plan
    rows,common=previous_rows(previous,prior)
    sources,_,_=common_sources(rows,common,stable=True)
    print("R605 FROZEN",prior["identity"],len(rows),len(common),previous["raceCounts"],flush=True)
    print("R605 COMMON SOURCES",[(x["number"],x["researchScore"]) for x in sources],flush=True)
    return previous,prior

def prepare(out):
    state,_=verify_hold()
    previous,prior=frozen()
    production=read_json(STORE/"promotion"/"production.json")
    seen=set(read_json(STORE/"renewal_initial_parents.json")["evidenceDigests"])
    for n in range(201,ROUND):
        # All historical sessions are immutable. Use the same historical model
        # exclusion set as the operational coordinator.
        seen.update(Session(STORE/"renewal_sessions"/str(n)).plan["tasks"])
    started=time.monotonic()
    p=make_plan(ROUND,previous["parents"],rule_state=previous["ruleState"],
        source_commit=prior["sourceCommit"],raw_commit=prior["rawCommit"],years=prior["years"],
        runtime=identity(ROOT),incumbent_event=production["events"][-1],root=ROOT,cache=out/"cache",
        seen_models=seen,retired=previous["retired"],
        code_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        allocation_previous=previous,previous_plan=prior)
    validate_plan(p)
    assert p["layout"]["version"]==STABILITY_LAYOUT
    assert len(p["tasks"])==12 and sum(len(t["theories"]) for t in p["tasks"].values())==144
    assert len(validate_parents(p["parents"]))==6
    assert len(p["layout"]["ruleBank"])==6
    assert len({t["ruleId"] for m in p["layout"]["models"] for t in m["theories"]})==78
    assert not {t["ruleId"] for m in p["layout"]["models"] for t in m["theories"]} & {r["ruleId"] for r in previous["ranked"]}
    assert p["generationEvidence"]["novelty"]["accepted"]==78
    evidence=p["generationEvidence"]["migrationPairs"]
    assert evidence and all(len(v["rules"])==5 for v in evidence.values())
    session=Session(out/"session",p)
    summary={"status":"plan-verified","planIdentity":p["identity"],"priorPlanIdentity":prior["identity"],
        "sourceCommit":p["sourceCommit"],"rawCommit":p["rawCommit"],"years":p["years"],
        "categoryCounts":p["layout"]["categoryCounts"],
        "parents":{r:[x["id"] for x in p["parents"][r]] for r in ROLES},
        "novelty":p["generationEvidence"]["novelty"],"migrationPairCount":len(evidence),
        "elapsedSeconds":round(time.monotonic()-started,2),"productionPromoted":False}
    write_json(out/"plan-summary.json",summary)
    print("R606 TRIAL PLAN",json.dumps(summary,ensure_ascii=False),flush=True)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
            f.write("matrix="+json.dumps({"include":[{"model":mid} for mid in session.plan["taskOrder"]]},separators=(",",":"))+"\n")
    verify_hold()

def worker(out,mid):
    verify_hold()
    session=Session(out/"session")
    if session.plan["runtime"]!=identity(ROOT):raise ValueError("trial worker runtime changed")
    started=time.monotonic()
    env=session.compute(mid,ROOT,out/"cache")
    print("R606 TRIAL WORKER",mid,len(env["result"]["records"]),round(time.monotonic()-started,2),flush=True)
    verify_hold()

def control(out):
    verify_hold()
    session=Session(out/"session")
    if session.plan["runtime"]!=identity(ROOT):raise ValueError("trial control runtime changed")
    current=read_json(STORE/"promotion"/"production.json")["events"][-1]
    if current!=session.plan["incumbentEvent"]:raise ValueError("trial incumbent changed")
    result=incumbent_control(session.plan,current,ROOT)
    write_envelope(out/"control.json.gz",{"planIdentity":session.plan["identity"],"control":result})
    verify_hold()

def finish(out):
    state,maintenance=verify_hold()
    session=Session(out/"session");p=session.plan
    if p["runtime"]!=identity(ROOT):raise ValueError("trial finish runtime changed")
    control_env=read_envelope(out/"control.json.gz")
    if control_env["planIdentity"]!=p["identity"]:raise ValueError("stale trial control")
    c=control_env["control"];result=session.finish(c)
    import continuous_lab as lab
    import logic_lab as old
    import promotion_gate as gate
    import production_replay as projection
    from core.frozen_raw_days import reader
    from core.renewal_inference import verify_replay
    from core.renewal_handoff import stage,validate
    from core.renewal_persistence import persist
    from build_lab_dashboard import previous_models,theory_numbers
    from core.renewal_cultivation import coevolution_sources
    days=[d for y in p["years"] for d in lab.read_year(p["sourceCommit"],y)]
    winner=result["selected"];mid=winner["modelId"]
    expected=read_envelope(session.path(mid))["result"]["records"][winner["id"]]
    proof=verify_replay(p["tasks"][mid]["model"],winner["bestRule"],days,expected,reader(ROOT,p["rawCommit"]),parallel=True)
    result=with_replay(p,result,proof)
    check_handoff(p,result)
    proof.update(planIdentity=p["identity"],boundaryDigest=fingerprint(result),modelId=mid,productionPromoted=False)
    baseline={}
    for d in days:
        t=baseline.setdefault(d["date"][:4],old.bucket())
        for r in d["races"]:
            if not lab.excluded(r):old.add(t,projection.baseline(r),r["result"])
    current=p["incumbentEvent"]
    incumbent={**c["record"],"spec":current.get("spec"),"predictionFingerprints":c["provenance"]["fingerprints"]}
    public_plan,report=prepare_records(p,result,incumbent,baseline,proof)
    assert len(candidate_slots(public_plan))==144
    nxt=next_inputs(607,result)
    assert len(validate_parents(nxt["parents"]))==6 and nxt["rule_state"]["nextRound"]==607
    choices=coevolution_sources(607,nxt["parents"],result["ranked"])
    models=previous_models(result,nxt["parents"],choices,theory_numbers(606,public_plan),stable=True)
    assert len(models)==12 and all(m["theoryNumber"] for m in models)
    assert len({m["theoryNumber"] for m in models})==12
    sys.path.insert(0,str(ROOT/".github/pages"))
    from candidate_lineage import coevolution_meta,validate_candidate_matrix
    from parent_rule_display import annotate_coevolution
    prior,prior_plan=frozen()
    prior_public=read_json(STORE/"rounds"/"605"/"plan.json")
    meta=coevolution_meta(p,public_plan,prior,prior_public)
    validate_candidate_matrix(606,meta,result["ranked"])
    renewal={"parents":{r:[{"id":x["id"],"modelId":x["modelId"]} for x in nxt["parents"][r]] for r in ROLES},"previousModels":models}
    annotate_coevolution(renewal,606,p,result,STORE)
    cfg=read_json(STORE/"promotion"/"production.json")
    hist=gate.historical_gate(report["champion"],report,current)
    assert hist["checks"]==result["adoption"]["checks"]
    status=gate.adoption_status(report["champion"],hist,current,cfg,gate.today())
    transaction="not-attempted"
    if status=="qualified":
        # Trial only: no proposed or active promotion. Confirm unresolved
        # qualification cannot advance canonical state.
        try:stage(p,result,incumbent,baseline,proof,state,cfg)
        except ValueError as exc:
            if "qualified candidate requires verified adoption preflight" not in str(exc):raise
        else:raise AssertionError("qualification without preflight was accepted")
        transaction="qualified-blocked-without-preflight"
    else:
        bundle=stage(p,result,incumbent,baseline,proof,state,cfg)
        validate(bundle,state,cfg)
        temporary=out/"temporary-store"
        write_json(temporary/"state.json",state)
        write_json(temporary/"promotion"/"production.json",cfg)
        try:persist(temporary,bundle,maintenance)
        except ValueError as exc:
            if "maintenance hold" not in str(exc):raise
        else:raise AssertionError("held transaction was accepted")
        assert read_json(temporary/"state.json")==state
        # Exercise the exact persistence path ONLY under the sandbox store.
        simulated={**maintenance,"pauseAfterRound":None,"renewalCoevolutionReady":True,"renewalCoevolutionStartRound":601,"renewalStabilityPolicyStartRound":606,"renewalStabilityPolicyReady":True}
        persist(temporary,bundle,simulated)
        assert read_json(temporary/"state.json")["round"]==607
        assert read_json(temporary/"promotion"/"production.json")==cfg
        transaction="temporary-store-verified"
    summary={"status":"verified","planIdentity":p["identity"],"candidateCount":len(result["ranked"]),
        "workerCount":result["workerCount"],"raceCounts":result["raceCounts"],
        "exactPicksVerified":proof["exactPicksVerified"],"winnerNumber":winner["number"],
        "researchScore":winner["researchScore"],"validationScore":winner["validationScore"],
        "parents":{r:[x["number"] for x in result["parents"][r]] for r in ROLES},
        "nextCultivation":sorted(choices),"adoptionChecks":hist["checks"],"adoptionStatus":status,
        "transaction":transaction,"productionPromoted":False}
    write_json(out/"verification-summary.json",summary)
    write_json(out/"public-plan.json",public_plan)
    write_json(out/"public-report.json",report)
    print("R606 TRIAL VERIFIED",json.dumps(summary,ensure_ascii=False),flush=True)
    verify_hold()

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("phase",choices=("inspect","prepare","worker","control","finish"))
    cli.add_argument("out",type=Path)
    cli.add_argument("--model")
    a=cli.parse_args();out=held_workspace(a.out)
    if a.phase=="inspect":
        verify_hold();frozen()
    elif a.phase=="prepare":prepare(out)
    elif a.phase=="worker":worker(out,a.model)
    elif a.phase=="control":control(out)
    else:finish(out)
