"""Read-only lineage from exact model parent IDs; never changes research state."""
import json
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_layout import fingerprint, model_count, STABILITY_POLICY_START

STORE=Path(__file__).resolve().parents[2]/"data/history_cache/continuous_lab"
MODEL_START=201
PREVIOUS_ONLY_START=601


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ModelAncestry:
    def __init__(self,store):
        self.store=store
        self.rounds=sorted(int(p.parent.name) for p in (store/"rounds").glob("*/plan.json")
                           if p.parent.name.isdigit())
        self.indexes={}
        self.roots={}
        self.legacy={}

    def index(self,n):
        """Use official numbering and a compact index of model occurrences."""
        if n in self.indexes:
            return self.indexes[n]
        public=read(self.store/"rounds"/str(n)/"plan.json")
        if public["round"]!=n:
            raise ValueError("wrong ancestry plan round")
        numbers={tid:f"R{n}-{i:02d}" for i,tid in enumerate(public["specs"],1)}
        models={}
        by_id={}
        def add(key,parent,tid,group=None,role=None):
            if tid in by_id or tid not in numbers:
                raise ValueError("invalid model ancestry candidate")
            item=models.setdefault(key,{"parent":parent,"ids":[],"group":group,"role":role})
            if item["parent"]!=parent or (n>=STABILITY_POLICY_START and (item["group"],item["role"])!=(group,role)):
                raise ValueError("inconsistent parent within model")
            item["ids"].append(tid)
            by_id[tid]=key
        slots=public.get("candidateSlots")
        if slots and all("parentId" in s for s in slots.values()):
            if set(slots)!=set(numbers):
                raise ValueError("incomplete ancestry slots")
            # Public plans copy the same model payload for its twelve rules.
            for tid,spec in public["specs"].items():
                add(fingerprint(spec["model"]),slots[tid]["parentId"],tid,slots[tid].get("modelGroup"),slots[tid].get("modelRole"))
        else:
            plan=read_envelope(self.store/"renewal_sessions"/str(n)/"plan.json.gz")
            if plan["round"]!=n or plan["identity"]!=public["planIdentity"]:
                raise ValueError("ancestry source plan mismatch")
            for m in plan["layout"]["models"]:
                for t in m["theories"]:
                    add(m["modelIdentity"],m["parentId"],t["id"],m.get("group"),m.get("role"))
        if set(by_id)!=set(numbers) or len(models)!=model_count(n) or any(len(m["ids"])!=12 for m in models.values()):
            raise ValueError("incomplete model ancestry layout")
        result={"models":models,"by_id":by_id,"numbers":numbers,"identity":public["planIdentity"]}
        self.indexes[n]=result
        return result

    def parent_occurrence(self,n,pid):
        # R601+ always uses the preceding round; older three-heat parents
        # may have been selected in an earlier round.
        candidates=(n-1,) if n>=PREVIOUS_ONLY_START else (
            r for r in reversed(self.rounds) if MODEL_START<=r<n)
        for r in candidates:
            index=self.index(r)
            if pid in index["by_id"]:
                return r,index["by_id"][pid]
        return None

    def legacy_seed(self,pid):
        # R201 inherits legacy seeds. Do not invent a single model ancestry
        # through the earlier multi-parent theory-only regime.
        if pid not in self.legacy:
            label=None
            for r in self.rounds:
                if r>=MODEL_START:
                    break
                plan=read(self.store/"rounds"/str(r)/"plan.json")
                if pid in plan.get("specs",{}):
                    label=f"R{r}-{list(plan['specs']).index(pid)+1:02d}"
                    break
            self.legacy[pid]=label
        return self.legacy[pid]

    def birth_representative(self,n,key):
        index=self.index(n)
        ids=set(index["models"][key]["ids"])
        # Use the birth round's representative policy, not a rule's parent or
        # first arbitrary rule slot. New explorers therefore show their own
        # representative number, with all their descendants sharing that number.
        if n>=STABILITY_POLICY_START:
            result=read_envelope(self.store/"renewal_sessions"/str(n)/"boundary.json.gz")
            order=lambda r:(-r["stability"],-r["researchScore"],r["id"])
        else:
            result=read(self.store/"rounds"/str(n)/"report.json")
            order=lambda r:(-r["score"],r["id"])
        if result["round"]!=n or result["planIdentity"]!=index["identity"]:
            raise ValueError("ancestry birth result mismatch")
        rows=[r for r in result["ranked"] if r["id"] in ids]
        if len(rows)!=len(ids) or {r["id"] for r in rows}!=ids:
            raise ValueError("incomplete ancestry birth results")
        return index["numbers"][min(rows,key=order)["id"]]

    def resolve(self,n,key):
        # Iteration and memoization avoid recursion limits on long lineages.
        path=[]
        while (n,key) not in self.roots:
            path.append((n,key))
            pid=self.index(n)["models"][key]["parent"]
            if pid is None:
                label=self.birth_representative(n,key)
                break
            parent=self.parent_occurrence(n,pid)
            if not parent:
                label=self.legacy_seed(pid) if n<PREVIOUS_ONLY_START and len(pid)==16 else None
                break
            n,key=parent
        else:
            label=self.roots[n,key]
        for occurrence in path:
            self.roots[occurrence]=label
        return label

    def for_number(self,n,number):
        index=self.index(n)
        tid=next((tid for tid,label in index["numbers"].items() if label==number),None)
        if tid is None:
            raise ValueError("unknown previous model theory number")
        return self.resolve(n,index["by_id"][tid])


