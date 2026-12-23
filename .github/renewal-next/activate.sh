#!/usr/bin/env bash
# Activate only before a new immutable plan is created. The research workflow
# already serializes prepare/finalize in its operational concurrency group.
set -euo pipefail
stage=.github/renewal-next
store=data/history_cache/continuous_lab
skip() { echo "Generation cache expansion deferred: $*"; exit 0; }
n="$(jq -er '.round | select(type=="number" and .>=606 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round is not confirmed"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already has research evidence"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked working tree not clean"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot verify live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced before activation"
git apply --check --index "$stage/generation-retention.patch" || skip "source preimage changed"
rollback() { git reset --hard "$base"; }
if ! git apply --index "$stage/generation-retention.patch"; then
  rollback
  skip "patch application failed"
fi
if ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_generation_cache_retention.py; then
  rollback
  echo "::warning::Generation cache expansion validation failed; old implementation preserved"
  exit 0
fi
git rm "$stage/generation-retention.patch" "$stage/activate.sh"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git commit -m "Research speedup: activate generation cache retention at R$n"; then
  rollback
  skip "could not commit staged update"
fi
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "Generation cache expansion activated at unfrozen R$n"
  exit 0
fi
# A lost push response is distinguishable from an actual competing update.
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then
  echo "Generation cache expansion already published at R$n"
  exit 0
fi
rollback
skip "concurrent main update; retry at next unfrozen round"
