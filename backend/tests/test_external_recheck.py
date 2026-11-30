"""The post-scoring re-check of the primary dataset against its abstracts (PROTOCOL.md, Amendment 24)."""
import pytest

from benchmark.external import recheck, score
from benchmark.external.curation import trees


def test_every_finding_names_a_record_in_the_frozen_primary_dataset():
    ds = score.load_dataset(trees.PRIMARY)
    findings = recheck.load()["findings"]
    assert findings and all(f["verdict"] in recheck.VERDICTS and f["note"] for f in findings)
    for f in findings:
        studies = ds[f["drug"]]["record"][f["kind"]]
        assert any(s["pmid"] == f["pmid"] and s["decision"] == "include" for s in studies), f


def test_the_corrections_change_only_flags_and_drop_the_duplicate_adult_abstract():
    ds = score.load_dataset(trees.PRIMARY)
    fixed = recheck.corrected(ds)
    vanc = next(s for s in fixed["vancomycin"]["record"]["pediatric"] if s["pmid"] == "32947559")
    assert "fixed_allometry" in vanc["flags"]
    gent = next(s for s in fixed["gentamicin"]["record"]["pediatric"] if s["pmid"] == "12741432")
    assert gent["observations"][0]["flags"] == ["birth_weight"] and gent["observations"][0]["weight_kg"] == 1.92
    adults = [s["pmid"] for s in fixed["ceftazidime"]["record"]["adult"] if s["decision"] == "include"]
    assert "19802998" not in adults and "7030200" in adults
    assert score.adult_reference(fixed["ceftazidime"]["record"]["adult"])["median_l_h"] == pytest.approx(6.8128, abs=1e-3)
    # the frozen dataset itself is untouched
    assert "fixed_allometry" not in next(s for s in ds["vancomycin"]["record"]["pediatric"] if s["pmid"] == "32947559")["flags"]


def test_an_unknown_correction_is_refused():
    ds = score.load_dataset(trees.PRIMARY)
    with pytest.raises(ValueError):
        recheck.corrected(ds, [{"drug": "vancomycin", "kind": "pediatric", "pmid": "1", "add_study_flags": ["x"]}])
