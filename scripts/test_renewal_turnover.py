"""R676 transition and future seven-model selection regression."""
import unittest
from unittest.mock import patch
from core import renewal_coevolution as policy
from core.renewal_cultivation import turnover_candidates,turnover_result,turnover_models,evolution_duty,evolution_duel,evolution_cutover
from core.renewal_layout import CULTIVATION_ROLES

def rows(round_no=676):
    # R676 may have extra explorers from its pre-transition policy.
    result=[]
    for i in range(12):
        group="maintain" if i<6 else "cultivate" if i<11 else "explore"
        role=("score" if i==0 else "stability" if i<3 else "expansion") if i<6 else CULTIVATION_ROLES[i-6] if i<11 else "1"
        result.append({"id":str(i),"number":12*i+1,"modelId":str(i),"group":group,"role":role,
                       "researchScore":100-i,"stability":100-i,"validationScore":0})
    return result

def parents(models):
    return {"score":models[:1],"stability":models[1:3],"expansion":models[3:6]}

class Turnover(unittest.TestCase):
    def test_rotation_and_no_direct_promotion(self):
        for n in range(676,686):
            rs=rows(n);duty=(n-601)%5
            allowed=turnover_candidates(n,rs)
            self.assertEqual(allowed,{str(i) for i in range(6)}|{str(6+duty)})
            rs[11]["stability"]=999 # explorer still cannot reach retained
            rs[6+duty]["stability"]=200
            with patch.object(policy,"histories",return_value={r["modelId"]:[r] for r in rs}):
                actual=policy.select_retained(rs,lambda a,b:1.,stable=True,boundary_round=n)
            chosen={e["modelId"] for group in actual.values() for e in group}
            self.assertEqual(len(chosen),6)
            self.assertIn(str(6+duty),chosen)
            self.assertNotIn("11",chosen)
            choices,loser=turnover_result(n,actual,rs)
            self.assertEqual(choices[CULTIVATION_ROLES[duty]]["modelId"],"11")
            self.assertIn(loser["modelId"],{str(i) for i in range(6)})
            for i,slot in enumerate(CULTIVATION_ROLES):
                if i!=duty:self.assertEqual(choices[slot]["modelId"],str(6+i))

    def test_tie_protects_nonselected_and_demotion(self):
        rs=rows();duty=0
        p=parents([rs[0],rs[1],rs[2],rs[3],rs[4],rs[6]])
        rs[11]["stability"]=rs[5]["stability"]
        choices,loser=turnover_result(676,p,rs)
        self.assertEqual(choices["A"]["modelId"],"5")
        self.assertEqual(loser["modelId"],"11")
        rs[11]["stability"]+=1
        choices,loser=turnover_result(676,p,rs)
        self.assertEqual(choices["A"]["modelId"],"11")
        self.assertEqual(loser["modelId"],"5")

    def test_migration_extra_slots_and_future_reject(self):
        rs=rows();rs[6]["group"]="explore";rs[6]["role"]="2"
        self.assertEqual(len(turnover_models(676,rs)),12)
        with self.assertRaises(ValueError):turnover_models(677,rs)

    def test_judgment_invariant(self):
        rs=rows()
        p=parents(rs[:6])
        before=turnover_result(676,p,rs)
        # Compare the identities; the full evidence rows retain judgment metadata.
        for r in rs:r["validationScore"]=10000-int(r["modelId"])
        after=turnover_result(676,p,rs)
        self.assertEqual([r["modelId"] for r in before[0].values()],[r["modelId"] for r in after[0].values()])
        self.assertEqual(before[1]["modelId"],after[1]["modelId"])

