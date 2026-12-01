"""
Run the AIIMS study analysis (issue #19). From backend/:

    python -m prospective.run --synthetic                 # CI: 200 synthetic children
    python -m prospective.run --data prospective/data     # real records, ON AN AIIMS MACHINE ONLY

Writes results.json, report.md and the figures to --out (default prospective/output/<source>/,
which git ignores). The same input and seed give the same results.json.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from prospective import figures
from prospective.analysis import DEFAULT_N_BOOT, analyse
from prospective.metrics import DEFAULT_SEED
from prospective.refine import tdm_refine
from prospective.report import build_report
from prospective.subgroups import age_group
from prospective.synthetic import synthetic_cohort

OUTPUT = Path(__file__).with_name("output")


def load_records(folder: Path) -> list[dict]:
    """Every record in the folder's *.json files (each a record or a list of them), by name."""
    records: list[dict] = []
    for path in sorted(Path(folder).glob("*.json")):
        data = json.loads(path.read_text())
        records += data if isinstance(data, list) else [data]
    return records


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--synthetic", action="store_true", help="run on the synthetic cohort")
    src.add_argument("--data", type=Path, help="folder of real, de-identified records")
    ap.add_argument("--n", type=int, default=200, help="synthetic cohort size")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--n-boot", type=int, default=DEFAULT_N_BOOT)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    source = "synthetic" if args.synthetic else "real"
    records = synthetic_cohort(args.n, args.seed) if args.synthetic else load_records(args.data)
    results = analyse(records, refine=tdm_refine, n_boot=args.n_boot, seed=args.seed)
    results.update(source=source, n_boot=args.n_boot, seed=args.seed)
    out = args.out or OUTPUT / source
    os.makedirs(out, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=1, sort_keys=True) + "\n")
    (out / "report.md").write_text(build_report(results))
    rows = results["primary"]["rows"]
    groups = {r["study_id"]: age_group(r) for r in records if isinstance(r, dict)
              and r.get("study_id") in {x["study_id"] for x in rows}}
    figures.predicted_vs_observed(rows, str(out), source)
    figures.fold_error_by_age_group(rows, groups, str(out), source)
    print(f"{source}: {results['flow']['primary']} children in the primary set -> {out}")
    return results


if __name__ == "__main__":
    main()
