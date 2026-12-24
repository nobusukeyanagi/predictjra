"""One-time reconsideration of the completed R684 decision, not a new research round."""
import hashlib,json,re,subprocess
from pathlib import Path
from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest.mock import patch
import promotion_gate as gate
import production_replay as projection
from core.json_io import read_json,write_json

ROOT=Path.cwd()
STORE=ROOT/"data/history_cache/continuous_lab"
N=684
CANDIDATE="7c74f8d80cfde88ad92792a6e92b44428f7c6e839f728d0346510848856a0900"
INCUMBENT="de635053ec5484aa3852196328b3355e35e268b3fb382648f3f22cf4087e048f"

def frozen_manifest(report):
    m=report["researchManifest"]; runtime=m["runtime"]; commit=m["codeCommit"]
    if not re.fullmatch(r"[0-9a-f]{40}",commit):raise ValueError("invalid frozen commit")
    entries=subprocess.check_output(["git","ls-tree","-r","-z",commit],cwd=ROOT).split(b"\0")
    files={};payloads={}
    for entry in entries:
        if not entry:continue
        meta,name=entry.split(b"\t",1);name=name.decode()
        if name!="requirements.txt" and not (name.endswith(".py") and (name.startswith("scripts/") or "/" not in name) and not Path(name).name.startswith("test_")):continue
        if meta.decode().split()[:2] not in (["100644","blob"],["100755","blob"]):raise ValueError("non-regular source")
        payload=subprocess.check_output(["git","show",commit+":"+name],cwd=ROOT)
        files[name]=hashlib.sha256(payload).hexdigest();payloads[name]=payload
    code=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if code!=runtime["code"]:raise ValueError("frozen R684 code does not match recorded runtime")
    digest=hashlib.sha256()
    for p in ("continuous_lab.py","theory_lab.py","single_win_d3.py","single_win_d2.py","logic_lab.py","promotion_gate.py","core/policy.py","jra/baseline_v68.py"):
        digest.update(p.encode());digest.update(payloads["scripts/"+p])
    return {"version":2,"commit":commit,"files":files,"python":runtime["python"],"packages":runtime["packages"],"runtime":runtime},digest.hexdigest()

def main():
    path=STORE/"promotion"/"decisions"/f"{N}.json"
    decision=read_json(path);cfg=gate.config();current=gate.comparison_incumbent(cfg)
    if decision["status"]!="pending" or decision["id"]!=CANDIDATE or current["id"]!=INCUMBENT:
        print("R684 reconsideration skipped: decision already resolved or incumbent has changed")
        return
    report=read_json(STORE/"rounds"/str(N)/"report.json");winner=report["champion"]
    if report["round"]!=N or winner["id"]!=CANDIDATE or report["sourceCommit"]!=decision["sourceCommit"]:
        raise ValueError("frozen R684 identity mismatch")
    hist=gate.historical_gate(winner,report,current)
    if hist!=decision["historical"] or not hist["passed"] or not all(v is True for v in hist["checks"].values()):
        raise ValueError("R684 historical comparison changed")
    from research_period import ready_years
    if not set(ready_years()).issubset(report["developmentYears"]):
        raise ValueError("research period changed since R684")
    if gate.adoption_status(winner,hist,current,cfg,gate.today())!="qualified":
        raise ValueError("R684 is not currently qualified")
    manifest,digest=frozen_manifest(report)
    proposed_cfg=deepcopy(cfg)
    with TemporaryDirectory(prefix="ysjra-r684-adoption-") as tmp:
        temp=Path(tmp)
        def preflight(event):
            cache=temp/"replay"
            with patch.multiple(projection,CACHE=cache,MANIFEST=cache/"manifest.json"):
                ready=projection.prepare([*cfg["events"],event],activate=False)
                if not ready or not ready.get("researchVerification"):
                    raise ValueError("R684 production replay incomplete")
        with patch.object(gate,"CONFIG",temp/"production.json"):
            event=gate.new_event(proposed_cfg,{**winner,"codeDigest":digest,"runtimeManifest":manifest},
                                 current,gate.lab().live_data(),"promote",
                                 {"mode":"historical-only","round":N,"sourceCommit":report["sourceCommit"],
                                  "historical":hist,"reconsideration":"scheduled-adoption-policy"},preflight=preflight)
    # No overwrite of immutable research report or the previous adoption.
    if gate.config()!=cfg or read_json(path)!=decision:raise ValueError("R684 adoption state changed")
    updated={**decision,"status":"promoted","effectiveDate":event["effectiveDate"],"productionPromoted":True,
             "reconsideration":{"originalStatus":"pending","at":event["createdAt"],"reason":"scheduled-adoption-policy"}}
    write_json(path,updated)
    summary_path=STORE/"promotion"/"summary.json"
    if read_json(summary_path).get("round")==N:write_json(summary_path,updated)
    write_json(gate.CONFIG,proposed_cfg)
    print("R684 verified for adoption; effective date",event["effectiveDate"])

if __name__=="__main__":main()
