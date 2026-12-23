"""Bounded parallel preparation of the same research-only novelty streams.

No change to candidate order, selection predicates, score keys or evidence.
Separate cache lanes avoid concurrent cache eviction; only the normal validated
score-cache files are returned. All model/coverage checks precede publication.
"""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import filecmp
import os
import re
import shutil

from .renewal_layout import RESEARCH_YEARS
from .renewal_rule_policy import sample_races

KINDS=("index-scores","selection-scores")
CACHE_NAME=re.compile(r"[a-f0-9]{64}\.json\.gz")
MAX_CACHE_FILE=64*1024*1024


def parallel_capacity():
    """Two unchanged two-thread numerical processes require real capacity."""
    try:
        cpus=len(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else os.cpu_count() or 1
        quota=Path("/sys/fs/cgroup/cpu.max")
        if quota.is_file():
            limit,period=quota.read_text().split()
            if limit!="max":cpus=min(cpus,int(limit)/int(period))
        ram=os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")
        memory=Path("/sys/fs/cgroup/memory.max")
        if memory.is_file():
            limit=memory.read_text().strip()
            if limit!="max":ram=min(ram,int(limit))
        return cpus>=4 and ram>=10*1024**3
    except (OSError,ValueError,AttributeError):
        return False


def read_stream(model,source,raw,root,cache):
    from .renewal_worker import evaluate_model
    rows=[]
    w=evaluate_model(model,[],source_commit=source,raw_commit=raw,
                     years=RESEARCH_YEARS,root=root,cache=cache,
                     score_capture=lambda d,r,e,h:rows.append((d,r,e,h)))
    coverage=w["coverage"]
    expected=[str(r) for y in RESEARCH_YEARS for r in coverage[str(y)]]
    if [str(r["raceId"]) for d,r,e,h in rows]!=expected:
        raise ValueError("novelty stream order mismatch")
    selected={str(r) for ids in sample_races(coverage).values() for r in ids}
    return coverage,rows,[i for i,r in enumerate(expected) if r in selected]


def _lane(batch,source,raw,root,cache):
    # Only the parent writes Actions output variables. Numerical thread
    # environment is left exactly as in ordinary prepare.
    os.environ.pop("GITHUB_OUTPUT",None)
    cache=Path(cache);root=Path(root)
    samples=[]
    for mid,model in batch:
        coverage,rows,indices=read_stream(model,source,raw,root,cache)
        samples.append((mid,coverage,[rows[i] for i in indices]))
        del rows
    return samples


def _files(root,kind):
    return [p for p in (root/kind).glob("*.json.gz")
            if p.is_file() and not p.is_symlink() and CACHE_NAME.fullmatch(p.name)
            and p.stat().st_size<=MAX_CACHE_FILE]


def _seed(cache,lane):
    for kind in KINDS:
        target=lane/kind
        target.mkdir(parents=True,exist_ok=True)
        for p in _files(cache,kind):
            shutil.copy2(p,target/p.name)


def _publish(cache,lanes):
    from .index_score_cache import GENERATION_MAX_FILES as index_limit
    from .selection_score_cache import GENERATION_MAX_FILES as selection_limit
    limits={"index-scores":index_limit,"selection-scores":selection_limit}
    changed={kind:False for kind in KINDS}
    for kind in KINDS:
        target=cache/kind
        target.mkdir(parents=True,exist_ok=True)
        candidates={}
        for lane in lanes:
            for p in _files(lane,kind):
                old=candidates.get(p.name)
                if old is None or p.stat().st_mtime_ns>old.stat().st_mtime_ns:
                    candidates[p.name]=p
        for name,p in candidates.items():
            dst=target/name
            if dst.is_file() and not dst.is_symlink() and filecmp.cmp(p,dst,shallow=False):
                # Identical content retains validated recency without writing
                # a fresh Actions cache merely for an mtime change.
                if p.stat().st_mtime_ns>dst.stat().st_mtime_ns:
                    os.utime(dst,ns=(p.stat().st_atime_ns,p.stat().st_mtime_ns))
            else:
                os.replace(p,dst)
                filecmp.clear_cache()
                changed[kind]=True
        files=sorted(_files(cache,kind),key=lambda p:(p.stat().st_mtime_ns,p.name),reverse=True)
        for p in files[limits[kind]:]:p.unlink(missing_ok=True)
    marker=os.environ.get("GITHUB_OUTPUT")
    if marker:
        with open(marker,"a",encoding="utf-8") as f:
            if changed["index-scores"]:f.write("index_cache_updated=true\n")
            if changed["selection-scores"]:f.write("score_cache_updated=true\n")


def prefetch_sample_streams(models,source,raw,root,cache,*,lane_worker=_lane):
    """Parallel lanes compute scores only; the parent validates ordered samples.

    The two isolated lanes are temporary, so worker failure cannot mutate the
    canonical plan (not yet created) or delete the shared cache.
    """
    if not models or len(models)!=12:
        raise ValueError("twelve novelty models required")
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    started=perf_counter()
    ordered=list(models.items())
    with TemporaryDirectory(prefix="novelty-",dir=cache.parent) as temp:
        lanes=[Path(temp)/str(i)/"generation" for i in range(2)]
        for lane in lanes:_seed(cache,lane)
        # Interleave adjacent slots so retained/experimental models are spread.
        # Futures are collected deterministically, not in completion order.
        with ProcessPoolExecutor(max_workers=2,mp_context=get_context("spawn")) as pool:
            futures=[pool.submit(lane_worker,ordered[i::2],source,raw,str(root),str(lane))
                     for i,lane in enumerate(lanes)]
            results=[row for future in futures for row in future.result()]
        by_mid={}
        coverage=None
        for mid,cov,sample in results:
            if mid in by_mid or mid not in models:
                raise ValueError("unexpected parallel novelty model")
            if coverage is None:coverage=cov
            if cov!=coverage:raise ValueError("parallel novelty coverage mismatch")
            chosen={str(r) for ids in sample_races(cov).values() for r in ids}
            expected=[str(r) for y in RESEARCH_YEARS for r in cov[str(y)] if str(r) in chosen]
            if [str(r["raceId"]) for d,r,e,h in sample]!=expected:
                raise ValueError("parallel novelty sample order mismatch")
            by_mid[mid]=sample
        if set(by_mid)!=set(models):
            raise ValueError("incomplete parallel novelty streams")
        _publish(cache,lanes)
    print("TIMING novelty_parallel_sample_preparation",round(perf_counter()-started,3),flush=True)
    return coverage,{mid:by_mid[mid] for mid,_ in ordered}
