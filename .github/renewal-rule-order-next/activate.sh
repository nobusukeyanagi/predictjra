#!/usr/bin/env bash
# Apply only before a fresh round; preserve immutable round plans and old numbers.
set -euo pipefail
stage=.github/renewal-rule-order-next
store=data/history_cache/continuous_lab
skip() { echo "Rule order deferred: $*"; exit 0; }
n="$(jq -er '.round | select(type=="number" and .>=636 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round not confirmed"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already has research evidence"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked working tree not clean"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot verify live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced before activation"
patchfile="$(mktemp)"
trap 'rm -f "$patchfile"' EXIT
sed "s/^+RULE_ORDER_START=636$/+RULE_ORDER_START=$n/" "$stage/order.patch" > "$patchfile"
git apply --check --index "$patchfile" || skip "source preimage changed"
rollback() { git reset --hard "$base"; }
if ! git apply --index "$patchfile"; then rollback; skip "patch application failed"; fi
if ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_renewal_rule_order.py || ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_renewal_coevolution.py || ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_renewal_stability_policy.py; then
  rollback
  echo "::warning::Rule order regression validation failed; original order preserved"
  exit 0
fi
if ! git rm "$stage/order.patch" "$stage/activate.sh"; then rollback; skip "could not retire staged files"; fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git commit -m "Research: use common/local evolution then common/local exploration from R$n"; then rollback; skip "could not commit"; fi
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "12-rule order activated at unfrozen R$n"
  exit 0
fi
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then
  echo "12-rule order already published at R$n"
  exit 0
fi
rollback
skip "concurrent main update; retry at next unfrozen round"
