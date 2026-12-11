# Evaluation evidence · December 10, 2026

Run `python evals/results/2026-12-10/verify.py` from the repository root to recompute the headline figures offline. It reads the published tables and makes no model calls.

## Controlled development tests

[Study summary](study-summary.json) records the prompt version, evaluation dimensions, model usage and batch totals. [Reliability](reliability.json) and [decisions](decisions.json) retain one row per attempt. Check names identify unmet criteria. The [benchmark cases](../../benchmark/cases.json) and [decision cases](../../development/decision_cases.json) define the scenarios. Only the evaluated case IDs appear in the results.

The 48 reliability cases passed 138 of 144 attempts. Three failures involved incomplete attribution, one omitted a question about which constraint could change, and two withheld simulated listings with test domains. The 10 additional decisions passed all 30 attempts. Each case was repeated three times. Automated checks and a model grader evaluated these development scenarios. Repeat attempts are correlated.

## Online checks

[Public runs](public-runs.json) separates three synthetic profiles from three additional Long Island City searches. Each profile sent eight messages and reopened a project. Search turns took 80.58–104.12 seconds, compared with a median of 9.26 seconds for other turns. The [listing audit](listing-audit.json) covers the six leads from the three profiles only. Static and rendered pages supplied direct evidence. Provider-only leads lacked independent page confirmation. A null field means unconfirmed. All six leads still had missing information.

## Costs

[Cost stages](cost-stages.json) covers 48 shared cases with three repeats each. The November 28 afternoon and December 10 batches cost about $6.82 and $1.77 for advisor inference. Execution conditions and some grading rules changed. The December batch used Sol for all 277 advisor calls, with 95.9% of input tokens cached. The batch difference cannot isolate routing savings.

[Mixed model costs](mixed-model-costs.json) covers three separate local three-turn searches using live providers on December 7. The comparison holds token counts, cache hits and fixed search fees constant. Pricing all three sessions at Sol rates gives a mean of $0.16633 against $0.11375 for observed routing. This estimates a pricing difference for the same usage. An actual Sol-only agent could take different actions.

All costs are in USD. The controlled advisor totals exclude grading costs. Token usage and API prices do not measure electricity consumption.

## Guide to the report references

| Study materials cited in the report | Public counterpart |
| --- | --- |
| [6] Study summary, Reliability and Cost stages | [Summary](study-summary.json), [attempts](reliability.json) and [costs](cost-stages.json) |
| [7] Decision criteria, dialogues and Decisions | [Synthetic scenarios and criteria](../../development/decision_cases.json) and [outcomes](decisions.json) |
| [8] Public runs, dialogues and Listing audit | [Profile outcomes](public-runs.json) and [verification categories](listing-audit.json) |
| [11–12] Pricing and Mixed model costs | [Dated rates](../../../data/pricing/) and [session costs](mixed-model-costs.json) |

The public tables use lowercase filenames and omit raw conversations, personal identifiers and publisher text. The study version refers to the original evaluation, separate from this source snapshot's Git history.
