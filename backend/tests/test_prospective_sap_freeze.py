"""AIIMS prospective validation (issue #19): the analysis plan is hashed before any real data.

`prospective/sap_freeze.json` lists every version of docs/prospective/sap.md with its SHA-256
(line endings normalised to LF, so a Windows checkout gives the same hash). Editing the SAP
without adding a dated version entry fails here, which is what makes the freeze auditable.
"""

import hashlib
import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SAP = BACKEND.parent / "docs" / "prospective" / "sap.md"
FREEZE = BACKEND / "prospective" / "sap_freeze.json"


def _sap_sha256() -> str:
    return hashlib.sha256(SAP.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _versions() -> list[dict]:
    return json.loads(FREEZE.read_text())["versions"]


def test_the_latest_freeze_entry_hashes_the_sap_as_it_stands():
    assert _versions()[-1]["sha256"] == _sap_sha256(), (
        "docs/prospective/sap.md changed: add a dated version to its section 14 and a new entry "
        "to prospective/sap_freeze.json with the new hash")


def test_every_entry_is_complete_and_versions_only_move_forward():
    versions = _versions()
    assert versions
    for v in versions:
        assert set(v) >= {"version", "date", "status", "sha256", "code_commit", "note"}, v
        assert re.fullmatch(r"\d+\.\d+", v["version"]), v
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", v["date"]), v
        assert v["status"] in {"draft", "frozen"}, v
        assert re.fullmatch(r"[0-9a-f]{64}", v["sha256"]), v
        assert re.fullmatch(r"[0-9a-f]{7,40}", v["code_commit"]), v
    numbers = [tuple(map(int, v["version"].split("."))) for v in versions]
    assert numbers == sorted(set(numbers))
    assert [v["date"] for v in versions] == sorted(v["date"] for v in versions)


def test_the_sap_names_its_latest_version_and_lists_every_version():
    text = SAP.read_text()
    latest = _versions()[-1]
    assert re.search(rf"\*\*Version {re.escape(latest['version'])}\b", text)
    for v in _versions():
        assert re.search(rf"^\| {re.escape(v['version'])} \| {v['date']} \|", text, re.M), v
