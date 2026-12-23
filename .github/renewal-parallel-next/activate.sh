#!/usr/bin/env bash
# Activate only before a new immutable plan is created. The research workflow
# already serializes prepare/finalize in its operational concurrency group.
set -euo pipefail
stage=.github/renewal-parallel-next
store=data/history_cache/continuous_lab
skip() { echo "Parallel novelty deferred: $*"; exit 0; }
n="$(jq -er '.round | select(type=="number" and .>=606 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round is not confirmed"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already has research evidence"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked working tree not clean"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot verify live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced before activation"
[[ ! -e .github/renewal-next/activate.sh ]] || skip "retention stage precedes parallel stage"
[[ -f "$stage/verified.json" ]] || skip "real frozen-round proof not published"
digest="$(sha256sum "$stage/parallel.patch" | cut -d' ' -f1)"
jq -e --arg digest "$digest" '.patch==$digest and .round==627 and .novelty.accepted==78 and (.run|length)>0' "$stage/verified.json" >/dev/null || skip "proof does not match this patch"
grep -q '^GENERATION_MAX_FILES = ' scripts/core/index_score_cache.py || skip "generation retention not active"
grep -q '^GENERATION_MAX_FILES = ' scripts/core/selection_score_cache.py || skip "annual retention not active"
git apply --check --index "$stage/parallel.patch" || skip "source preimage changed"
rollback() { git reset --hard "$base"; }
if ! git apply --index "$stage/parallel.patch"; then
  rollback
  skip "patch application failed"
fi
if ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_novelty_prefetch.py; then
  rollback
  echo "::warning::Parallel novelty validation failed; old implementation preserved"
  exit 0
fi
git rm "$stage/parallel.patch" "$stage/activate.sh" "$stage/verified.json" "$stage/verify.py" .github/workflows/r606-parallel-verification.yml
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git commit -m "Research speedup: activate verified two-process novelty preparation at R$n"; then
  rollback
  skip "could not commit staged update"
fi
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "Parallel novelty activated at unfrozen R$n"
  exit 0
fi
# A lost push response is distinguishable from an actual competing update.
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then
  echo "Parallel novelty already published at R$n"
  exit 0
fi
rollback
skip "concurrent main update; retry at next unfrozen round"
