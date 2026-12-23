"""Regression: changing public/numbering order must not change generated rules."""
import unittest
from unittest.mock import patch
from core import renewal_coevolution as policy
from core.renewal_layout import RULE_ORDER_START, coevolution_rule_label
from test_renewal_coevolution import fixture, model

class RuleOrder(unittest.TestCase):
    def test_numbering_only(self):
        n=RULE_ORDER_START
        rows,common=fixture()
        parents=policy.select_retained(rows,lambda a,b:1.,stable=True)
        cultivation=policy.next_cultivation(n,parents,rows)
        with patch.object(policy,"explore_model",side_effect=lambda seed:model(seed%800000+100000)):
            models=policy.generate_models(n,parents,cultivation,seen_models=policy.histories(rows))
        self.assertEqual(policy.rule_slots(n-1),policy.STABLE_RULE_SLOTS)
        with patch.object(policy,"rule_slots",return_value=policy.STABLE_RULE_SLOTS):
            old=policy.generate_rule_banks(n,models,rows,common,offline=True)
            old_theories=policy.build_theories(models,old["modelBanks"],n)
        new=policy.generate_rule_banks(n,models,rows,common,offline=True)
        result=policy.build_theories(models,new["modelBanks"],n)
        self.assertEqual(old["commonBank"],new["commonBank"])
        self.assertEqual(old["commonSources"],new["commonSources"])
        self.assertEqual(old["commonMeanScores"],new["commonMeanScores"])
        self.assertEqual([t["number"] for m in result for t in m["theories"]],list(range(1,145)))
        expected=[f"{scope}{group}{i}" for group in ("進化","探索") for scope in ("共通","固有") for i in range(1,4)]
        for before,after in zip(old_theories,result):
            self.assertEqual({t["id"]:{k:v for k,v in t.items() if k!="number"} for t in before["theories"]},
                             {t["id"]:{k:v for k,v in t.items() if k!="number"} for t in after["theories"]})
            self.assertEqual([coevolution_rule_label(n,t["ruleGroup"],t["ruleRole"],t["ruleScope"]) for t in after["theories"]],expected)
        self.assertEqual(coevolution_rule_label(n-1,"improve","4","common"),"共通進化4")

if __name__=="__main__":
    unittest.main()
