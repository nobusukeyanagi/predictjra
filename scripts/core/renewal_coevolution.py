"""R601+ coevolution policy (pure planning/selection; no canonical writes).

Model roles and rule scopes are independent. All evaluation supplied here
must be from the preceding completed research period, not judgment years.
Historical v2 layouts are intentionally untouched.
"""
from copy import deepcopy
import math
import random
from statistics import fmean

from .renewal_generation import (ATTEMPTS, FAMILIES, changed_paths, explore_model,
                                 model_id, mutate_model, structure, theory_id)
from .renewal_layout import CULTIVATION_ROLES, ROLES, STABILITY_POLICY_START, RULE_ORDER_START, TURNOVER_BOUNDARY_START, EVOLUTION_START
from .renewal_rule_policy import canonical_rule, explore, mutate, rule_id

START = 601
PARENT_COUNTS = {"score": 1, "stability": 2, "expansion": 3}

def parent_counts(round_no):
    return {**PARENT_COUNTS,"expansion":2} if round_no is not None and round_no>=EVOLUTION_START else PARENT_COUNTS
RULE_SLOTS = (
    ("maintain", "1", "local"),
    *[("improve", str(i), "local" if i <= 3 else "common") for i in range(1, 6)],
    *[("explore", str(i), "local" if i <= 3 else "common") for i in range(1, 7)],
)
COMMON_SLOTS = tuple(s for s in RULE_SLOTS if s[2] == "common")
LOCAL_SLOTS = tuple(s for s in RULE_SLOTS if s[2] == "local")
VERSION = "renewal-coevolution-v1"
STABLE_RULE_SLOTS = (
    *[("improve", str(i), "local" if i <= 3 else "common") for i in range(1, 7)],
    *[("explore", str(i), "local" if i <= 3 else "common") for i in range(1, 7)],
)

ORDERED_RULE_SLOTS = tuple(s for group in ("improve", "explore")
                           for scope in ("common", "local")
                           for s in STABLE_RULE_SLOTS if s[0]==group and s[2]==scope)

def rule_slots(round_no):
    if round_no>=RULE_ORDER_START:
        return ORDERED_RULE_SLOTS
    return STABLE_RULE_SLOTS if round_no>=STABILITY_POLICY_START else RULE_SLOTS

def stability(row):
    value=float(row["stability"])
    if not math.isfinite(value) or value<0:
        raise ValueError("invalid stability score")
    return value

def stability_rank(rows):
    return sorted(rows,key=lambda r:(-stability(r),-_score(r),r["id"]))



def _score(row):
    score = float(row["researchScore"])
    if not math.isfinite(score) or score < 0:
        raise ValueError("invalid research score")
    return score


def ranked_rows(rows):
    return sorted(rows, key=lambda r: (-_score(r), r["id"]))


def histories(rows):
    """Require all 144 candidates; group twelve distinct rules per model."""
    result = {}
    ids = set()
    for row in ranked_rows(rows):
        mid = model_id(row)
        if mid != row["modelId"] or row["id"] != theory_id(row, row["bestRule"]):
            raise ValueError("wrong model/theory identity")
        if rule_id(row["bestRule"]) != row["ruleId"] or row["id"] in ids:
            raise ValueError("wrong rule identity or duplicate theory")
        ids.add(row["id"])
        result.setdefault(mid, []).append(row)
    if len(result) != 12 or any(len(rs) != 12 or len({r["ruleId"] for r in rs}) != 12 for rs in result.values()):
        raise ValueError("complete twelve-by-twelve research required")
    return result


