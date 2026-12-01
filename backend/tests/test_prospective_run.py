"""AIIMS prospective validation (issue #19): the whole pipeline, synthetic cohort → report.

Acceptance: runs in CI in under 2 minutes and reproduces the same numbers on rerun.
"""

import json
import time

from prospective.run import load_records, main
from prospective.synthetic import synthetic_cohort


def test_synthetic_pipeline_writes_the_report_fast_and_reproducibly(tmp_path):
    t0 = time.monotonic()
    main(["--synthetic", "--out", str(tmp_path / "a")])
    elapsed = time.monotonic() - t0
    main(["--synthetic", "--out", str(tmp_path / "b")])
    assert elapsed < 120, f"pipeline took {elapsed:.0f} s"
    first = (tmp_path / "a" / "results.json").read_text()
    assert first == (tmp_path / "b" / "results.json").read_text()
    report = (tmp_path / "a" / "report.md").read_text()
    assert "SYNTHETIC" in report and "Primary endpoint" in report
    results = json.loads(first)
    assert results["source"] == "synthetic" and results["flow"]["primary"] > 0
    n_all = results["characteristics"]["all"]["n"]
    assert "## Participant characteristics" in report
    assert f"| Children | {n_all} |" in report
    for fig in ("fig_predicted_vs_observed.png", "fig_fold_error_by_age_group.png"):
        assert (tmp_path / "a" / fig).stat().st_size > 1000


def test_real_records_are_read_from_a_folder_of_json_files(tmp_path):
    a, b, c = synthetic_cohort(n=3, seed=2)
    (tmp_path / "one.json").write_text(json.dumps(a))
    (tmp_path / "two.json").write_text(json.dumps([b, c]))
    (tmp_path / "README.md").write_text("not a record")
    assert [r["study_id"] for r in load_records(tmp_path)] == [a["study_id"], b["study_id"],
                                                                 c["study_id"]]
