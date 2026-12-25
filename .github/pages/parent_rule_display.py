"""Read-only Pages display adapter; deliberately outside the research runtime.
A rule's representative is its highest research-scoring model, with the
same model's judgment score. Parent selection metrics remain unchanged.
"""
import json,math,re,sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_rule_policy import rule_id
from core.renewal_layout import period_research_score,ROLES,fingerprint,model_count,CULTIVATION_START,CULTIVATION_ROLES,ranked_rule_counts
from core.renewal_cultivation import cultivation_sources as fixed_sources,coevolution_sources,turnover_result

ROOT=Path(__file__).resolve().parents[2]
STORE=ROOT/"data/history_cache/continuous_lab"

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def ranked_parent_source(roles):
    matches=[re.fullmatch(r"R(\d+)-(0[1-9]|1[0-2])",e["label"]) for e in roles.values()]
    if not matches or not all(matches) or len({m[1] for m in matches})!=1:
        raise ValueError("invalid ranked parent source labels")
    n=int(matches[0][1])
    count=ranked_rule_counts(n+1)[0]
    if set(roles)!=set(ROLES[:count]) or [roles[r]["rank"] for r in ROLES[:count]]!=list(range(1,count+1)):
        raise ValueError("invalid ranked parent roles")
    return n,count


def enrich(data,store=STORE):
    renewal=data.get("renewal") or {}
    parents=renewal.get("parentRules")
    if not parents:return
    seed=None
    for heat,roles in parents.items():
        ranked=all("rank" in e for e in roles.values())
        if ranked:
            n,count=ranked_parent_source(roles)
            for e in roles.values():e["sourceRound"]=n
        else:
            n=roles[ROLES[0]]["sourceRound"]
        if any(e["sourceRound"]!=n for e in roles.values()):raise ValueError("mixed parent rule rounds")
        report=read(store/"rounds"/str(n)/"report.json")
        if report.get("ruleMode")!="shared-v2":
            # Migration candidates were evaluated in the research years only.
            # They are not official twelve-slot rules; never invent labels or
            # judgment scores, or use the original v1 score as a substitute.
            if seed is None:
                seed=read_envelope(store/"renewal_rule_v2_seed.json.gz")
            sel=seed["selections"][heat]
            if seed["sources"][heat]["round"]!=n:raise ValueError("invalid initial source")
            for role,e in roles.items():
                if sel["parentIds"][role]!=e["id"]:raise ValueError("invalid initial parent")
                e.update(label="―",initial=True,researchScore=sel["metrics"][e["id"]]["score"],checkScore=None)
            continue
        plan=read(store/"rounds"/str(n)/"plan.json")
        bank=plan["ruleBank"]
        if plan["planIdentity"]!=report["planIdentity"] or plan["round"]!=n or report["round"]!=n or len(bank)!=12:
            raise ValueError("invalid completed rule report")
        ids=[r["id"] for r in bank]
        if len(set(ids))!=12:raise ValueError("duplicate rule slots")
        grouped={rid:[] for rid in ids}
        for row in report["ranked"]:
            key=rule_id(row["spec"]["rule"])
            grouped[key].append(row)
        if any(len(rows)!=model_count(n) or len({r["modelId"] for r in rows})!=model_count(n) for rows in grouped.values()):
            raise ValueError("incomplete rule/model results")
        if ranked:
            selection=report["parentRules"]
            incumbent=set(selection["parentIds"].values())
            order=selection.get("rankedRuleIds") or sorted(ids,key=lambda k:(-max(r["score"] for r in grouped[k]),k not in incumbent,k))
            if len(order)<count or len(set(order))!=len(order) or not set(order)<=set(ids):
                raise ValueError("invalid ranked rule evidence")
        for role,e in roles.items():
            rid=e["id"]
            expected=order[e["rank"]-1] if ranked else report["parentRules"]["parentIds"][role]
            if expected!=rid:raise ValueError("invalid completed parent rule")
            best=min(grouped[rid],key=lambda r:(-r["score"],r["id"]))
            research=period_research_score(best["yearly"],report["developmentYears"])
            check=period_research_score(best["yearly"],report["checkYears"])
            if not math.isclose(research,best["score"],abs_tol=1e-9,rel_tol=0) or not math.isclose(research,report["parentRules"]["metrics"][rid]["score"],abs_tol=1e-9,rel_tol=0):
                raise ValueError("rule representative score mismatch")
            e.update(label=f"R{n}-{ids.index(rid)+1:02d}",researchScore=research,checkScore=check)
            print("PARENT RULE",heat,role,e["label"],round(research,4),round(check,4))
