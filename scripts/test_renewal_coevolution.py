"""Offline contracts for R601 model/rule coevolution; no production writes."""
import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from core.renewal_coevolution import (
    COMMON_SLOTS, LOCAL_SLOTS, START, build_theories, choose_exploration,
    common_sources, generate_models, generate_rule_banks, histories,
    next_cultivation, select_retained,
)
from core.renewal_generation import model_id, theory_id
from core.renewal_rule_policy import DEFAULT, canonical_rule, rule_id


def model(i):
    return {"structure":{"family":"index","blend":{"family":"market","weight":i/1000000}},
            "spec":{"family":"index"}}


def rule(i):
    return canonical_rule({**DEFAULT,"winWeight":(i+1)/100})


def fixture():
    rows=[]
    for i in range(12):
        m=model(i+1)
        group="maintain" if i<3 else "improve" if i<6 else "cultivate" if i<11 else "explore"
        role="score" if i<6 else chr(65+i-6) if i<11 else "1"
        for j in range(12):
            r=rule(j)
            # Rule 0 is best on one model, rule 1 is best overall by mean.
            score=200 if (i,j)==(0,0) else 100+i if j==1 else 10+i+j/10
            rows.append({**m,"modelId":model_id(m),"id":theory_id(m,r),
                         "bestRule":r,"ruleId":rule_id(r),"researchScore":score,
                         "stability":i,"group":group,"role":role,"validationScore":999-j})
    return rows,[rule_id(rule(j)) for j in range(12)]


class Contracts(unittest.TestCase):
    def setUp(self):
        self.rows,self.common=fixture()
        self.distance=lambda a,b: 1.
        self.parents=select_retained(self.rows,self.distance)

    def test_selection(self):
        self.assertEqual([len(v) for v in self.parents.values()],[1,2,3])
        self.assertEqual(self.parents["score"][0]["researchScore"],200)
        self.assertEqual([r["stability"] for r in self.parents["stability"]],[11,10])
        ids=[p["modelId"] for ps in self.parents.values() for p in ps]
        self.assertEqual(len(set(ids)),6)
        calls=[]
        def distance(a,b):
            calls.append((a["modelId"],b["modelId"]))
            return 1.
        self.assertEqual(select_retained(self.rows,distance),self.parents)
        self.assertTrue(any(b in {r["modelId"] for r in self.parents["expansion"][:2]} for a,b in calls))
        changed=[{**r,"validationScore":-r["validationScore"]} for r in self.rows]
        self.assertEqual([[r["id"] for r in ps] for ps in select_retained(changed,self.distance).values()],
                         [[r["id"] for r in ps] for ps in self.parents.values()])
        with self.assertRaises(ValueError): select_retained(self.rows[:-1],self.distance)

    def test_common_sources(self):
        sources,ranking,metrics=common_sources(self.rows,self.common)
        self.assertEqual([r["ruleId"] for r in sources],self.common[:2])
        self.assertEqual(len(ranking),12)
        self.assertGreater(metrics[self.common[1]],metrics[self.common[0]])
        with self.assertRaises(ValueError):common_sources(self.rows,self.common[:4])

    def test_full_plan(self):
        cultivation=next_cultivation(START,self.parents,self.rows)
        occupied={r["modelId"] for ps in self.parents.values() for r in ps}
        self.assertFalse(occupied & {r["modelId"] for r in cultivation.values()})
        # Stub only the heavyweight configuration loader; mutation and all
        # rule/identity logic run unchanged.
        with patch("core.renewal_coevolution.explore_model",side_effect=lambda seed:model(seed%800000+100000)):
            models=generate_models(START,self.parents,cultivation,seen_models=histories(self.rows))
            self.assertEqual(models,generate_models(START,self.parents,cultivation,seen_models=histories(self.rows)))
        self.assertEqual(sum(m["group"]=="maintain" for m in models),6)
        self.assertEqual(len(models),12)
        self.assertEqual(models[-1]["role"],"1")
        with self.assertRaises(ValueError):
            generate_rule_banks(START,models,self.rows,self.common)
        banks=generate_rule_banks(START,models,self.rows,self.common,offline=True)
        self.assertEqual(len(banks["commonBank"]),5)
        self.assertEqual(banks,generate_rule_banks(START,models,self.rows,self.common,offline=True))
        src={r["id"]:r for r in self.rows}
        by_model=histories(self.rows)
        common_ids=[r["id"] for r in banks["commonBank"]]
        for m in models:
            bank=banks["modelBanks"][m["modelIdentity"]]
            self.assertEqual(len(bank),12)
            self.assertEqual([r["id"] for r in bank if r["scope"]=="common"],common_ids)
            self.assertEqual(sum(r["scope"]=="local" for r in bank),7)
            parents=by_model[src[m["parentId"]]["modelId"]] if m["parentId"] else common_sources(self.rows,self.common)[1]
            self.assertEqual(bank[0]["id"],parents[0]["ruleId"])
            self.assertEqual([r["parentRuleId"] for r in bank if r["scope"]=="local" and r["group"]=="improve"],
                             [r["ruleId"] for r in parents[:3]])
        full=build_theories(models,banks["modelBanks"])
        self.assertEqual([r["number"] for m in full for r in m["theories"]],list(range(1,145)))
        self.assertEqual(len({r["id"] for m in full for r in m["theories"]}),144)
        broken=deepcopy(banks["modelBanks"])
        broken[models[0]["modelIdentity"]][0]["id"]="invalid"
        with self.assertRaises(ValueError):build_theories(models,broken)

    def test_saturated_expanded_exploration(self):
        # Force all normal attempts to hit an existing model identity.
        # The expanded-window fallback must still generate unique models.
        def expanded(i):
            cfg={"algorithm":"logistic","source":"raw","window":12000+100*i,"refit":12}
            return {"id":f"parent-{i}", "spec":{"family":"expanded","config":cfg},
                    "structure":{"family":"expanded","config":deepcopy(cfg)}}
        parents={"score":[expanded(0)],"stability":[expanded(1),expanded(2)],
                 "expansion":[expanded(3),expanded(4),expanded(5)]}
        seen={model_id(p) for ps in parents.values() for p in ps}
        with patch("core.renewal_coevolution.choose_exploration",return_value="retained"), \
             patch("core.renewal_coevolution.mutate_model",side_effect=lambda p,rng:deepcopy(p)):
            result=generate_models(673,parents,{},seen_models=seen)
            self.assertEqual(result,generate_models(673,parents,{},seen_models=seen))
        self.assertEqual(len(result),12)
        self.assertEqual(len({m["modelIdentity"] for m in result}),12)
        for m in result[6:]:
            self.assertNotIn(m["modelIdentity"],seen)
            self.assertEqual(m["model"]["modelChanges"],["config.window"])

    def test_exploration_distribution(self):
        groups=[choose_exploration(i) for i in range(10000)]
        for kind,target in (("new",.6),("retained",.2),("cultivation",.2)):
            self.assertLess(abs(groups.count(kind)/len(groups)-target),.02)

if __name__=="__main__":
    unittest.main()
