"""Exercise the actual Pages postprocessing adapters with the R601 fixture."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
from core.renewal_envelope import write_envelope
from core.renewal_layout import fingerprint
from core.renewal_report import prepare_records
from core.renewal_operational_v2 import next_inputs,merge,with_replay
from core.renewal_cultivation import coevolution_sources
from build_lab_dashboard import previous_models,theory_numbers
from test_renewal_coevolution_plan import PlanBridge
from test_renewal_coevolution_boundary import fixture_outputs,replay
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/".github/pages"))
from candidate_lineage import coevolution_meta,validate_candidate_matrix
from parent_rule_display import annotate_coevolution

b=PlanBridge();b.setUp();p=b.make()
workers,control=fixture_outputs(p)
result=merge(p,workers,control)
result=with_replay(p,result,replay(result))
proof={**replay(result),"planIdentity":p["identity"],"boundaryDigest":fingerprint(result),
       "modelId":result["selected"]["modelId"],"productionPromoted":False}
public,report=prepare_records(p,result,control["record"],control["record"]["yearly"],proof)
previous_public={"round":600,"planIdentity":b.previous["planIdentity"],"specs":{r["id"]:{} for r in b.rows}}
meta=coevolution_meta(p,public,b.previous,previous_public)
validate_candidate_matrix(601,meta,[{"id":k} for k in public["specs"]])
assert len(meta)==144 and sum(f["ruleScope"]=="common" for _,f in meta.values())==60
assert all((f["parentTheoryNumber"] or "").startswith("R600-") for _,f in meta.values() if f["parentId"])
broken=deepcopy(public);key=next(iter(broken["candidateSlots"]));broken["candidateSlots"][key]["ruleScope"]="invalid"
try:coevolution_meta(p,broken,b.previous,previous_public)
except ValueError:pass
else:raise AssertionError("invalid candidate metadata accepted")

nxt=next_inputs(602,result);parents=nxt["parents"]
choices=coevolution_sources(602,parents,result["ranked"])
rows=previous_models(result,parents,choices,theory_numbers(601,public))
renewal={"coevolutionStart":601,"previousModels":rows,
         "parents":{role:[{"id":x["id"],"modelId":x["modelId"]} for x in group] for role,group in parents.items()}}
with TemporaryDirectory() as d:
    store=Path(d)
    write_envelope(store/"renewal_sessions"/"600"/"boundary.json.gz",b.previous)
    annotate_coevolution(renewal,601,p,result,store)
    bad=deepcopy(renewal);bad["previousModels"][0]["status"]="unknown"
    try:annotate_coevolution(bad,601,p,result,store)
    except ValueError:pass
    else:raise AssertionError("invalid published model status accepted")
print("PASS R601 Pages postprocessing, all 144 scoped theories and 12 prior models")
