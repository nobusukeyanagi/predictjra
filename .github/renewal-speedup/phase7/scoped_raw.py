"""Candidate exact-input raw fingerprint for the index-score cache only.

This mirrors frozen_raw_days.reader's day, grade and warm-up file accesses
for historical walk_forward_index_scores; the full raw fingerprint remains
mandatory for result/plan/adoption provenance.
"""
import hashlib
import json
import re
import subprocess
from datetime import date
from functools import lru_cache
from pathlib import PurePosixPath

INDEX="data/history_cache/research_extension/index.json"
PREFIX="data/history_cache/research_extension/"

def _tree(root,commit,paths):
    # Literal paths prevent pathspec metacharacters from widening the scope.
    return subprocess.check_output(["git","--literal-pathspecs","ls-tree","-r","-z",commit,"--",*sorted(paths)],cwd=root)

@lru_cache(maxsize=32)
def _scope(root,commit,dates):
    if not re.fullmatch(r"[0-9a-f]{40}",commit) or not dates:
        raise ValueError("invalid raw scope")
    paths=set()
    for day in dates:
        if date.fromisoformat(day).isoformat()!=day:raise ValueError("invalid racing date")
        year=day[:4]
        paths.add(f"data/history_cache/raw_racing/days/{year}/{day}.json.gz")
        if int(year)<2022:paths.add(f"{PREFIX}{year}/pairs/{day}.json")
        # Keep every relevant year grade file, even for models not using it.
        paths.add(f"data/history_cache/race_grades/{year}.json")
    if dates[0].startswith("2020-"):
        paths.add(INDEX)
        if _tree(root,commit,{INDEX}):
            index=json.loads(subprocess.check_output(["git","show",commit+":"+INDEX],cwd=root))
            if index.get("fixedStart")==2020 and index.get("activatedAt"):
                for rel in index.get("priorHistory",{}).get("files",[]):
                    p=PurePosixPath(rel)
                    if not rel.startswith(PREFIX) or str(p)!=rel or ".." in p.parts or date.fromisoformat(p.stem).year>=2020:
                        raise ValueError("invalid prior input path")
                    paths.add(rel)
    # Names are included explicitly so absence, later addition, or removal is
    # distinguished; Git tree entries cover exact bytes of all existing files.
    h=hashlib.sha256(b"index-score-raw-scope-v1\0")
    h.update(json.dumps(sorted(paths),separators=(",",":")).encode())
    h.update(_tree(root,commit,paths))
    return h.hexdigest()

def scoped_raw_identity(root,commit,days):
    return _scope(str(root),commit,tuple(sorted(days)))