def cultivation_sources(boundary):
    # Same ordering and exclusion as renewal_allocation.next_sources.
    occupied={p["modelId"] for rows in boundary["parents"].values() for p in rows}
    seen=set();sources=[]
    for row in sorted(boundary["ranked"],key=lambda e:(-e["researchScore"],e["id"])):
        mid=row["modelId"]
        if row["group"] not in ("cultivate","explore") or mid in occupied or mid in seen:continue
        sources.append(row);seen.add(mid)
        if len(sources)==2:break
    return sources

def completed_session(store,n):
    report=read(store/"rounds"/str(n)/"report.json")
    plan=read_envelope(store/"renewal_sessions"/str(n)/"plan.json.gz")
    boundary=read_envelope(store/"renewal_sessions"/str(n)/"boundary.json.gz")
    if (plan["round"]!=n or boundary["round"]!=n or report["round"]!=n
        or plan["identity"]!=report["planIdentity"]
        or plan["identity"]!=fingerprint({k:v for k,v in plan.items() if k!="identity"})):
        raise ValueError("invalid parent pool source")
    return plan,boundary

def cultivation_changes(plan,sources,previous_sources):
    """Compare direct cultivation lineage, not the identity of a mutated model.

    Any descendant of a previous cultivation source is unchanged, regardless
    of rank. A newly selected lineage is a replacement. Use the frozen plan,
    never infer from changing public theory numbers or similar scores.
    """
    models={m["modelIdentity"]:m for m in plan["layout"]["models"]}
    prior_ids={row["id"] for row in previous_sources}
    changes=[]
    for row in sources:
        model=models[row["modelId"]]
        if model["group"]!=row["group"] or model["group"] not in ("cultivate","explore"):
            raise ValueError("invalid cultivation source lineage")
        changes.append(model["group"]!="cultivate" or model["parentId"] not in prior_ids)
    return changes

def previous_models(plan,boundary,sources,*,stable=False,pending=False):
    """Represent every previous model by its best research theory.

    Use the completed session's model identities and verified next sources;
    never infer promotions from a change of rank, role or theory number.
    """
    n=plan["round"]
    models=plan["layout"]["models"]
    best={}
    for row in sorted(boundary["ranked"],key=lambda e:(-e["stability"] if stable else -e["researchScore"],-e["researchScore"],e["id"])):
        best.setdefault(row["modelId"],row)
    expected={m["modelIdentity"] for m in models}
    if boundary["round"]!=n or len(expected)!=model_count(n) or set(best)!=expected:
        raise ValueError("incomplete previous model representatives")
    maintain={e["modelId"] for entries in boundary["parents"].values() for e in entries}
    cultivate={e["modelId"] for e in (sources.values() if isinstance(sources,dict) else sources) if e is not None}
    if maintain & cultivate or not (maintain|cultivate)<=expected:
        raise ValueError("invalid next model selection")
    rows=[]
    for model in models:
        mid=model["modelIdentity"];group=model["group"];e=best[mid]
        if (e["group"]!=group or e["role"]!=model["role"]
            or not any(t["id"]==e["id"] and t["number"]==e["number"] for t in model["theories"])):
            raise ValueError("previous model representative mismatch")
        target="maintain" if mid in maintain else "cultivate" if mid in cultivate else None
        status="pending" if pending else "retired" if target is None else "continued" if target==group else "demoted" if group=="maintain" and target=="cultivate" else "promoted"
        rows.append({"modelId":mid,"group":group,"theoryNumber":f'R{n}-{e["number"]:02d}',
                     "researchScore":e["researchScore"],"checkScore":e.get("validationScore"),
                     "status":status,"nextGroup":target})
    return rows

