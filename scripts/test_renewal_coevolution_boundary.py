"""Synthetic full-round coevolution handoff; no production data writes."""
import unittest
from copy import deepcopy
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from core.renewal_operational_v2 import merge,with_replay,check_handoff,make_plan,next_inputs
from core.renewal_layout import fingerprint
from core.renewal_report import prepare_records
from core.renewal_rule_public_v2 import candidate_slots
from core.renewal_handoff import parent_shape,stage,validate
from core.renewal_persistence import persist
from core.json_io import write_json,read_json
from core.renewal_coevolution import validate_parents
from test_renewal_coevolution_plan import PlanBridge,FakeNovelty
from test_renewal_coevolution import model

def annual(points,n=2):
    return dict(n=n,win=points,tri=points*6,winStake=200,triStake=1200,
                winHits=1,triHits=1,winCapped=points,triCapped=points*6)

def fixture_outputs(plan):
    coverage={str(y):[f"{y}-{i}" for i in range(2)] for y in plan["years"]}
    envelopes=[]
    for i,(mid,task) in enumerate(plan["tasks"].items()):
        rows={}
        for j,t in enumerate(task["theories"]):
            yearly={y:annual(100+20*i+j if int(y)<2025 else 50) for y in coverage}
            predictions={y:[[1+i,14,15,16],[1+i,14,15,16]] for y in coverage}
            rows[t["id"]]={"id":t["id"],"snapshot":"snap","coverage":coverage,"yearly":yearly,"predictions":predictions}
        envelopes.append({"planIdentity":plan["identity"],"result":{
            "modelId":mid,"sourceCommit":plan["source"],"rawCommit":plan["raw"],"runtime":plan["runtime"],
            "snapshot":"snap","coverage":coverage,"records":rows}})
    control={"sourceCommit":plan["source"],"rawCommit":plan["raw"],"coverage":coverage,
             "record":{"id":plan["incumbentEvent"]["id"],"yearly":{y:annual(180 if int(y)<2025 else 100) for y in coverage}},
             "provenance":{"kind":"frozen-adopted-replay","eventDigest":fingerprint(plan["incumbentEvent"]),
                           "fingerprints":{y:{"races":2,"sha256":"a"*64} for y in coverage}}}
    return envelopes,control

def replay(result):
    return {"id":result["selected"]["id"],"yearly":result["selected"]["yearly"],
            "exactPicksVerified":sum(result["raceCounts"].values()),
            "predictionFingerprints":{y:{"races":n,"sha256":"b"*64} for y,n in result["raceCounts"].items()}}

