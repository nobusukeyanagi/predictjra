"""R605→R606 migration, stable selection, 6+6 rule banks and replay contracts."""
import unittest
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from core import renewal_coevolution as policy
from core.renewal_layout import STABILITY_LAYOUT, fingerprint
from core.renewal_operational_v2 import make_plan, merge, with_replay, check_handoff, next_inputs
from core.renewal_rule_state_v2 import initialize, rule_snapshot
from core.renewal_coevolution_plan import Novelty
from core.renewal_rule_policy import rule_id, sample_races
from core.renewal_report import prepare_records
from core.renewal_rule_public_v2 import candidate_slots
from core.renewal_envelope import write_envelope
from test_renewal_coevolution import fixture, model, rule
from test_renewal_coevolution_plan import PlanBridge, FakeNovelty, FakeMigration
from test_renewal_coevolution_boundary import fixture_outputs, replay

class NewNovelty(FakeNovelty):
    def __init__(self,*args,strict_common=False):
        super().__init__(*args)
        self.strict_common=strict_common
    def evidence(self):
        return {"kind":"research-prediction-novelty-v2" if self.strict_common else "research-prediction-novelty-v1",
                "accepted":self.accepted}

class StabilityPolicy(unittest.TestCase):
    def test_activation_gate(self):
        from renewal_operational import allowed
        config={"pauseAfterRound":605,"renewalOperationalReady":True,"renewalRuleV2Ready":True,
                "renewalCoevolutionReady":True,"renewalCoevolutionStartRound":601,
                "renewalStabilityPolicyStartRound":606,"renewalStabilityPolicyReady":False}
        self.assertTrue(allowed({"round":605},config))
        self.assertFalse(allowed({"round":606},config))
        self.assertFalse(allowed({"round":606},{**config,"pauseAfterRound":None}))
        self.assertTrue(allowed({"round":606},{**config,"pauseAfterRound":None,"renewalStabilityPolicyReady":True}))

    def test_representatives_and_sequential_originality(self):
        rows,common=fixture()
        for i,r in enumerate(rows):
            # Deliberately place highest stability on the worst research rule.
            r["stability"]=(i//12+1)*10+(i%12==2)*100
        reps=policy.select_retained(rows,lambda a,b:1.,stable=True)
        self.assertEqual([r["stability"] for r in reps["score"]+reps["stability"]],[220,210,200])
        self.assertEqual([r["ruleId"] for r in reps["score"]+reps["stability"]],[common[2]]*3)
        selected=[]
        def distance(a,b):
            selected.append(b["modelId"])
            return .8
        parents=policy.select_retained(rows,distance,stable=True)
        self.assertIn(parents["expansion"][0]["modelId"],selected)
        self.assertIn(parents["expansion"][1]["modelId"],selected)
        self.assertEqual(parents,reps)
        changed=[{**r,"validationScore":-r["validationScore"]} for r in rows]
        self.assertEqual(
            [[r["id"] for r in g] for g in parents.values()],
            [[r["id"] for r in g] for g in policy.select_retained(changed,distance,stable=True).values()])
        sources,_,means=policy.common_sources(rows,common,stable=True)
        self.assertEqual(sources[0]["ruleId"],common[2])
        self.assertEqual(len({r["ruleId"] for r in sources}),3)
        self.assertEqual(len(means),12)

    def test_cultivation_duel_stability_and_legacy(self):
        from core.renewal_cultivation import coevolution_sources
        # Six retained models, five cultivation lineages, one normal explorer.
        rows=[]
        for i in range(12):
            group="maintain" if i<6 else "cultivate" if i<11 else "explore"
            role="score" if i<6 else "ABCDE"[i-6] if i<11 else "1"
            rows.append({"id":f"m{i}-high","modelId":f"m{i}","group":group,"role":role,
                         "researchScore":200 if i==11 else 100,"stability":20})
            rows.append({**rows[-1],"id":f"m{i}-stable","researchScore":80,"stability":70 if i==11 else 80})
        parents={"score":[rows[0]],"stability":[rows[2],rows[4]],
                 "expansion":[rows[6],rows[8],rows[10]]}
        # R605 planned from R604: old research duel selects the explorer.
        self.assertEqual(coevolution_sources(605,parents,rows)["D"]["modelId"],"m11")
        # R606 planned from R605: E duel now uses best stability, not research.
        self.assertEqual(coevolution_sources(606,parents,rows)["E"]["id"],"m10-stable")
        rows[-1]["stability"]=80
        self.assertEqual(coevolution_sources(606,parents,rows)["E"]["modelId"],"m10")
        rows[-1]["stability"]=81
        self.assertEqual(coevolution_sources(606,parents,rows)["E"]["id"],"m11-stable")
        # Promotion vacancies are filled without a duel, normal explorer first.
        promoted={**parents,"score":[rows[12]]}
        rows[-1]["stability"]=1
        self.assertEqual(coevolution_sources(606,promoted,rows)["A"]["modelId"],"m11")
        self.assertNotIn("m6",{r["modelId"] for r in coevolution_sources(606,promoted,rows).values()})

    def test_migration_boundary_and_second_round(self):
        b=PlanBridge();b.setUp()
        p604=deepcopy(b.prev_plan);p604["round"]=604
        prev=deepcopy(b.previous);prev.update(round=604,planDigest=fingerprint(p604),parents=b.parents)
        bank=p604["layout"]["ruleBank"]
        seeds={r:rule(i) for i,r in enumerate(("score","stability","expansion"))}
        state=initialize(605,{"A":rule_snapshot(604,{"parents":seeds,"parentIds":{r:rule_id(x) for r,x in seeds.items()}}, bank)})
        kwargs=dict(source_commit="src",raw_commit="raw",years=range(2020,2027),runtime="runtime",incumbent_event={"id":"R0"},root=None,cache=None)
        with patch("core.renewal_coevolution_plan.MigrationDistance",FakeMigration),             patch("core.renewal_coevolution_plan.Novelty",NewNovelty),             patch("core.renewal_coevolution.explore_model",side_effect=lambda seed:model(seed%800000+100000)):
            old=make_plan(605,b.parents,rule_state=state,previous_plan=p604,allocation_previous=prev,**kwargs)
            ws,c=fixture_outputs(old)
            old_result=merge(old,ws,c)
            old_result=with_replay(old,old_result,replay(old_result))
            original=deepcopy(old_result)
            new=make_plan(606,previous_plan=old,allocation_previous=old_result,**next_inputs(606,old_result),**kwargs)
            self.assertEqual(old_result,original)
            self.assertEqual(new["layout"]["version"],STABILITY_LAYOUT)
            self.assertEqual(new["generationEvidence"]["novelty"]["accepted"],78)
            self.assertEqual(len(new["layout"]["ruleBank"]),6)
            self.assertEqual(len(new["tasks"]),12)
            self.assertEqual(sum(len(t["theories"]) for t in new["tasks"].values()),144)
            old_ids={r["ruleId"] for r in old_result["ranked"]}
            new_ids={t["ruleId"] for m in new["layout"]["models"] for t in m["theories"]}
            self.assertEqual(len(new_ids),78)
            self.assertFalse(old_ids & new_ids)
            self.assertEqual(new["parents"],policy.select_retained(old_result["ranked"],lambda a,b:1.,stable=True))
            for bank in new["layout"]["modelBanks"].values():
                self.assertEqual(sum(r["scope"]=="local" for r in bank),6)
                self.assertEqual(sum(r["group"]=="improve" for r in bank),6)
                self.assertFalse(any(r["group"]=="maintain" for r in bank))
            workers,control=fixture_outputs(new)
            raw=merge(new,workers,control)
            result=with_replay(new,raw,replay(raw))
            check_handoff(new,result)
            self.assertEqual(result["selected"],result["ranked"][0])
            self.assertTrue(all(len(e["rules"])==6 for e in result["pairEvidence"].values()))
            proof={**replay(result),"planIdentity":new["identity"],"boundaryDigest":fingerprint(result),
                   "modelId":result["selected"]["modelId"],"productionPromoted":False}
            public,report=prepare_records(new,result,control["record"],control["record"]["yearly"],proof)
            self.assertEqual(sum(s["ruleScope"]=="common" for s in candidate_slots(public).values()),72)
            self.assertEqual(public["allocation"],"coevolution-651-local6-common6")
            second=make_plan(607,previous_plan=new,allocation_previous=result,**next_inputs(607,result),**kwargs)
            self.assertEqual(second["parents"],result["parents"])
            self.assertEqual(second["generationEvidence"]["novelty"]["accepted"],78)
            # R605 -> R606 parent/candidate display uses actual frozen migration.
            import sys
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]/".github/pages"))
            from candidate_lineage import coevolution_meta
            from parent_rule_display import annotate_coevolution
            from build_lab_dashboard import previous_models,theory_numbers
            old_proof={**replay(old_result),"planIdentity":old["identity"],"boundaryDigest":fingerprint(old_result),
                       "modelId":old_result["selected"]["modelId"],"productionPromoted":False}
            old_public,_=prepare_records(old,old_result,c["record"],c["record"]["yearly"],old_proof)
            meta=coevolution_meta(new,public,old_result,old_public)
            self.assertEqual(len(meta),144)
            choices=policy.next_cultivation(606,new["parents"],old_result["ranked"])
            rd={"previousModels":previous_models(old_result,new["parents"],choices,theory_numbers(605,old_public),stable=True),
                "parents":{role:[{"id":x["id"],"modelId":x["modelId"]} for x in group] for role,group in new["parents"].items()}}
            with TemporaryDirectory() as d:
                store=Path(d)
                write_envelope(store/"renewal_sessions"/"604"/"boundary.json.gz",prev)
                write_envelope(store/"renewal_sessions"/"606"/"plan.json.gz",new)
                annotate_coevolution(rd,605,old,old_result,store)

    def test_strict_common_requires_difference_on_each_model(self):
        models=[model(1),model(2)]
        from core.renewal_generation import model_id
        coverage={str(y):[f"{y}-{i}" for i in range(12)] for y in range(2020,2025)}
        def evaluate(m,ts,**kw):
            for y,ids in coverage.items():
                for rid in ids:kw["score_capture"](y+"-01-01",{"raceId":rid},{},None)
            return {"coverage":coverage}
        def predict(m,rules,day,race,entry,hs):
            axes=[1,2]
            if rule_id(rules[0])==rule_id(rule(1)) and model_id(m)==model_id(models[0]):
                axes=[2,1]
            return [{"axes":axes,"opponents":[3,4]}]
        oracle=Novelty([{"modelIdentity":model_id(m),"model":m} for m in models],"src","raw",None,None,strict_common=True)
        # Sample prediction now reuses prepared contexts; mock both paths.
        with (patch("core.renewal_worker.evaluate_model",evaluate),
              patch("core.renewal_worker.predict_rules",predict),
              patch("core.renewal_worker.prepare_prediction",lambda *args:args),
              patch("core.renewal_worker.predict_prepared",lambda context,rules:predict(context[0],rules,*context[1:]))):
            self.assertTrue(oracle(None,rule(0),[]))
            self.assertFalse(oracle(None,rule(1),[rule(0)]))
        self.assertEqual(oracle.accepted,1)

if __name__=="__main__":
    unittest.main()
