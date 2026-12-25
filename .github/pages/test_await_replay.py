"""Deterministic orchestration checks; never contact GitHub or write main."""
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import os
import await_replay as gate

class Fixture:
    def __init__(self, stale_for=0, active_for=0, timeout=600):
        self.t=0; self.stale_for=stale_for; self.active_for=active_for
        self.timeout=timeout; self.refreshes=0; self.dispatches=[]; self.queries=0
        self.messages=[]; self.checks=0
    def needed(self):
        self.checks+=1
        return self.t<self.stale_for
    def active(self):
        self.queries+=1
        return self.t<self.active_for
    def dispatch(self):self.dispatches.append(self.t)
    def sleep(self, seconds):self.t+=seconds
    def refresh(self):self.refreshes+=1
    def run(self):
        return gate.wait_until_ready(self.needed,self.refresh,self.active,self.dispatch,
            self.sleep,lambda:self.t,self.timeout,self.messages.append)

# Unchanged data: no API call, no refresh, no wait.
f=Fixture();f.run()
assert f.refreshes==f.queries==0 and f.dispatches==[] and f.t==0
# Already queued/running replay: wait and adopt only a ready checkout.
f=Fixture(stale_for=60,active_for=90);f.run()
assert f.t==60 and f.refreshes==3 and f.dispatches==[]
# No existing replay: request it once even if the queue API lags.
f=Fixture(stale_for=100);f.run()
assert f.dispatches==[0] and f.t==100
# A later race-data update can require another replay; never build stale.
f=Fixture(stale_for=280);f.run()
assert f.dispatches==[0,120,240] and f.t==280
# Persistent stale data surfaces an actionable failure, never a fake success.
f=Fixture(stale_for=1000,active_for=1000,timeout=65)
try:f.run()
except TimeoutError:pass
else:raise AssertionError("stale checkout accepted")
assert f.dispatches==[] and f.t==65 and not any("REPLAY READY" in x for x in f.messages)
# Real integrity/readiness errors must still fail instead of being converted to waits.
f=Fixture()
with patch.object(f,"needed",side_effect=ValueError("invalid readiness")):
    try:f.run()
    except ValueError:pass
    else:raise AssertionError("integrity error suppressed")
# A temporarily failed dispatch can recover; it does not start a stale build.
f=Fixture(stale_for=60)
real=f.dispatch
with patch.object(f,"dispatch",side_effect=[subprocess.CalledProcessError(1,"gh"),None]) as send:
    f.run()
assert send.call_count==2 and f.t==60
# Git checkout refresh is pinned to the fetched revision, not a moving branch.
with TemporaryDirectory() as tmp:
    root=Path(tmp); remote=root/"remote.git"; writer=root/"writer"; reader=root/"reader"
    def git(*args,cwd=root):
        return subprocess.check_output(["git",*args],cwd=cwd,text=True,stderr=subprocess.DEVNULL).strip()
    git("init","--bare",str(remote))
    git("init","-b","main",str(writer));git("config","user.name","fixture",cwd=writer);git("config","user.email","fixture@example.invalid",cwd=writer)
    (writer/"data.txt").write_text("old");git("add",".",cwd=writer);git("commit","-m","old",cwd=writer)
    git("remote","add","origin",str(remote),cwd=writer);git("push","origin","main",cwd=writer)
    git("clone","--branch","main",str(remote),str(reader))
    previous=git("rev-parse","HEAD",cwd=reader)
    (writer/"data.txt").write_text("new");git("commit","-am","new",cwd=writer);git("push","origin","main",cwd=writer)
    latest=git("rev-parse","HEAD",cwd=writer)
    oldcwd=Path.cwd()
    try:
        os.chdir(reader);gate.refresh_checkout()
        assert git("rev-parse","HEAD",cwd=reader)==latest!=previous
        assert (reader/"data.txt").read_text()=="new"
        # After ready, a subsequent origin advance does not mutate this checkout.
        f=Fixture();f.run()
        (writer/"data.txt").write_text("later");git("commit","-am","later",cwd=writer);git("push","origin","main",cwd=writer)
        assert git("rev-parse","HEAD",cwd=reader)==latest
    finally:os.chdir(oldcwd)
print("PASS immediate ready path, queued replay, deduplicated request, stale timeout, integrity guard and pinned checkout")
