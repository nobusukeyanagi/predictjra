"""Aggregate R601+ candidate workers and verify the next-round handoff.

The five common rules provide a comparable prediction-distance basis across
all twelve models. Local rules contribute to each model's best research score,
but are never compared as if they were common. The adoption gate is unchanged.
"""
from copy import deepcopy
from functools import lru_cache
import math
from statistics import fmean

from . import renewal_coevolution as policy
from .renewal_coevolution_plan import VERSION as LAYOUT_VERSION, validate_payload
from .renewal_generation import model_id
from .renewal_layout import fingerprint, RESEARCH_YEARS, ROLES, STABILITY_POLICY_START, TURNOVER_BOUNDARY_START, EVOLUTION_START
from .renewal_boundary import evaluate_record, validate_record
from .renewal_rule_boundary_v2 import VERSION, validate_inputs
from .renewal_rule_policy import model_originality, fraction
from select_renewal_parents import encode, rule_difference, structural


def compatibility_rules(entries, bank, *, stable=False):
    """Three legacy state keys are compatibility metadata, not rule parents.

    Actual next common mutation sources are chosen anew from all 144 rows by
    policy.common_sources (global best and best remaining common mean).
    """
    _, _, means = policy.common_sources(entries, [r["id"] for r in bank],stable=stable)
    lookup = {r["id"]:r["rule"] for r in bank}
    ids = sorted(means, key=lambda k:(-means[k],k))
    selected = dict(zip(ROLES,ids[:3]))
    return {"parents":{r:deepcopy(lookup[k]) for r,k in selected.items()},
            "parentIds":selected,
            "metrics":{k:{"score":means[k],"selectedMetric":means[k]} for k in ids},
            "compatibilityOnly":True}


def retired_models(plan, entries, parents):
    retained=policy.validate_parents(parents,plan["round"])
    lookup={e["id"]:e for e in entries}
    retired=deepcopy(plan["retired"])
    if plan["round"]>TURNOVER_BOUNDARY_START:
        from .renewal_cultivation import turnover_result
        _,loser=turnover_result(plan["round"],parents,entries)
        if plan["round"]>=EVOLUTION_START:
            from .renewal_cultivation import evolution_duel
            _,duel_loser=evolution_duel(plan["round"],entries)
            retired["A"].append({"retiredAt":plan["round"],"role":duel_loser["role"],"parent":deepcopy(duel_loser)})
        retired["A"].append({"retiredAt":plan["round"],"role":loser["role"],"parent":deepcopy(loser)})
        return retired
    for role in ROLES:
        for p in plan["parents"][role]:
            mid=model_id(p)
            if mid not in retained:
                ref=plan["parentRefs"][mid]["theory"]
                if plan["round"]>=STABILITY_POLICY_START:
                    ref=policy.stability_rank([e for e in entries if e["modelId"]==mid])[0]["id"]
                retired["A"].append({"retiredAt":plan["round"],"role":role,
                                     "parent":deepcopy(lookup[ref])})
    return retired


def finalize(plan, workers, control):
    validate_payload(plan)
    coverage,snapshot,incumbent=validate_inputs(plan,workers,control)
    layout=plan["layout"];years=plan["years"]
    keys=[r["id"] for r in layout["ruleBank"]]
    models={m["modelIdentity"]:m for m in layout["models"]}
    entries=[];common={}
    for mid,m in models.items():
        w=workers[mid]
        common[mid]={}
        for t in m["theories"]:
            row=w["records"][t["id"]]
            e=evaluate_record({k:v for k,v in row.items() if k not in ("predictions","coverage")},years)
            entries.append({**e,"id":t["id"],"modelId":mid,
                            "structure":deepcopy(m["model"]["structure"]),"spec":deepcopy(m["model"]["spec"]),
                            "bestRule":deepcopy(t["policy"]),"group":m["group"],"role":m["role"],
                            "number":t["number"],"ruleId":t["ruleId"],"ruleScope":t["ruleScope"]})
            if t["ruleScope"]=="common":common[mid][t["ruleId"]]=t["id"]
        if set(common[mid])!=set(keys):raise ValueError("missing common rule evidence")
    entries=policy.ranked_rows(entries)
    @lru_cache(None)
    def vectors(mid,key):
        row=workers[mid]["records"][common[mid][key]]["predictions"]
        return encode([p for y in RESEARCH_YEARS for p in row[str(y)]])
    pairs={}
    @lru_cache(None)
    def pair(a,b):
        st,parts=structural(models[a]["model"]["structure"],models[b]["model"]["structure"])
        distances=[rule_difference(vectors(a,k),vectors(b,k)) for k in keys]
        pred=math.fsum(distances)/len(keys)
        value=model_originality(st,pred)
        pairs[a+":"+b]={"structure":st,"classes":parts,"rules":distances,"prediction":pred,"distance":value}
        return value
    stable=plan["round"]>=STABILITY_POLICY_START
    parents=policy.select_retained(entries,lambda a,b:pair(*sorted((a["modelId"],b["modelId"]))),stable=stable,boundary_round=plan['round'] if plan['round']>TURNOVER_BOUNDARY_START else None)
    winner=entries[0]
    ref=evaluate_record(incumbent,years)
    checks={"researchImprovement":winner["researchScore"]>ref["researchScore"],
            "checkImprovement":winner["validationScore"]>ref["validationScore"]}
    return {"version":VERSION,"round":plan["round"],"heat":"A","candidateCount":144,
            "ranked":entries,"selected":winner,"parents":parents,"retired":retired_models(plan,entries,parents),
            "parentRules":compatibility_rules(entries,layout["ruleBank"],stable=plan["round"]>=STABILITY_POLICY_START),"pairEvidence":pairs,
            "workerCount":len(workers),"candidateModelCount":len(models),"raceCounts":{y:len(ids) for y,ids in coverage.items()},
            "snapshot":snapshot,"adoption":{"id":winner["id"],"incumbentId":ref["id"],"checks":checks,
                                           "qualified":all(checks.values()),"productionPromoted":False},
            "incumbent":ref,"incumbentProvenance":control["provenance"],
            "productionPromoted":False,"planDigest":fingerprint(plan),"layoutVersion":layout["version"]}


