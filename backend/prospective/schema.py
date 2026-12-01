"""
The case report form as code (issue #19): one record per child per drug course.

FIELDS (and the row fields of doses, levels and assay) are the data dictionary. The document
docs/prospective/data_dictionary.md is generated from them (`python -m prospective.schema`), and
a test keeps the two identical. `validate_record` is the single check a record passes before
analysis: the de-identification gate (prospective.deid) plus every rule here.

Times are hours from the START of the first dose in the course, never clock times or dates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

from engine.interactions import PERPETRATORS
from prospective.deid import identifier_problems

DRUGS = ("vancomycin", "gentamicin", "amikacin")
# Co-medications are coded, never free text (so no name can be typed in). The list is every
# CYP perpetrator PaedScale has a cited value for (engine/interactions.py) plus drugs that
# change kidney function or are given with the study drugs; anything else is "other".
COMEDICATIONS = tuple(sorted(set(PERPETRATORS) | {
    "acyclovir", "amikacin", "amphotericin b", "cefotaxime", "ceftriaxone", "colistin",
    "furosemide", "gentamicin", "ibuprofen", "indomethacin", "iodinated contrast", "meropenem",
    "paracetamol", "piperacillin-tazobactam", "tacrolimus", "vancomycin",
    "vasopressor or inotrope",
})) + ("other",)
ASSAY_METHODS = ("CMIA", "PETINIA", "KIMS", "EMIT", "FPIA", "HPLC", "LC-MS/MS", "other")
DAYS_PER_YEAR = 365.25
ENGINE_SEX = {"M": "male", "F": "female"}     # the CRF's codes in the engine's words
# age_years has two decimals (± 1.83 days) and postnatal_age_days counts completed days (up to
# 1 day less), so the two may honestly differ by up to about 2.8 days.
AGE_AGREEMENT_DAYS = 3.0


@dataclass(frozen=True)
class Field:
    name: str
    kind: str                       # str | number | integer | boolean | coded list | rows | object
    required: bool
    description: str
    unit: str = ""
    low: Optional[float] = None
    high: Optional[float] = None
    low_open: bool = False          # low itself is not allowed
    high_open: bool = False         # high itself is not allowed
    choices: tuple = ()
    nullable: bool = False          # a required field that may hold null (blank)
    subfields: tuple = ()           # the fields of each row (rows) or of the object (object)

    def range_text(self) -> str:
        if self.choices:
            return "see the coded list" if self.kind == "coded list" else \
                " / ".join(str(c) for c in self.choices)
        if self.low is None and self.high is None:
            return ""
        lo = f"{'>' if self.low_open else '≥'} {self.low:g}" if self.low is not None else ""
        hi = f"{'<' if self.high_open else '≤'} {self.high:g}" if self.high is not None else ""
        return ", ".join(x for x in (lo, hi) if x)


DOSE_FIELDS = (
    Field("time_h", "number", True, "Start of this dose, hours from the start of the first dose.",
          "h", 0, 2000),
    Field("dose_mg", "number", True, "Amount actually given (not prescribed).", "mg", 0, 10000,
          low_open=True),
    Field("infusion_h", "number", True, "Infusion duration. A push is recorded as its duration "
          "(3 minutes = 0.05 h), never 0.", "h", 0, 24, low_open=True),
    Field("time_exact", "boolean", True, "True when the start time was recorded to the minute "
          "(drug chart or pump record); false when estimated."),
)
LEVEL_FIELDS = (
    Field("time_h", "number", True, "Sample time, hours from the start of the first dose.", "h",
          0, 2000),
    Field("conc_mg_l", "number", True, "Measured concentration; empty when below the limit of "
          "quantification.", "mg/L", 0, 500, nullable=True),
    Field("blq", "boolean", True, "True when the lab reported the level below its limit of "
          "quantification."),
    Field("time_exact", "boolean", True, "True when the sample time was recorded to the minute "
          "(lab or nursing timestamp); false when estimated."),
)
ASSAY_FIELDS = (
    Field("method", "str", True, "Assay method code.", choices=ASSAY_METHODS),
    Field("lloq_mg_l", "number", True, "Lower limit of quantification of the assay.", "mg/L",
          0, 50, low_open=True),
)

FIELDS = (
    Field("study_id", "str", True, "Study ID PS-0001 onwards, assigned at AIIMS. The key "
          "linking it to the patient never leaves AIIMS."),
    Field("drug", "str", True, "Study drug.", choices=DRUGS),
    Field("unit", "str", True, "Where the child was treated at the first dose.",
          choices=("NICU", "PICU", "ward")),
    Field("sex", "str", True, "Sex recorded in the clinical record.", choices=("M", "F")),
    Field("age_years", "number", True, "Age at the first dose, in years to two decimals "
          "(never the date of birth).", "years", 0, 18, high_open=True),
    Field("postnatal_age_days", "integer", False, "Days since birth at the first dose. "
          "Required under 2 years.", "days", 0, 730, high_open=True),
    Field("gestational_age_weeks", "number", False, "Gestational age at birth. Record under 2 "
          "years when known; if unknown the analysis assumes term and reports the assumption.",
          "weeks", 22, 44),
    Field("weight_kg", "number", True, "Weight on the day of the first dose.", "kg", 0.3, 150),
    Field("height_cm", "number", False, "Length or height closest to the first dose.", "cm",
          20, 200),
    Field("serum_creatinine_mg_dl", "number", False, "Serum creatinine closest before the first "
          "dose (within 48 h).", "mg/dL", 0.05, 15),
    Field("creatinine_method", "str", False, "Creatinine assay.",
          choices=("enzymatic", "jaffe", "unknown")),
    Field("measured_crcl_ml_min_1_73m2", "number", False, "Measured (timed-urine) creatinine "
          "clearance, if done within 48 h of the first dose.", "mL/min/1.73 m²", 1, 400),
    Field("ecmo", "boolean", True, "On ECMO at the first dose."),
    Field("therapeutic_hypothermia", "boolean", True, "Receiving therapeutic hypothermia at the "
          "first dose."),
    Field("critical_illness_change_h", "number", False, "Hours from the first dose at which "
          "ECMO or therapeutic hypothermia first started or stopped during the course; blank "
          "if neither changed.", "h", 0, 2000),
    Field("dialysis_or_crrt", "boolean", True, "On dialysis or CRRT at any time during the "
          "course (an exclusion)."),
    Field("comedications", "coded list", True, "Other drugs given during the course, from "
          "the coded list below (empty list if none; anything not listed is \"other\").",
          choices=COMEDICATIONS),
    Field("doses", "rows", True, "Every IV dose of the study drug in the course, in order.",
          subfields=DOSE_FIELDS),
    Field("levels", "rows", True, "Every routine level of the study drug in the course.",
          subfields=LEVEL_FIELDS),
    Field("assay", "object", True, "The laboratory assay used for the levels.",
          subfields=ASSAY_FIELDS),
)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _check_value(f: Field, v: Any, path: str) -> list[str]:
    if v is None:
        return [] if f.nullable else [f"{path}: required"]
    if f.kind in ("number", "integer"):
        if not _is_number(v) or (f.kind == "integer" and not float(v).is_integer()):
            return [f"{path}: must be a{'n integer' if f.kind == 'integer' else ' number'}"]
        below = f.low is not None and (v <= f.low if f.low_open else v < f.low)
        above = f.high is not None and (v >= f.high if f.high_open else v > f.high)
        return [f"{path}: {v} is outside {f.range_text()} {f.unit}".rstrip()] if below or above \
            else []
    if f.kind == "boolean":
        return [] if isinstance(v, bool) else [f"{path}: must be true or false"]
    if f.kind == "str":
        if not isinstance(v, str):
            return [f"{path}: must be text"]
        return [f"{path}: '{v}' is not one of {f.range_text()}"] \
            if f.choices and v not in f.choices else []
    if f.kind == "coded list":
        if not isinstance(v, list):
            return [f"{path}: must be a list"]
        return [f"{path}[{i}]: '{x}' is not in the coded list (use \"other\")"
                for i, x in enumerate(v) if x not in f.choices]
    if f.kind == "rows":
        if not (isinstance(v, list) and v):
            return [f"{path}: needs at least one row"]
        out = []
        for i, row in enumerate(v):
            out += _check_object(f.subfields, row, f"{path}[{i}]")
        return out
    if f.kind == "object":
        return _check_object(f.subfields, v, path)
    raise AssertionError(f"unknown kind {f.kind}")


def _check_object(fields: tuple, obj: Any, path: str) -> list[str]:
    prefix = f"{path}." if path else ""
    if not isinstance(obj, dict):
        return [f"{path}: must be an object"]
    known = {f.name for f in fields}
    out = [f"{prefix}{k}: not in the data dictionary" for k in obj if k not in known]
    for f in fields:
        if f.name not in obj or (obj[f.name] is None and not f.required):
            if f.required:
                out.append(f"{prefix}{f.name}: required")
            continue
        out += _check_value(f, obj[f.name], f"{prefix}{f.name}")
    return out


def _cross_checks(r: dict) -> list[str]:
    out = []
    age, days = r.get("age_years"), r.get("postnatal_age_days")
    if _is_number(age) and age < 2 and days is None:
        out.append("postnatal_age_days: required under 2 years")
    if _is_number(age) and _is_number(days) and \
            abs(days - age * DAYS_PER_YEAR) > AGE_AGREEMENT_DAYS:
        out.append(f"postnatal_age_days: {days} days and age_years {age} disagree")
    doses = r.get("doses") if isinstance(r.get("doses"), list) else []
    times = [d.get("time_h") for d in doses if isinstance(d, dict) and _is_number(d.get("time_h"))]
    if times and min(times) != 0:
        out.append("doses: the first dose must be at time_h 0 (times are hours from it)")
    if any(b <= a for a, b in zip(times, times[1:])):
        out.append("doses: rows must be in time order with no two at the same time")
    lloq = r["assay"].get("lloq_mg_l") if isinstance(r.get("assay"), dict) else None
    for i, lv in enumerate(r.get("levels") if isinstance(r.get("levels"), list) else []):
        if not isinstance(lv, dict):
            continue
        conc = lv.get("conc_mg_l")
        if lv.get("blq") is True and _is_number(conc) and _is_number(lloq) and conc >= lloq:
            out.append(f"levels[{i}].blq: marked below quantification but {conc} mg/L is at or "
                       f"above the limit {lloq} mg/L")
        if lv.get("blq") is False and conc is None:
            out.append(f"levels[{i}].conc_mg_l: required when the level is quantifiable")
        if lv.get("blq") is False and _is_number(conc) and _is_number(lloq) and conc < lloq:
            out.append(f"levels[{i}].conc_mg_l: {conc} mg/L is below the assay limit {lloq} "
                       "mg/L; record it as blq")
    return out


def validate_record(record: dict) -> list[str]:
    """Every problem with one record (empty when it may be analysed)."""
    if not isinstance(record, dict):
        return ["record: must be an object"]
    return identifier_problems(record) + _check_object(FIELDS, record, "") + \
        _cross_checks(record)


def _rows_markdown(fields: tuple) -> list[str]:
    lines = ["| Field | Type | Required | Unit | Allowed | Description |",
             "|---|---|---|---|---|---|"]
    for f in fields:
        lines.append(f"| `{f.name}` | {f.kind}{' (may be empty)' if f.nullable else ''} | "
                     f"{'yes' if f.required else 'no'} | {f.unit} | {f.range_text()} | "
                     f"{f.description} |")
    return lines


def data_dictionary_markdown() -> str:
    """The data dictionary / CRF field list, generated from the schema."""
    parts = [
        "# PaedScale AIIMS prospective validation: data dictionary",
        "",
        "Generated from `backend/prospective/schema.py` by `python -m prospective.schema` "
        "(run from `backend/`). Do not edit by hand; a test fails if this file and the schema "
        "differ.",
        "",
        "One record per child per course of a study drug, as JSON. Times are hours from the "
        "start of the first dose. No names, hospital numbers, dates, phone numbers or "
        "addresses: `prospective.deid` refuses any record that has them.",
        "",
        "## Record",
        "",
        *_rows_markdown(FIELDS),
    ]
    for f in FIELDS:
        if f.subfields:
            parts += ["", f"## `{f.name}` {'rows' if f.kind == 'rows' else 'fields'}", "",
                      *_rows_markdown(f.subfields)]
    parts += ["", "## Coded list: `comedications`", "",
              ", ".join(f"`{c}`" for c in COMEDICATIONS), ""]
    parts += ["", "## Cross-checks", "",
              "- Under 2 years, `postnatal_age_days` is required. When given, it must agree "
              f"with `age_years` within {AGE_AGREEMENT_DAYS:g} days.",
              "- The first dose is at `time_h` 0, and doses are in time order with no two at "
              "the same time.",
              "- A level marked `blq` has no concentration at or above the assay's `lloq_mg_l`; "
              "a quantifiable level has a concentration at or above it.",
              "- A blank optional field may be left out or sent as null.",
              "- Fields not listed here are refused.",
              "",
              "## Open items (to settle with AIIMS before the first enrolment)",
              "",
              "- The laboratory's assay method and limit of quantification for each drug "
              "(fills `assay`).",
              "- The source of each field: which hospital system (HIS/EMR, drug chart, pump "
              "record, laboratory system) the data collector reads it from.",
              "- Whether timed-urine creatinine clearance is measured on the study wards (else "
              "`measured_crcl_ml_min_1_73m2` stays blank).",
              "- The Hindi (or local-language) CRF, if data collectors need one.",
              ""]
    return "\n".join(parts)


if __name__ == "__main__":
    print(data_dictionary_markdown(), end="")