from core.renewal_layout import COEVOLUTION_LAYOUT, COEVOLUTION_LAYOUTS, STABILITY_LAYOUT, STABILITY_POLICY_START, TURNOVER_BOUNDARY_START, EVOLUTION_START

def annotate_coevolution(renewal,n,plan,boundary,store):
    """Use the real next selection, including R600→R601's six-parent migration."""
    parents=boundary["parents"]
    stable=boundary.get("layoutVersion")==STABILITY_LAYOUT
    if n+1==EVOLUTION_START:
        from core.renewal_cultivation import evolution_cutover
        parents,cutover_choices,_=evolution_cutover(parents,boundary["ranked"])
    active_path=store/"renewal_sessions"/str(n+1)/"plan.json.gz"
    pending=n==TURNOVER_BOUNDARY_START and not active_path.exists()
    if active_path.exists():
        active=read_envelope(active_path)
        if (active["round"]!=n+1 or active["layout"]["version"] not in COEVOLUTION_LAYOUTS
            or active["identity"]!=fingerprint({k:v for k,v in active.items() if k!="identity"})):
            raise ValueError("invalid active coevolution plan")
        if n>=601 and n+1 not in (STABILITY_POLICY_START,TURNOVER_BOUNDARY_START+1) and active["parents"]!=parents:raise ValueError("next coevolution parents changed")
        parents=active["parents"]
        stable=active["layout"]["version"]==STABILITY_LAYOUT
    elif n<601:
        raise ValueError("R601 display requires a real frozen migration plan")
    if {r:len(parents[r]) for r in ROLES}!={"score":1,"stability":2,"expansion":2 if n+1>=EVOLUTION_START else 3}:
        raise ValueError("incomplete six-parent selection")
    if n>=TURNOVER_BOUNDARY_START:
        if renewal.get("turnoverBoundaryStart")!=TURNOVER_BOUNDARY_START or renewal.get("selectionTransitionPending")!=pending:
            raise ValueError("incorrect turnover display state")
        choices={} if pending else cutover_choices if n+1==EVOLUTION_START else turnover_result(n,parents,boundary["ranked"])[0]
    else:
        choices=coevolution_sources(n+1,parents,boundary["ranked"],stable=stable)
    expected=previous_models(plan,{**boundary,"parents":parents},choices,stable=stable,pending=pending)
    published=renewal.get("previousModels",[])
    if [{k:r.get(k) for k in e} for r,e in zip(published,expected)]!=expected or len(published)!=len(expected):
        raise ValueError("published coevolution model representatives differ")
    # Verify each role/source identity and preserve prior rule numbers. The
    # three compatibility rule-state keys intentionally have no public table.
    if renewal.get("parentRules"):raise ValueError("legacy parent rules exposed in coevolution")
    for role in ROLES:
        rows=renewal["parents"][role]
        if [(x["id"],x["modelId"]) for x in rows]!=[(p["id"],p["modelId"]) for p in parents[role]]:
            raise ValueError("published coevolution parent mismatch")
        old={p["modelId"] for group in plan["parents"].values() for p in group}
        for row in rows:row["changed"]=row["modelId"] not in old
    if n>=601:
        prior=read_envelope(store/"renewal_sessions"/str(n-1)/"boundary.json.gz")
        if n==EVOLUTION_START:
            from core.renewal_cultivation import evolution_cutover
            expected_parents,prior_sources,_=evolution_cutover(prior["parents"],prior["ranked"])
            if plan["parents"]!=expected_parents:raise ValueError("completed evolution cutover parent mismatch")
        else:
            prior_sources=(turnover_result(n-1,plan["parents"],prior["ranked"])[0]
                           if n>TURNOVER_BOUNDARY_START else coevolution_sources(n,plan["parents"],prior["ranked"]))
        actual={m["role"]:m["parentId"] for m in plan["layout"]["models"] if m["group"]=="cultivate"}
        if actual!={r:e["id"] for r,e in prior_sources.items()}:
            raise ValueError("completed coevolution cultivation lineage mismatch")
    print("PASS coevolution parent and cultivation sources",n+1,len(choices))

