"""Real subprocess fixture for isolated cache lanes and exact sample ordering."""
from pathlib import Path
from tempfile import TemporaryDirectory
from core.renewal_layout import RESEARCH_YEARS
from core.renewal_rule_policy import sample_races
from core.renewal_novelty_prefetch import prefetch_sample_streams
from core import index_score_cache as ix

def fixture_lane(batch,source,raw,root,cache):
    coverage={str(y):[f"{y}-{i}" for i in range(10)] for y in RESEARCH_YEARS}
    sample=sample_races(coverage)
    rows=[(str(y),{"raceId":rid},{},None) for y in RESEARCH_YEARS for rid in coverage[str(y)] if rid in sample[str(y)]]
    for mid,model in batch:
        sample_rows=[{"date":"2024-01-01","id":"fixture","horses":[1,2],"rawHistoryRunners":2,"probabilities":[[0.2,0.8],[0.4,0.6],[0.7,0.3]]}]
        assert ix.save_scores(Path(cache)/"index-scores",f"{int(mid):064x}",sample_rows,[("2024-01-01","fixture",[1,2])])
    return [(mid,coverage,rows) for mid,model in batch]

def invalid_lane(batch,source,raw,root,cache):
    return [(mid,coverage,list(reversed(rows))) for mid,coverage,rows in fixture_lane(batch,source,raw,root,cache)]

def main():
    models={str(i):{} for i in range(12)}
    with TemporaryDirectory() as temp:
        root=Path(temp);cache=root/"generation"
        coverage,samples=prefetch_sample_streams(models,"source","raw",root,cache,lane_worker=fixture_lane)
        assert list(samples)==list(models)
        assert all(rows==samples["0"] for rows in samples.values())
        assert len(samples["0"])==len(RESEARCH_YEARS)
        assert set(coverage)=={str(y) for y in RESEARCH_YEARS}
        assert len(list((cache/"index-scores").glob("*.json.gz")))==12
        for i in range(12):assert ix.load_scores(cache/"index-scores",f"{i:064x}",[("2024-01-01","fixture",[1,2])]) is not None
        try:prefetch_sample_streams(models,"source","raw",root,cache,lane_worker=invalid_lane)
        except ValueError as exc:assert "sample order" in str(exc)
        else:raise AssertionError("invalid parallel samples accepted")
        assert not list(root.glob("novelty-*"))
    print("PASS spawned parallel sample lanes: order, coverage, cardinality and failure isolation")

if __name__=="__main__":main()
