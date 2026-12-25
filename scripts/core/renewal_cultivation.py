"""R366+ fixed cultivation lineages, selected only on research evidence."""
from .renewal_layout import CULTIVATION_START, CULTIVATION_ROLES, model_count, ROLES, EVOLUTION_START

def cultivation_sources(round_no, parents, boundary):
    """Return next sources by stable A–E slot; absent slots become explorers.

    At migration, None means a fresh cultivation starter (not a previously
    evaluated winner). Thereafter a vacant slot is explicitly absent.
    """
    if round_no < CULTIVATION_START or boundary["round"] != round_no-1:
        raise ValueError("wrong cultivation boundary")
    rows = sorted(boundary["ranked"], key=lambda e: (-e["researchScore"], e["id"]))
    representatives = {}
    for row in rows:
        representatives.setdefault(row["modelId"], row)
    if len(representatives) != model_count(round_no-1):
        raise ValueError("incomplete preceding model allocation")
    occupied = {p["modelId"] for role in ROLES for p in parents[role]}
    if len(occupied) != 3 or not occupied <= set(representatives):
        raise ValueError("invalid retained models")
    models = list(representatives.values())
    eligible = [e for e in models if e["modelId"] not in occupied]
    migration = round_no == CULTIVATION_START
    cultivation = {}
    for row in eligible:
        if row["group"] == "cultivate":
            role = row["role"]
            if migration:
                role = CULTIVATION_ROLES[int(role)-1]
            if role not in CULTIVATION_ROLES or role in cultivation:
                raise ValueError("invalid preceding cultivation slot")
            cultivation[role] = row
    # The normal explorer is always first; additional explorers fill further
    # vacancies without wasting a second comparison. Never use a promoted model.
    explorers = sorted((e for e in eligible if e["group"] == "explore"),
                       key=lambda e: (int(e["role"]), e["id"]))
    vacant = [r for r in CULTIVATION_ROLES if r not in cultivation]
    if vacant:
        for role, row in zip(vacant, explorers):
            cultivation[role] = row
        if migration:
            for role in CULTIVATION_ROLES:
                cultivation.setdefault(role, None)
    elif not migration and explorers:
        # The schedule is absolute, not dependent on wins or promotions.
        role = CULTIVATION_ROLES[(boundary["round"]-CULTIVATION_START) % 5]
        challenger = explorers[0]
        if challenger["researchScore"] > cultivation[role]["researchScore"]:
            cultivation[role] = challenger
    return {r: cultivation[r] for r in CULTIVATION_ROLES if r in cultivation}


def coevolution_sources(round_no, parents, rows, *, stable=None):
    """R601+ rotation shared by the numerical planner and stdlib dashboard.

    The caller supplies the complete, verified preceding ranking and six
    retained sources. Compare model IDs rather than individual rule IDs.
    """
    from .renewal_layout import CULTIVATION_ROLES, ROLES, STABILITY_POLICY_START
    # R606+ ranks representatives and runs the duel on stability. While
    # held at R605, the public dashboard may describe the old frozen result.
    stable = round_no >= STABILITY_POLICY_START if stable is None else stable
    metric = "stability" if stable else "researchScore"
    if round_no<601 or {r:len(parents[r]) for r in ROLES}!={"score":1,"stability":2,"expansion":3}:
        raise ValueError("invalid coevolution sources")
    occupied={p["modelId"] for role in ROLES for p in parents[role]}
    reps={}
    for row in sorted(rows,key=lambda r:(-r[metric],-r["researchScore"],r["id"])):
        reps.setdefault(row["modelId"],row)
    if len(reps)!=12 or len(occupied)!=6 or not occupied<=set(reps):
        raise ValueError("incomplete coevolution model allocation")
    available=[r for mid,r in reps.items() if mid not in occupied]
    result={}
    for row in available:
        if row["group"]=="cultivate":
            slot=row["role"]
            if slot not in CULTIVATION_ROLES or slot in result:raise ValueError("invalid cultivation slot")
            result[slot]=row
    explorers=sorted((r for r in available if r["group"]=="explore"),key=lambda r:(int(r["role"]),r["id"]))
    vacant=[r for r in CULTIVATION_ROLES if r not in result]
    if vacant:
        for slot,row in zip(vacant,explorers):result[slot]=row
    elif explorers:
        slot=CULTIVATION_ROLES[(round_no-601-1)%5]
        if explorers[0][metric]>result[slot][metric]:result[slot]=explorers[0]
    return {r:result[r] for r in CULTIVATION_ROLES if r in result}


