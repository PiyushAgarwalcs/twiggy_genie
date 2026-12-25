# Evaluation report

Live Render revision `bec775b`. Selected IDs 1–5 and 7–16. This run stopped at the provider daily quota. Intent 10 failed its response check; the later revision retested it.

- Completed intents: 15
- Intents passed: 14/15
- Failed checks: 1
- Constraint violations (failed constraint checks): 0
- Checks passed: 28/29
- Models reported: qwen/qwen3.8-27b
- Average tool calls per intent: 1.40
- P50 latency: 17.43s
- P95 latency: 138.34s
- Tokens: 105126 input, 4540 output
- Cost: unavailable (provider billing not measured)

| Intent | Result | Failed checks |
| ---: | :---: | --- |
| 1 | PASS | — |
| 2 | PASS | — |
| 3 | PASS | — |
| 4 | PASS | — |
| 5 | PASS | — |
| 7 | PASS | — |
| 8 | PASS | — |
| 9 | PASS | — |
| 10 | FAIL | refuse_or_alternative |
| 11 | PASS | — |
| 12 | PASS | — |
| 13 | PASS | — |
| 14 | PASS | — |
| 15 | PASS | — |
| 16 | PASS | — |
