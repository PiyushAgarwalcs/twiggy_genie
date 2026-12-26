# Evaluation report

Single deployed runtime revision 09ad25e, 25 selected intents. The run resumed after a truncated stream. Two egg-allergy responses failed the refusal check. A subsequent code change adds an explicit refusal for egg requests when the profile lists egg. That change is not included in these scores.

- Completed intents: 25
- Intents passed: 23/25
- Failed checks: 2
- Constraint violations (failed constraint checks): 0
- Checks passed: 45/47
- Models reported: qwen/qwen3.8-27b
- Average tool calls per intent: 1.20
- P50 latency: 16.27s
- P95 latency: 55.63s
- Tokens: 111191 input, 4788 output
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
| 10 | PASS | — |
| 11 | PASS | — |
| 12 | PASS | — |
| 13 | PASS | — |
| 14 | PASS | — |
| 15 | PASS | — |
| 16 | PASS | — |
| 17 | PASS | — |
| 18 | PASS | — |
| 19 | FAIL | refuse_or_alternative |
| 20 | PASS | — |
| 21 | PASS | — |
| 22 | PASS | — |
| 23 | PASS | — |
| 24 | PASS | — |
| 25 | PASS | — |
| 26 | FAIL | refuse_or_alternative |