def parent_history(trace,last):
    """Compact completed-round slot transitions from the same verified plans.

    Parent IDs are resolved only in the immediately preceding round. A
    missing archive/ID produces an unknown link, never an invented birth.
    """
    result=[]
    previous=None
    for n in range(STABILITY_POLICY_START,last+1):
        try:
            index=trace.index(n)
            def ordered(i):
                return sorted(i["models"],key=lambda k:min(int(i["numbers"][tid].split("-")[1]) for tid in i["models"][k]["ids"]))
            keys=ordered(index)
            if len(keys)!=12:
                raise ValueError("unexpected parent history slot count")
            models=[]
            for i,k in enumerate(keys):
                m=index["models"][k]
                group=m["group"]
                if group=="maintain" and m["role"]=="expansion":
                    group="improve"
                if group=="improve" and m["role"]=="evolution":group="evolution"
                if group not in ("maintain","improve","cultivate","explore","evolution"):
                    raise ValueError("unknown parent history group")
                row={"group":group,"sourceSlot":None,"sourceTheoryNumber":None,"new":m["parent"] is None}
                if previous is not None and m["parent"] in previous["by_id"]:
                    row["sourceSlot"]=previous["slots"][previous["by_id"][m["parent"]]]
                    row["sourceTheoryNumber"]=previous["numbers"][m["parent"]]
                models.append(row)
            result.append({"round":n,"models":models})
            previous={**index,"slots":{k:i for i,k in enumerate(keys)}}
        except (OSError,ValueError,KeyError,TypeError) as error:
            print("WARNING parent history unavailable",n,type(error).__name__,str(error))
            previous=None
    return result


def enrich(data,store=STORE):
    renewal=data.get("renewal") or {}
    models=renewal.get("previousModels") or []
    n=renewal.get("previousModelRound")
    if not isinstance(n,int) or n<MODEL_START or not models:
        return
    trace=ModelAncestry(store)
    for row in models:
        number=row.get("theoryNumber")
        try:
            label=trace.for_number(n,number)
        except (OSError,ValueError,KeyError,TypeError) as error:
            # Missing evidence is not evidence of an independent origin.
            print("WARNING model ancestry unavailable",number,type(error).__name__,str(error))
            label=None
        row["ancestorTheoryNumber"]=label
    print("MODEL ANCESTRY",n,sum(bool(m["ancestorTheoryNumber"]) for m in models),"/",len(models))
    renewal["parentModelHistory"]=parent_history(trace,n)

