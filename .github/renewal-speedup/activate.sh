#!/usr/bin/env bash
# Historical entry point retained for the running research workflow.
# Apply both verified speedups atomically before freezing the next round.
set -euo pipefail
if [[ -f .github/renewal-rule-order-next/activate.sh ]]; then
  bash .github/renewal-rule-order-next/activate.sh
  exit 0
fi
if [[ -f .github/renewal-speedup/phase345-next/activate.sh ]]; then
  bash .github/renewal-speedup/phase345-next/activate.sh
  exit 0
fi
if [[ -f .github/renewal-speedup/notification-next/activate.sh ]]; then
  bash .github/renewal-speedup/notification-next/activate.sh
  exit 0
fi
first=.github/renewal-next
second=.github/renewal-parallel-next
store=data/history_cache/continuous_lab
skip() { echo "Combined research speedup deferred: $*"; exit 0; }
if [[ ! -f "$first/activate.sh" ]]; then
  # Compatibility if retention was already activated by an earlier runner.
  if [[ -f "$second/activate.sh" && -f "$second/verified.json" ]]; then
    bash "$second/activate.sh"
  fi
  exit 0
fi
if [[ ! -f "$second/activate.sh" ]]; then
  skip "both staged changes are required"
fi
n="$(jq -er '.round | select(type=="number" and .>=606 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round is not confirmed"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already has research evidence"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked working tree not clean"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot verify live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced before activation"
[[ -f "$first/generation-retention.patch" && -f "$second/parallel.patch" && -f "$second/verified.json" ]] || skip "staged changes or proof missing"
# Both blobs were exercised together by successful isolated R627 run 51212590913.
[[ "$(git hash-object "$first/generation-retention.patch")" == "26f4081e723b0fa0fb547f6eab7bb9338b5127fa" ]] || skip "retention patch differs from verified source"
[[ "$(git hash-object "$second/parallel.patch")" == "7b7103be04b4e2a68a745d7fb38e59fe9f6af63e" ]] || skip "parallel patch differs from verified source"
digest="$(sha256sum "$second/parallel.patch" | cut -d' ' -f1)"
jq -e --arg digest "$digest" '.patch==$digest and .round==627 and .novelty.accepted==78 and .run=="51212590913"' "$second/verified.json" >/dev/null || skip "proof does not match verified patches"
git apply --check --index "$first/generation-retention.patch" || skip "retention source preimage changed"
git apply --check --index "$second/parallel.patch" || skip "parallel source preimage changed"
rollback() { git reset --hard "$base"; }
if ! git apply --index "$first/generation-retention.patch" || ! git apply --index "$second/parallel.patch"; then
  rollback
  skip "patch application failed; neither activated"
fi
if ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_generation_cache_retention.py || ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_novelty_prefetch.py; then
  rollback
  echo "::warning::Combined research speedup validation failed; old implementation preserved"
  exit 0
fi
if ! git rm "$first/generation-retention.patch" "$first/activate.sh" "$second/parallel.patch" "$second/activate.sh" "$second/verified.json" "$second/verify.py" .github/workflows/r606-parallel-verification.yml; then
  rollback
  skip "could not retire staged files"
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git commit -m "Research speedup: activate verified retention and parallel novelty together at R$n"; then
  rollback
  skip "could not commit staged update"
fi
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "Combined retention and parallel novelty speedups activated at unfrozen R$n"
  exit 0
fi
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then
  echo "Combined research speedups already published at R$n"
  exit 0
fi
rollback
skip "concurrent main update; retry at next unfrozen round"
