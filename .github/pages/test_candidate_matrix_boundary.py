"""Public candidate matrix checks across the model-count transition."""
from candidate_lineage import validate_candidate_matrix
from core.renewal_layout import CULTIVATION_START,model_count

def rejects(n,meta,candidates):
    try:
        validate_candidate_matrix(n,meta,candidates)
    except ValueError:
        return
    raise AssertionError("invalid candidate matrix accepted")

for n in (CULTIVATION_START-2,CULTIVATION_START-1,CULTIVATION_START,CULTIVATION_START+1):
    count=model_count(n)*12
    meta={str(i):(i,{}) for i in range(1,count+1)}
    candidates=[{"id":key} for key in meta]
    validate_candidate_matrix(n,meta,candidates)
    rejects(n,meta,candidates[:-1])
    rejects(n,meta,candidates+[candidates[0]])
    rejects(n,meta,candidates[:-1]+[candidates[0]])
    rejects(n,meta,candidates[:-1]+[{"id":"unknown"}])
    bad=dict(meta);bad[str(count)]=(1,{});rejects(n,bad,candidates)
    bad=dict(meta);bad[str(count)]=(count+1,{});rejects(n,bad,candidates)
print("PASS candidate matrix model-count boundary, duplicates and numbering")


# Exercise the actual public lineage validator, not just the candidate count.
# R677 is the first new generation; R678 formerly failed when a roster
# demotion supplied a cultivation source that did not exist under old rules.
from copy import deepcopy
from candidate_lineage import coevolution_meta, read, STORE
from core.renewal_cultivation import coevolution_sources
from core.renewal_envelope import read_envelope
from core.renewal_layout import STABILITY_LAYOUT, ROLES, CULTIVATION_ROLES, fingerprint, TURNOVER_BOUNDARY_START

def fixture(n, promoted, outcome, vacancy=False):
    before=n-1
    duty=(before-601)%5
    roles=["score","stability","stability","expansion","expansion","expansion"]+list(CULTIVATION_ROLES)+["1"]
    groups=["maintain"]*6+["cultivate"]*5+["explore"]
    if vacancy:
        groups[6+duty]="explore";roles[6+duty]="2"
    previous_specs={f"p{i}":{} for i in range(1,145)}
    rows=[{"id":f"p{i*12+1}","number":i*12+1,"modelId":f"m{i}","role":roles[i],"group":groups[i],
           "researchScore":100-i,"stability":100-i} for i in range(12)]
    retained=list(range(6)) if not promoted else list(range(5))+[6+duty]
    parent_rows=[rows[i] for i in retained]
    parents=dict(zip(ROLES,[parent_rows[:1],parent_rows[1:3],parent_rows[3:6]]))
    if n>TURNOVER_BOUNDARY_START:
        leftover=5 if promoted else 6+duty
        rows[11]["stability"]=rows[leftover]["stability"]+outcome
        # Independent expected result (do not compute using the validator).
        source_ids=[rows[6+i]["id"] for i in range(5)]
        source_ids[duty]=rows[11 if outcome>0 else leftover]["id"]
        explorer_source=None
    else:
        source_ids=[r["id"] for r in coevolution_sources(n,parents,rows).values()]
        explorer_source=parent_rows[0]["id"]  # old indirect exploration is valid
    prior={"round":before,"planIdentity":"previous","ranked":rows}
    prior_public={"round":before,"planIdentity":"previous","specs":previous_specs}
    models=[]
    slots={}
    for i in range(12):
        if i<6:
            role,group,origin,parent_slot=roles[i],"maintain","retained",(0,0,1,0,1,2)[i]
            pid=parent_rows[i]["id"]
        elif i<11:
            role,group,origin,parent_slot,pid=CULTIVATION_ROLES[i-6],"cultivate","cultivation",0,source_ids[i-6]
        else:
            role,group,parent_slot,pid="1","explore",0,explorer_source
            origin="retained" if pid else "new"
        theories=[]
        for j in range(12):
            number=i*12+j+1;tid=f"t{number}"
            scope="local" if j<6 else "common"
            row={"id":tid,"number":number,"ruleScope":scope,"ruleGroup":"improve","ruleRole":str(j%6+1)}
            theories.append(row)
            slots[tid]={"modelGroup":group,"modelRole":None if group=="explore" else role,
                        "ruleGroup":row["ruleGroup"],"ruleRole":row["ruleRole"],"ruleScope":scope,
                        "ruleLabel":("固有" if scope=="local" else "共通")+"進化"+str(j%3+1),
                        "parentSlot":parent_slot,"parentId":pid,"origin":origin}
        models.append({"role":role,"group":group,"parentSlot":parent_slot,"parentId":pid,"origin":origin,"theories":theories})
    plan={"round":n,"parents":parents,"generationEvidence":{"previousBoundary":fingerprint(prior)},
          "layout":{"version":STABILITY_LAYOUT,"models":models}}
    public={"ruleMode":"shared-v2","allocation":"coevolution-651-local6-common6",
            "candidateSlots":slots,"specs":dict.fromkeys(slots,{})}
    return plan,public,prior,prior_public

def expect_bad(plan,public,prior,prior_public,slot,pid,origin,reason):
    plan,public=deepcopy((plan,public))
    m=plan["layout"]["models"][slot]
    m.update(parentId=pid,origin=origin)
    for t in m["theories"]:
        public["candidateSlots"][t["id"]].update(parentId=pid,origin=origin)
    try:
        coevolution_meta(plan,public,prior,prior_public)
    except ValueError as exc:
        assert reason in str(exc),str(exc)
    else:
        raise AssertionError("invalid candidate lineage accepted")

# Legacy generation still accepts derived exploration.
args=fixture(TURNOVER_BOUNDARY_START,False,0)
assert len(coevolution_meta(*args))==144
# Both promotion outcomes, all five rotations, win/tie/loss, and a migration vacancy.
count=0
for n in range(TURNOVER_BOUNDARY_START+1,TURNOVER_BOUNDARY_START+11):
    for promoted in (False,True):
        for outcome in (-1,0,1):
            for vacancy in ((False,True) if n==TURNOVER_BOUNDARY_START+1 else (False,)):
                args=fixture(n,promoted,outcome,vacancy)
                plan,public,prior,prior_public=args
                meta=coevolution_meta(*args)
                validate_candidate_matrix(n,meta,[{"id":key} for key in public["specs"]])
                assert all(meta[t["id"]][1]["parentTheoryNumber"] is None for t in plan["layout"]["models"][11]["theories"])
                duty=(n-1-601)%5
                bad=prior["ranked"][0]["id"]
                expect_bad(*args,6+duty,bad,"cultivation","wrong cultivation source")
                expect_bad(*args,11,bad,"retained","turnover exploration must have no parent")
                count+=1
print("PASS",count,"turnover candidate lineage cases, all duties and outcome paths")

# Frozen real plans: keep the three boundary generations in every Pages
# preflight, independent of which round happens to be current.
for n in (676,677,678):
    folder=STORE/"rounds"/str(n)
    if not folder.exists():
        continue  # isolated synthetic fixture checkout
    plan=read_envelope(STORE/"renewal_sessions"/str(n)/"plan.json.gz")
    prior=read_envelope(STORE/"renewal_sessions"/str(n-1)/"boundary.json.gz")
    public=read(folder/"plan.json")
    prior_public=read(STORE/"rounds"/str(n-1)/"plan.json")
    meta=coevolution_meta(plan,public,prior,prior_public)
    validate_candidate_matrix(n,meta,[{"id":key} for key in public["specs"]])
    print("PASS frozen real candidate lineage",n,len(meta))
