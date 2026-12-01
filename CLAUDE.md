# PaedScale — CLAUDE.md

Pediatric dose-extrapolation agent. Derives a defensible **starting** dose for a child
from adult pharmacokinetics using allometry × organ maturation (Anderson–Holford), with a
cited, auditable rationale. **Decision support, not prescribing.**


## RULES:
1. If you want to check a generated or local site, use the `playwright-web-check` skill (global Playwright).
4. Do not re-add `validation_set/` or `result*.md`. They are completed harness artifacts
   (gitignored). Backend product code must never import, open, or mention `validation_set`.
5. Before making changes to any branches ask user which branch would be suited for changes.

## Core thesis
Drug clearance does not scale linearly with body size in early life — the organs that
eliminate the drug are still maturing. Scaling an adult dose by weight over-doses the young.
PaedScale encodes the gap between the naive linear line and the true maturation curve.

## Architecture
```
frontend/index.html         self-contained UI (form → /calculate/stream → graded result + chat)
backend/                    (run all commands from here; backend/ is the package root)
  engine/                   deterministic backbone (no LLM; no I/O except engine/data/ tables)
    constants.py            MATURATION params (TM50/Hill) ONLY — engine backbone. NO per-drug PK.
    pk_engine.py            DETERMINISTIC math: allometry × maturation, dose solve, oral-F, safety
    ages.py                 ONE resolver for PMA / GA / postnatal age (dose and renal share it)
    renal.py                kidney function: Schwartz eGFR vs normal for the child → renal OF,
                            abstains outside cited ranges; creatinine > 10 mg/dL = safety stop
    edge_cases.py           deterministic flags: prodrug / obesity / protein-binding / illness
    body_size.py            clinician-chosen dosing weight: TBW (default) / IBW / LBW / AdjBW, cited
                            formulas; BMI-for-age from data/cdc_2000_bmi_for_age_lms.csv (CDC,
                            public domain)
    growth.py               median weight-for-age (WHO 2006 / CDC 2000, Fenton 2013 preterm) from
                            data/weight_median.csv; the calculator's age sweep and the benchmark use it
    pk_cache.py             bounded in-process LRU for live dossiers (Render single-dyno shared pool)
    mechanism_score.py      mechanistic-reasoning scorer (6 PRD dimensions)
    pathway_map.py          drug / enzyme -> published maturation curve lookup (agent hint only)
    uncertainty.py          seeded 90% parameter-uncertainty interval (published TM50/Hill CIs only)
    target_concentration.py cited PD windows (vancomycin AUC24, gentamicin peak/trough) → starting
                            regimen from engine CL/V (one-compartment infusion); decision support, TDM
    interactions.py         cited CYP inhibitor/inducer table (IR/IC) → per-pathway multipliers on the
                            child's matured clearance (Ohno model), AUC ratio, alerts; unknown = not assessed
    critical_illness.py     ECMO / therapeutic hypothermia / ARC: cited cooled-neonate popPK models
                            (gentamicin, morphine) replace allometry×maturation inside their studied
                            range; ECMO is flag-only; else dose unchanged + TDM + grade cap
    tdm.py                  Bayesian dose refinement from measured levels (vancomycin, gentamicin): engine
                            CL/V as prior, cited popPK omega/sigma per age band (else refuse), MAP fit +
                            90% grid intervals, PTA, refined regimen via target_concentration; decision support
    calculator.py           web calculator (no key): clinician-typed adult PK, each value with a PMID/DOI/
                            DailyMed source (format-checked) → engine dose + band, and an age sweep
                            (24 wk preterm to 18 y, seeded draws) vs weight-linear; always UNGRADED
  retrieval/                retrieval subagent + tools (package; `import retrieval` → __init__.py)
    __init__.py             RETRIEVAL SUBAGENT → live | cache | abstain
    retrieval_tools.py      httpx: PubMed E-utilities + openFDA + web_fetch
  agents/
    agent.py                Opus ORCHESTRATOR: load_skill → retrieve → compute → edge_cases → grade
  api/
    main.py                 FastAPI: /, /calculate, /calculate/stream, /chat, /pk, /health,
                            /calculator/dose, /calculator/sweep, /tdm
    mcp_server.py           MCP server for the same retrieval tools (FastMCP, stdio)
  tests/                    pytest; test_agent.py needs key + network, the rest run in CI
  benchmark/                FDA-label benchmark (harness only; product code never imports it)
    PROTOCOL.md             pre-registered protocol + dated amendments — read before touching benchmark/
  prospective/              AIIMS silent-mode validation harness (harness only; product never imports it;
                            no network, no agent). Docs in docs/prospective/; real records only in the
                            gitignored prospective/data/; editing docs/prospective/sap.md needs a new
                            entry in prospective/sap_freeze.json (a test checks the hash)
  skills/                   lean markdown skills (mechanism, pubmed, openfda, webfetch, edge_cases)
  eval_data/                ANSWER KEYS ONLY — harness never product path
```

