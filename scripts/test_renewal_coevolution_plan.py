"""R601 planning bridge tests, with synthetic preceding boundary and oracle."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from core.renewal_coevolution import select_retained
from core.renewal_coevolution_plan import VERSION, previous_rows, Novelty
from core.renewal_operational_v2 import make_plan,validate_plan,merge
from core.renewal_layout import fingerprint
from core.renewal_rule_state_v2 import initialize,rule_snapshot
from core.renewal_rule_policy import rule_id,sample_races
from test_renewal_coevolution import fixture, model, rule

class FakeNovelty:
    def __init__(self,*args):
        self.accepted=0
    def prime_samples(self):
        # Offline fixture has no score stream to prefetch.
        pass
    def __call__(self,*args):
        self.accepted+=1
        return True
    def evidence(self):
        return {"kind":"research-prediction-novelty-v1","accepted":self.accepted}

class FakeMigration:
    def __init__(self,*args):
        self.evidence={}
    def __call__(self,a,b):
        return 1.

class PlanBridge(unittest.TestCase):
    def setUp(self):
        rows,common=fixture()
        self.rows=rows
        self.parents=select_retained(rows,lambda a,b:1.)
        models=[]
        for i in range(12):
            rs=rows[i*12:(i+1)*12]
            models.append({"modelIdentity":rs[0]["modelId"],"theories":[{"id":r["id"],"ruleId":r["ruleId"]} for r in rs]})
        bank=[{"id":key,"rule":rule(j)} for j,key in enumerate(common)]
        self.prev_plan={"round":600,"identity":"fixture600","layout":{"models":models,"ruleBank":bank}}
        self.previous={"round":600,"planIdentity":"fixture600","planDigest":fingerprint(self.prev_plan),"ranked":rows}
        parents={r:rule(j) for j,r in enumerate(("score","stability","expansion"))}
        selection={"parents":parents,"parentIds":{r:rule_id(p) for r,p in parents.items()}}
        self.state=initialize(601,{"A":rule_snapshot(600,selection,bank)})

    def make(self):
        with patch("core.renewal_coevolution_plan.MigrationDistance",FakeMigration),\
             patch("core.renewal_coevolution_plan.Novelty",FakeNovelty),\
             patch("core.renewal_coevolution.explore_model",side_effect=lambda seed:model(seed%800000+100000)):
            return make_plan(601,self.parents,rule_state=self.state,source_commit="src",raw_commit="raw",
                             years=range(2020,2027),runtime="runtime",incumbent_event={"id":"R0"},
                             root=None,cache=None,allocation_previous=self.previous,previous_plan=self.prev_plan)
    def test_plan(self):
        p=self.make()
        self.assertEqual(p["layout"]["version"],VERSION)
        self.assertEqual(len(p["tasks"]),12)
        self.assertEqual(len(p["parentRefs"]),6)
        self.assertEqual(sum(len(t["theories"]) for t in p["tasks"].values()),144)
        self.assertEqual(p["generationEvidence"]["novelty"]["accepted"],77)
        self.assertEqual(validate_plan(p),p)
        self.assertEqual(self.make(),p)
    def test_missing_workers(self):
        with self.assertRaisesRegex(ValueError,"missing candidate/control worker"):
            merge(self.make(),[],{})

    def test_tampered_plan(self):
        p=self.make()
        for change in ("common","task","evidence"):
            x=deepcopy(p)
            if change=="common":x["layout"]["ruleBank"].pop()
            elif change=="task":x["taskOrder"].pop()
            else:x["generationEvidence"]["novelty"]["accepted"]-=1
            x["identity"]=fingerprint({k:v for k,v in x.items() if k!="identity"})
            with self.assertRaises(ValueError):validate_plan(x)
    def test_previous_boundary(self):
        x=deepcopy(self.previous);x["ranked"].pop()
        with self.assertRaises(ValueError):previous_rows(x,self.prev_plan)
        x=deepcopy(self.previous);x["planDigest"]="invalid"
        with self.assertRaises(ValueError):previous_rows(x,self.prev_plan)

class NoveltyContract(unittest.TestCase):
    def test_full_fallback(self):
        coverage={str(y):[f"{y}-{i}" for i in range(12)] for y in range(2020,2025)}
        selected={r for ids in sample_races(coverage).values() for r in ids}
        m=model(1)
        def evaluate(model,theories,**kw):
            self.assertEqual(tuple(kw["years"]),tuple(range(2020,2025)))
            for y,ids in coverage.items():
                for rid in ids:kw["score_capture"](y+"-01-01",{"raceId":rid},{},None)
            return {"coverage":coverage}
        def predict(model,rules,day,race,entry,hs):
            axes=[1,2]
            if race["raceId"] not in selected and rule_id(rules[0])==rule_id(rule(1)):
                axes=[2,1]
            return [{"axes":axes,"opponents":[3,4]}]
        oracle=Novelty([{"modelIdentity":fixture()[0][0]["modelId"],"model":m}],"src","raw",None,None)
        # Sample prediction now reuses prepared contexts; mock both paths.
        with (patch("core.renewal_worker.evaluate_model",evaluate),
              patch("core.renewal_worker.predict_rules",predict),
              patch("core.renewal_worker.prepare_prediction",lambda *args:args),
              patch("core.renewal_worker.predict_prepared",lambda context,rules:predict(context[0],rules,*context[1:]))):
            self.assertTrue(oracle(m,rule(1),[rule(0)]))
            self.assertFalse(oracle(m,rule(2),[rule(0)]))
        self.assertEqual(oracle.evidence()["accepted"],1)

if __name__=="__main__":
    unittest.main()
