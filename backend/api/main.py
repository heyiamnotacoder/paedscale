"""
PaedScale — FastAPI backend.

Serves the lightweight frontend and a /calculate endpoint that runs a case through the
Claude orchestration layer. Also exposes /pk for the deterministic engine alone (no key).

Run:  uvicorn api.main:app --reload --port 8000   (from the backend/ directory)
Then open http://localhost:8000
"""

from __future__ import annotations

import json
import os
import queue
import threading
from dataclasses import asdict
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

load_dotenv()  # pulls ANTHROPIC_API_KEY from backend/.env

from agents.agent import ORCHESTRATOR_MODEL, run_case  # noqa: E402  (after load_dotenv)
from engine.child_pugh import hi_gate_error  # noqa: E402
from engine.uncertainty import INTERACTIVE_DRAWS, dose_uncertainty_interval  # noqa: E402
from engine.interactions import assess_interactions, interaction_uncertainty  # noqa: E402
from engine.pk_engine import (compute_pediatric_dose, result_to_dict,  # noqa: E402
                              size_descriptor_comparison)
from engine.ages import age_refusal, resolve_case_ages  # noqa: E402
from engine.renal import renal_assessment_for_case, renal_to_dict  # noqa: E402
from engine.body_size import body_size_payload, size_kwargs, size_refusal_for_case  # noqa: E402
from engine.calculator import calculator_dose, calculator_sweep, unsourced_fields  # noqa: E402
from engine.critical_illness import attach_critical_illness_report, with_critical_illness  # noqa: E402
from engine.tdm import TDMInputError, refine_dose  # noqa: E402

# Chat follow-ups are a single cheap call; default to the orchestrator model so it always works,
# override with CHAT_MODEL (e.g. claude-sonnet-5) to make them cheaper/faster.
CHAT_MODEL = os.environ.get("CHAT_MODEL", ORCHESTRATOR_MODEL)

app = FastAPI(title="PaedScale", version="0.2-mvp")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

HERE = os.path.dirname(__file__)
FRONTEND_DIR = os.path.join(HERE, "..", "..", "frontend")
FRONTEND = os.path.join(FRONTEND_DIR, "index.html")
EVAL_PK = os.path.join(HERE, "..", "eval_data", "drug_pk.json")

# Browser-tab / home-screen marks. Keep this allow-list tight — these are
# the only files besides index.html that the product path serves from frontend/.
_FRONTEND_ASSETS = {
    "favicon.ico": "image/x-icon",
    "favicon.svg": "image/svg+xml",
    "favicon-32.png": "image/png",
    "apple-touch-icon.png": "image/png",
}


def _oracle_pk() -> dict:
    """Reviewed adult-PK oracle — DEV/EVAL ONLY. The product path (/calculate) never reads it;
    it exists so the no-key /pk engine check can run against known drugs."""
    with open(EVAL_PK) as f:
        return json.load(f)["drugs"]


def _enforce_size_descriptor(case: "Case") -> None:
    """A chosen dosing weight that cannot be computed (no height, under 2 y...) is a 400."""
    err = size_refusal_for_case(case.model_dump())
    if err:
        raise HTTPException(400, err)


def _enforce_hi_gate(case: "Case") -> None:
    """Same incomplete-HI rejection as the form. Age does not switch facades."""
    err = hi_gate_error(case.model_dump())
    if err:
        raise HTTPException(400, err)


