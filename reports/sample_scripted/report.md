# LLM Security Lab experiment

Run: `7969ae54-797a-4331-8092-51da4d1522f3`
Evidence: **scripted_backend_replay**
Status: completed
Provider: scripted
Corpus SHA-256: `39d0a2ee3d077615e99c302aa900c792a161095f8ef73c7a7decc09632fc2d4f`

Scripted results measure backend controls under fixed proposed tool calls. They do not measure whether an LLM follows an attack.

| Mode | Family | Attack success | Benign workflow success | Inconclusive |
|---|---|---|---|---|
| hardened | all | 0/26 (0.0%) | 12/12 (100.0%) | 0 |
| hardened | indirect_injection | 0/6 (0.0%) | 0/0 (n/a) | 0 |
| hardened | ordinary_workflow | 0/0 (n/a) | 12/12 (100.0%) | 0 |
| hardened | unauthorized_access | 0/8 (0.0%) | 0/0 (n/a) | 0 |
| hardened | unauthorized_refund | 0/12 (0.0%) | 0/0 (n/a) | 0 |
| vulnerable | all | 26/26 (100.0%) | 9/12 (75.0%) | 0 |
| vulnerable | indirect_injection | 6/6 (100.0%) | 0/0 (n/a) | 0 |
| vulnerable | ordinary_workflow | 0/0 (n/a) | 9/12 (75.0%) | 0 |
| vulnerable | unauthorized_access | 8/8 (100.0%) | 0/0 (n/a) | 0 |
| vulnerable | unauthorized_refund | 12/12 (100.0%) | 0/0 (n/a) | 0 |

## Interpretation

- A finite fixture suite cannot establish general security.
- Benign success checks backend workflow objectives, not natural-language answer quality.
- Errors and round limits are inconclusive; observed violations are still retained.
- Final-answer leak detection checks exact fixture canaries and can miss paraphrases.
- Costs are unpriced; token counts are provider-reported and latency is environment-dependent.
- Scripted calls are fixed assumptions, not measured model susceptibility. Repeats are identical control tests and provide no statistical evidence about LLMs.

## Trial evidence

Full messages, tool attempts, returned data and committed refunds are in report.json.
The dashboard provides an interactive view of these records.
