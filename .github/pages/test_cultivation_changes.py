"""Cultivation replacement flags follow the verified direct parent lineage."""
from parent_rule_display import cultivation_changes

previous=[{"id":"p1","modelId":"old1"},{"id":"p2","modelId":"old2"}]
plan={"layout":{"models":[
    {"modelIdentity":"new1","group":"cultivate","parentId":"p1"},
    {"modelIdentity":"new2","group":"cultivate","parentId":"p2"},
    {"modelIdentity":"explorer","group":"explore","parentId":None},
]}}
one={"modelId":"new1","group":"cultivate"}
two={"modelId":"new2","group":"cultivate"}
explorer={"modelId":"explorer","group":"explore"}
assert cultivation_changes(plan,[one,two],previous)==[False,False]
assert cultivation_changes(plan,[one,explorer],previous)==[False,True]
assert cultivation_changes(plan,[explorer,two],previous)==[True,False]
assert cultivation_changes(plan,[explorer,one],previous)==[True,False]
assert cultivation_changes(plan,[two],previous)==[False]
assert cultivation_changes(plan,[two,one],previous[:1])==[True,False]
assert cultivation_changes(plan,[two,one],previous)==[False,False]
assert cultivation_changes(plan,[two,explorer],previous)==[False,True]
assert cultivation_changes(plan,[one,two],previous[:1])==[False,True]
assert cultivation_changes(plan,[one,two],[])==[True,True]
assert cultivation_changes(plan,[],previous)==[]
print("PASS cultivation lineage continuation, replacement and rank-independent continuity")

# All twelve previous model representatives, including losing explorers and
# replaced incumbents. A role/rank change within the same group is not promotion.
from parent_rule_display import previous_models
groups=["maintain"]*3+["improve"]*3+["cultivate"]*5+["explore"]
roles=["score","stability","expansion"]*2+list("ABCDE")+["1"]
models=[]
ranked=[]
for i,(group,role) in enumerate(zip(groups,roles)):
    mid=f"model{i}"
    theories=[{"id":f"{mid}-low","number":i*12+1},{"id":f"{mid}-best","number":i*12+2}]
    models.append({"modelIdentity":mid,"group":group,"role":role,"theories":theories})
    ranked.extend({**theory,"modelId":mid,"group":group,"role":role,
                   "researchScore":70+j,"validationScore":90-j}
                  for j,theory in enumerate(theories))
best={e["modelId"]:e for e in ranked if e["researchScore"]==71}
plan={"round":366,"layout":{"models":models}}
boundary={"round":366,"ranked":ranked[::-1],"parents":{"score":[best["model2"]],
    "stability":[best["model3"]],"expansion":[best["model6"]]}}
sources={"A":best["model11"],"B":best["model7"],"C":best["model8"],"D":best["model9"],"E":best["model10"]}
rows=previous_models(plan,boundary,sources)
assert len(rows)==12 and [r["theoryNumber"] for r in rows]==[f"R366-{i*12+2:02d}" for i in range(12)]
assert all(r["researchScore"]==71 and r["checkScore"]==89 for r in rows)
assert [r["status"] for r in rows]==[
    "retired","retired","continued","promoted","retired","retired",
    "promoted","continued","continued","continued","continued","promoted"]
assert rows[11]["nextGroup"]=="cultivate" and rows[6]["nextGroup"]=="maintain"
# Explorer directly promoted to inheritance, vacancy not yet filled.
boundary["parents"]["expansion"]=[best["model11"]]
sources.pop("A")
rows=previous_models(plan,boundary,sources)
assert rows[11]["status"]=="promoted" and rows[11]["nextGroup"]=="maintain"
assert rows[6]["status"]=="retired"
print("PASS all 12 previous model representatives and exact promotion/retirement flags")

# R676 transition and R677+ turnover must use the same 7+2 selection
# as the researcher, including one demotion and exactly one retirement.
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from core.renewal_cultivation import turnover_result
from core.renewal_layout import STABILITY_LAYOUT, ROLES
from parent_rule_display import annotate_coevolution

def turnover_fixture(n):
    rows=[];models=[]
    for i in range(12):
        group="maintain" if i<6 else "cultivate" if i<11 else "explore"
        role=("score" if i==0 else "stability" if i<3 else "expansion") if i<6 else "ABCDE"[i-6] if i<11 else "1"
        item={"id":f"{n}-{i}","number":i*12+1,"modelId":f"{n}-m{i}","group":group,
              "role":role,"researchScore":100-i,"stability":100-i,"validationScore":50+i}
        rows.append(item)
        models.append({"modelIdentity":item["modelId"],"group":group,"role":role,"theories":[item]})
    return rows,models

def parent_groups(rows):
    return dict(zip(ROLES,[rows[:1],rows[1:3],rows[3:6]]))

old,_=turnover_fixture(676)
r,models=turnover_fixture(677)
incoming=parent_groups(old[:6])
previous_choices,_=turnover_result(676,incoming,old)
for model in models[6:11]:
    model["parentId"]=previous_choices[model["role"]]["id"]
plan={"round":677,"parents":incoming,"layout":{"models":models}}
# B is the duty model at R677; model 5 falls out and beats the explorer.
next_parents=parent_groups(r[:5]+[r[7]])
boundary={"round":677,"ranked":r,"parents":next_parents,"layoutVersion":STABILITY_LAYOUT}
choices,loser=turnover_result(677,next_parents,r)
assert choices["B"]["modelId"]==r[5]["modelId"] and loser==r[11]
published=previous_models(plan,boundary,choices,stable=True)
assert published[5]["status"]=="demoted" and published[7]["status"]=="promoted"
assert published[11]["status"]=="retired" and sum(x["status"]=="retired" for x in published)==1
renewal={"previousModels":published,"parents":{k:[dict(x) for x in v] for k,v in next_parents.items()},
         "turnoverBoundaryStart":676,"selectionTransitionPending":False}
with TemporaryDirectory() as temp, patch("parent_rule_display.read_envelope",return_value={"ranked":old}):
    annotate_coevolution(renewal,677,plan,boundary,Path(temp))
# A pending R676 migration must not pretend that the old selection is final.
old_plan={"round":676,"layout":{"models":turnover_fixture(676)[1]}}
pending=previous_models(old_plan,{"round":676,"ranked":old,"parents":incoming},{},stable=True,pending=True)
assert all(x["status"]=="pending" for x in pending)
print("PASS R676/R677 turnover representatives, frozen cultivation provenance and pending state")
