"""Regression: a scheduled adoption must never block a verified research handoff."""
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from core.json_io import read_json,write_json
from core.renewal_persistence import persist
from core.renewal_layout import STABILITY_POLICY_START
from core import renewal_handoff as handoff
from core.renewal_layout import ROLES
import promotion_gate as gate

DAY="2026-12-24"
plan={"round":684,"sourceCommit":"source","identity":"frozen","years":[2020,2025]}
state={"version":"continuous-v1","round":684,"reports":[]}
event={"event":"promote","id":"incumbent","effectiveDate":"2026-12-25","spec":{"family":"index"}}
production={"events":[event]}
current=gate.comparison_incumbent(production)
winner={"id":"candidate","spec":{"family":"index"},"score":80,"development":{},"check":{}}
parents={role:[{"modelId":role+"-1"}] for role in ROLES}
report={"planIdentity":"frozen","champion":winner,"baseline":{"development":{},"check":{}}}
checks={"researchImprovement":True,"checkImprovement":True}
original=deepcopy(production)

def build(hist,*,candidate=winner,day=DAY,verified_event=None,forced_status=None):
    boundary={"planIdentity":"frozen","adoption":{"checks":hist["checks"]}}
    args=(plan,boundary,current,{}, {},state,production)
    with patch.object(handoff,"prepare_records",return_value=(plan,{**deepcopy(report),"champion":candidate})), \
         patch.object(handoff,"prepare_inputs",return_value={"parents":parents}), \
         patch.object(handoff,"parent_shape",return_value=(True,len(ROLES))), \
         patch.object(gate,"historical_gate",return_value=hist):
        if forced_status:
            with patch.object(gate,"adoption_status",return_value=forced_status):
                return handoff.stage(*args,decision_day=day,verified_event=verified_event)
        return handoff.stage(*args,decision_day=day,verified_event=verified_event)

def rejects(msg,**kwargs):
    try:build(**kwargs)
    except ValueError as exc:assert msg in str(exc),str(exc)
    else:raise AssertionError("expected rejection: "+msg)

passed={"passed":True,"checks":checks}
bundle=build(passed,candidate={**winner,"id":"incumbent"})
assert bundle["decision"]["status"]=="pending"
assert bundle["decision"]["historical"]==passed
assert bundle["decision"]["effectiveDate"] is None
assert bundle["decision"]["productionPromoted"] is False
assert bundle["report"]["productionPromoted"] is False
assert bundle["nextState"]["round"]==685
assert bundle["production"]==original==production
# Exercise the real persistence/validation path in a disposable store.
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    write_json(root/"state.json",state)
    write_json(root/"promotion"/"production.json",production)
    maintenance={"renewalOperationalReady":True,"renewalCoevolutionReady":True,
                 "renewalCoevolutionStartRound":601,"renewalRuleV2Ready":True,
                 "renewalStabilityPolicyReady":True,"renewalStabilityPolicyStartRound":STABILITY_POLICY_START}
    with patch.object(handoff,"prepare_inputs",return_value={"parents":parents}), \
         patch.object(handoff,"parent_shape",return_value=(True,len(ROLES))):
        persist(root,bundle,maintenance)
    assert read_json(root/"state.json")["round"]==685
    assert read_json(root/"promotion"/"production.json")==original
    assert read_json(root/"promotion"/"decisions"/"684.json")["status"]=="pending"
    assert read_json(root/"rounds"/"684"/"report.json")==bundle["report"]
# The already scheduled theory may also recur without another promotion.
assert build(passed,candidate={**winner,"id":"incumbent"})["decision"]["status"]=="pending"
assert build({"passed":False,"checks":{**checks,"checkImprovement":False}})["decision"]["status"]=="not_qualified"
rejects("unexpected adoption event",hist=passed,candidate={**winner,"id":"incumbent"},verified_event=event)
rejects("requires verified adoption preflight",hist=passed)
proposed={"event":"promote","id":winner["id"],"spec":winner["spec"],"eventId":"test-new",
          "effectiveDate":"2026-12-25","codeDigest":"verified","runtimeManifest":{"verified":True},
          "previous":{"id":current["id"]},"reason":{"round":684,"sourceCommit":"source","historical":passed}}
result=build(passed,verified_event=proposed)
assert result["decision"]["status"]=="promoted"
assert result["production"]["events"]==[event,proposed]
assert result["nextState"]["round"]==685 and production==original
assert gate.active_for(DAY,result["production"])["id"]==gate.LEGACY["id"]
assert gate.active_for("2026-12-25",result["production"])["id"]==winner["id"]
assert gate.comparison_incumbent(result["production"])["id"]==winner["id"]
rejects("invalid adoption effective date",hist=passed,verified_event={**proposed,"effectiveDate":DAY})
rejects("requires verified adoption preflight",hist=passed,day="2026-12-25")
rejects("pending adoption without a scheduled event",hist=passed,day="2026-12-25",forced_status="pending")
rejects("unresolved adoption status: comparison_pending",hist={"passed":False,"checks":{**checks,"checkImprovement":None}})
rejects("unresolved adoption status: implementation_pending",hist=passed,candidate={**winner,"spec":{"family":"renewal"}})
print("PASS scheduled adoption preserves decision, production and research continuity; unresolved evidence fails closed")

# new_event cannot backdate or displace a later scheduled date. All writes stay isolated.
with TemporaryDirectory() as tmp:
    path=Path(tmp)/"production.json"
    cfg=deepcopy(production)
    with patch.object(gate,"CONFIG",path),patch.object(gate,"today",return_value=DAY),patch.object(gate,"write",side_effect=write_json),patch.object(gate,"lab") as lab:
        lab.return_value.sha.return_value="0123456789abcdef"
        e=gate.new_event(cfg,winner,current,[{"date":"2026-12-24","races":[{}]}],"promote",{"round":684})
        assert e["effectiveDate"]=="2026-12-25"
        later={"id":"later","spec":{"family":"index"}}
        assert gate.new_event(cfg,later,e,[{"date":"2026-12-28","races":[{}]}],"promote",{"round":685})["effectiveDate"]=="2026-12-29"
        final={"id":"final","spec":{"family":"index"}}
        assert gate.new_event(cfg,final,cfg["events"][-1],[],"promote",{"round":686})["effectiveDate"]=="2026-12-29"
        assert gate.active_for("2026-12-25",cfg)["id"]==winner["id"]
        assert gate.active_for("2026-12-29",cfg)["id"]==final["id"]
print("PASS consecutive future adoptions, same-day precedence and published race protection")
