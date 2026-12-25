#!/usr/bin/env bash
# Called by the serialized prepare job. Each pending stage must implement its
# own exact boundary, proof and non-force-push guards. No pending stage is a no-op.
set -euo pipefail
for stage in \
  .github/renewal-speedup/evolution-728-next/activate.sh \
  .github/renewal-speedup/scheduled-adoption-next/activate.sh \
  .github/renewal-rule-order-next/activate.sh \
  .github/renewal-speedup/phase345-next/activate.sh \
  .github/renewal-speedup/notification-next/activate.sh; do
  if [[ -f "$stage" ]]; then
    bash "$stage"
    exit 0
  fi
done
