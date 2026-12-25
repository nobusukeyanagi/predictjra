"""Public-only lineage from the immutable completed session, not current parents."""
import json,re,sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_layout import GROUPS,ROLES,heat_for_round,fingerprint,model_count,CULTIVATION_START
from core.renewal_cultivation import cultivation_sources as fixed_sources,coevolution_sources,turnover_result
from public_identifiers import theory_label
from parent_rule_display import cultivation_sources,COEVOLUTION_LAYOUT
from core.renewal_layout import COEVOLUTION_LAYOUTS,STABILITY_LAYOUT,TURNOVER_BOUNDARY_START,EVOLUTION_START,coevolution_rule_label
from core.renewal_rule_public_v2 import candidate_slots
from build_lab_dashboard import theory_numbers, category_check_medians

ROOT=Path(__file__).resolve().parents[2]
STORE=ROOT/"data/history_cache/continuous_lab"

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def validate_candidate_matrix(n,meta,candidates):
    expected=model_count(n)*12
    ids=[c["id"] for c in candidates]
    if len(meta)!=expected or len(ids)!=expected or set(meta)!=set(ids):
        raise ValueError("incomplete or duplicate candidate lineage")
    if {number for number,_ in meta.values()}!=set(range(1,expected+1)):
        raise ValueError("invalid candidate numbering matrix")


def coevolution_meta(plan,public,previous,previous_public):
    """Validate local/common scope and the actual prior-round parent lineage."""
    n=plan["round"];layout=plan["layout"]
    if n<601 or layout["version"] not in COEVOLUTION_LAYOUTS or previous["round"]!=n-1 or previous_public["round"]!=n-1:
        raise ValueError("invalid coevolution lineage round")
    if previous["planIdentity"]!=previous_public["planIdentity"] or plan["generationEvidence"]["previousBoundary"]!=fingerprint(previous):
        raise ValueError("wrong preceding boundary")
    retained={p["id"] for group in plan["parents"].values() for p in group}
    turnover=n>TURNOVER_BOUNDARY_START
    if n==EVOLUTION_START:
        from core.renewal_cultivation import evolution_cutover
        expected_parents,choices,_=evolution_cutover(previous["parents"],previous["ranked"])
        if plan["parents"]!=expected_parents:raise ValueError("wrong cutover retained parents")
    else:
        choices=(turnover_result(n-1,plan["parents"],previous["ranked"])[0]
                 if turnover else coevolution_sources(n,plan["parents"],previous["ranked"]))
    if turnover and ([m["group"] for m in layout["models"]]!=(["maintain"]*5+["improve"] if n>=EVOLUTION_START else ["maintain"]*6)+["cultivate"]*5+["explore"]
                     or [m["role"] for m in layout["models"][6:11]]!=list(choices)):
        raise ValueError("invalid turnover model allocation")
    cultivated={r["id"] for r in choices.values()}
    labels=theory_numbers(n-1,previous_public)
    slots=candidate_slots(public)
    meta={}
    for m in layout["models"]:
        role,group,pid,origin=m["role"],m["group"],m["parentId"],m["origin"]
        if group=="maintain":
            if origin!="retained" or pid!=plan["parents"][role][m["parentSlot"]]["id"]:
                raise ValueError("wrong retained source")
        elif group=="improve" and n>=EVOLUTION_START:
            from core.renewal_cultivation import evolution_duty
            duty=evolution_duty(n)
            source=[p for r in ROLES for p in plan["parents"][r]][duty]
            if origin!="evolution" or role!="evolution" or m["parentSlot"]!=duty or pid!=source["id"]:
                raise ValueError("wrong scheduled evolution source")
        elif group=="cultivate":
            if origin!="cultivation" or role not in choices or pid!=choices[role]["id"]:
                raise ValueError("wrong cultivation source")
        elif group=="explore":
            if turnover:
                if origin!="new" or pid is not None or role!="1":
                    raise ValueError("turnover exploration must have no parent")
            elif not ((origin=="new" and pid is None) or (origin=="retained" and pid in retained) or (origin=="cultivation" and pid in cultivated)):
                raise ValueError("wrong exploration source")
        else:raise ValueError("invalid coevolution group")
        label=labels.get(pid) if pid else None
        if pid and not label:raise ValueError("missing prior theory number")
        for t in m["theories"]:
            key=t["id"]
            fields={"parentTheoryNumber":label,"modelGroup":group,"modelRole":None if group=="explore" else role,
                    "ruleGroup":t["ruleGroup"],"ruleRole":t["ruleRole"],"ruleScope":t["ruleScope"],
                    "ruleLabel":coevolution_rule_label(n,t["ruleGroup"],t["ruleRole"],t["ruleScope"]),
                    "parentSlot":m["parentSlot"],"parentId":pid,"origin":origin}
            if key in meta or {k:v for k,v in fields.items() if k!="parentTheoryNumber"}!=slots[key]:
                raise ValueError("public coevolution candidate metadata mismatch")
            meta[key]=(t["number"],fields)
    return meta

