"""Model ancestry regressions: old seed, new birth, shared descendants, and missing data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from core.renewal_envelope import write_envelope
from core.renewal_layout import model_count
from model_ancestry import ModelAncestry,enrich,parent_history


def archive(store,n,parents,*,old=False):
    folder=store/"rounds"/str(n)
    folder.mkdir(parents=True)
    session=store/"renewal_sessions"/str(n)
    session.mkdir(parents=True)
    specs={};slots={};models=[];ranked=[]
    for i in range(model_count(n)):
        ids=[]
        for j in range(12):
            tid=f"{n:04d}{i:02d}{j:02d}".ljust(64,"a")
            ids.append(tid)
            specs[tid]={"model":{"structure":{"family":"fixture","slot":i,"round":n},"spec":{}},"rule":{"slot":j}}
            slots[tid]={"parentId":parents.get(i),"ruleRole":str(j),"modelGroup":"maintain" if i<6 else "cultivate" if i<11 else "explore","modelRole":"score" if i<3 else "expansion" if i<6 else str(i)}
            ranked.append({"id":tid,"score":100+j,"researchScore":100+j,"stability":100-j})
        models.append({"modelIdentity":str(i),"parentId":parents.get(i),"theories":[{"id":tid} for tid in ids]})
    identity=f"fixture-{n}"
    public={"round":n,"specs":specs,"planIdentity":identity}
    if old:
        write_envelope(session/"plan.json.gz",{"round":n,"identity":identity,"layout":{"models":models}})
    else:
        public["candidateSlots"]=slots
    (folder/"plan.json").write_text(json.dumps(public),encoding="utf-8")
    result={"round":n,"planIdentity":identity,"ranked":ranked}
    (folder/"report.json").write_text(json.dumps(result),encoding="utf-8")
    write_envelope(session/"boundary.json.gz",result)
    return list(specs)


def test():
    with TemporaryDirectory() as temp:
        store=Path(temp)
        seed="1234567890abcdef"
        legacy=store/"rounds"/"105"
        legacy.mkdir(parents=True)
        (legacy/"plan.json").write_text(json.dumps({"round":105,"specs":{"other":{},seed:{}}}),encoding="utf-8")
        r201=archive(store,201,{0:seed},old=True)
        r202=archive(store,202,{0:r201[0],1:r201[12]},old=True)
        # Older three-heat source can skip one or more rounds.
        r290=archive(store,290,{0:r201[0],1:r202[12]})
        trace=ModelAncestry(store)
        assert trace.for_number(290,"R290-01")=="R105-02"
        assert trace.for_number(290,"R290-13")=="R201-24"
        previous=archive(store,600,{0:r290[0]})
        for n in range(601,606):
            previous=archive(store,n,{0:previous[0]})
        r605=previous
        r606=archive(store,606,{0:r605[0],1:r605[0]})
        r607=archive(store,607,{0:r606[0],1:r606[12],2:r606[24],3:r606[25],4:"f"*64})
        trace=ModelAncestry(store)
        assert trace.for_number(607,"R607-01")=="R105-02"
        assert trace.for_number(607,"R607-13")=="R105-02"
        assert trace.for_number(607,"R607-25")==trace.for_number(607,"R607-37")=="R606-25"
        assert trace.for_number(607,"R607-49") is None
        assert trace.for_number(607,"R607-133")=="R607-133"
        rows=[{"theoryNumber":f"R607-{i*12+1:02d}","status":"promoted" if i==0 else "continued"} for i in range(12)]
        enrich({"renewal":{"previousModelRound":607,"previousModels":rows}},store)
        assert len(rows)==12 and all("ancestorTheoryNumber" in r for r in rows)
        assert rows[0]["status"]=="promoted" and rows[0]["ancestorTheoryNumber"]=="R105-02"
        assert rows[4]["ancestorTheoryNumber"] is None
        assert rows[-1]["ancestorTheoryNumber"]==rows[-1]["theoryNumber"]
        history=parent_history(trace,607)
        assert [r["round"] for r in history]==[606,607]
        models=history[-1]["models"]
        assert len(models)==12 and models[3]["sourceSlot"]==2
        assert models[0]["sourceTheoryNumber"]=="R606-01"
        assert models[1]["group"]=="maintain" and models[3]["group"]=="improve"
        assert models[4]["sourceSlot"] is None and models[4]["new"] is False
        assert models[11]["new"] is True and models[11]["sourceSlot"] is None
        # Missing rounds break the lines rather than jumping over a gap.
        archive(store,609,{0:r607[0]})
        gap=parent_history(trace,609)
        assert [r["round"] for r in gap]==[606,607,609]
        assert gap[-1]["models"][0]["sourceSlot"] is None and not gap[-1]["models"][0]["new"]
        # R601+ cannot silently attach an earlier occurrence across a gap.
        archive(store,608,{0:r605[0]})
        assert ModelAncestry(store).for_number(608,"R608-01") is None


if __name__=="__main__":
    test()
    print("PASS exact model ancestry, shared roots, birth representatives and missing source")