def annotate_pools(data,store=STORE):
    renewal=data.get("renewal") or {}
    start=renewal.get("allocationStart")
    if not isinstance(start,int) or not data.get("history"):return
    n=data["history"][-1]["round"]
    if n+1<start:return
    plan,boundary=completed_session(store,n)
    if renewal.get("coevolutionStart")==601:
        annotate_coevolution(renewal,n,plan,boundary,store)
        return
    sources=cultivation_sources(boundary) if n+1<CULTIVATION_START else fixed_sources(n+1,boundary["parents"],boundary)
    renewal["previousModels"]=previous_models(plan,boundary,sources)
    previous_sources=[]
    if n>=start:
        _,prior=completed_session(store,n-1)
        if n>=CULTIVATION_START:
            previous_sources=fixed_sources(n,prior["parents"],prior)
            actual={m["role"]:m["parentId"] for m in plan["layout"]["models"] if m["group"]=="cultivate"}
            expected={r:e["id"] if e else None for r,e in previous_sources.items()}
            if actual!=expected:
                raise ValueError("previous fixed cultivation source mismatch")
        else:
            previous_sources=cultivation_sources(prior)
            actual=[m["parentId"] for m in plan["layout"]["models"] if m["group"]=="cultivate"]
            if actual!=[r["id"] for r in previous_sources]:
                raise ValueError("previous cultivation source mismatch")
    for role in ROLES:
        e=renewal["parents"][role][0]
        if e["modelId"]!=boundary["parents"][role][0]["modelId"]:
            raise ValueError("published parent model mismatch")
        e["changed"]=e["modelId"]!=plan["parents"][role][0]["modelId"]
    previous_rules=[r["id"] for r in plan["layout"]["ruleBank"] if r["group"]=="maintain"]
    for i,role in enumerate(ROLES[:ranked_rule_counts(n+1)[0]]):
        e=renewal["parentRules"]["A"][role]
        e["changed"]=i>=len(previous_rules) or e["id"]!=previous_rules[i]
    if n+1>=CULTIVATION_START:
        models={m["modelIdentity"]:m for m in plan["layout"]["models"]}
        renewal["cultivationParents"]=[]
        for role in CULTIVATION_ROLES:
            row=sources.get(role)
            if row is None:
                renewal["cultivationParents"].append({"slot":role,"theoryNumber":"新規" if role in sources else "探索補充"})
                continue
            m=models[row["modelId"]]
            changed=m["group"]!="cultivate" or (n>=CULTIVATION_START and m["parentId"] is None)
            renewal["cultivationParents"].append({"slot":role,
                "theoryNumber":f'R{n}-{row["number"]:02d}',"researchScore":row["researchScore"],
                "checkScore":row.get("validationScore"),"changed":changed})
    else:
        changes=cultivation_changes(plan,sources,previous_sources)
        renewal["cultivationParents"]=[
            {"theoryNumber":f'R{n}-{row["number"]:02d}',"researchScore":row["researchScore"],
             "checkScore":row.get("validationScore"),"changed":changed}
            for row,changed in zip(sources,changes)]
    print("PASS current cultivation sources and parent replacement flags",n+1,len(sources))

def main():
    path=Path(sys.argv[1]);data=read(path);enrich(data);annotate_pools(data)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
if __name__=="__main__":main()

