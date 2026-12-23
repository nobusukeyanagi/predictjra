#!/usr/bin/env bash
# Activate only a verified, still-applicable patch before freezing a round.
set -euo pipefail
stage=.github/renewal-speedup/phase345-next
store=data/history_cache/continuous_lab
skip() { echo "Phase 3-5 research speedup deferred: $*"; exit 0; }
[[ -f "$stage/verified.json" && -f "$stage/combined.patch" ]] || skip "combined verification not published"
n="$(jq -er '.round | select(type=="number" and .>=643 and .==floor)' "$store/state.json")" || skip "no eligible round"
jq -e --argjson n "$n" '.renewalOperationalReady == true and .renewalStabilityPolicyReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null || skip "research hold"
[[ "$(jq -er .round "$store/latest.json")" == "$((n-1))" ]] || skip "previous round not confirmed"
[[ ! -e "$store/renewal_sessions/$n" && ! -e "$store/rounds/$n/report.json" ]] || skip "R$n already frozen"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || skip "tracked working tree not clean"
base="$(git rev-parse HEAD)"
git fetch --no-tags origin main || skip "cannot verify live main"
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || skip "main advanced before activation"
digest="$(sha256sum "$stage/combined.patch" | cut -d' ' -f1)"
runtime() { PYTHONPATH=scripts python -c 'from pathlib import Path; from core.research_runtime import identity; from core.renewal_layout import fingerprint; print(fingerprint(identity(Path.cwd())))'; }
old="$(runtime)" || skip "cannot identify runtime"
jq -e --arg digest "$digest" --arg runtime "$old" '.status=="exact-match" and .round==642 and .patch==$digest and .baselineRuntime==$runtime and .theories==144 and .models==12 and .equalVectors>0 and .worker.fits>0 and .worker.parallelFits==.worker.fits and (.run|test("^[0-9]+$"))' "$stage/verified.json" >/dev/null || skip "proof or baseline runtime changed"
git apply --check --index "$stage/combined.patch" || skip "source preimage changed"
rollback() { git reset --hard "$base"; }
if ! git apply --index "$stage/combined.patch"; then
  rollback; skip "patch application failed"
fi
if [[ "$(runtime)" != "$(jq -er .candidateRuntime "$stage/verified.json")" ]]; then
  rollback; skip "candidate runtime differs from verified runtime"
fi
if ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_renewal_session.py || ! env -u GITHUB_OUTPUT PYTHONPATH=scripts python scripts/test_novelty_prefetch.py; then
  rollback; skip "validation failed; old implementation retained"
fi
# Keep proof, patch and verifier as a historical record, but remove the hook.
if ! git rm "$stage/activate.sh"; then
  rollback; skip "could not retire activation hook"
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git commit -m "Research speedup: activate verified phases 3-5 at R$n"; then
  rollback; skip "could not commit"
fi
activated="$(git rev-parse HEAD)"
if git push origin HEAD:main; then
  echo "Verified phase 3-5 speedups activated at unfrozen R$n"
  exit 0
fi
if git fetch --no-tags origin main && git merge-base --is-ancestor "$activated" FETCH_HEAD; then
  echo "Verified phase 3-5 speedups already published at R$n"
  exit 0
fi
rollback
skip "concurrent main update; retry at next unfrozen round"