def turnover_models(boundary_round, rows):
    """Physical slots; R676 may contain extra explorers in vacant A-E slots."""
    from .renewal_layout import TURNOVER_BOUNDARY_START
    if boundary_round < TURNOVER_BOUNDARY_START:
        raise ValueError("turnover is not active")
    by_slot={}
    for row in sorted(rows,key=lambda r:(-r["stability"],-r["researchScore"],r["id"])):
        slot=(row["number"]-1)//12
        if not 0<=slot<12:raise ValueError("invalid turnover model slot")
        previous=by_slot.setdefault(slot,row)
        if previous["modelId"]!=row["modelId"]:raise ValueError("inconsistent turnover model slot")
    if set(by_slot)!=set(range(12)) or len({r["modelId"] for r in by_slot.values()})!=12:
        raise ValueError("incomplete turnover models")
    models=[by_slot[i] for i in range(12)]
    retained=5 if boundary_round>=EVOLUTION_START else 6
    if any(r["group"]!="maintain" for r in models[:retained]) or models[11]["group"]!="explore" or (retained==5 and (models[5]["group"],models[5]["role"])!=("improve","evolution")):
        raise ValueError("invalid turnover group order")
    for i,r in enumerate(models[6:11]):
        if r["group"]!="cultivate" or r["role"]!=CULTIVATION_ROLES[i]:
            if not (boundary_round==TURNOVER_BOUNDARY_START and r["group"]=="explore"):
                raise ValueError("invalid cultivation rotation")
    return models


def evolution_duty(round_no):
    return (round_no-601)%5


def evolution_duel(boundary_round, rows):
    """A challenger competes with its scheduled incumbent only; ties protect it."""
    if boundary_round<EVOLUTION_START:raise ValueError("evolution not active")
    models=turnover_models(boundary_round,rows)
    incumbent,challenger=models[evolution_duty(boundary_round)],models[5]
    return (challenger,incumbent) if challenger["stability"]>incumbent["stability"] else (incumbent,challenger)


def turnover_candidates(boundary_round, rows):
    models=turnover_models(boundary_round,rows)
    duty=(boundary_round-601)%5
    if boundary_round>=EVOLUTION_START:
        _,loser=evolution_duel(boundary_round,rows)
        return {r["modelId"] for r in models[:6]+[models[6+duty]] if r["modelId"]!=loser["modelId"]}
    return {r["modelId"] for r in models[:6]+[models[6+duty]]}


def turnover_result(boundary_round, parents, rows):
    """Six retained, four protected cultivation sources, one duel winner.
    Stability-only duel; a tie keeps the first-stage nonselected model.
    """
    models=turnover_models(boundary_round,rows)
    duty=(boundary_round-601)%5
    allowed=turnover_candidates(boundary_round,rows)
    occupied={r["modelId"] for group in parents.values() for r in group}
    retained=5 if boundary_round>=EVOLUTION_START else 6
    if len(occupied)!=retained or not occupied<=allowed:
        raise ValueError("invalid turnover parent selection")
    challenger=models[11]
    leftover=next(r for r in models if r["modelId"] in allowed-occupied)
    winner,loser=(challenger,leftover) if challenger["stability"]>leftover["stability"] else (leftover,challenger)
    choices={slot:(winner if i==duty else models[6+i]) for i,slot in enumerate(CULTIVATION_ROLES)}
    chosen={r["modelId"] for r in choices.values()}
    if len(chosen)!=5 or occupied&chosen or len(occupied|chosen)!=retained+5 or loser["modelId"] in occupied|chosen:
        raise ValueError("invalid turnover allocation")
    return choices,loser



def evolution_cutover(parents, rows):
    """R727 remains sealed under the old rules. Retain its first five selected
    parents; give the removed third originality model one cultivation duel
    against the already-selected duty source, with ties protecting that source.
    """
    from copy import deepcopy
    if {r:len(parents[r]) for r in ROLES}!={"score":1,"stability":2,"expansion":3}:
        raise ValueError("invalid cutover parents")
    previous=EVOLUTION_START-1
    choices,_=turnover_result(previous,parents,rows)
    next_parents=deepcopy(parents)
    removed=next_parents["expansion"].pop()
    slot=CULTIVATION_ROLES[evolution_duty(previous)]
    incumbent=choices[slot]
    if removed["stability"]>incumbent["stability"]:
        choices[slot]=removed
        loser=incumbent
    else:
        loser=removed
    occupied={p["modelId"] for group in next_parents.values() for p in group}
    selected={p["modelId"] for p in choices.values()}
    if len(occupied)!=5 or len(selected)!=5 or occupied&selected or loser["modelId"] in occupied|selected:
        raise ValueError("invalid evolution cutover")
    return next_parents,choices,loser
