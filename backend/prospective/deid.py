"""
De-identification gate for study records (issue #19, data protection).

`identifier_problems(record)` lists every place a record looks identifiable. An empty list is
required before a record leaves the ward's data-entry machine. The rules err on the side of
refusing: a false positive costs the data collector a correction, a false negative leaks a
child's identity (Digital Personal Data Protection Act 2023, India).

The first line of defence is the schema (prospective.schema): it has no free-text field at
all (co-medications and assay methods are coded lists), so a name can only reach a record by
mistake. This gate is the second line, and it scans keys and values at any depth:
- a field NAMED like an identifier (name, MRN/UHID/CR/IPD number, date of birth, phone, email,
  address, PIN code, Aadhaar/ABHA, parent or guardian);
- a VALUE that looks like a name (two or more capitalised words, or "Baby of" / "B/O"), a
  hospital number (seven or more digits, or UHID/MRN/CR/IPD with a number), a calendar date
  (with or without the year), a phone number, an Aadhaar or ABHA number, an email address or a
  postal address; an integer with seven or more digits anywhere is taken as a hospital number;
- a study ID that is not the study's own format (PS-0001), so a hospital number cannot stand in.

A single lower-case word (a first name typed into a coded field) cannot be told from a drug by
pattern; the coded lists in the schema are what stop it.
"""

from __future__ import annotations

import re
from typing import Any

STUDY_ID = re.compile(r"^PS-\d{4}$")

# A key is an identifier when one of its words (split on _ - space) is in this table, or it
# contains one of the multi-word phrases. Whole words only, so birth_weight_kg is not a DOB.
_KEY_WORDS = {
    "name": "name", "names": "name", "surname": "name", "mrn": "MRN", "uhid": "MRN",
    "crno": "MRN", "ipd": "MRN", "ipno": "MRN", "dob": "date of birth", "phone": "phone",
    "mobile": "phone", "telephone": "phone", "email": "email", "address": "address",
    "pincode": "address", "aadhaar": "national ID", "aadhar": "national ID",
    "abha": "national ID", "guardian": "relative", "mother": "relative", "father": "relative",
}
_KEY_PHRASES = (("date_of_birth", "date of birth"), ("birth_date", "date of birth"),
                ("cr_number", "MRN"), ("cr_no", "MRN"), ("ip_number", "MRN"),
                ("hospital_number", "MRN"), ("registration_number", "MRN"),
                ("pin_code", "address"), ("contact_number", "phone"))

_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_SEP = r"[\s\-/.,]*"
_VALUE_RULES = (
    ("date", re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b")),
    ("date", re.compile(r"\b\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}\b")),
    ("date", re.compile(r"\b\d{1,2}/\d{1,2}\b")),                       # 12/03, no year
    ("date", re.compile(rf"\b\d{{1,2}}{_SEP}{_MONTH}\b", re.I)),          # 12 Mar, 12-Mar-24
    ("date", re.compile(rf"\b{_MONTH}{_SEP}(\d{{1,2}}{_SEP})?\d{{4}}\b", re.I)),   # March 2024
    ("national ID", re.compile(r"\b\d{4}[\s\-]\d{4}[\s\-]\d{4}\b")),      # Aadhaar
    ("national ID", re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b")),          # ABHA
    ("email", re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")),
    ("MRN", re.compile(r"\b(uhid|mrn|cr\s*no|crno|ipd|ip\s*no|opd|reg(istration)?\s*no|"
                       r"hospital\s*no)\b\.?\s*[:#\-]?\s*\d", re.I)),
    ("address", re.compile(r"\b(h\.?\s*no|house\s*no|flat\s*no|ward\s*no)\b", re.I)),
    ("address", re.compile(r"\b(sector|block|road|street|lane|nagar|colony|gali|marg)\b"
                           r"\s*[-#:]?\s*\d", re.I)),
    ("address", re.compile(r"\b(village|vill|distt|district|tehsil|mohalla)\b", re.I)),
    ("name", re.compile(r"\b(baby|infant)\s+of\b|\b[bsdw]/o\b", re.I)),
    ("name", re.compile(r"\b[A-Z][a-z]+(?:[\s,]+[A-Z][a-z]+)+\b")),          # Priya Sharma
    ("name", re.compile(r"\b[A-Z]{2,}(?:\s+[A-Z]{2,})+\b")),                 # PRIYA SHARMA
)
# Digits joined by single spaces or hyphens are read as one number for these rules.
_COMPACT_RULES = (
    ("phone", re.compile(r"(?<!\d)(91)?[6-9]\d{9}(?!\d)")),
    ("MRN", re.compile(r"\d{7,}")),
    ("address", re.compile(r"(?<!\d)\d{6}(?!\d)")),                          # PIN code
)
_MIN_HOSPITAL_NUMBER = 10 ** 6       # an integer with seven or more digits


def _key_kind(key: str) -> str | None:
    k = re.sub(r"[\s\-]+", "_", key.strip().lower())
    for phrase, kind in _KEY_PHRASES:
        if phrase in k:
            return kind
    return next((_KEY_WORDS[w] for w in k.split("_") if w in _KEY_WORDS), None)


def _value_kinds(text: str) -> list[str]:
    compact = re.sub(r"(?<=\d)[\s\-](?=\d)", "", text.replace("+", ""))
    hits = [kind for kind, rule in _VALUE_RULES if rule.search(text)]
    if "national ID" not in hits:        # an Aadhaar is twelve digits, not also an MRN
        hits += [kind for kind, rule in _COMPACT_RULES if rule.search(compact)]
    if "phone" in hits and "MRN" in hits:
        hits.remove("MRN")
    return list(dict.fromkeys(hits))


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
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        if float(node).is_integer() and abs(node) >= _MIN_HOSPITAL_NUMBER:
            out.append(f"{path}: {node:.0f} looks like a hospital number (MRN); remove it")


def identifier_problems(record: dict) -> list[str]:
    """Every identifier found in `record`, as '<path>: <what>' (empty when de-identified)."""
    out: list[str] = []
    sid = record.get("study_id")
    if not (isinstance(sid, str) and STUDY_ID.match(sid)):
        out.append(f"study_id: '{sid}' is not a study ID of the form PS-0001 (never a "
                   "hospital number)")
    _walk({k: v for k, v in record.items() if k != "study_id"}, "", out)
    return out
