"""R601 plan adapter. Existing v2 envelopes and workers, new model/rule layout.

This module does not enable the coordinator or change maintenance settings.
The preceding confirmed boundary remains the only source of model/rule scores.
"""
from copy import deepcopy
from functools import lru_cache
import math

from . import renewal_coevolution as policy
from .renewal_generation import model_id, theory_id, initial_rule
from .renewal_layout import fingerprint, RESEARCH_YEARS, ROLES, STABILITY_POLICY_START, TURNOVER_BOUNDARY_START, EVOLUTION_START, coevolution_layout, COEVOLUTION_LAYOUTS
from .renewal_rule_policy import rule_id, model_originality, sample_races

VERSION = "renewal-coevolution-layout-v1"


def build_layout(n, models, banks):
    if n < policy.START:
        raise ValueError("invalid coevolution round")
    expected = [(role, i) for role in ROLES for i in range(policy.parent_counts(n)[role])]
    retained_count=len(expected)
    if [(m["role"], m["parentSlot"]) for m in models[:retained_count]] != expected:
        raise ValueError("invalid retained order")
    if n>TURNOVER_BOUNDARY_START and (any(m['group']!='cultivate' for m in models[6:11]) or models[11]['origin']!='new'):
        raise ValueError('turnover requires five cultivation models and new explorer')
    extra = 2
    for i, m in enumerate(models):
        if model_id(m["model"]) != m["modelIdentity"]:
            raise ValueError("model identity mismatch")
        if i < retained_count:
            if m["group"] != "maintain" or m["origin"] != "retained" or not m["parentId"]:
                raise ValueError("invalid retained model")
        elif i==5 and n>=EVOLUTION_START:
            from .renewal_cultivation import evolution_duty
            if (m["group"],m["role"],m["origin"],m["parentSlot"])!=("improve","evolution","evolution",evolution_duty(n)) or not m["parentId"]:
                raise ValueError("invalid scheduled evolution")
        elif i < 11:
            if m["group"] == "cultivate":
                if m["role"] != policy.CULTIVATION_ROLES[i-6] or m["origin"] != "cultivation" or not m["parentId"]:
                    raise ValueError("invalid cultivation slot")
            elif m["group"] == "explore" and m["role"] == str(extra):
                extra += 1
            else:
                raise ValueError("invalid vacant slot")
        elif m["group"] != "explore" or m["role"] != "1":
            raise ValueError("missing normal explorer")
        if m["group"] == "explore" and (m["origin"] not in ("new", "retained", "cultivation") or
            (m["parentId"] is None) != (m["origin"] == "new")):
            raise ValueError("invalid exploration provenance")
    result = policy.build_theories(models, banks, n)
    shared = [[r for r in banks[m["modelIdentity"]] if r["scope"] == "common"] for m in models]
    if any(b != shared[0] for b in shared):
        raise ValueError("inconsistent common bank metadata")
    return {"version": coevolution_layout(n), "round": n, "heat": "A", "models": result,
            "ruleBank": deepcopy(shared[0]), "modelBanks": deepcopy(banks),
            "theoryCount": 144,
            "categoryCounts": {g: 12*sum(m["group"] == g for m in models)
                               for g in ("maintain", "improve", "cultivate", "explore")},
            "commonRuleVersion": fingerprint([r["id"] for r in shared[0]])}


def make_tasks(layout, parents):
    retained = policy.validate_parents(parents,layout["round"])
    tasks = {m["modelIdentity"]: {"model": deepcopy(m["model"]), "theories": deepcopy(m["theories"]),
                                  "candidate": True} for m in layout["models"]}
    refs = {}
    for r in ROLES:
        for p in parents[r]:
            mid = model_id(p)
            t = theory_id(p, initial_rule(p))
            if layout["round"]<STABILITY_POLICY_START and t not in {x["id"] for x in tasks[mid]["theories"]}:
                raise ValueError("retained source rule absent")
            refs[mid] = {"id": p["id"], "theory": t}
    if layout["round"]>=EVOLUTION_START:
        from .renewal_cultivation import evolution_duty
        parent=[p for role in ROLES for p in parents[role]][evolution_duty(layout["round"])]
        if layout["models"][5]["parentId"]!=parent["id"]:
            raise ValueError("evolution must derive from its scheduled incumbent")
    if retained != {m["modelIdentity"] for m in layout["models"][:len(retained)]}:
        raise ValueError("retained task mismatch")
    return tasks, refs


