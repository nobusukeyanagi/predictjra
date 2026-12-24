"""Read-only R669 A/B replay of the exact full-fallback context candidate.

All cache and reports are temporary. First require the original frozen plan
and exact numerical runtime, then compare all vectors and the complete layout.
The candidate-only runtime identity override is strictly confined to this
isolated verifier so both sides use identical, validated score-cache keys.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pickle
import resource
import shutil
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "scripts"))
from core import research_runtime
from core.renewal_envelope import read_envelope
from core.renewal_layout import fingerprint
from core.renewal_coevolution import generate_rule_banks
from core.renewal_coevolution_plan import Novelty, previous_rows, build_layout

ROUND = 669

def fixture(work):
    directory = work / "fixture"
    plan = read_envelope(directory / "669" / "plan.json.gz")
    boundary = read_envelope(directory / "669" / "boundary.json.gz")
    previous = read_envelope(directory / "668" / "boundary.json.gz")
    previous_plan = read_envelope(directory / "668" / "plan.json.gz")
    assert plan["round"] == ROUND and boundary["round"] == ROUND
    assert boundary["planDigest"] == fingerprint(plan)
    assert boundary["planIdentity"] == plan["identity"]
    assert len(boundary["ranked"]) == plan["layout"]["theoryCount"] == 144
    prior, common = previous_rows(previous, previous_plan)
    models = [{k:v for k,v in m.items() if k != "theories"}
              for m in plan["layout"]["models"]]
    assert len(models) == 12
    return plan, models, prior, common

def vector_digest(vectors):
    h = hashlib.sha256()
    for a in vectors:
        h.update(str(a.dtype).encode())
        h.update(str(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()

class ObservedNovelty(Novelty):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.digests = {}
        self.calls = {"sample": 0, "full": 0}
        self.seconds = {"sample": 0.0, "full": 0.0}

    def vectors(self, mid, key, full):
        kind = "full" if full else "sample"
        start = perf_counter()
        value = super().vectors(mid, key, full)
        self.seconds[kind] += perf_counter() - start
        self.calls[kind] += 1
        k = (mid, key, full)
        if k not in self.digests:
            self.digests[k] = vector_digest(value)
        return value

def prepare(work):
    plan, models, _, _ = fixture(work)
    assert research_runtime.identity(ROOT) == plan["runtime"], "frozen R669 runtime mismatch"
    seed = work / "seed" / "generation"
    seed.mkdir(parents=True)
    n = Novelty(models, plan["sourceCommit"], plan["rawCommit"], ROOT, seed, strict_common=True)
    start = perf_counter()
    assert n.prime_samples(), "parallel preparation unavailable"
    # This pickle is produced and consumed by this same isolated run only.
    with (work / "samples.pkl").open("wb") as f:
        pickle.dump((n.coverage, n.prefetched_samples), f, protocol=pickle.HIGHEST_PROTOCOL)
    print("PHASE6 PREFETCH SECONDS", round(perf_counter()-start, 3), flush=True)

def compare(mode, work):
    plan, models, prior, common = fixture(work)
    runtime = research_runtime.identity(ROOT)
    assert {k:v for k,v in runtime.items() if k!="code"} == {k:v for k,v in plan["runtime"].items() if k!="code"}
    assert (runtime == plan["runtime"]) == (mode == "baseline"), "unexpected code identity"
    assert hasattr(Novelty, "full_contexts") == (mode == "candidate")
    with (work / "samples.pkl").open("rb") as f:
        coverage, samples = pickle.load(f)
    cache = work / mode / "generation"
    shutil.copytree(work / "seed" / "generation", cache)
    n = ObservedNovelty(models, plan["sourceCommit"], plan["rawCommit"], ROOT, cache, strict_common=True)
    n.coverage = coverage
    n.prefetched_samples = samples
    # The original runtime/cache key is used only here, never in production.
    start = perf_counter()
    with patch.object(research_runtime, "identity", return_value=plan["runtime"]):
        banks = generate_rule_banks(ROUND, models, prior, common, novelty=n)
    elapsed = perf_counter() - start
    layout = build_layout(ROUND, models, banks["modelBanks"])
    assert layout == plan["layout"], "144 theory identities/layout differ"
    for k in ("commonSources", "commonMeanScores"):
        assert banks[k] == plan["generationEvidence"][k], k
    assert n.evidence() == plan["generationEvidence"]["novelty"], "novelty evidence differs"
    result = {"round":ROUND, "plan":plan["identity"], "runtime":runtime,
              "layout":fingerprint(layout), "evidence":n.evidence(),
              "theories":144, "models":12, "seconds":round(elapsed,3),
              "vectorSeconds":{k:round(v,3) for k,v in n.seconds.items()},
              "vectorCalls":n.calls, "vectors":[[list(k),v] for k,v in sorted(n.digests.items())],
              "fullStreamCache":dict(Novelty.stream.cache_info()._asdict()),
              "peakRssMiB":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,1)}
    if mode == "candidate":
        result["fullContextCache"] = dict(n.full_contexts.cache_info()._asdict())
    (work / (mode+".json")).write_text(json.dumps(result, indent=2)+"\n")
    print(mode, "PASS", json.dumps({k:v for k,v in result.items() if k!="vectors"},sort_keys=True),flush=True)

def proof(work):
    b,c=[json.loads((work/(m+".json")).read_text()) for m in ("baseline","candidate")]
    for k in ("round","plan","layout","evidence","theories","models","vectors","vectorCalls"):
        assert b[k]==c[k], "comparison differs: "+k
    assert c["vectorCalls"]["full"] > 0, "no full fallback exercised"
    assert c["fullContextCache"]["hits"] > 0 and c["fullContextCache"]["currsize"] <= 1
    result={"status":"exact-match","round":ROUND,"plan":c["plan"],"run":os.environ.get("GITHUB_RUN_ID"),
            "theories":144,"models":12,"equalVectors":len(c["vectors"]),
            "equalFullVectors":sum(x[0][2] for x in c["vectors"]),
            "baselineSeconds":b["seconds"],"candidateSeconds":c["seconds"],
            "secondsSaved":round(b["seconds"]-c["seconds"],3),
            "baselineFullSeconds":b["vectorSeconds"]["full"],"candidateFullSeconds":c["vectorSeconds"]["full"],
            "baselinePeakRssMiB":b["peakRssMiB"],"candidatePeakRssMiB":c["peakRssMiB"],
            "fullContextCache":c["fullContextCache"],
            "patch":hashlib.sha256((Path(__file__).parent/"full-context.patch").read_bytes()).hexdigest()}
    # Avoid recommending a change that merely shifts cost to memory.
    result["activationEligible"]=(c["seconds"]<b["seconds"]
        and c["peakRssMiB"]<=b["peakRssMiB"]+1024 and c["peakRssMiB"]<8192)
    (work/"proof.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2),flush=True)
    assert result["activationEligible"], "no speed improvement or excessive memory; do not activate"

if __name__=="__main__":
    os.environ.pop("GITHUB_OUTPUT",None)
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("prepare","baseline","candidate","proof"))
    parser.add_argument("work",type=Path)
    args=parser.parse_args()
    if args.mode=="prepare":prepare(args.work)
    elif args.mode=="proof":proof(args.work)
    else:compare(args.mode,args.work)
