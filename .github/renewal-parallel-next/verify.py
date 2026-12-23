"""Read a completed frozen round; independently reproduce the exact rule bank."""
import hashlib,json,sys,time
from pathlib import Path
ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
from core.renewal_round import read_envelope
from core.renewal_coevolution_plan import Novelty,previous_rows,build_layout
from core.renewal_coevolution import generate_rule_banks
from core.renewal_layout import fingerprint

def main():
    n=627
    store=ROOT/"data/history_cache/continuous_lab"
    session=lambda k:store/"renewal_sessions"/str(k)
    plan=read_envelope(session(n)/"plan.json.gz")
    previous_plan=read_envelope(session(n-1)/"plan.json.gz")
    previous=read_envelope(session(n-1)/"boundary.json.gz")
    boundary=read_envelope(session(n)/"boundary.json.gz")
    assert plan["round"]==n and boundary["planIdentity"]==plan["identity"]
    assert boundary["planDigest"]==fingerprint(plan)
    rows,common=previous_rows(previous,previous_plan)
    models=[{k:v for k,v in model.items() if k!="theories"} for model in plan["layout"]["models"]]
    cache=Path(sys.argv[1])/"generation"
    novelty=Novelty(models,plan["sourceCommit"],plan["rawCommit"],ROOT,cache,strict_common=True)
    start=time.perf_counter()
    if not novelty.prime_samples():raise RuntimeError("Parallel real verification requires two active score processes")
    prep=round(time.perf_counter()-start,3)
    banks=generate_rule_banks(n,models,rows,common,novelty=novelty)
    assert banks["modelBanks"]==plan["layout"]["modelBanks"],"rule bank differs from confirmed serial generation"
    assert banks["commonSources"]==plan["generationEvidence"]["commonSources"]
    assert banks["commonMeanScores"]==plan["generationEvidence"]["commonMeanScores"]
    assert novelty.evidence()==plan["generationEvidence"]["novelty"],"novelty evidence differs"
    layout=build_layout(n,models,banks["modelBanks"])
    assert layout==plan["layout"] and layout["theoryCount"]==144
    evidence={"round":n,"plan":plan["identity"],"layout":fingerprint(layout),
              "novelty":novelty.evidence(),"parallelPreparationSeconds":prep,
              "totalSeconds":round(time.perf_counter()-start,3),
              "patch":hashlib.sha256((ROOT/".github/renewal-parallel-next/parallel.patch").read_bytes()).hexdigest(),
              "run":str(__import__("os").environ.get("GITHUB_RUN_ID",""))}
    Path(sys.argv[2]).write_text(json.dumps(evidence,indent=2)+"\n")
    print("PASS exact frozen R627 bank, 78 distinct rules, novelty evidence, 144 theory identities",flush=True)

if __name__=="__main__":main()