def validate_payload(p):
    layout = p["layout"]
    models = [{k:v for k,v in m.items() if k != "theories"} for m in layout["models"]]
    if build_layout(p["round"], models, layout["modelBanks"]) != layout:
        raise ValueError("coevolution layout mismatch")
    tasks, refs = make_tasks(layout, p["parents"])
    if tasks != p["tasks"] or refs != p["parentRefs"] or list(tasks) != p["taskOrder"]:
        raise ValueError("coevolution tasks mismatch")
    evidence = p["generationEvidence"]
    if evidence["previousRound"] != p["round"]-1 or evidence["novelty"]["kind"] != ("research-prediction-novelty-v2" if p["round"]>=STABILITY_POLICY_START else "research-prediction-novelty-v1"):
        raise ValueError("missing coevolution generation evidence")
    if evidence["novelty"]["accepted"] != (78 if p["round"]>=STABILITY_POLICY_START else 77):
        raise ValueError("incomplete rule novelty coverage")
    return p


def previous_rows(previous, previous_plan):
    if (previous["round"] != previous_plan["round"] or previous["planDigest"] != fingerprint(previous_plan)
        or previous["planIdentity"] != previous_plan["identity"]):
        raise ValueError("previous boundary not bound to its plan")
    rows = previous["ranked"]
    policy.histories(rows)
    expected = {t["id"]:(m["modelIdentity"],t["ruleId"]) for m in previous_plan["layout"]["models"] for t in m["theories"]}
    if {r["id"]:(r["modelId"],r["ruleId"]) for r in rows} != expected:
        raise ValueError("previous candidate history mismatch")
    common = [r["id"] for r in previous_plan["layout"]["ruleBank"]]
    return rows, common


class MigrationDistance:
    """R600 frozen common-rule predictions, recomputed only when necessary."""
    def __init__(self, plan, previous, root, cache):
        self.plan, self.root, self.cache = plan, root, cache
        self.rows, self.common = previous_rows(previous, plan)
        self.by_model = policy.histories(self.rows)
        self.models = {m["modelIdentity"]:m for m in plan["layout"]["models"]}
        self.coverage = None
        self.evidence = {}
        self.previous_pairs=previous.get("pairEvidence",{}) if plan["round"]>=policy.START else {}

    @lru_cache(None)
    def vectors(self, mid):
        from .renewal_worker import evaluate_model
        from select_renewal_parents import encode
        m = self.models[mid]
        ts = [t for t in m["theories"] if t["ruleId"] in self.common]
        w = evaluate_model(m["model"], ts, source_commit=self.plan["sourceCommit"],
                           raw_commit=self.plan["rawCommit"], years=RESEARCH_YEARS,
                           root=self.root, cache=self.cache)
        if self.coverage is None:
            self.coverage = w["coverage"]
        if w["coverage"] != self.coverage:
            raise ValueError("migration coverage mismatch")
        old = {r["id"]:r for r in self.by_model[mid]}
        result = {}
        for t in ts:
            record = w["records"][t["id"]]
            if any(record["yearly"][str(y)] != old[t["id"]]["yearly"][str(y)] for y in RESEARCH_YEARS):
                raise ValueError("migration research replay differs from preceding round")
            result[t["ruleId"]] = encode([p for y in RESEARCH_YEARS for p in record["predictions"][str(y)]])
        return result

    @lru_cache(None)
    def pair(self, a, b):
        from select_renewal_parents import structural, rule_difference
        prior=self.previous_pairs.get(a+":"+b)
        if prior is not None:
            st,parts=structural(self.models[a]["model"]["structure"],self.models[b]["model"]["structure"])
            ds=prior["rules"]
            if len(ds)!=len(self.common) or any(not math.isfinite(d) or not 0<=d<=1 for d in ds):
                raise ValueError("invalid previous distance evidence")
            pred=math.fsum(ds)/len(ds)
            value=model_originality(st,pred)
            if (st,parts,pred,value)!=(prior["structure"],prior["classes"],prior["prediction"],prior["distance"]):
                raise ValueError("inconsistent prior pair evidence")
            self.evidence[a+":"+b]=deepcopy(prior)
            return value
        x, y = self.vectors(a), self.vectors(b)
        st, parts = structural(self.models[a]["model"]["structure"], self.models[b]["model"]["structure"])
        distances = [rule_difference(x[k],y[k]) for k in self.common]
        pred = math.fsum(distances)/len(distances)
        value = model_originality(st,pred)
        self.evidence[a+":"+b] = {"structure":st,"classes":parts,"rules":distances,"prediction":pred,"distance":value}
        return value

    def __call__(self, a, b):
        return self.pair(*sorted((a["modelId"],b["modelId"])))


