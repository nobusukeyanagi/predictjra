#!/usr/bin/env bash
# Historical entry point retained for the running research workflow.
# The original parallel-control / checkpoint migration has completed.
# A future staged change must provide its own boundary checks and activation.
set -euo pipefail
if [[ -f .github/renewal-next/activate.sh ]]; then
  bash .github/renewal-next/activate.sh
elif [[ -f .github/renewal-parallel-next/activate.sh && -f .github/renewal-parallel-next/verified.json ]]; then
  bash .github/renewal-parallel-next/activate.sh
fi