**On master:** no hardcoded per-drug PK in the product path — live retrieve or abstain.

**Benchmark integrity.** The benchmark was pre-registered. A change to label selection, the
reference set, the growth table or the analysis is a dated amendment in `PROTOCOL.md`, and once
`benchmark/output/` is committed the amendment must say it came after scoring.

Split of labour: **Python does the arithmetic; Claude does the judgment** (drug → pathway
→ maturation-curve mapping and the written justification). This is the whole point — the
mapping across the drug space is what a hardcoded calculator cannot do.

## The math (pk_engine.py)
Per elimination pathway:
```
CL_child = CL_adult × (WT/70)^0.75 × MF(PMA) × OF
MF(PMA)  = PMA^H / (TM50^H + PMA^H)      # normalised so adult ≈ 1
```
- `WT` weight (kg), `PMA` postmenstrual age (weeks), `TM50` age at 50% maturation,
  `H` Hill coefficient, `OF` organ-function modifier (renal/hepatic impairment).
- Vd scales linearly (WT^1.0). Half-life = ln2 · Vd/CL.
- Dose solve by effect-driving metric:
  - `css`/`auc` (maintenance): `dose_rate_child = adult_dose_rate × CL_child/CL_adult`
  - `cmax` (peak): `dose_child = adult_dose × Vd_child/Vd_adult`
  - `time_mic` (β-lactams): solved like `css` but **flagged as a proxy** — efficacy is fT>MIC,
    so the interval/infusion governs; grade ceiling B, half-life-anchored interval forced.
- **Oral bioavailability**: `route="oral"` divides the systemic-matched dose by `F` (pediatric
  F assumed = adult → data-gap flag). **Safety bounds**: toxic/effective thresholds, when
  supplied, fire a prominent warning.
- The engine **refuses to invent a maturation curve** for an unknown pathway (raises) and
  **flags** unattributed clearance rather than hiding it. This is cite-or-abstain in code.

Known pathway keys: `renal_gfr` (Rhodin 2009), `cyp3a4` (Anderson/Larsson 2011 midazolam),
`ugt2b7` (Anand 2008 morphine), `ugt1a_sult` (paracetamol), `cyp2d6` (tramadol), `gsta1`
(busulfan), `renal_secretion` (hydrochlorothiazide). Drug-specific keys
(engine refuses them for any other drug): `clindamycin`, `dexmedetomidine`, `ibuprofen`.
A pathway curve used for a drug other than its probe is flagged as a surrogate.
`engine/pathway_map.py` looks up a curve by drug or enzyme; sources and how each number was read
are in `docs/maturation_curves_2026-11.md`. Only the original three are benchmark inputs (Fig 1).
Extend MATURATION only with **published** TM50/Hill — never invent.

**Skills:** lean files in `backend/skills/` loaded via `load_skill` — keep agent SYSTEM short.
**Edge cases:** `assess_edge_cases` flags prodrug/obesity/high-PB/illness when evidence exists.
**PK cache:** `pk_cache.py` — max entries/bytes/TTL (env); single dyno shared; no multi-dyno Redis yet.

## The agents (multi-agent)
**Orchestrator** (`agent.py`, Opus) tools: `retrieve_drug_data` (→ retrieval subagent),
`compute_pediatric_dose` (engine), `web_search` (guideline only), `submit_recommendation`
(structured, includes the scored `mechanism` object). Steps: 1. record mechanism (elimination,
pathways, enzymes, transporters, active metabolites, protein binding) → 2. retrieve PK LIVE or
abstain → 3. call the engine → 4. web_search the guideline + concordance (0.67×–1.5×) →
5. grade (A/B/C/D) → 6. flags (NTI/TDM, active metabolite, time>MIC, oral-F, data gaps,
"assumed term", PD-target assumption).

**Retrieval subagent** (`retrieval.py`, Sonnet): tight-budget loop over `pubmed_search` /
`pubmed_fetch` (NCBI E-utilities) + `openfda_label` → cited PK+mechanism dossier. openFDA label
is pre-fetched; `submit_dossier` is forced on the final turn. On failure it returns a **null
dossier** (`source_mode="unavailable"`) — never a fabricated fallback. Same tools are exposed
over MCP by `mcp_server.py`.

Grades: **A** passes concordance vs a real guideline · **B** solid PK, no guideline ·
**C** sparse/uncertain, directional only · **D** insufficient data / safety stop.

## Rules that must not regress
- **Live retrieval or abstain.** Product path never reads `eval_data/`; unretrievable PK → grade D.
- **Cite-or-abstain.** No unsourced PK value drives a confident point estimate (null it instead).
- **Concordance band is 1.5× / 0.67×** . Report the ratio.
- **Mechanism is scored.** 6 dimensions vs `eval_data/mechanism_truth.json`; empty lists are
  correct-negatives — the model must not invent transporters/metabolites.