class Novelty:
    """Non-equivalence on real research predictions; sample proof or full fallback.

    A common rule differs from each reference on at least one of the twelve
    models. A local rule must differ on its own model. No judgment races enter.
    """
    def __init__(self, models, source, raw, root, cache, *, strict_common=False):
        self.models = {m["modelIdentity"]:m["model"] for m in models}
        self.source,self.raw,self.root,self.cache = source,raw,root,cache
        self.coverage = None
        self.rules = {}
        self.accepted = 0
        self.tests = 0
        self.strict_common = strict_common
        self.accepted_common=set()
        self.prefetched_samples={}

    def prime_samples(self):
        from .renewal_novelty_prefetch import parallel_capacity, prefetch_sample_streams
        if not parallel_capacity():
            print("NOVELTY PREFETCH: insufficient parallel runner capacity; serial fallback",flush=True)
            return False
        try:
            coverage, samples=prefetch_sample_streams(self.models,self.source,self.raw,self.root,self.cache)
        except Exception as exc:
            print("NOVELTY PREFETCH: serial fallback after",type(exc).__name__,str(exc)[:200],flush=True)
            return False
        self.coverage=coverage
        self.prefetched_samples=samples
        return True

    @lru_cache(maxsize=2)
    def stream(self, mid):
        from .renewal_novelty_prefetch import read_stream
        coverage, rows, indices=read_stream(self.models[mid],self.source,self.raw,self.root,self.cache)
        if self.coverage is None:self.coverage=coverage
        if self.coverage!=coverage:raise ValueError("novelty coverage mismatch")
        return rows,indices

    @lru_cache(maxsize=12)
    def sample_stream(self,mid):
        if mid in self.prefetched_samples:return self.prefetched_samples[mid]
        rows,sample=self.stream(mid)
        return [rows[i] for i in sample]

    @lru_cache(maxsize=12)
    def sample_contexts(self,mid):
        # Bounded to the twelve models; full fallback remains independent.
        from .renewal_worker import prepare_prediction
        return [prepare_prediction(self.models[mid],d,r,e,h)
                for d,r,e,h in self.sample_stream(mid)]

    @lru_cache(maxsize=2048)
    def vectors(self, mid, key, full):
        from .renewal_worker import predict_rules, predict_prepared
        from select_renewal_parents import encode
        picks = []
        if full:
            for d,r,e,h in self.stream(mid)[0]:
                p = predict_rules(self.models[mid], [self.rules[key]], d,r,e,h)[0]
                picks.append([*p["axes"],*p["opponents"]])
        else:
            for context in self.sample_contexts(mid):
                p = predict_prepared(context,[self.rules[key]])[0]
                picks.append([*p["axes"],*p["opponents"]])
        return encode(picks)

    def __call__(self, model, candidate, references):
        from select_renewal_parents import rule_difference
        a = rule_id(candidate)
        self.rules[a] = candidate
        mids = [model_id(model)] if model is not None else list(self.models)
        for ref in references:
            b = rule_id(ref)
            self.rules[b] = ref
            self.tests += 1
            if a == b:
                return False
            if self.strict_common and model is None and b in self.accepted_common:
                if any(rule_difference(self.vectors(m,a,False),self.vectors(m,b,False))==0 and
                       rule_difference(self.vectors(m,a,True),self.vectors(m,b,True))==0 for m in mids):
                    return False
                continue
            if any(rule_difference(self.vectors(m,a,False),self.vectors(m,b,False)) > 0 for m in mids):
                continue
            if not any(rule_difference(self.vectors(m,a,True),self.vectors(m,b,True)) > 0 for m in mids):
                return False
        self.accepted += 1
        if model is None: self.accepted_common.add(a)
        return True

    def evidence(self):
        if self.coverage is None:
            raise ValueError("no verified novelty stream")
        return {"kind":"research-prediction-novelty-v2" if self.strict_common else "research-prediction-novelty-v1","accepted":self.accepted,"tests":self.tests,
                "coverage":fingerprint(self.coverage),"sample":fingerprint(sample_races(self.coverage))}


