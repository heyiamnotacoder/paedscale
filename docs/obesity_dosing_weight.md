# Obesity: choosing the dosing weight (issue #14)

PaedScale scales clearance by WT^0.75 and volume by WT. WT is the child's **total body weight
(TBW) by default**, and nothing changes unless the clinician chooses another descriptor. The
choice is the clinician's: the agent cannot set it, and every result that uses it says so.

## Descriptors (`backend/engine/body_size.py`)

| Descriptor | Formula | Needs | Source |
|---|---|---|---|
| TBW | measured weight | — | — |
| IBW | CDC median BMI-for-age and sex × height² (BMI method) | height, sex, 2 to < 20 y | Phillips 2007 (PMID 17374798); compared in Callaghan & Walker 2015 (PMID 25289986); CDC 2000 LMS table (PMID 12043359) |
| LBW | 3.8 × eECV, eECV = 0.02154 × WT^0.6469 × HT(cm)^0.7236 | height, 2 to < 20 y | Peters 2011 (PMID 21498495); eECV from Bird 2003 (PMID 12843217) |
| AdjBW | IBW + 0.4 × (TBW − IBW) | height, sex, 2 to < 20 y | Kendrick 2010 (PMID 22477800) |

Obesity is BMI-for-age ≥ 95th percentile (CDC 2000 LMS; Barlow 2007, PMID 18055651). Without
height and sex the older rough weight-for-age flag stays as the fallback.

Descriptor guidance the agent may state (never apply): hydrophilic → IBW, lipophilic → TBW,
partly lipophilic → AdjBW for loading doses; LBW for maintenance (Matson 2017, PMID 28337087).

## Decisions

- **mg/kg is always per kg TBW**, so a per-kg figure never depends on the descriptor. The
  dosing weight drives CL and Vd only.
- **Refused, with a reason, never guessed:** a missing height (or sex for IBW/AdjBW); age under
  2 years (adult-derived obesity scalars are not applied to infants); age 20 or over (the CDC
  table ends); BMI outside 5–80 kg/m² (likely an entry error).
- **Above-TBW flag:** a descriptor larger than TBW (for example IBW in a thin, tall child)
  raises "ABOVE THE TOTAL-BODY-WEIGHT DOSE". Toxic and effective bounds still apply.
- **Same inputs, same output:** with no descriptor named, `/pk`, the agent and the benchmark
  return exactly what they did before (guard test against a captured `/pk` fixture; benchmark
  numbers re-run unchanged). A descriptor, a height or sex is new input and can add output.
- **Comparison:** when a descriptor is named, the result lists the engine dose on all four
  weights; a weight that cannot be computed stays in the list with its reason. The UI names
  the descriptor (TBW included) whenever the clinician gives sex, so the comparison shows on the
  default weight too; a height alone (as in a renal case) does not add it.
- **Expected values in the tests** are hand-calculated from the published equations; neither
  Peters 2011 nor Kendrick 2010 prints a worked example to copy.

## Future work

- **Normal fat mass (NFM)** with a drug-specific Ffat (Anderson & Holford 2017, PMID 29076211)
  is the principled size descriptor for obese children, but it needs a published Ffat for each
  drug. Not implemented: no drug-specific Ffat is retrieved or cited yet.
- WHO weight-for-length classification and any obesity scalar under 2 years.
- Automatic descriptor choice by drug class is out of scope by design.
