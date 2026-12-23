"""Phase 3 experiment only: compare exact prepared-context reuse with R631.

Never writes canonical research or production data. Run from the repository
root with the frozen round's exact Python runtime. All cache writes are local
to the temporary verification directory, and only an artifact is published.
"""
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
import shutil
import sys
from time import perf_counter

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
from core.renewal_envelope import read_envelope
from core.renewal_coevolution_plan import Novelty, previous_rows, build_layout
from core.renewal_coevolution import generate_rule_banks
from core.renewal_layout import fingerprint
from core.research_runtime import identity
from core.renewal_worker import prepare_prediction, predict_prepared
from select_renewal_parents import encode

ROUND=631
STORE=ROOT/"data/history_cache/continuous_lab"


def vector_digest(vectors):
    h=hashlib.sha256()
    for a in vectors:
        h.update(str(a.dtype).encode())
        h.update(str(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()


class ObservedNovelty(Novelty):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.vector_digests={}
        self.vector_calls={"sample":0,"full":0}
        self.vector_seconds={"sample":0.0,"full":0.0}

    def compute_vector(self,mid,key,full):
        return super().vectors(mid,key,full)

    def vectors(self,mid,key,full):
        group="full" if full else "sample"
        started=perf_counter()
        result=self.compute_vector(mid,key,full)
        self.vector_seconds[group]+=perf_counter()-started
        self.vector_calls[group]+=1
        k=(mid,key,full)
        if k not in self.vector_digests:
            self.vector_digests[k]=vector_digest(result)
        return result


class PreparedNovelty(ObservedNovelty):
    """Only reuse sample contexts; keep independent full fallback unchanged."""
    @lru_cache(maxsize=12)
    def sample_contexts(self,mid):
        return [prepare_prediction(self.models[mid],d,r,e,h)
                for d,r,e,h in self.sample_stream(mid)]

    @lru_cache(maxsize=2048)
    def prepared_vector(self,mid,key):
        picks=[]
        for context in self.sample_contexts(mid):
            p=predict_prepared(context,[self.rules[key]])[0]
            picks.append([*p["axes"],*p["opponents"]])
        return encode(picks)

    def compute_vector(self,mid,key,full):
        if full:
            return super().compute_vector(mid,key,full)
        return self.prepared_vector(mid,key)


def clear_caches():
    Novelty.stream.cache_clear()
    Novelty.sample_stream.cache_clear()
    Novelty.vectors.cache_clear()
    PreparedNovelty.sample_contexts.cache_clear()
    PreparedNovelty.prepared_vector.cache_clear()


def verify_round(plan,boundary,novelty,banks,models):
    assert banks["modelBanks"]==plan["layout"]["modelBanks"],"rule bank differs"
    assert banks["commonSources"]==plan["generationEvidence"]["commonSources"],"common sources differ"
    assert banks["commonMeanScores"]==plan["generationEvidence"]["commonMeanScores"],"common means differ"
    assert novelty.evidence()==plan["generationEvidence"]["novelty"],"novelty evidence differs"
    layout=build_layout(ROUND,models,banks["modelBanks"])
    assert layout==plan["layout"] and layout["theoryCount"]==144,"theory layout differs"
    assert boundary["planIdentity"]==plan["identity"],"boundary differs"
    return fingerprint(layout)


def evaluate(cls,models,plan,boundary,prior,common,coverage,samples,cache):
    clear_caches()
    n=cls(models,plan["sourceCommit"],plan["rawCommit"],ROOT,cache,strict_common=True)
    n.coverage=coverage
    n.prefetched_samples=samples
    start=perf_counter()
    banks=generate_rule_banks(ROUND,models,prior,common,novelty=n)
    elapsed=perf_counter()-start
    layout=verify_round(plan,boundary,n,banks,models)
    metrics={"seconds":round(elapsed,3),"vectorSeconds":{k:round(v,3) for k,v in n.vector_seconds.items()},
             "vectorCalls":n.vector_calls,"uniqueVectors":len(n.vector_digests),
             "fullStreamCache":dict(Novelty.stream.cache_info()._asdict()),"layout":layout}
    if cls is PreparedNovelty:
        metrics["preparedContextCache"]=dict(n.sample_contexts.cache_info()._asdict())
    print(cls.__name__,json.dumps(metrics,sort_keys=True),flush=True)
    result=n.vector_digests
    clear_caches()
    return metrics,result


def main():
    os.environ.pop("GITHUB_OUTPUT",None)
    state=json.loads((STORE/"state.json").read_text())
    assert state["round"]>ROUND and (STORE/"rounds"/str(ROUND)/"report.json").is_file(),"R631 not completed"
    session=lambda n:STORE/"renewal_sessions"/str(n)
    plan=read_envelope(session(ROUND)/"plan.json.gz")
    previous_plan=read_envelope(session(ROUND-1)/"plan.json.gz")
    previous=read_envelope(session(ROUND-1)/"boundary.json.gz")
    boundary=read_envelope(session(ROUND)/"boundary.json.gz")
    assert plan["round"]==ROUND and boundary["planDigest"]==fingerprint(plan)
    assert plan["runtime"]==identity(ROOT),"runtime differs from frozen R631"
    prior,common=previous_rows(previous,previous_plan)
    models=[{k:v for k,v in m.items() if k!="theories"} for m in plan["layout"]["models"]]
    warm=Path(sys.argv[1]).resolve()
    work=Path(sys.argv[2]).resolve()
    work.mkdir(parents=True,exist_ok=False)
    generation=work/"seed"/"generation"
    if warm.is_dir():shutil.copytree(warm,generation)
    else:generation.mkdir(parents=True)
    n=Novelty(models,plan["sourceCommit"],plan["rawCommit"],ROOT,generation,strict_common=True)
    start=perf_counter()
    if not n.prime_samples():raise RuntimeError("two-process preparation required for comparable benchmark")
    prefetch=round(perf_counter()-start,3)
    print("PHASE3 PREFETCH SECONDS",prefetch,flush=True)
    # Use the identical prefetched samples and identical warm on-disk scores
    # for each variant; isolate any full-fallback cache writes.
    baseline_cache=work/"baseline"/"generation"
    candidate_cache=work/"candidate"/"generation"
    shutil.copytree(generation,baseline_cache)
    shutil.copytree(generation,candidate_cache)
    baseline,expected=evaluate(ObservedNovelty,models,plan,boundary,prior,common,n.coverage,n.prefetched_samples,baseline_cache)
    candidate,actual=evaluate(PreparedNovelty,models,plan,boundary,prior,common,n.coverage,n.prefetched_samples,candidate_cache)
    assert actual==expected,"at least one sampled or full prediction vector differs"
    result={"round":ROUND,"plan":plan["identity"],"runtime":fingerprint(plan["runtime"]),"prefetchSeconds":prefetch,
            "baseline":baseline,"candidate":candidate,"equalVectors":len(expected),
            "candidateSecondsSaved":round(baseline["seconds"]-candidate["seconds"],3),
            "novelty":plan["generationEvidence"]["novelty"],"theories":144}
    Path(sys.argv[3]).write_text(json.dumps(result,indent=2)+"\n")
    print("PASS exact R631 rule bank, novelty evidence, 144 theory identities and all compared prediction vectors",flush=True)


if __name__=="__main__":
    main()