def make_payload(n, parents, *, previous, previous_plan, rule_state, source_commit, raw_commit, years,
                 runtime, incumbent_event, root, cache, seen_models=(), retired=None):
    from .renewal_rule_state_v2 import inputs
    rows,common = previous_rows(previous,previous_plan)
    if n != previous["round"]+1 or n < policy.START:
        raise ValueError("invalid preceding coevolution boundary")
    migration = None
    if n in (policy.START, STABILITY_POLICY_START):
        migration = MigrationDistance(previous_plan,previous,root,cache)
        parents = policy.select_retained(rows,migration,stable=n>=STABILITY_POLICY_START)
    elif n==TURNOVER_BOUNDARY_START+1:
        from .renewal_cultivation import turnover_result
        migration = MigrationDistance(previous_plan,previous,root,cache)
        parents = policy.select_retained(rows,migration,stable=True,boundary_round=n-1)
        _,loser=turnover_result(n-1,parents,rows)
        retired=deepcopy(retired)
        retired['A']=[r for r in retired['A'] if r['retiredAt']!=n-1]
        retired['A'].append({'retiredAt':n-1,'role':loser['role'],'parent':deepcopy(loser)})
    elif n==EVOLUTION_START:
        from .renewal_cultivation import evolution_cutover
        if parents!=previous["parents"]:raise ValueError("wrong evolution cutover parents")
        parents,cultivation,loser=evolution_cutover(parents,rows)
        retired=deepcopy(retired)
        retired["A"].append({"retiredAt":n-1,"role":loser["role"],"parent":deepcopy(loser)})
    else:
        policy.validate_parents(parents,n)
        if parents != previous["parents"]:
            raise ValueError("parents must come from confirmed preceding boundary")
    if n!=EVOLUTION_START:
        cultivation = policy.next_cultivation(n,parents,rows)
    models = policy.generate_models(n,parents,cultivation,seen_models=seen_models)
    novelty = Novelty(models,source_commit,raw_commit,root,cache,strict_common=True) if n>=STABILITY_POLICY_START else Novelty(models,source_commit,raw_commit,root,cache)
    if n>=STABILITY_POLICY_START:novelty.prime_samples()
    banks = policy.generate_rule_banks(n,models,rows,common,novelty=novelty)
    layout = build_layout(n,models,banks["modelBanks"])
    tasks, refs = make_tasks(layout,parents)
    prior = inputs(rule_state,n)
    evidence = {"previousRound":previous["round"],"previousPlan":previous_plan["identity"],
                "previousBoundary":fingerprint(previous),"novelty":novelty.evidence(),
                "commonSources":banks["commonSources"],"commonMeanScores":banks["commonMeanScores"],
                "migrationPairs":migration.evidence if migration else None}
    return {"layout":layout,"source":source_commit,"raw":raw_commit,"years":list(years),
            "runtime":runtime,"incumbentEvent":deepcopy(incumbent_event),"parents":deepcopy(parents),
            "retired":deepcopy(retired or {"A":[]}),"tasks":tasks,"parentRefs":refs,"taskOrder":list(tasks),
            "seedParents":{"parents":prior["parents"],"parentIds":{r:rule_id(prior["parents"][r]) for r in ROLES}},
            "generationEvidence":evidence,"productionPromoted":False}
