# Edge cases

Call `assess_edge_cases` after retrieve (and after compute if dose exists). Merge returned flags into `submit_recommendation.flags`.

| Trigger | Action |
|---------|--------|
| Prodrug / active moiety | Flag: parent CL ≠ effect; check metabolite maturation |
| Obesity (BMI-for-age ≥ 95th centile, or high wt for age) | Flag overestimation risk. The dosing weight (TBW / IBW / LBW / AdjBW) is the **clinician's choice from the case**; you cannot set it. In the rationale, say which descriptor the literature favours for this drug: hydrophilic → IBW, lipophilic → TBW, partly lipophilic → AdjBW for loading; LBW for maintenance (Matson 2017, PMID 28337087) |
| High PB (≥90%) + neonate/illness | Flag free-fraction ↑ |
| Renal/hepatic impairment or critical illness | Flag organ OF / PD assumptions |

Do not silently rewrite the engine dose without a flag.
