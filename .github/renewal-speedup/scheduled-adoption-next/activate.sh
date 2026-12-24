#!/usr/bin/env bash
# Apply once, only between serialized research rounds. Never alter a frozen plan.
set -euo pipefail
stage=.github/renewal-speedup/scheduled-adoption-next
store=data/history_cache/continuous_lab
skip(){ echo "Scheduled-adoption policy deferred: $*"; exit 0; }
n="$(jq -er '.round | select(type=="number" and .>=685 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round incomplete"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already frozen"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked changes"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot inspect live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced"
[[ "$(sha256sum "$stage/policy.patch" | cut -d' ' -f1)" == "1b4e4b837e3fde6627ae797cf21028f4b6fb77caabca2fea0746989fb3939d6f" ]] || skip "patch changed"
git apply --check --index "$stage/policy.patch" || skip "source changed"
rollback(){ git reset --hard "$base"; }
if ! git apply --index "$stage/policy.patch" || ! python scripts/test_renewal_scheduled_adoption.py || ! python scripts/test_theory_promotion.py; then
  rollback
  skip "verification failed; original policy retained"
fi
# R684 was qualified under the identical score policy, but held solely by
# the previous schedule gate. Reconsider only with the unchanged comparator
# and exact frozen source; leave historical report and research evidence intact.
rescued=false
if PYTHONPATH=scripts python "$stage/reconsider_684.py"; then
  if ! git diff --quiet -- "$store/promotion/production.json"; then
    git add "$store/promotion/production.json" "$store/promotion/decisions/684.json" "$store/promotion/summary.json"
    rescued=true
  fi
else
  git restore -- "$store/promotion/production.json" "$store/promotion/decisions/684.json" "$store/promotion/summary.json"
  echo "::warning::R684 reconsideration could not be verified; original decision preserved"
fi
git rm "$stage/activate.sh" || { rollback; skip "could not retire activation hook"; }
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Research: allow consecutive scheduled adoptions at R$n" || { rollback; skip "commit failed"; }
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "Scheduled-adoption policy activated at unfrozen R$n; R684 reconsidered=$rescued"
  # Finalization will request production replay independently if needed.
  exit 0
fi
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then exit 0; fi
rollback
skip "concurrent update; next boundary will retry"
