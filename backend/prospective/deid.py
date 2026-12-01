"""
De-identification gate for study records (issue #19, data protection).

`identifier_problems(record)` lists every place a record looks identifiable. An empty list is
required before a record leaves the ward's data-entry machine. The rules err on the side of
refusing: a false positive costs the data collector a correction, a false negative leaks a
child's identity (Digital Personal Data Protection Act 2023, India).

What it refuses, wherever it appears (keys and string values, nested at any depth):
- a field NAMED like an identifier (name, MRN/UHID/CR number, date of birth, phone, email,
  address, PIN code, Aadhaar/ABHA, parent or guardian);
- a VALUE that looks like a name (two or more capitalised words), an MRN-like number (seven or
  more digits, or the words UHID/MRN/CR No), a calendar date, a phone number, an email address
  or a postal address;
- a study ID that is not the study's own format (PS-0001), so a hospital number cannot stand in.

Times in a record are hours from the first dose and ages are numbers, so no date is ever needed.
"""

from __future__ import annotations

import re
from typing import Any

STUDY_ID = re.compile(r"^PS-\d{4}$")

# Substrings of a normalised key (lower case, spaces and hyphens as underscores).
_IDENTIFIER_KEYS = (
    ("name", "name"), ("mrn", "MRN"), ("uhid", "MRN"), ("cr_number", "MRN"), ("crno", "MRN"),
    ("ipd", "MRN"), ("registration", "MRN"), ("dob", "date of birth"), ("birth", "date of birth"),
    ("phone", "phone"), ("mobile", "phone"), ("contact", "phone"), ("email", "email"),
    ("address", "address"), ("pincode", "address"), ("pin_code", "address"),
    ("aadhaar", "national ID"), ("abha", "national ID"), ("guardian", "relative"),
    ("mother", "relative"), ("father", "relative"),
)

_MONTHS = (r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*")
_VALUE_RULES = (
    ("date", re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b")),
    ("date", re.compile(r"\b\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}\b")),
    ("date", re.compile(rf"\b\d{{1,2}}\s*{_MONTHS}\.?,?\s*\d{{2,4}}\b", re.I)),
    ("date", re.compile(rf"\b{_MONTHS}\.?\s*\d{{1,2}},?\s*\d{{4}}\b", re.I)),
    ("phone", re.compile(r"(\+?91[\s\-]?)?\b[6-9]\d{4}[\s\-]?\d{5}\b")),
    ("email", re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")),
    ("MRN", re.compile(r"\b(uhid|mrn|cr\s*no|reg(istration)?\s*no)\b", re.I)),
    ("MRN", re.compile(r"\d{7,}")),
    ("address", re.compile(r"\b(h\.?\s*no|house|flat|sector|road|street|lane|nagar|colony|"
                           r"village|vill|district|distt|tehsil|block|ward\s*no)\b\.?", re.I)),
    ("address", re.compile(r"(?<!\d)\d{6}(?!\d)")),          # Indian PIN code
    ("name", re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b")),
)


def _key_kind(key: str) -> str | None:
    k = re.sub(r"[\s\-]+", "_", key.strip().lower())
    return next((kind for token, kind in _IDENTIFIER_KEYS if token in k), None)


def _value_kinds(text: str) -> list[str]:
    kinds: list[str] = []
    for kind, rule in _VALUE_RULES:
        if kind not in kinds and rule.search(text):
            kinds.append(kind)
    return kinds


def _walk(node: Any, path: str, out: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            kind = _key_kind(str(key))
            if kind:
                out.append(f"{child}: field '{key}' is an identifier ({kind}); remove it")
                continue
            _walk(value, child, out)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            _walk(value, f"{path}[{i}]", out)
    elif isinstance(node, str):
        for kind in _value_kinds(node):
            out.append(f"{path}: value looks like a {kind}; remove it or recode it")


def identifier_problems(record: dict) -> list[str]:
    """Every identifier found in `record`, as '<path>: <what>' (empty when de-identified)."""
    out: list[str] = []
    sid = record.get("study_id")
    if not (isinstance(sid, str) and STUDY_ID.match(sid)):
        out.append(f"study_id: '{sid}' is not a study ID of the form PS-0001 (never a "
                   "hospital number)")
    _walk({k: v for k, v in record.items() if k != "study_id"}, "", out)
    return out
