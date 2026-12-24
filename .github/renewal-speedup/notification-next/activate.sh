#!/usr/bin/env bash
# Workflow-only optimization. Publish only from the serialized prepare job
# before a new research plan exists; no runtime-scoped Python is changed.
set -euo pipefail
stage=.github/renewal-speedup/notification-next
store=data/history_cache/continuous_lab
skip(){ echo "Notification speedup deferred: $*"; exit 0; }
n="$(jq -er '.round | select(type=="number" and .>=677 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round incomplete"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already has evidence"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked changes"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot inspect live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced"
[[ "$(sha256sum "$stage/notify.patch" | cut -d' ' -f1)" == "7fc9c8d5a3915a692b210738293362e5a0422d01d196e071845f836f65320366" ]] || skip "patch changed"
git apply --check --index "$stage/notify.patch" || skip "workflow preimage changed"
rollback(){ git reset --hard "$base"; }
if ! git apply --index "$stage/notify.patch" || ! bash "$stage/test.sh" || ! python scripts/test_final_workflows.py; then
  rollback
  skip "verification failed; old workflow retained"
fi
git rm "$stage/activate.sh" || { rollback; skip "could not retire activation hook"; }
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Research: skip non-adoption notification runner at R$n" || { rollback; skip "commit failed"; }
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "Notification runner optimization activated at unfrozen R$n (effective next workflow)"
  exit 0
fi
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then exit 0; fi
rollback
skip "concurrent update; retry next boundary"