def select_retained(rows, diversity, *, stable=False, boundary_round=None):
    """Q1–Q3: 1 high, 2 stable, 3 sequential research × originality."""
    remaining = [(stability_rank(rs) if stable else rs)[0] for rs in histories(rows).values()]
    if boundary_round is not None and boundary_round>=TURNOVER_BOUNDARY_START:
        from .renewal_cultivation import turnover_candidates
        allowed=turnover_candidates(boundary_round,rows)
        remaining=[r for r in remaining if r['modelId'] in allowed]
        if len(remaining)!=sum(parent_counts(boundary_round).values())+1:raise ValueError('invalid turnover selection')
    selected = []
    parents = {role: [] for role in ROLES}
    def quality(row, role):
        score = _score(row)
        if role == "score":
            metric = stability(row) if stable else score
        elif role == "stability":
            metric = float(row["stability"])
        else:
            ds = [float(diversity(row, p)) for p in selected]
            if any(not math.isfinite(d) or not 0 <= d <= 1 for d in ds):
                raise ValueError("invalid measured originality")
            metric = (stability(row) if stable else score) * min(ds)
        if not math.isfinite(metric):
            raise ValueError("invalid selection metric")
        return (-metric, -score, row["id"])
    for role, count in parent_counts(boundary_round).items():
        for _ in range(count):
            row = min(remaining, key=lambda r: quality(r, role))
            remaining.remove(row)
            selected.append(row)
            parents[role].append(deepcopy(row))
    return parents


def validate_parents(parents, round_no=None):
    counts=parent_counts(round_no)
    if set(parents) != set(counts) or any(len(parents[r]) != n for r,n in counts.items()):
        raise ValueError("invalid retained parent counts")
    ids = [model_id(p) for role in ROLES for p in parents[role]]
    if len(set(ids)) != sum(counts.values()):
        raise ValueError("duplicate retained parent")
    return set(ids)


def next_cultivation(round_no, parents, rows):
    """Q6: promotion vacancies first; normal challenger used for refill.

    A dropped retained model is never silently returned to cultivation.
    A slot without a prior explorer is an extra exploration in the next
    round, not a fictitious proven cultivation source.
    """
    validate_parents(parents,round_no)
    histories(rows)
    from .renewal_cultivation import coevolution_sources
    if round_no>TURNOVER_BOUNDARY_START:
        from .renewal_cultivation import turnover_result
        return turnover_result(round_no-1,parents,rows)[0]
    return coevolution_sources(round_no,parents,rows)


def common_sources(rows, common_ids, *, stable=False):
    """Q9: best rule anywhere, plus best mean score over all 12 models.

    Only actual rules evaluated on every model are eligible for the second
    source. Exclude the first selected rule from that choice.
    """
    by_model = histories(rows)
    ranked = stability_rank(rows) if stable else ranked_rows(rows)
    common_ids = set(common_ids)
    intersection = set.intersection(*[{r["ruleId"] for r in rs} for rs in by_model.values()])
    if not common_ids <= intersection or len(common_ids) not in (5, 6, 12):
        raise ValueError("common rule coverage missing")
    metric = stability if stable else _score
    score = {k: fmean(next(metric(r) for r in rs if r["ruleId"] == k)
                      for rs in by_model.values()) for k in sorted(common_ids)}
    first = ranked[0]
    remaining = common_ids - {first["ruleId"]}
    mean_research = {k: fmean(next(_score(r) for r in rs if r["ruleId"] == k)
                              for rs in by_model.values()) for k in remaining}
    selected_ids = sorted(remaining,key=lambda k:(-score[k],-mean_research[k] if stable else 0,k))[:2 if stable else 1]
    selected = [first]+[next(r for r in ranked if r["ruleId"] == k) for k in selected_ids]
    common_ranked = []
    for row in ranked:
        if row["ruleId"] in common_ids and row["ruleId"] not in {r["ruleId"] for r in common_ranked}:
            common_ranked.append(row)
    return selected, common_ranked, score


def choose_exploration(seed):
    """Q5: deterministic weighted draw, 60/20/20 across explorer slots."""
    return random.Random(seed).choices(("new", "retained", "cultivation"), weights=(60,20,20), k=1)[0]


