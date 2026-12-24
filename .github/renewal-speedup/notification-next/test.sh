#!/usr/bin/env bash
set -euo pipefail
file="${1:-.github/workflows/renewal-operational.yml}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
python3 - "$file" "$tmp/check.sh" <<'PY'
from pathlib import Path
import sys,textwrap
text=Path(sys.argv[1]).read_text()
assert "skip_notification: ${{ steps.committed.outputs.skip_notification }}" in text
assert "needs.finalize.outputs.skip_notification != 'true'" in text
section=text.split("          # Skip the extra runner",1)[1].split("      - name: Preserve",1)[0]
shell=textwrap.dedent(section[section.index("          if jq"):])
Path(sys.argv[2]).write_text(shell)
PY
export ROUND=678 base="$tmp" GITHUB_OUTPUT="$tmp/output"
mkdir -p "$base/promotion/decisions"
decision="$base/promotion/decisions/$ROUND.json"
for status in not_qualified implementation_pending previously_adopted comparison_pending pending promoted unknown; do
  printf '{"round":678,"status":"%s"}\n' "$status" > "$decision"
  : > "$GITHUB_OUTPUT"
  bash "$tmp/check.sh"
  case "$status" in promoted|unknown) expected=false;; *) expected=true;; esac
  grep -qx "skip_notification=$expected" "$GITHUB_OUTPUT"
done
for payload in '{"round":677,"status":"not_qualified"}' '{"round":678}' 'invalid'; do
  printf '%s\n' "$payload" > "$decision"
  : > "$GITHUB_OUTPUT"; bash "$tmp/check.sh" 2>/dev/null
  grep -qx "skip_notification=false" "$GITHUB_OUTPUT"
done
rm "$decision"
: > "$GITHUB_OUTPUT"; bash "$tmp/check.sh" 2>/dev/null
grep -qx "skip_notification=false" "$GITHUB_OUTPUT"
echo "PASS confirmed non-adoption skips extra runner; promotion, missing and ambiguous evidence never skip"
