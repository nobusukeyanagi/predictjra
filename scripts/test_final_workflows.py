"""Verify the six active workflow contracts without invoking GitHub or a writer."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
folder=root/".github/workflows"
expected={"pages":"01 ページ公開","renewal-operational":"02 理論研究","production-replay":"03 予想再構築",
          "update-races":"04 最新データ取得","raw-racing":"05 競走データ補完","maintenance":"06 システム保守"}
# Keep the six production contracts mandatory. Known isolated experiments may
# coexist without being treated as unexpected production workflows, and may be
# removed when their verification evidence has been retained.
isolated={
    "r606-isolated-verification":"08 R606 隔離検証",
    "r631-phase3-verification":"08 第3弾高速化候補隔離検証",
    "r631-phase45-verification":"09 第4・第5弾高速化候補隔離検証",
    "phase345-combined-verification":"10 第3～第5弾高速化 組み合わせ検証",
}
present={p.stem for p in folder.glob("*.yml")}
assert set(expected)<=present, f"Missing production workflows: {sorted(set(expected)-present)}"
assert present<=set(expected)|set(isolated), f"Unexpected workflows: {sorted(present-set(expected)-set(isolated))}"
for k in present & set(isolated):
    lines=(folder/(k+".yml")).read_text().splitlines()
    assert lines[0]=="name: "+isolated[k], k
    # These verification actions must not join the regular scheduled/automatic chain.
    triggers="\n".join(lines).split("\npermissions:",1)[0]
    assert "  schedule:" not in triggers and "  workflow_run:" not in triggers, k
files={k:(folder/(k+".yml")).read_text() for k in expected}
for k,name in expected.items():assert files[k].splitlines()[0]=="name: "+name
for k in ("renewal-operational","update-races"):assert "cron: '17 2,10,18 * * *'" in files[k]
for k in ("raw-racing","maintenance"):assert "cron: '17 20 * * 0'" in files[k]
assert "workflows: ['05 競走データ補完']" in files["production-replay"]
assert "repair_dispatch_gate.py" in files["update-races"] and "repair_origin=true" in files["raw-racing"]
assert "if [[ \"$REPAIR_ORIGIN\" == true ]]; then live=false; fi" in files["update-races"]
assert "health:" in files["update-races"] and "observe:" in files["update-races"]
assert "health:" not in files["raw-racing"]
assert "cron: '*/15 * * * *'" in files["maintenance"]
assert "research-watchdog:" in files["maintenance"] and "recover:" in files["renewal-operational"]
assert "renewal_recovery.sh dispatch" in files["maintenance"] and "renewal_recovery.sh dispatch" in files["renewal-operational"]
# Each recovery-sensitive cache must bypass both clean recomputation modes.
renewal=files["renewal-operational"]
assert "recovery_mode: ${{ steps.recovery.outputs.mode }}" in renewal
for key,mode in (
    ("id: generation_restore", "steps.recovery.outputs.mode"),
    ("id: model_cache", "needs.prepare.outputs.recovery_mode"),
    ("id: shared_restore", "needs.prepare.outputs.recovery_mode"),
    ("name: Restore shared preparation scores for cold models", "needs.prepare.outputs.recovery_mode"),
    ("name: Seed only matching annual score files", "needs.prepare.outputs.recovery_mode"),
    ("id: control_restore", "needs.prepare.outputs.recovery_mode"),
):
    condition=renewal.split(key+"\n",1)[1].splitlines()[0].strip()
    assert condition.startswith("if: "),key
    assert all(f"{mode} != '{m}'" in condition for m in ("fresh","replan")),key
assert "inputs.mode == 'preflight'" in files["maintenance"]
assert "test_renewal_completed_real.py" in files["maintenance"]
assert "persist-credentials: false" in files["maintenance"].split("\n  preflight:\n",1)[1]
for k,s in files.items():
    assert "gh workflow run research-extension.yml" not in s,k
    assert "gh workflow run logic-lab.yml" not in s,k
print("PASS six production workflows, isolated verification, schedules, dispatch, bounded retry and maintenance")

# Exercise the actual resolver using a deterministic clock, including the
# leading-zero hours that Bash otherwise interprets as invalid octal numbers.
from os import environ
from subprocess import run
from tempfile import TemporaryDirectory
from textwrap import dedent

resolver=files["update-races"].split("      - name: Resolve mode and date\n",1)[1].split("\n      - name:",1)[0]
resolver=dedent(resolver.split("        run: |\n",1)[1])
clock=r'''
date() {
    case "$*" in
        '+%H') printf '%s\n' "$TEST_HOUR" ;;
        '-d yesterday +%F') printf '2026-12-23\n' ;;
        '-d tomorrow +%F') printf '2026-12-25\n' ;;
        '+%F') printf '2026-12-24\n' ;;
        *) return 1 ;;
    esac
}
'''
def resolve(hour, event="schedule", schedule="17 2,10,18 * * *", mode="", target=""):
    script=resolver.replace("${{ github.event_name }}",event).replace("${{ github.event.schedule }}",schedule)
    script=script.replace("${{ inputs.mode }}",mode).replace("${{ inputs.target_date }}",target)
    with TemporaryDirectory() as tmp:
        output=Path(tmp)/"output"
        result=run(["bash","-e","-c",clock+script],check=True,capture_output=True,text=True,
                   env={**environ,"TEST_HOUR":f"{hour:02d}","GITHUB_OUTPUT":str(output)})
        assert not result.stderr, result.stderr
        return dict(line.split("=",1) for line in output.read_text().splitlines())
for hour in range(24):
    observed=resolve(hour)
    assert observed["mode"]=="recovery", hour
    assert observed["date"]==("2026-12-23" if hour<19 else "2026-12-24"), hour
    assert observed["notify_mode"]==("" if hour<19 else "result"), hour
    assert observed["notify_date"]==("" if hour<19 else "2026-12-24"), hour
assert resolve(15,schedule="17 6 * * 5,6")["notify_date"]=="2026-12-25"
assert resolve(8,event="workflow_dispatch",mode="prepare",target="2026-12-26")["date"]=="2026-12-26"
print("PASS all 24 JST hours, scheduled notifications and explicit dates")

