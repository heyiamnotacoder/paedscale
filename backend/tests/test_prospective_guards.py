"""AIIMS prospective validation (issue #19): the harness stays a harness and holds no patients.

Product code never imports `prospective`, and the harness never imports the agent, the API or
a network client; real records live only in prospective/data/, which
git ignores, and nothing in that folder but its README is ever committed.
"""

import re
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent


def test_product_code_never_imports_the_prospective_harness():
    for pkg in ("engine", "agents", "api", "retrieval"):
        for path in (BACKEND / pkg).rglob("*.py"):
            src = path.read_text()
            assert not re.search(r"^\s*(from|import)\s+prospective\b", src, re.M), path


def test_the_harness_never_reaches_the_agent_or_the_network():
    # No patient data to external AI services (issue #19, story 11): the harness may use the
    # deterministic engine, never the agent, the retrieval subagent, the API or an HTTP client.
    banned = r"(agents|retrieval|api|anthropic|httpx|requests|urllib|socket|http)"
    for path in (BACKEND / "prospective").rglob("*.py"):
        src = path.read_text()
        assert not re.search(rf"^\s*(from|import)\s+{banned}\b", src, re.M), path


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True,
                          check=True).stdout


def test_real_data_paths_are_ignored_by_git():
    for path in ("backend/prospective/data/PS-0001.json", "backend/prospective/data/key.csv",
                 "backend/prospective/output/report.md"):
        assert _git("check-ignore", path).strip() == path, f"{path} is not gitignored"


def test_no_record_is_committed_in_the_data_folder():
    tracked = _git("ls-files", "backend/prospective/data").split()
    assert tracked == ["backend/prospective/data/README.md"], tracked