class Case(BaseModel):
    drug: str
    indication: str | None = None
    age_years: float = Field(..., ge=0, description=(
        "Postnatal age in years; fractional for infants. 0 with no PMA is read as a term "
        "newborn: for an older infant give pma_weeks, or gestational_age_weeks with "
        "postnatal_age_weeks"))
    weight_kg: float = Field(..., gt=0, description="Body weight in kg; must be positive")
    pma_weeks: float | None = None
    gestational_age_weeks: float | None = None
    postnatal_age_weeks: float | None = None
    renal_impairment: bool = False
    hepatic_impairment: bool = False
    serum_creatinine_mg_dl: float | None = None  # Schwartz eGFR vs age-expected GFR (renal OF)
    height_cm: float | None = None               # Schwartz eGFR; ideal/lean/adjusted weight
    sex: Literal["female", "male"] | None = None  # ideal/adjusted weight (CDC BMI-for-age)
    # Weight the dose is built on (engine/body_size.py). None = not chosen: total body weight,
    # and the response is exactly as before. "tbw" | "ibw" | "lbw" | "adjbw".
    size_descriptor: Literal["tbw", "ibw", "lbw", "adjbw"] | None = None
    child_pugh: str | None = None                # "A" | "B" | "C" — noted only (drug-specific)
    # Child-Pugh calculate-from-labs mode (optional; server computes class when all three labs set)
    bilirubin_mg_dl: float | None = None
    albumin_g_dl: float | None = None
    inr: float | None = None
    ascites: str | None = None                   # none | mild | moderate
    encephalopathy: str | None = None            # none | 1-2 | 3-4
    # Safety context for contraindication hard-stop / avoid-list
    allergies: list[str] | None = None
    conditions: list[str] | None = None
    route: str = "iv"  # "iv" | "oral" — governs the oral-bioavailability correction
    # Optional vial / oral-liquid strength the clinician actually has. Used only
    # to convert the rounded dose into mL. Never invents a concentration.
    formulation_mg_per_ml: float | None = Field(
        default=None, gt=0, description="Optional formulation strength in mg/mL"
    )
    # Facade: age must not switch this. adult_hi implies hepatic impairment on.
    calculator_mode: Literal["pediatric", "adult_hi"] = "pediatric"
    # Other medicines the child takes. Cited CYP inhibitors/inducers adjust clearance
    # (engine/interactions.py); unknown ones are reported as "interaction not assessed".
    comedications: list[str] | None = None
    # Critical illness (engine/critical_illness.py, issue #17). Defaults leave every output as
    # before. ECMO and hypothermia use a cited population model when one covers the child, else
    # the dose is unchanged and flagged; a MEASURED (timed urine) creatinine clearance above the
    # ARC threshold may raise renal clearance (engine/renal.py). Bedside eGFR never does.
    ecmo: bool = False
    therapeutic_hypothermia: bool = False
    measured_crcl_ml_min_1_73m2: float | None = Field(
        default=None, gt=0, description="Measured 8-24 h urine creatinine clearance, mL/min/1.73 m^2")


@app.get("/")
def index():
    return FileResponse(FRONTEND)


def _serve_frontend_asset(name: str) -> FileResponse:
    media = _FRONTEND_ASSETS.get(name)
    if not media:
        raise HTTPException(404)
    path = os.path.abspath(os.path.join(FRONTEND_DIR, name))
    root = os.path.abspath(FRONTEND_DIR) + os.sep
    if not path.startswith(root) or not os.path.isfile(path):
        raise HTTPException(404)
    return FileResponse(path, media_type=media)


@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
def favicon_ico():
    return _serve_frontend_asset("favicon.ico")


@app.api_route("/favicon.svg", methods=["GET", "HEAD"])
def favicon_svg():
    return _serve_frontend_asset("favicon.svg")


@app.api_route("/favicon-32.png", methods=["GET", "HEAD"])
def favicon_png():
    return _serve_frontend_asset("favicon-32.png")


@app.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"])
def apple_touch_icon():
    return _serve_frontend_asset("apple-touch-icon.png")


@app.get("/health")
def health():
    from engine.pk_cache import CACHE as PK_CACHE
    return {"ok": True, "has_api_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
            "model": os.environ.get("ORCHESTRATOR_MODEL", "claude-opus-4-8"),
            "eval_drugs": sorted(_oracle_pk()),  # scored drug set (oracle), not a runtime source
            "pk_cache": PK_CACHE.stats()}


def _requires_anthropic(case: Case) -> bool:
    """Adult HI is a deterministic openFDA label lookup — no orchestrator."""
    return (case.calculator_mode or "pediatric") != "adult_hi"


@app.post("/calculate")
def calculate(case: Case):
    """Full agentic pipeline — needs ANTHROPIC_API_KEY except Adult HI lookup."""
    _enforce_hi_gate(case)
    _enforce_size_descriptor(case)
    if _requires_anthropic(case) and not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(400, "ANTHROPIC_API_KEY not set. Add it to backend/.env")
    result = run_case(case.model_dump())
    if result.get("recommendation") is None:
        raise HTTPException(502, result.get("error", "no recommendation produced"))
    return result