class Evolution(unittest.TestCase):
    def test_all_duties_and_strict_duel(self):
        for n in range(728,733):
            rs=rows(n);rs[5].update(group="improve",role="evolution")
            duty=evolution_duty(n)
            self.assertEqual(duty,(n-601)%5)
            for gain in (-1,0,1):
                rs[5]["stability"]=rs[duty]["stability"]+gain
                rs[11]["stability"]=999
                winner,loser=evolution_duel(n,rs)
                self.assertEqual(winner["modelId"],str(5 if gain>0 else duty))
                self.assertEqual(loser["modelId"],str(duty if gain>0 else 5))
                allowed=turnover_candidates(n,rs)
                self.assertEqual(allowed,({str(i) for i in range(6)}-{loser["modelId"]})|{str(6+duty)})
                with patch.object(policy,"histories",return_value={r["modelId"]:[r] for r in rs}):
                    p=policy.select_retained(rs,lambda a,b:1.,stable=True,boundary_round=n)
                    for r in rs:r["validationScore"]=9999-int(r["modelId"])
                    again=policy.select_retained(rs,lambda a,b:1.,stable=True,boundary_round=n)
                chosen={e["modelId"] for group in p.values() for e in group}
                self.assertEqual(chosen,{e["modelId"] for group in again.values() for e in group})
                self.assertEqual(len(chosen),5)
                self.assertNotIn("11",chosen)
                self.assertNotIn(loser["modelId"],chosen)
                choices,second=turnover_result(n,p,rs)
                self.assertEqual(choices[CULTIVATION_ROLES[duty]]["modelId"],"11")
                self.assertNotEqual(loser["modelId"],second["modelId"])
                self.assertEqual(len(chosen|{x["modelId"] for x in choices.values()}),10)

    def test_cutover_preserves_previous_result(self):
        from copy import deepcopy
        rs=rows(727);p=parents(rs[:6]);original=deepcopy(p)
        new,choices,loser=evolution_cutover(p,rs)
        self.assertEqual(p,original)
        self.assertEqual([len(x) for x in new.values()],[1,2,2])
        self.assertEqual(choices["B"]["modelId"],"5")
        self.assertEqual(loser["modelId"],"7")

    def test_cutover_full_round_and_public_handoff(self):
        from copy import deepcopy
        from pathlib import Path
        import sys
        from core.renewal_layout import fingerprint,STABILITY_LAYOUT
        from core.renewal_rule_state_v2 import initialize,rule_snapshot
        from core.renewal_rule_policy import rule_id
        from core.renewal_operational_v2 import make_plan,merge,with_replay,check_handoff,next_inputs
        from core.renewal_handoff import parent_shape
        from core.renewal_report import prepare_records
        from test_renewal_coevolution import fixture,model,rule
        from test_renewal_stability_policy import NewNovelty
        from test_renewal_coevolution_boundary import fixture_outputs,replay
        rs,common=fixture()
        for i,r in enumerate(rs):
            slot=i//12
            r.update(number=i+1,group="maintain" if slot<6 else "cultivate" if slot<11 else "explore",role="score" if slot==0 else "stability" if slot<3 else "expansion" if slot<6 else "ABCDE"[slot-6] if slot<11 else "1")
        models=[{"modelIdentity":rs[i*12]["modelId"],"theories":[{"id":r["id"],"ruleId":r["ruleId"]} for r in rs[i*12:(i+1)*12]]} for i in range(12)]
        bank=[{"id":key,"rule":rule(j)} for j,key in enumerate(common[:6])]
        old={"round":726,"identity":"fixture726","layout":{"models":models,"ruleBank":bank}}
        p=policy.select_retained(rs,lambda a,b:1.,stable=True,boundary_round=726)
        prev={"round":726,"planIdentity":"fixture726","planDigest":fingerprint(old),"ranked":rs,"parents":p}
        seeds={r:rule(i) for i,r in enumerate(("score","stability","expansion"))}
        state=initialize(727,{"A":rule_snapshot(726,{"parents":seeds,"parentIds":{r:rule_id(x) for r,x in seeds.items()}},bank)})
        kwargs=dict(source_commit="src",raw_commit="raw",years=range(2020,2027),runtime="runtime",incumbent_event={"id":"R0"},root=None,cache=None)
        def complete(plan):
            ws,c=fixture_outputs(plan);raw=merge(plan,ws,c);result=with_replay(plan,raw,replay(raw))
            check_handoff(plan,result)
            proof={**replay(result),"planIdentity":plan["identity"],"boundaryDigest":fingerprint(result),"modelId":result["selected"]["modelId"],"productionPromoted":False}
            public,report=prepare_records(plan,result,c["record"],c["record"]["yearly"],proof)
            return result,public,report
        with patch("core.renewal_coevolution_plan.Novelty",NewNovelty),patch("core.renewal_coevolution.explore_model",side_effect=lambda seed:model(seed%800000+100000)):
            first=make_plan(727,p,rule_state=state,previous_plan=old,allocation_previous=prev,**kwargs)
            boundary,public,_=complete(first)
            before=deepcopy(boundary)
            current=make_plan(728,previous_plan=first,allocation_previous=boundary,**next_inputs(728,boundary),**kwargs)
            self.assertEqual(boundary,before)
            self.assertEqual(len(current["parentRefs"]),5)
            m=current["layout"]["models"]
            self.assertEqual([x["group"] for x in m],["maintain"]*5+["improve"]+["cultivate"]*5+["explore"])
            self.assertEqual(m[5]["parentId"],m[2]["parentId"])
            self.assertIsNone(m[-1]["parentId"])
            after,public2,report2=complete(current)
            self.assertEqual(parent_shape(after),(True,5))
            self.assertEqual(len(after["retired"]["A"]),len(current["retired"]["A"])+2)
            nxt=make_plan(729,previous_plan=current,allocation_previous=after,**next_inputs(729,after),**kwargs)
            self.assertEqual(nxt["layout"]["models"][5]["parentId"],nxt["layout"]["models"][3]["parentId"])
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]/".github/pages"))
            from candidate_lineage import coevolution_meta
            self.assertEqual(len(coevolution_meta(current,public2,boundary,public)),144)
            after2,public3,_=complete(nxt)
            self.assertEqual(len(coevolution_meta(nxt,public3,after,public2)),144)

if __name__=="__main__":unittest.main()