def display_history_medians(data,store):
    """Split the public R601+ model groups without changing canonical scores."""
    for h in data.get("history",[]):
        n=h["round"]
        if n<601:
            continue
        folder=store/"rounds"/str(n)
        public=read(folder/"plan.json")
        slots=candidate_slots(public)
        report=read(folder/"report.json")
        categories={key:("improve" if slot["modelGroup"]=="maintain" and slot["modelRole"]=="expansion" else "evolution" if slot["modelRole"]=="evolution" and n>=EVOLUTION_START else slot["modelGroup"])
                    for key,slot in slots.items()}
        groups=("maintain","improve","cultivate","explore","evolution") if n>=EVOLUTION_START else ("maintain","improve","cultivate","explore")
        counts={key:list(categories.values()).count(key) for key in groups}
        if counts["maintain"]!=36 or counts["improve"]!=(24 if n>=EVOLUTION_START else 36) or (n>=EVOLUTION_START and counts["evolution"]!=12) or len(categories)!=144:
            raise ValueError("invalid coevolution display categories")
        display_report={**report,"ranked":[{**row,"category":categories[row["id"]]} for row in report["ranked"]]}
        h["displayCategoryCheckMedians"]=category_check_medians(display_report,{**public,"categoryCounts":counts,"categories":categories})


def enrich(data,store=STORE):
    display_history_medians(data,store)
    comparison=data.get("comparison") or {}
    candidates=comparison.get("candidates") or []
    if not candidates:return
    history=data["history"]
    n=history[-1]["round"]
    public=read(store/"rounds"/str(n)/"plan.json")
    if public.get("ruleMode")!="shared-v2":return
    plan=read_envelope(store/"renewal_sessions"/str(n)/"plan.json.gz")
    if plan["round"]!=n or plan["identity"]!=public["planIdentity"] or plan["identity"]!=fingerprint({k:v for k,v in plan.items() if k!="identity"}):
        raise ValueError("completed candidate plan mismatch")
    layout=plan["layout"]
    if layout["heat"]!=heat_for_round(n,len(plan['parents']['score'])==1):raise ValueError("candidate heat mismatch")
    if layout.get("version") in COEVOLUTION_LAYOUTS:
        previous=read_envelope(store/"renewal_sessions"/str(n-1)/"boundary.json.gz")
        previous_public=read(store/"rounds"/str(n-1)/"plan.json")
        meta=coevolution_meta(plan,public,previous,previous_public)
        validate_candidate_matrix(n,meta,candidates)
        for c in candidates:
            number,fields=meta[c["id"]]
            if c["theoryNumber"]!=f"R{n}-{number:02d}" or c["category"]!=fields["modelGroup"]:
                raise ValueError("candidate numbering/category mismatch")
            c.update(fields)
        if comparison.get("champion"):
            comparison["champion"].update(meta[comparison["champion"]["id"]][1])
        print("PASS",len(meta),"coevolution candidate lineages",n)
        return
    parents={m["parentId"] for m in layout["models"] if m["parentId"]}
    labels={}
    for path in sorted((store/"rounds").glob("*/plan.json"),key=lambda p:int(p.parent.name)):
        r=int(path.parent.name)
        if r>=n:break
        for key,label in theory_numbers(r,read(path)).items():
            if key in parents:labels.setdefault(key,theory_label(label))
        if set(labels)==parents:break
    ranked="rankedRuleIds" in plan
    if ranked:
        previous=read_envelope(store/"renewal_sessions"/str(n-1)/"boundary.json.gz")
        if n>=CULTIVATION_START:
            sources={role:row["id"] if row else None for role,row in fixed_sources(n,previous["parents"],previous).items()}
        else:
            sources=[row["id"] for row in cultivation_sources(previous)]
    meta={}
    for m in layout["models"]:
        role,group=m["role"],m["group"]
        pid=m["parentId"]
        if group=="explore":
            if pid is not None:raise ValueError("exploration has direct parent")
        elif ranked and group=="cultivate":
            if n>=CULTIVATION_START:
                if role not in sources or pid!=sources[role]:raise ValueError("wrong fixed cultivation source")
            elif not role.isdigit() or not 1<=int(role)<=len(sources) or pid!=sources[int(role)-1]:
                raise ValueError("wrong cultivation source")
        elif pid!=plan["parents"][role][m["parentSlot"]]["id"]:
            raise ValueError("wrong generation parent")
        label=labels.get(pid) if pid else None
        if pid and not label:raise ValueError("parent theory number unavailable")
        for row in m["theories"]:
            if row["id"] in meta:raise ValueError("duplicate candidate")
            fields=dict(parentTheoryNumber=label,modelGroup=group,modelRole=None if ranked and group=="explore" else role,
                ruleGroup=row["ruleGroup"],ruleRole=row["ruleRole"] if ranked or row["ruleGroup"]!="explore" else None)
            if ranked:
                fields["ruleLabel"]={"maintain":"継承","improve":"進化","explore":"探索"}[row["ruleGroup"]]+row["ruleRole"]
            meta[row["id"]]=(row["number"],fields)
    validate_candidate_matrix(n,meta,candidates)
    for c in candidates:
        number,fields=meta[c["id"]]
        if c["theoryNumber"]!=f"R{n}-{number:02d}" or c["category"]!=fields["modelGroup"]:
            raise ValueError("candidate numbering/category mismatch")
        c.update(fields)
    if comparison.get("champion"):
        winner=next(c for c in candidates if c["id"]==comparison["champion"]["id"])
        comparison["champion"].update(meta[winner["id"]][1])
    print("PASS",len(meta),"candidate lineages",n,"direct parents",len(parents))

if __name__=="__main__":
    path=Path(sys.argv[1]);data=read(path);enrich(data)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")