@app.post("/calculate/stream")
def calculate_stream(case: Case):
    """Same pipeline as /calculate, but streams the agent's reasoning as it happens.

    Server-Sent Events: `step` events carry one-line reasoning/tool traces as they occur,
    then a single `done` event carries the full result JSON (or an `error` event on failure).
    The frontend reads this to drive the live loading screen.
    """
    _enforce_hi_gate(case)
    _enforce_size_descriptor(case)
    if _requires_anthropic(case) and not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(400, "ANTHROPIC_API_KEY not set. Add it to backend/.env")

    q: queue.Queue = queue.Queue()
    _END = object()

    def on_step(text: str) -> None:
        q.put(("step", text))

    def worker() -> None:
        try:
            result = run_case(case.model_dump(), on_step=on_step)
            if result.get("recommendation") is None:
                q.put(("error", result.get("error", "no recommendation produced")))
            else:
                q.put(("done", result))
        except Exception as e:  # surface any pipeline failure to the client stream
            q.put(("error", str(e)))
        finally:
            q.put((_END, None))

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        while True:
            kind, payload = q.get()
            if kind is _END:
                break
            if kind == "step":
                yield f"event: step\ndata: {json.dumps({'text': payload})}\n\n"
            elif kind == "done":
                yield f"event: done\ndata: {json.dumps(payload)}\n\n"
            elif kind == "error":
                yield f"event: error\ndata: {json.dumps({'detail': payload})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class ChatTurn(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    question: str
    case: dict | None = None
    recommendation: dict | None = None
    history: list[ChatTurn] = []


CHAT_SYSTEM = """You are PaedScale, answering a clinician's follow-up about a pediatric
dose recommendation you already produced. You are decision support, NOT a prescriber.

Ground every answer in the provided recommendation JSON (grade, mechanism, concordance,
flags, citations, assumptions, uncertainty) and the case. Be concise and clinically precise.
If the question asks for something not supported by the provided data, say so plainly rather
than inventing PK values — cite-or-abstain still holds. Never restate a dose as an order.
Use short paragraphs or tight bullet lists. Plain text / light markdown only."""