def validate_selection(plan,result):
    """Rebuild selection from frozen research scores and recorded distances.

    Actual prediction vectors are checked at the worker merge. The sealed
    boundary retains the measured pair components so retries need no training.
    """
    validate_payload(plan)
    layout=plan["layout"];entries=result["ranked"]
    if result.get("layoutVersion")!=layout["version"] or result["workerCount"]!=12 or result["candidateModelCount"]!=12:
        raise ValueError("invalid coevolution boundary")
    if result["candidateCount"]!=144 or entries!=policy.ranked_rows(entries):
        raise ValueError("invalid research ranking")
    policy.histories(entries)
    expected={t["id"]:(m,t) for m in layout["models"] for t in m["theories"]}
    if set(expected)!={e["id"] for e in entries}:raise ValueError("incomplete boundary candidates")
    counts=result["raceCounts"];years=plan["years"];snapshot=result["snapshot"]
    for e in entries:
        m,t=expected[e["id"]]
        if (e["modelId"],e["group"],e["role"],e["number"],e["ruleId"],e["ruleScope"],e["bestRule"])!=(m["modelIdentity"],m["group"],m["role"],t["number"],t["ruleId"],t["ruleScope"],t["policy"]):
            raise ValueError("candidate slot evidence mismatch")
        if e["structure"]!=m["model"]["structure"] or e["spec"]!=m["model"]["spec"]:
            raise ValueError("candidate model evidence mismatch")
        validate_record(e,years,counts,snapshot)
        scored=evaluate_record(e,years)
        if any(e[k]!=scored[k] for k in ("researchScore","stability","validationScore")):
            raise ValueError("candidate score evidence mismatch")
    used=set()
    def distance(a,b):
        key=":".join(sorted((a["modelId"],b["modelId"])))
        evidence=result["pairEvidence"].get(key)
        if evidence is None:raise ValueError("missing selection pair evidence")
        used.add(key)
        st,parts=structural(a["structure"],b["structure"])
        ds=evidence["rules"]
        if len(ds)!=len(layout["ruleBank"]):raise ValueError("wrong common distance count")
        pred=math.fsum(fraction(v) for v in ds)/len(layout["ruleBank"])
        value=model_originality(st,pred)
        if (st,parts,pred,value)!=(evidence["structure"],evidence["classes"],evidence["prediction"],evidence["distance"]):
            raise ValueError("inconsistent selection pair evidence")
        return value
    parents=policy.select_retained(entries,distance,stable=plan["round"]>=STABILITY_POLICY_START,boundary_round=plan["round"] if plan["round"]>TURNOVER_BOUNDARY_START else None)
    if parents!=result["parents"] or used!=set(result["pairEvidence"]):
        raise ValueError("invalid selected parents or pair evidence")
    if retired_models(plan,entries,parents)!=result["retired"]:
        raise ValueError("invalid retirement evidence")
    if compatibility_rules(entries,layout["ruleBank"],stable=plan["round"]>=STABILITY_POLICY_START)!=result["parentRules"]:
        raise ValueError("invalid compatibility rule snapshot")
    ref=result["incumbent"]
    validate_record(ref,years,counts,snapshot)
    ref=evaluate_record(ref,years)
    checks={"researchImprovement":entries[0]["researchScore"]>ref["researchScore"],
            "checkImprovement":entries[0]["validationScore"]>ref["validationScore"]}
    if result["adoption"]!={"id":entries[0]["id"],"incumbentId":plan["incumbentEvent"]["id"],"checks":checks,
                            "qualified":all(checks.values()),"productionPromoted":False} or ref["id"]!=plan["incumbentEvent"]["id"]:
        raise ValueError("invalid adoption evidence")
    return result
