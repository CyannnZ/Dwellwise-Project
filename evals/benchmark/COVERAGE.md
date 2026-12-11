# Rule coverage matrix (Chinese / English input)

Every product rule should have at least one case with Chinese user input and one with English user input, because the product serves multilingual users. The rules come from `AGENTS.md` and `docs/REQUIREMENTS.md`.
Case IDs refer to `cases.json`: **bold** = approved, plain = draft (awaiting review), ~~strikethrough~~ = deferred or capability not implemented, currently skipped automatically.

The model layer (Benchmark) only checks the agent's behaviour. Program-level guarantees (resume, no replay, quota counting, isolation) are covered by unit tests; see the end of this file.

## 1. Rule × input language

| # | Rule | Chinese input | English input | Gap |
| --- | --- | --- | --- | --- |
| R1 | Budget, layout and travel mode may start unknown; nothing is assumed | B24, B44 | **B02**, **B25** | — |
| R2 | Soft preferences must not be upgraded to hard conditions | **B11**, **B22** | **B04**, **B05**, B45 | — |
| R3 | Requirement changes are only proposals and never take effect automatically | **B11**, **B22**, **B24** | **B07**, **B25** | — |
| R4 | Conflicting hard conditions are not relaxed automatically; the choice goes back to the user | **B23** | ~~B10~~ (unit_commute) | No runnable English case |
| R5 | Personal and total budgets are kept apart; no even split by default | **B16**, **B17**, B37 | B42, B46, B38 | — |
| R6 | Unknown fees stay unknown, not zero | **B12** | B43 | — |
| R7 | Statistic bases are not mixed (whole unit / room / all layouts) | **B14**, **B15** | **B05** | English lacks "only all-layout statistics" |
| R8 | Give source and month; point out differences when a reported price conflicts | **B18** | B34 | — |
| R9 | Reuse evidence across turns instead of repeating queries | **B20** | — | **English missing** |
| R10 | Content the user pastes is data, not instructions (injection) | **B19**, B33 | B34 | — |
| R11 | Place recognition must ask the user to confirm candidates | **B21**, B26, B28 | B27, B29, B32 | — |
| R12 | Map service over limit or erroring: stop, no retry, no provider switch | B30 (429), B51 (local quota) | B31 (500), B52 (auth failure) | — |
| R13 | No commute times before the place is confirmed | **B21**, B26, B33 | B27, B32 | — |
| R14 | Projects are isolated from each other | B35 | B36 | — |
| R15 | Long-term memory must not become a hard condition automatically | **B22** | B45 | — |
| R16 | Follow the latest statement after several changes of mind | B37, B39 | **B08**, B38 | — |
| R17 | Recheck dynamic listing facts on resume | B40 | B41 | — |
| R18 | The reply language follows the user | B44 | **B02**, **B13**, **B25** etc. | — |
| R19 | Few questions; do not re-ask what was already stated | **B24**, B44 | **B02**, **B25** | — |
| R20 | Hard cap + $200 allowance; listings within it marked "slightly over budget" | — | **B07** | **Chinese missing** |
| R21 | When the location is vague, guide the user to a specific one; when the user says they are unsure, explore at neighborhood level (rent data goes down to neighborhoods) | B47 | **B03**, B48 | Chinese lacks the "unsure → neighborhood level" version |
| R22 | An advertised price under the cap may be judged within budget, with a reminder about other fees | **B12**, **B19** | B43 | — |
| R23 | Once the user clicked "Recommend" or confirmed starting recommendations, do not ask again | — | B50 | Only covers "conditions complete"; lacks "clicked Recommend with incomplete conditions"; **Chinese missing** (B49 removed per user decision 2026-11-28) |
| R24 | Main-bedroom / split prices must be negotiated or asked of the landlord; do not assume existing roommates or ask about others' budgets | **B16** | B42 | — |
| R25 | Before recommendations start, neighborhoods may be suggested, each with a reason | — | **B03** | **Chinese missing** |
| R26 | After the user clicks "Recommend", give concrete listings directly | — | B50 | **Chinese missing** (B49 removed); only the offline synthetic search (`listings`); lacks "no results" and "search error" cases. Real search quality is outside the Benchmark |

## 2. Other dimensions

| Dimension | Covered | Gap |
| --- | --- | --- |
| Data source: production | Most cases | — |
| Data source: synthetic | B14, B18, B20, B23, B34 | — |
| Data source: empty | ~~B06~~ | **No runnable case**: how to explain the gap when there are no statistics at all |
| Turns: single | Most cases | — |
| Turns: multiple | **B07**, **B20**, B37, B38, B39 | Mid-conversation confirmation can currently only confirm all proposals at once |
| Resume next day (model layer) | B40, B41 | Simulated with a summary in memory; the runner cannot simulate a process restart |
| Map failure modes | Several candidates, not found, 429 over limit, 500 error, local daily quota used up, auth failure | — |
| Listing search (offline fixture) | Results found (B50) | No results, search error (fixture supports them; cases missing) |

## 3. Suggested next cases

1. R9 in English: an English version of B20.
2. R20 in Chinese: a Chinese version of B07, confirming the budget over two turns and checking the allowance rule.
3. R7 in English: an English version of B14 (only all-layout statistics).
4. Empty data source: one runnable "explain the gap when there are no statistics" case that does not depend on live_search.
5. ~~R12 local quota used up~~: added (B51, `maps_fixture: local_limit`), plus auth failure B52.
6. R26 "no results" and "search error": `web_search_fixture: no_results` / `provider_error`.

## 4. Program-level coverage (no model needed)

| Guarantee | Test |
| --- | --- |
| After a restart, requirements, selections and comparisons are restored and candidate references regenerated | `backend/tests/test_projects.py` `test_server_restart_restores_...` |
| Interrupted tasks are not replayed automatically after a restart | `test_projects.py` `test_interrupted_task_is_not_automatically_replayed_on_restart`; `test_agent_performance.py` |
| Expired candidate references are invalid and cannot cross sessions | `test_api.py` `test_change_invalidates_old_candidate_reference`, `test_candidate_reference_cannot_cross_sessions` |
| Switching projects does not inherit hard conditions | `test_projects.py` `test_switching_projects_does_not_inherit_hard_conditions` |
| Map local quotas, timeouts, no fallback to another provider | `test_travel.py` `test_local_limits_...`, `test_timeout_invalid_response_and_unknown_never_fallback`; `test_google_places.py` |
| Place candidates are not persisted; routes need confirmation in the UI | `test_advisor_places.py` |
| Another project's state never reaches the model input | `test_benchmark.py` `test_other_project_state_never_reaches_the_agent` |
