"""Post-scoring re-check of the primary dataset (PROTOCOL.md, Amendment 24).

    cd backend && python3 -m benchmark.external.recheck [n_boot]   # -> output/recheck/

dataset/source_recheck.json lists what a re-read of every value against its abstract found.
This module applies its corrections to a copy of the frozen dataset and reruns the full
analysis as a descriptive sensitivity analysis. The frozen dataset and output/ are not changed.
"""
from __future__ import annotations

import copy
import json
import os

from benchmark.external import score
from benchmark.external.curation import trees

PATH = os.path.join(trees.PRIMARY.dataset, "source_recheck.json")
OUT = os.path.join(score.OUT, "recheck")
VERDICTS = {"flag_missing", "duplicate", "note"}


def load() -> dict:
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)


def corrected(ds: dict, corrections: list[dict] | None = None) -> dict:
    """A copy of `ds` with each correction applied; a correction naming no record is an error."""
    if corrections is None:
        corrections = [{**f, **f["correction"]} for f in load()["findings"] if f["correction"]]
    out = copy.deepcopy(ds)
    for c in corrections:
        studies = out[c["drug"]]["record"][c["kind"]]
        hits = [s for s in studies if s["pmid"] == c["pmid"] and s["decision"] == "include"]
        if len(hits) != 1:
            raise ValueError(f"no single included {c['kind']} study {c['pmid']} for {c['drug']}")
        study = hits[0]
        if c.get("drop"):
            study["decision"], study["reason"] = "exclude", "re-check: duplicate publication (Amendment 24)"
        study["flags"] = sorted(set(study.get("flags") or []) | set(c.get("add_study_flags") or []))
        for o in study.get("observations") or study.get("values") or []:
            o["flags"] = sorted(set(o.get("flags") or []) | set(c.get("add_observation_flags") or []))
    return out


def main(n_boot: int = 10000) -> dict:
    from benchmark.run import provenance
    res, _ = score.analyze(corrected(score.load_dataset(trees.PRIMARY)), n_boot, descriptive=True)
    res["provenance"] = provenance(n_boot)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    return res


if __name__ == "__main__":
    import sys
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10000)