class BoundaryBridge(unittest.TestCase):
    def setUp(self):
        b=PlanBridge();b.setUp();self.plan=b.make()
        self.envelopes,self.control=fixture_outputs(self.plan)

    def finish(self):
        raw=merge(self.plan,self.envelopes,self.control)
        return with_replay(self.plan,raw,replay(raw))

    def test_full_round_and_next_plan(self):
        p=self.plan;result=self.finish()
        self.assertEqual(result["candidateCount"],144)
        self.assertEqual([len(result["parents"][r]) for r in ("score","stability","expansion")],[1,2,3])
        old=validate_parents(p["parents"]);new=validate_parents(result["parents"])
        self.assertGreaterEqual(len(new-old),2)
        self.assertEqual(len(result["retired"]["A"]),len(old-new))
        self.assertFalse(result["adoption"]["qualified"])
        self.assertEqual(parent_shape(result),(True,6))
        check_handoff(p,result)
        self.assertEqual(result,self.finish())
        args=next_inputs(602,result)
        self.assertEqual(args["rule_state"]["nextRound"],602)
        self.assertEqual(len(args["rule_state"]["heats"]["A"]["previousBank"]),5)
        proof={**replay(result),"planIdentity":p["identity"],"boundaryDigest":fingerprint(result),
               "modelId":result["selected"]["modelId"],"productionPromoted":False}
        public,report=prepare_records(p,result,self.control["record"],self.control["record"]["yearly"],proof)
        self.assertEqual(len(candidate_slots(public)),144)
        self.assertEqual(len(public["modelBanks"]),12)
        self.assertEqual(report["champion"]["id"],result["selected"]["id"])
        with patch("core.renewal_coevolution_plan.Novelty",FakeNovelty),\
             patch("core.renewal_coevolution.explore_model",side_effect=lambda seed:model(seed%800000+100000)):
            nxt=make_plan(602,source_commit="src",raw_commit="raw",years=p["years"],runtime="runtime",
                       incumbent_event=p["incumbentEvent"],root=None,cache=None,allocation_previous=result,
                       previous_plan=p,seen_models=p["tasks"],**args)
        self.assertEqual(len(nxt["tasks"]),12)
        self.assertEqual(nxt["parents"],result["parents"])
        # Promoted models leave cultivation immediately; unpromoted exploration
        # is the first replacement, remaining vacancies become extra explorers.
        survivors=sum(m["group"]=="cultivate" and m["modelIdentity"] not in new for m in p["layout"]["models"])
        explorers=sum(m["group"]=="explore" and m["modelIdentity"] not in new for m in p["layout"]["models"])
        self.assertEqual(sum(m["group"]=="cultivate" for m in nxt["layout"]["models"]),min(5,survivors+explorers))
        self.assertEqual(sum(m["group"]=="explore" for m in nxt["layout"]["models"]),6-min(5,survivors+explorers))
        workers,control=fixture_outputs(nxt)
        second=merge(nxt,workers,control)
        second=with_replay(nxt,second,replay(second))
        self.assertEqual(second["ruleState"]["nextRound"],603)

    def test_transaction_and_stop(self):
        result=self.finish();p=self.plan
        proof={**replay(result),"planIdentity":p["identity"],"boundaryDigest":fingerprint(result),
               "modelId":result["selected"]["modelId"],"productionPromoted":False}
        state={"version":"fixture","round":601,"reports":[]}
        production={"events":[p["incumbentEvent"]]}
        gate=SimpleNamespace(comparison_incumbent=lambda cfg:cfg["events"][-1],
            historical_gate=lambda winner,report,current:{"checks":result["adoption"]["checks"]},
            adoption_status=lambda *args:"not_qualified",today=lambda:"2026-12-22")
        with patch.dict("sys.modules",{"promotion_gate":gate}):
            bundle=stage(p,result,self.control["record"],self.control["record"]["yearly"],proof,state,production)
            self.assertEqual(validate(bundle,state,production),bundle)
        with TemporaryDirectory() as d:
            store=Path(d)
            write_json(store/"state.json",state)
            write_json(store/"promotion"/"production.json",production)
            cfg={"renewalOperationalReady":True,"renewalRuleV2Ready":True,
                 "renewalCoevolutionReady":True,"renewalCoevolutionStartRound":601}
            with self.assertRaises(ValueError):persist(store,bundle,{**cfg,"pauseAfterRound":600})
            self.assertEqual(read_json(store/"state.json"),state)
            with self.assertRaises(ValueError):persist(store,bundle,{**cfg,"renewalCoevolutionReady":False})
            self.assertEqual(read_json(store/"state.json"),state)
            persist(store,bundle,cfg)
            self.assertEqual(read_json(store/"state.json")["round"],602)
            self.assertEqual(read_json(store/"promotion"/"production.json"),production)
            self.assertEqual(read_json(store/"rounds"/"601"/"report.json"),bundle["report"])
            with self.assertRaises(ValueError):persist(store,bundle,cfg)

    def test_judgment_not_used_for_selection(self):
        first=merge(self.plan,self.envelopes,self.control)
        for env in self.envelopes:
            for row in env["result"]["records"].values():
                for y in ("2025","2026"):row["yearly"][y]=annual(999)
        second=merge(self.plan,self.envelopes,self.control)
        self.assertEqual([p["id"] for group in first["parents"].values() for p in group],
                         [p["id"] for group in second["parents"].values() for p in group])
        self.assertEqual(first["parentRules"],second["parentRules"])
        self.assertTrue(second["adoption"]["qualified"])

    def test_invalid_handoff(self):
        result=self.finish()
        for kind in ("pair","parents","rule","score"):
            x=deepcopy(result)
            if kind=="pair":x["pairEvidence"].pop(next(iter(x["pairEvidence"])))
            elif kind=="parents":x["parents"]["stability"][0]=x["parents"]["score"][0]
            elif kind=="rule":x["parentRules"]["compatibilityOnly"]=False
            else:x["ranked"][0]["stability"]+=1
            with self.assertRaises(ValueError):check_handoff(self.plan,x)
        stale=deepcopy(self.envelopes);stale[0]["planIdentity"]="bad"
        with self.assertRaises(ValueError):merge(self.plan,stale,self.control)
        partial=deepcopy(self.envelopes)
        partial[0]["result"]["records"].pop(next(iter(partial[0]["result"]["records"])))
        with self.assertRaises(ValueError):merge(self.plan,partial,self.control)

if __name__=="__main__":unittest.main()