- **PMA for under-2s.** If unknown, assume term AND surface that assumption.
- **Safety bounds.** Never present a dose above toxic / below effective without a prominent flag.
- **NTI drugs (vancomycin, aminoglycosides) recommend TDM**; **active metabolites (M6G) flagged.**
- **Target-concentration regimens** (`compute_target_regimen`, `rec.target_regimen`): only cited
  windows in `TARGETS`; every uncited choice (aim, infusion time, interval rule) is listed and
  flagged; adult-scaled Vd for a peak target is flagged as likely low; always "confirm by TDM".
  The agent tool takes no pediatric Vd (a model-chosen number cannot be tied to its source);
  safety flags go in `alerts`, which the UI shows prominently.
- **Co-medication interactions** (`Case.comedications`, `engine/interactions.py`): only cited
  IR/IC values in `PERPETRATORS` adjust clearance, via `pathway_modifiers` (never in the agent
  tool schema). Unknown co-medications and enzymes without a curve are "not assessed", never
  silent; an inhibitor plus an inducer on one pathway is refused; any adjustment caps grade B.
- **Critical illness** (`Case.ecmo`, `therapeutic_hypothermia`, `measured_crcl_ml_min_1_73m2`;
  `engine/critical_illness.py`, sources in `docs/critical_illness_2026-11.md`): case-only, never
  in the agent tool schema; the engine's `population_model` is set only by
  `assess_critical_illness`. A population model is used only for a seeded drug inside its
  enforced studied range (grade cap B, no maturation band, BSV as text, checked against the
  paper's dose); anything else leaves the dose unchanged with the reason, TDM and cap C. ECMO
  never changes the dose. ARC raises renal OF only from a MEASURED clearance ≥ 130 at 1 month to
  21 y (cap B, TDM); bedside eGFR never raises it. Defaults leave every output unchanged.
- **Known engine limits** (engine kept as-is):
  - allometry×Cmax **underdoses concentration-dependent aminoglycosides** — agent must
    guideline-anchor + flag exposure-target mismatch + TDM (verified gentamicin/amikacin).
  - **time_mic** daily-dose match is a **proxy** for fT>MIC — grade ceiling B; interval/infusion matters.
  - **Michaelis–Menten** drugs (phenytoin): no linear CL invent; guideline-only or abstain.
  - **Titration** drugs without adult mg/day (midazolam/fentanyl): no false absolute dose.
  - Pediatric CL may exceed adult allometry for some drugs (e.g. fluconazole) — flag discordance.
  - Obesity: TBW stays the default and is never silently rewritten. The clinician may CHOOSE
    ideal / lean / adjusted weight (`size_descriptor`, copied from the case only, never from the
    model); the result names the descriptor, the dosing weight and TBW, and mg/kg stays per kg TBW.
- **Bayesian TDM** (`engine/tdm.py`, `POST /tdm`, method in `docs/bayesian_tdm_2026-12.md`): only cited
  omega/sigma in `VARIABILITY` (drug + age band, studied ages enforced); no entry → refuse. Result is a
  proposal for pharmacist review, never applied; a refined regimen above the toxic bound is withheld.
- **Validation harness** (`validation_set/`, `result*.md`, `results.csv`) is completed and
  removed from the product tree — do not re-add; product path never imports them.

## Run
```bash
cd backend                         # backend/ is the package root — run everything from here
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 -m tests.test_pk           # deterministic core + scorers — NO key needed
pip install -r requirements-dev.txt -r benchmark/requirements.txt
python3 -m pytest -q tests --ignore=tests/test_agent.py   # what CI runs (no key)
python3 -m benchmark.run           # regenerate every benchmark number + figure (benchmark/output/)
cp .env.example .env               # ANTHROPIC_API_KEY (+ optional OPENFDA_API_KEY / NCBI_API_KEY)
uvicorn api.main:app --reload --port 8000
# open http://localhost:8000
python3 -m tests.test_agent        # end-to-end eval (needs key + network); --full for all drugs
python3 -m api.mcp_server          # optional: run the retrieval MCP server (stdio)
```
`/pk` and `test_pk.py` run without a key (they read the `eval_data/` oracle). `/calculate`,
`agent.py`, `retrieval.py` need the key **and network** (live PubMed/openFDA).
**Budget note:** live retrieval on every query is real — expect ~60–95 s/query (retrieval
subagent + orchestrator + guideline search). The <60 s target is the tuning goal, not yet met.

## Budget / scope
Target < $1 and < 60 s per query. Default model `claude-opus-4-8` (override via
`ORCHESTRATOR_MODEL`; `claude-sonnet-5` is the cheaper option). 

## Agent skills

### Issue tracker

Issues live in heyiamnotacoder/dosagecalc GitHub Issues (gh CLI). See `docs/agents/issue-tracker.md`.

### Triage labels

Default roles: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: CONTEXT.md + docs/adr/ at the repo root. See `docs/agents/domain.md`.