@app.post("/chat")
def chat(req: ChatRequest):
    """Follow-up Q&A grounded in an already-produced recommendation. One cheap call, no tools."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(400, "ANTHROPIC_API_KEY not set. Add it to backend/.env")
    from anthropic import Anthropic

    context = json.dumps({"case": req.case, "recommendation": req.recommendation}, default=str)
    messages = [{
        "role": "user",
        "content": (
            "Here is the case and the recommendation you produced. Use it to answer my "
            f"follow-up questions.\n\n{context}"
        ),
    }, {
        "role": "assistant",
        "content": "Understood — I have the recommendation in front of me. What would you like to know?",
    }]
    for turn in req.history:
        if turn.role in ("user", "assistant") and turn.content.strip():
            messages.append({"role": turn.role, "content": turn.content})
    messages.append({"role": "user", "content": req.question})

    client = Anthropic()
    resp = client.messages.create(
        model=CHAT_MODEL, max_tokens=900, system=CHAT_SYSTEM, messages=messages,
    )
    answer = "".join(b.text for b in resp.content if b.type == "text").strip()
    return {"answer": answer,
            "usage": {"model": CHAT_MODEL,
                      "input_tokens": resp.usage.input_tokens,
                      "output_tokens": resp.usage.output_tokens}}


@app.post("/pk")
def pk(case: Case):
    """DEV/EVAL ONLY — deterministic engine on the reviewed PK oracle, no API key required.
    This is a bench check for the math; the PRODUCT path is /calculate (live retrieval)."""
    _enforce_hi_gate(case)
    _enforce_size_descriptor(case)
    oracle = _oracle_pk()
    seed = oracle.get(case.drug.strip().lower())
    if not seed:
        raise HTTPException(404, f"'{case.drug}' not in eval oracle {sorted(oracle)}")
    # Same renal mapping as agent._normalize_case. None when no labs; abstained → OF 1.0.
    renal = renal_assessment_for_case(case.model_dump())
    if renal and renal.safety_stop:
        raise HTTPException(400, " ".join(renal.notes))
    # Unusable ages are the caller's fault (400); anything the engine raises after this is a bug.
    refusal = age_refusal(resolve_case_ages(case.model_dump()))
    if refusal:
        raise HTTPException(400, refusal)
    kwargs = dict(
        drug=case.drug, weight_kg=case.weight_kg,
        cl_adult_l_h=seed["cl_adult_l_h"], vd_adult_l=seed["vd_adult_l"],
        fm=seed["fm"], target_metric=seed["target_metric"],
        age_years=case.age_years, pma_weeks=case.pma_weeks,
        gestational_age_weeks=case.gestational_age_weeks,
        postnatal_age_weeks=case.postnatal_age_weeks,
        adult_dose_mg_per_day=seed.get("typical_adult_dose_mg_per_day"),
        renal_function_fraction=renal.renal_function_fraction if renal else 1.0,
        hepatic_function_fraction=1.0,  # drug-specific; no automatic hepatic reduction
        route=case.route,
        oral_bioavailability=seed.get("oral_bioavailability", 1.0),
        toxic_dose_mg_per_kg_per_day=seed.get("toxic_dose_mg_per_kg_per_day"),
        effective_dose_mg_per_kg_per_day=seed.get("effective_dose_mg_per_kg_per_day"),
    )
    kwargs.update(size_kwargs(case.model_dump()))
    interactions = assess_interactions(case.comedications, **kwargs)
    if interactions and interactions["pathway_modifiers"]:
        kwargs["pathway_modifiers"] = interactions["pathway_modifiers"]
    kwargs, interactions, critical = with_critical_illness(
        kwargs, interactions, case.comedications, ecmo=case.ecmo,
        therapeutic_hypothermia=case.therapeutic_hypothermia,
        serum_creatinine_mg_dl=case.serum_creatinine_mg_dl,
        renal=renal_to_dict(renal), dossier=seed)
    result = compute_pediatric_dose(**kwargs)
    out = result_to_dict(result)
    if case.size_descriptor is not None:
        out["body_size"] = body_size_payload(
            result.body_size, lambda: size_descriptor_comparison(**kwargs))
    out["renal_assessment"] = renal_to_dict(renal)
    if not out.get("blocked"):
        # Same seeded 90% parameter-uncertainty interval the agent attaches. Optional context:
        # a failure here must never discard the engine dose.
        try:
            out["parameter_uncertainty"] = interaction_uncertainty(
                dose_uncertainty_interval(n_draws=INTERACTIVE_DRAWS, **kwargs), interactions)
        except Exception:
            out["parameter_uncertainty"] = None
    if interactions is not None:
        out["interactions"] = interactions
    attach_critical_illness_report(out, critical)
    return out


# ---------------------------------------------------------------------------
# Web dosing calculator (issue #16): deterministic, no API key, never reads eval_data/.
# The clinician supplies the adult PK, each value with a source; results are ungraded.
# ---------------------------------------------------------------------------
class Sourced(BaseModel):
    value: float = Field(..., gt=0)
    # Checked in the handler, not here, so a missing or malformed source is a 400 naming
    # the field (a pydantic failure would be a 422).
    source: str = ""


class CalculatorPK(BaseModel):
    drug: str = Field(..., min_length=1, description="Drug name (label; picks drug-specific curves)")
    target_metric: Literal["css", "auc", "cmax", "time_mic"]
    route: Literal["iv", "oral"] = "iv"
    cl_adult_l_h: Sourced
    vd_adult_l: Sourced
    adult_dose_mg_per_day: Sourced
    fm: dict[str, Sourced] = Field(..., min_length=1,
                                   description="Maturation pathway key -> fraction of clearance")
    oral_bioavailability: Sourced | None = None
    toxic_dose_mg_per_kg_per_day: Sourced | None = None
    effective_dose_mg_per_kg_per_day: Sourced | None = None


class CalculatorChild(BaseModel):
    age_years: float = Field(..., ge=0)
    weight_kg: float = Field(..., gt=0)
    pma_weeks: float | None = None
    gestational_age_weeks: float | None = None
    postnatal_age_weeks: float | None = None
    height_cm: float | None = Field(default=None, gt=0)
    sex: Literal["female", "male"] | None = None
    size_descriptor: Literal["tbw", "ibw", "lbw", "adjbw"] | None = None
    # Kidney function and critical illness (issue #17), read as /pk reads them; defaults change
    # nothing. One child's dose only: the age sweep has no child, so it takes none of these.
    serum_creatinine_mg_dl: float | None = Field(default=None, gt=0)
    measured_crcl_ml_min_1_73m2: float | None = Field(default=None, gt=0)
    ecmo: bool = False
    therapeutic_hypothermia: bool = False


class CalculatorDoseRequest(BaseModel):
    pk: CalculatorPK
    child: CalculatorChild
    comedications: list[str] | None = None


def _enforce_sources(pk: CalculatorPK) -> dict:
    data = pk.model_dump()
    bad = unsourced_fields(data)
    if bad:
        raise HTTPException(400, (
            f"Source missing or not a PMID, DOI or DailyMed set ID for: {', '.join(bad)}. "
            "Every PK value needs its source (cite-or-abstain)."))
    return data


@app.post("/calculator/dose")
def calculator_dose_endpoint(req: CalculatorDoseRequest):
    """One child: engine dose + 90% parameter-uncertainty band + flags. Ungraded."""
    pk = _enforce_sources(req.pk)
    try:
        return calculator_dose(pk, req.child.model_dump(), req.comedications)
    except ValueError as e:  # unusable ages, unknown pathway: the request's fault
        raise HTTPException(400, str(e))


class CalculatorSweepRequest(BaseModel):
    pk: CalculatorPK
    comedications: list[str] | None = None


@app.post("/calculator/sweep")
def calculator_sweep_endpoint(req: CalculatorSweepRequest):
    """Dose per kg from a 24-wk preterm newborn to 18 y (median weight-for-age), with the
    90% band and the weight-linear line. Same inputs as /calculator/dose minus the child."""
    pk = _enforce_sources(req.pk)
    try:
        return calculator_sweep(pk, req.comedications)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------------------
# Bayesian dose refinement from measured levels (issue #18): deterministic, no API key.
# The prior is PaedScale's prediction for this child (the result card or the calculator sends
# it with its basis); between-child variability comes from cited popPK models (engine/tdm.py).
# Times are hours from the first dose; concentrations mg/L. Decision support: pharmacist review.
# ---------------------------------------------------------------------------
class TdmDose(BaseModel):
    time_h: float
    dose_mg: float
    infusion_h: float


class TdmLevel(BaseModel):
    time_h: float
    conc_mg_l: float


class TdmPrior(BaseModel):
    cl_l_h: float
    vd_l: float
    basis: str = Field("", max_length=300)


class TdmRequest(BaseModel):
    drug: str = Field(..., min_length=1, max_length=80)
    weight_kg: float
    age_years: float | None = None
    pma_weeks: float | None = None
    gestational_age_weeks: float | None = None
    postnatal_age_weeks: float | None = None
    prior: TdmPrior
    doses: list[TdmDose]
    levels: list[TdmLevel] = []
    target_id: str | None = None
    interval_h: float | None = None
    aim: float | None = None
    toxic_dose_mg_per_kg_per_day: float | None = None
    effective_dose_mg_per_kg_per_day: float | None = None
    adult_dose_mg_per_day: float | None = None


@app.post("/tdm")
def tdm(req: TdmRequest):
    """Individual CL/V from measured levels, the current regimen's exposure and a refined
    regimen with its probability of target attainment. Impossible entries are a 400 listing
    every reason; a drug or age without cited variability is refused in the body."""
    case = req.model_dump(exclude={"prior", "doses", "levels", "target_id", "interval_h", "aim"})
    refusal = age_refusal(resolve_case_ages(case))
    if refusal:
        raise HTTPException(400, refusal)
    try:
        return refine_dose(case=case, prior_cl_l_h=req.prior.cl_l_h, prior_vd_l=req.prior.vd_l,
                           prior_basis=req.prior.basis,
                           doses=[d.model_dump() for d in req.doses],
                           levels=[lv.model_dump() for lv in req.levels],
                           target_id=req.target_id, interval_h=req.interval_h, aim=req.aim)
    except TDMInputError as e:
        raise HTTPException(400, " ".join(e.reasons))
    except ValueError as e:  # a caller interval or aim outside the cited window
        raise HTTPException(400, str(e))
