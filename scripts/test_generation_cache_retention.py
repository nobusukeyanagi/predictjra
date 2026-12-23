"""Generation-cache retention is independent of numerical results."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from core import index_score_cache as ix, selection_score_cache as sx

def key(i):
    return f"{i:064x}"

def test():
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        expected=[("2024-01-01","race-1",[1,2])]
        index_rows=[{"date":"2024-01-01","id":"race-1","horses":[1,2],"rawHistoryRunners":2,
                     "probabilities":[[0.2,0.8],[0.4,0.6],[0.7,0.3]]}]
        selection_expected=[("2024-01-01","race-1")]
        families=["fixture"]
        selection_rows=[{"date":"2024-01-01","id":"race-1","scores":{"fixture":[{"no":1,"score":0.3},{"no":2,"score":0.7}]}}]
        for module,kind,rows,save,load,count in (
            (ix,"index-scores",index_rows,lambda d,k,r:ix.save_scores(d,k,r,expected),
             lambda d,k:ix.load_scores(d,k,expected),12),
            (sx,"selection-scores",selection_rows,sx.save_scores,
             lambda d,k:sx.load_scores(d,k,selection_expected,families),60),
        ):
            generation=root/"generation"/kind
            ordinary=root/"worker"/kind
            for n in range(count):
                assert save(generation,key(n),rows)
                os.utime(generation/(key(n)+".json.gz"),(n+1,n+1))
            # A second sweep over every current-round key must require no replay.
            assert all(load(generation,key(n))==rows for n in range(count))
            assert len(list(generation.glob("*.json.gz")))==count
            # Retention remains bounded and validated hits survive eviction.
            limit=module.GENERATION_MAX_FILES
            for n in range(count,limit):
                assert save(generation,key(n),rows)
                os.utime(generation/(key(n)+".json.gz"),(n+1,n+1))
            cold=generation/(key(limit-1)+".json.gz")
            os.utime(cold,(1,1))
            assert load(generation,key(0))==rows
            assert save(generation,key(limit),rows)
            assert len(list(generation.glob("*.json.gz")))==limit
            assert load(generation,key(0))==rows and not cold.exists()
            for n in range(module.MAX_FILES+1):
                assert save(ordinary,key(n),rows)
                os.utime(ordinary/(key(n)+".json.gz"),(n+1,n+1))
            assert len(list(ordinary.glob("*.json.gz")))==module.MAX_FILES
            assert load(ordinary,key(0)) is None
        assert ix.load_scores(root/"generation"/"index-scores",key(0),[("2024-01-01","wrong",[1,2])]) is None
        assert sx.load_scores(root/"generation"/"selection-scores",key(0),[("2024-01-01","wrong")],families) is None
    print("PASS 12 index models and 60 annual series survive a second sweep; exact validation and ordinary cache bounds unchanged")

if __name__=="__main__":
    test()