def generate_models(round_no, parents, cultivation, *, seen_models=()):
    """Six unchanged parents, five evolving/vacant slots, normal explorer.

    The exploration provenance is separate from model role. A derivative
    inherits the exact source theory ID; genuinely new models have none.
    """
    if round_no < START or not set(cultivation) <= set(CULTIVATION_ROLES):
        raise ValueError("invalid coevolution generation")
    occupied = validate_parents(parents,round_no)
    if round_no>TURNOVER_BOUNDARY_START and set(cultivation)!=set(CULTIVATION_ROLES):
        raise ValueError('five cultivation slots required')
    sources = list(cultivation.values())
    mids = [model_id(p) for p in sources]
    if occupied.intersection(mids) or len(set(mids)) != len(mids):
        raise ValueError("duplicate cultivation source")
    used = set(occupied) | set(mids) | set(seen_models)
    retained = [p for role in ROLES for p in parents[role]]
    results = []
    def record(group, role, model, parent, origin, slot=None):
        results.append({"group": group, "role": role, "model": deepcopy(model),
                        "modelIdentity": model_id(model), "parentSlot": slot,
                        "parentId": parent["id"] if parent else None, "origin": origin})
    def unique(parent, seed):
        rng = random.Random(seed)
        def accept(model):
            if model is None:
                return None
            mid = model_id(model)
            if mid in used:
                return None
            used.add(mid)
            return model
        for i in range(ATTEMPTS):
            model = accept(mutate_model(parent, rng) if parent else explore_model(seed+i*7919))
            if model is not None:
                return model
        if parent:
            # Same bounded extension as the existing model mutation path.
            base = structure(parent)
            if base["family"] != "expanded":
                for denominator in (100, 1000, 10000):
                    options = [(f,i/denominator) for f in FAMILIES if f != base["family"]
                               for i in range(1,denominator//2+1)]
                    rng.shuffle(options)
                    for family, weight in options:
                        candidate = deepcopy(parent)
                        candidate["structure"] = {**base, "blend":{"family":family,"weight":weight}}
                        candidate["modelChanges"] = changed_paths(base, structure(candidate))
                        candidate["modelId"] = model_id(candidate)
                        if not 1 <= len(candidate["modelChanges"]) <= 3:
                            continue
                        model = accept(candidate)
                        if model is not None:
                            return model
            else:
                from .index_score_cache import effective_model_config
                cfg = parent["spec"]["config"]
                cap = 22000 if cfg.get("algorithm") == "extra-trees" else 40000 if cfg.get("algorithm") == "logistic" else 90000
                windows = list(range(12000,cap+1,100))
                rng.shuffle(windows)
                for window in windows:
                    candidate = deepcopy(parent)
                    candidate["spec"]["config"]["window"] = window
                    candidate["structure"] = {"family":"expanded","config":effective_model_config(candidate["spec"]["config"])}
                    candidate["modelChanges"] = changed_paths(base,structure(candidate))
                    candidate["modelId"] = model_id(candidate)
                    if not 1 <= len(candidate["modelChanges"]) <= 3:
                        continue
                    model = accept(candidate)
                    if model is not None:
                        return model
        raise ValueError("bounded coevolution model generation exhausted")
    for role in ROLES:
        for i, parent in enumerate(parents[role]):
            record("maintain", role, parent, parent, "retained", i)
    if round_no>=EVOLUTION_START:
        from .renewal_cultivation import evolution_duty
        duty=evolution_duty(round_no)
        parent=retained[duty]
        record("improve","evolution",unique(parent,round_no*100003+2519),parent,"evolution",duty)
    def explore_slot(role, seed):
        origin = 'new' if round_no>TURNOVER_BOUNDARY_START else choose_exploration(seed)
        pool = retained if origin == "retained" else sources if origin == "cultivation" else []
        # If all cultivation lineages were promoted, there is no legitimate
        # cultivation parent. Record the exceptional fallback explicitly.
        if not pool and origin == "cultivation":
            origin = "new"
        source = random.Random(seed+391).choice(pool) if pool else None
        record("explore", role, unique(source, seed), source, origin)
    extra = 2
    for i, slot in enumerate(CULTIVATION_ROLES):
        seed = round_no*100003+3027+i*31
        parent = cultivation.get(slot)
        if parent is not None:
            record("cultivate", slot, unique(parent,seed), parent, "cultivation")
        else:
            explore_slot(str(extra),seed)
            extra += 1
    explore_slot("1",round_no*100003+3027+5*31)
    if len(results) != 12 or len({r["modelIdentity"] for r in results}) != 12:
        raise ValueError("invalid coevolution allocation")
    return results


def _local_explore(model, rng):
    """Q10: broad random rules with an explicit model-structure prior.

    Bias a subset of draws by active score family/feature mode; never use
    judgment results. Other draws retain the full portable rule space.
    """
    rule = explore(rng)
    s = structure(model)
    if rng.random() < .5:
        family = s["family"]
        if family == "market":
            rule["formula"] = rng.choice(("edge", "expected-return"))
        elif family == "expanded":
            mode = s["config"].get("featureMode")
            rule["selection"] = rng.choice(("win-first", "joint") if mode == "speed" else ("top3-first", "joint"))
        elif family in ("index","components"):
            rule["selection"] = rng.choice(("top3-first","joint"))
        elif family == "ensemble":
            rule["combination"] = rng.choice(("mean","minimum"))
    return canonical_rule(rule)


def generate_rule_banks(round_no, models, prior_rows, prior_common_ids, *, novelty=None, offline=False):
    """Q7–Q12: local 1/3/3, common 0/2/3. Exactly 144 theories.

    novelty(model_or_none, candidate, references) can enforce prediction
    non-equivalence using the frozen research stream. None is permitted only
    for explicitly marked offline testing; the operational adapter must supply it.
    """
    if novelty is None and not offline:
        raise ValueError("operational generation requires verified prediction novelty")
    if round_no < START or len(models) != 12 or len({m["modelIdentity"] for m in models}) != 12:
        raise ValueError("invalid model set")
    by_model = histories(prior_rows)
    source_by_id = {r["id"]:r for r in prior_rows}
    stable = round_no >= STABILITY_POLICY_START
    slots = rule_slots(round_no)
    common_slots = tuple(s for s in slots if s[2]=="common")
    local_slots = tuple(s for s in slots if s[2]=="local")
    shared_sources, common_ranked, metrics = common_sources(prior_rows, prior_common_ids, stable=stable)
    seeds = {}
    for m in models:
        parent_id = m["parentId"]
        if parent_id is None:
            rows = common_ranked
        else:
            if parent_id not in source_by_id:
                raise ValueError("missing lineage rule history")
            rows = by_model[source_by_id[parent_id]["modelId"]]
            if stable: rows = stability_rank(rows)
        if len(rows) < 3:
            raise ValueError("incomplete local seed rules")
        seeds[m["modelIdentity"]] = [canonical_rule(r["bestRule"]) for r in rows[:3]]
    previous = {r["ruleId"] for r in prior_rows}
    generated = set(previous)
    common = {}
    def construct(slot, rng, parent, model, references):
        group, role, scope = slot
        for attempt in range(ATTEMPTS):
            # R606: small coefficient change, medium structural change, large structural+coefficient change.
            level = (int(role)-1)%3 if stable and parent is not None else None
            mutation_group = ("improve" if level==0 else "deepen") if level is not None else ("improve" if attempt%2==0 else "deepen")
            expanded = (level==2 or attempt>=32) if level is not None else attempt>=32
            candidate = canonical_rule(mutate(parent,rng,mutation_group,expanded)
                                       if parent is not None else explore(rng) if model is None else _local_explore(model,rng))
            key = rule_id(candidate)
            if key in generated:
                continue
            if novelty is not None and not novelty(model,candidate,references):
                continue
            generated.add(key)
            return {"group":group,"role":role,"scope":scope,"rule":candidate,"id":key,
                    "parentRuleId":rule_id(parent) if parent is not None else None}
        raise ValueError("bounded coevolution rule generation exhausted")
    for j, slot in enumerate(common_slots):
        parent = canonical_rule(shared_sources[j]["bestRule"]) if j < len(shared_sources) else None
        refs = [canonical_rule(r["bestRule"]) for r in common_ranked]+[r["rule"] for r in common.values()]
        if stable and parent is not None and rule_id(parent) not in {rule_id(r) for r in refs}: refs.append(parent)
        common[slot] = construct(slot,random.Random(round_no*100003+101+j*31),parent,None,refs)
    banks = {}
    for i,m in enumerate(models):
        mid = m["modelIdentity"]
        source = seeds[mid]
        keep = source[0]
        local = {} if stable else {LOCAL_SLOTS[0]:{"group":"maintain","role":"1","scope":"local",
                                 "rule":keep,"id":rule_id(keep),"parentRuleId":rule_id(keep)}}
        for j,slot in enumerate(local_slots if stable else local_slots[1:]):
            refs = source+[r["rule"] for r in common.values()]+[r["rule"] for r in local.values()]
            local[slot] = construct(slot,random.Random(round_no*100003+1009*(i+1)+j*31),
                                    source[j] if j < 3 else None,m["model"],refs)
        bank = [deepcopy((common if s[2]=="common" else local)[s]) for s in slots]
        if len({r["id"] for r in bank}) != 12:
            raise ValueError("duplicate rule within model")
        banks[mid] = bank
    return {"version":"renewal-coevolution-v2" if stable else VERSION,"commonBank":[deepcopy(common[s]) for s in common_slots],
            "modelBanks":banks,"commonSources":[r["ruleId"] for r in shared_sources],
            "commonMeanScores":metrics}


def build_theories(models, banks, round_no=START):
    """Assign stable model-major theory numbers, independent of selection rank."""
    if len(models) != 12 or set(banks) != {m["modelIdentity"] for m in models}:
        raise ValueError("incomplete local rule banks")
    result = []
    common = None
    all_ids = set()
    for i,m in enumerate(models):
        bank = banks[m["modelIdentity"]]
        if tuple((r["group"],r["role"],r["scope"]) for r in bank) != rule_slots(round_no):
            raise ValueError("invalid rule slots")
        shared = [r["id"] for r in bank if r["scope"] == "common"]
        if common is None:
            common = shared
        if shared != common or len({r["id"] for r in bank}) != 12:
            raise ValueError("invalid shared or model-local rule identity")
        theories = []
        for j,r in enumerate(bank):
            if rule_id(r["rule"]) != r["id"]:
                raise ValueError("wrong rule identity")
            tid = theory_id(m["model"],r["rule"])
            if tid in all_ids:
                raise ValueError("duplicate theory")
            all_ids.add(tid)
            theories.append({"id":tid,"policy":deepcopy(r["rule"]),"kind":"shared-v2",
                             "ruleId":r["id"],"ruleGroup":r["group"],"ruleRole":r["role"],
                             "ruleScope":r["scope"],"number":i*12+j+1})
        result.append({**deepcopy(m),"theories":theories})
    if round_no>=STABILITY_POLICY_START:
        rules=[r for bank in banks.values() for r in bank if r["scope"]=="local"] + [
            r for r in next(iter(banks.values())) if r["scope"]=="common"]
        if len(rules)!=78 or len({r["id"] for r in rules})!=78:
            raise ValueError("expected 78 distinct generated rules")
        if any((r["group"]=="improve")!=(r["parentRuleId"] is not None) or
               r["id"]==r["parentRuleId"] for r in rules):
            raise ValueError("invalid new rule lineage")
    if len(all_ids)!=144:
        raise ValueError("wrong theory count")
    return result
