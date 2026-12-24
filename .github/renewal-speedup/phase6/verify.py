"""Read-only benchmark for reusing one full-model prediction context.
Existing score preparation and exact novelty predicates are untouched.
All 144 theory identities, accepted rules, novelty counts and compared vectors
must equal a completed current-policy round; only a JSON artifact is written.
"""
import hashlib,json,os,shutil,sys
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from importlib.util import spec_from_file_location,module_from_spec

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
from core.renewal_envelope import read_envelope
from core.renewal_layout import fingerprint
from core.research_runtime import identity
from core.renewal_coevolution_plan import Novelty,previous_rows
from core.renewal_worker import prepare_prediction,predict_prepared
from select_renewal_parents import encode
spec=spec_from_file_location("prior_verifier",ROOT/".github/renewal-speedup/phase3/verify.py")
h=module_from_spec(spec);spec.loader.exec_module(h)
ROUND=682
h.ROUND=ROUND
STORE=ROOT/"data/history_cache/continuous_lab"

class FullPreparedNovelty(h.ObservedNovelty):
    @lru_cache(maxsize=1)
    def full_contexts(self,mid):
        return [prepare_prediction(self.models[mid],d,r,e,hs) for d,r,e,hs in self.stream(mid)[0]]

    @lru_cache(maxsize=2048)
    def full_vector(self,mid,key):
        picks=[]
        for context in self.full_contexts(mid):
            p=predict_prepared(context,[self.rules[key]])[0]
            picks.append([*p["axes"],*p["opponents"]])
        return encode(picks)

    def compute_vector(self,mid,key,full):
        return self.full_vector(mid,key) if full else super().compute_vector(mid,key,full)

def main():
    os.environ.pop("GITHUB_OUTPUT",None)
    assert json.loads((STORE/"state.json").read_text())["round"]>ROUND
    session=lambda n:STORE/"renewal_sessions"/str(n)
    plan=read_envelope(session(ROUND)/"plan.json.gz")
    boundary=read_envelope(session(ROUND)/"boundary.json.gz")
    prev=read_envelope(session(ROUND-1)/"boundary.json.gz")
    prev_plan=read_envelope(session(ROUND-1)/"plan.json.gz")
    assert plan["runtime"]==identity(ROOT),"runtime differs from frozen round"
    assert boundary["planDigest"]==fingerprint(plan)
    prior,common=previous_rows(prev,prev_plan)
    models=[{k:v for k,v in m.items() if k!="theories"} for m in plan["layout"]["models"]]
    warm,work,output=map(Path,sys.argv[1:4])
    work.mkdir(parents=True,exist_ok=False)
    seed=work/"seed"/"generation"
    if warm.is_dir():shutil.copytree(warm,seed)
    else:seed.mkdir(parents=True)
    novelty=Novelty(models,plan["sourceCommit"],plan["rawCommit"],ROOT,seed,strict_common=True)
    started=perf_counter()
    assert novelty.prime_samples(),"comparable parallel preparation unavailable"
    prefetch=round(perf_counter()-started,3)
    baseline_cache=work/"baseline"/"generation"
    candidate_cache=work/"candidate"/"generation"
    shutil.copytree(seed,baseline_cache)
    shutil.copytree(seed,candidate_cache)
    baseline,expected=h.evaluate(h.ObservedNovelty,models,plan,boundary,prior,common,novelty.coverage,novelty.prefetched_samples,baseline_cache)
    Novelty.sample_contexts.cache_clear()
    candidate,actual=h.evaluate(FullPreparedNovelty,models,plan,boundary,prior,common,novelty.coverage,novelty.prefetched_samples,candidate_cache)
    info=FullPreparedNovelty.full_contexts.cache_info()._asdict()
    assert expected==actual,"sample or full prediction vector changed"
    assert baseline["vectorCalls"]["full"]>0,"no full fallback benchmark evidence"
    report={"round":ROUND,"plan":plan["identity"],"runtime":fingerprint(plan["runtime"]),
            "verifier":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "prefetchSeconds":prefetch,"baseline":baseline,"candidate":candidate,
            "fullContextCache":dict(info),"equalVectors":len(expected),"theories":144,
            "secondsSaved":round(baseline["seconds"]-candidate["seconds"],3)}
    FullPreparedNovelty.full_contexts.cache_clear()
    FullPreparedNovelty.full_vector.cache_clear()
    Novelty.sample_contexts.cache_clear()
    output.write_text(json.dumps(report,indent=2)+"\n")
    print("PHASE6 RESULT",json.dumps(report,sort_keys=True),flush=True)
    print("PASS exact frozen rule bank, all 144 theory identities, prediction vectors and novelty evidence",flush=True)

if __name__=="__main__":main()
