#!/usr/bin/env bash
# Only the serialized prepare job may release this specific cutover hold.
set -euo pipefail
stage=.github/renewal-speedup/evolution-728-next
store=data/history_cache/continuous_lab
cfg=scripts/research_maintenance.json
skip(){ echo "R728 evolution cutover deferred: $*"; exit 0; }
n="$(jq -er '.round | select(type=="number" and .==floor)' "$store/state.json")" || skip "invalid state"
[[ "$n" == 728 ]] || skip "R727 not yet confirmed (current R$n)"
jq -e '.pauseAfterRound==727 and .renewalEvolutionStagedStartRound==728 and .renewalOperationalReady==true and .renewalStabilityPolicyReady==true and .renewalCoevolutionReady==true and .renewalRuleV2Ready==true' "$cfg" >/dev/null || skip "cutover hold/readiness changed"
[[ "$(jq -er .round "$store/latest.json")" == 727 && "$(jq -er .round "$store/rounds/727/report.json")" == 727 ]] || skip "R727 incomplete"
[[ -s "$store/renewal_sessions/727/plan.json.gz" && -s "$store/renewal_sessions/727/boundary.json.gz" ]] || skip "R727 evidence missing"
[[ ! -e "$store/renewal_sessions/728" && ! -e "$store/rounds/728/report.json" ]] || skip "R728 already has evidence"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked changes"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot inspect main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced"
[[ "$(sha256sum "$stage/evolution.patch" | cut -d' ' -f1)" == "f6a919088d7521bc5a37410105a6afd10db74818bab36f40c9a4741f6fbc14a8" ]] || skip "patch digest changed"
git apply --check --index "$stage/evolution.patch" || skip "source changed"
rollback(){ git reset --hard "$base"; }
verify(){
  (
    cd scripts
    python -m unittest test_renewal_turnover test_renewal_coevolution test_renewal_coevolution_plan test_renewal_coevolution_boundary test_renewal_stability_policy
  ) &&
  python scripts/test_renewal_coevolution_public.py &&
  python scripts/test_renewal_ui.py &&
  PYTHONPATH=scripts python -S .github/pages/test_candidate_matrix_boundary.py &&
  PYTHONPATH=scripts python -S .github/pages/test_model_ancestry.py &&
  PYTHONPATH=scripts python -S .github/pages/test_theory_matrix.py &&
  node --check logic-lab.js && node --check scripts/test_browser.cjs &&
  PYTHONPATH=scripts python - <<'PY'
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_operational_v2 import check_handoff
from core.renewal_cultivation import evolution_cutover
from core.renewal_layout import fingerprint
from core.json_io import read_json
store=Path("data/history_cache/continuous_lab")
plan=read_envelope(store/"renewal_sessions/727/plan.json.gz")
boundary=read_envelope(store/"renewal_sessions/727/boundary.json.gz")
report=read_json(store/"rounds/727/report.json")
assert plan["round"]==boundary["round"]==report["round"]==727
assert report["renewalBoundaryDigest"]==fingerprint(boundary)
check_handoff(plan,boundary)
parents,cultivation,loser=evolution_cutover(boundary["parents"],boundary["ranked"])
assert len([p for group in parents.values() for p in group])==len(cultivation)==5
print("PASS frozen R727 boundary, real cutover sources and retirement")
PY
}
if ! git apply --index "$stage/evolution.patch" || ! verify; then
  rollback
  skip "verification failed; R727 hold retained"
fi
if ! jq 'del(.renewalEvolutionStagedStartRound) | .pauseAfterRound=null' "$cfg" > "$cfg.evolution.tmp" ||
   ! mv "$cfg.evolution.tmp" "$cfg" ||
   ! git add "$cfg" ||
   ! git rm "$stage/activate.sh" "$stage/evolution.patch"; then
  rm -f "$cfg.evolution.tmp"
  rollback
  skip "cannot stage atomic activation; hold retained"
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Research: activate R728 rotating evolution and release R727 hold" || { rollback; skip "commit failed"; }
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "R728 evolution policy activated; R727 unchanged, hold released"
  exit 0
fi
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then exit 0; fi
rollback
skip "concurrent update; R727 hold retained for retry"
