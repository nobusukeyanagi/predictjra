"""Stage a complete round handoff; do not modify canonical research or adoption.

The caller must commit the entire verified bundle as one transaction, after
rechecking the live maintenance boundary, state and incumbent. A qualified
candidate needs a separately verified adoption event; absence of that event
must never be treated as a completed round unless the existing adoption gate
identifies the same already registered, future-effective theory.
"""
from copy import deepcopy
from .renewal_layout import fingerprint,ROLES,heat_for_round,parent_slot_count
from .renewal_report import prepare_records
from .renewal_session import prepare_inputs

VERSION="renewal-handoff-v1"

def parent_shape(boundary):
    from .renewal_layout import COEVOLUTION_LAYOUTS, STABILITY_POLICY_START
    if boundary.get("layoutVersion") in COEVOLUTION_LAYOUTS:
        from .renewal_coevolution import validate_parents
        return True,len(validate_parents(boundary["parents"],boundary["round"]))
    count=parent_slot_count(boundary["parents"])
    return count==1,3*count

def stage(plan,boundary,incumbent,baseline,proof,state,production,*,verified_event=None,decision_day=None):
    import promotion_gate as gate
    n=plan["round"]
    if state.get("round")!=n or n<201:raise ValueError("state/round mismatch")
    current=gate.comparison_incumbent(production)
    if current["id"]!=incumbent["id"] or (plan.get("incumbentEvent") is not None and current!=plan["incumbentEvent"]):
        raise ValueError("incumbent changed")
    pp,report=prepare_records(plan,boundary,incumbent,baseline,proof)
    winner=report["champion"]
    hist=gate.historical_gate(winner,report,current)
    if hist["checks"]!=boundary["adoption"]["checks"]:raise ValueError("adoption mismatch")
    day=decision_day if decision_day is not None else gate.today()
    status=gate.adoption_status(winner,hist,current,production,day)
    cfg=deepcopy(production)
    effective=None
    if status=="qualified":
        if not verified_event:raise ValueError("qualified candidate requires verified adoption preflight")
        event=deepcopy(verified_event)
        if (event.get("event")!="promote" or event.get("id")!=winner["id"] or event.get("spec")!=winner["spec"]
            or event.get("reason",{}).get("round")!=n or event["reason"].get("sourceCommit")!=plan["sourceCommit"]
            or event["reason"].get("historical")!=hist or not event.get("runtimeManifest") or not event.get("codeDigest")
            or not event.get("eventId") or not event.get("effectiveDate") or (event.get("previous") or {}).get("id")!=current["id"]):
            raise ValueError("invalid verified event")
        if any(e.get("eventId")==event["eventId"] or e["id"]==event["id"] for e in cfg["events"]):
            raise ValueError("duplicate adoption")
        if event["effectiveDate"]<=day or any(e["effectiveDate"]>event["effectiveDate"] for e in cfg["events"]):
            raise ValueError("invalid adoption effective date")
        cfg["events"].append(event)
        effective=event["effectiveDate"];status="promoted"
    elif verified_event is not None:
        raise ValueError("unexpected adoption event")
    # "pending" is a legitimate, non-promoting outcome while a previously
    # registered event is scheduled. Keep the report and decision, continue
    # research, and do not modify production. Other unresolved states remain
    # fail-closed: missing comparison or implementation evidence is not safe.
    if status=="pending" and not (winner["id"]==current["id"] and any(e["id"]==winner["id"] and e["effectiveDate"]>day for e in production["events"])):
        raise ValueError("pending adoption without a scheduled event")
    if status not in ("not_qualified","previously_adopted","adopted","promoted","pending"):
        raise ValueError("unresolved adoption status: "+status)
    # Only an actual verified event may change the incumbent.
    decision={"mode":"historical-only","id":winner["id"],"round":n,"sourceCommit":plan["sourceCommit"],
              "status":status,"historical":hist,"effectiveDate":effective,"historicalScore":winner["score"],
              "historicalResults":{k:{"candidate":winner[k],"baseline":report["baseline"][k]} for k in ("development","check")},
              "productionPromoted":status in ("promoted","adopted")}
    report["productionPromoted"]=decision["productionPromoted"]
    inputs=prepare_inputs(n+1,None,boundary)
    single,expected=parent_shape(boundary)
    if len({p["modelId"] for role in ROLES for p in inputs["parents"][role]})!=expected:
        raise ValueError("next parent models not distinct")
    next_state={"version":state["version"],"round":n+1,"years":list(plan["years"]),
                "reports":[*state.get("reports",[]),f"data/history_cache/continuous_lab/rounds/{n}/report.json"][-2:]}
    # No plan or inference is created for the next round here.
    bundle={"version":VERSION,"round":n,"heat":heat_for_round(n,single),"stateBefore":fingerprint(state),
            "productionBefore":fingerprint(production),"planIdentity":plan["identity"],
            "plan":pp,"report":report,"boundary":deepcopy(boundary),"decision":decision,
            "production":cfg,"nextState":next_state,"nextHeat":heat_for_round(n+1,single),
            "nextInputsDigest":fingerprint(inputs)}
    bundle["identity"]=fingerprint(bundle)
    return bundle

def validate(bundle,state,production):
    if bundle["version"]!=VERSION or bundle["identity"]!=fingerprint({k:v for k,v in bundle.items() if k!="identity"}):
        raise ValueError("handoff checksum mismatch")
    if bundle["stateBefore"]!=fingerprint(state) or bundle["productionBefore"]!=fingerprint(production):
        raise ValueError("stale handoff; state or adoption changed")
    n=bundle["round"]
    if state["round"]!=n or bundle["nextState"]["round"]!=n+1 or bundle["nextHeat"]!=heat_for_round(n+1,parent_shape(bundle["boundary"])[0]):
        raise ValueError("invalid next round")
    if bundle["planIdentity"]!=bundle["boundary"]["planIdentity"] or bundle["report"]["planIdentity"]!=bundle["planIdentity"]:
        raise ValueError("invalid handoff provenance")
    if bundle["report"].get("ruleMode")=="shared-v2" and bundle["report"]["renewalBoundaryDigest"]!=fingerprint(bundle["boundary"]):
        raise ValueError("invalid v2 boundary digest")
    if bundle["nextInputsDigest"]!=fingerprint(prepare_inputs(n+1,None,bundle["boundary"])):
        raise ValueError("invalid next parent snapshot")
    return bundle
