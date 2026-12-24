"""R676 transition and future seven-model selection regression."""
import unittest
from unittest.mock import patch
from core import renewal_coevolution as policy
from core.renewal_cultivation import turnover_candidates,turnover_result,turnover_models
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

if __name__=="__main__":unittest.main()
