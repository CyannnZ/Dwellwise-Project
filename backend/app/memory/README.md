# Memory layers

Dwellwise strictly separates "information needed for this turn" from "information to remember later". Each of the three layers has its own writer, scope, lifetime and expiry conditions, and no layer is ever promoted automatically to the next.

| Layer | Contents | Written by | Scope | Lifetime / expiry |
| --- | --- | --- | --- | --- |
| 1. Task context | Segments of the user's words this turn, this turn's tool results, draft proposals, repair hints, budget counters | Assembled by the host within one run | One Task / Run | Discarded when the run ends; only the delivered result snapshot is kept with the Task |
| 2. Project working memory | Confirmed requirements contract, pending clarifications (`request_notes`), recent conversation, **ledger of verified public market evidence** | Written automatically by the host | One Project | Requirements by version; evidence by main database version, 30-day limit, at most 12 entries |
| 3. Long-term memory | Conversation language, answer style, explicit stable preferences, this project's decision reasons, discussion summaries | Saved by the user, or saved automatically by rule from **the user's own words** | Automatic saves stay in this project; cross-project only when the user says so | Until the user deletes it or it expires (automatic saves: 180 days); never inferred from behaviour |

## Layer 1: task context

- Assembled by `context/builder.py` and `agent/loop.py` within one run; its contents are data, not instructions.
- Includes `source_segments`, this turn's tool results, the `pending_changes` draft, host validation and repair hints, and the execution budget.
- Never enters memory after the run. The Task only stores the delivered snapshot (answer, evidence, proposals) for refresh and audit; it is not replayed as context in the next turn.

## Layer 2: project working memory

Maintained automatically by the host so the next turn in the same project can "carry on", but it is **not a user preference**.

| Entry | Source | When it expires |
| --- | --- | --- |
| Requirements contract (`document`) | Changes the user confirmed | Authoritative source, managed by version number |
| Pending clarifications (`request_notes`) | Model understanding + host binding to source segments | Latest 100 kept, at most 16 enter the context |
| Recent conversation (`messages`) | Conversation | At most 10 enter the context; replies over 600 characters are truncated rather than dropped |
| **Evidence ledger (`evidence_ledger`)** | Successful public market queries in this project | Dropped when the main database file changes, after 30 days, or beyond 12 entries |

### Evidence ledger rules (`memory/working.py`)

1. **Only public, read-only evidence unrelated to requirements**: `query_market_comparison`, `get_market_evidence`, `get_market_evidence_batch`, `compare_living_options`.
2. **Not included**: historical sample queries and pages (bound to session results and requirement versions), rule-based recommendations, comparisons, place candidates (expire after 30 minutes and contain addresses), requirement proposals.
3. **Rechecked before every reuse**: the main database file fingerprint (size + modification time) is recorded when written; a different fingerprint invalidates the entry, so old data can never pass as new.
4. **How it is reused**: valid entries go into the next turn's context as `prior_evidence` and are pre-registered in this turn's evidence table. The model can cite their `result_ref` directly without querying again; if the same query is called again the host returns "reused" instead of re-querying.
5. **Bounded**: each entry is at most 24,000 characters and the total entering the context is at most 36,000 characters, newest first.
6. The ledger is stored in private project state, never in Trace or the public main database, and is exported with the project.

## Layer 3: long-term memory

There are two write paths; the rules live in `memory/rules.py`:

1. **Saved by the user** (`source=explicit_user`): saying "remember …" in the chat and then choosing "this project only / all projects", or adding one manually in the memory list. The host picks the category from the wording (language, answer style, decision reason; anything else is a stable preference).
2. **Saved automatically** (`source=user_statement`, `memory/auto.py`): the model proposes in `memory_notes`, and the host checks each item before writing:
   - Only from **the user's own words this turn**, bound to this turn's `source_ref`; never from clicks, photos, dwell time, tool results, listings or model guesses.
   - Only `language`, `communication_preference`, `stable_preference` and `decision`; discussion summaries are saved only when the user asks.
   - Written to **this project** only; cross-project requires the user to say so.
   - At most 3 per turn and 30 automatic memories per project; duplicates of existing memories are skipped; they expire after 180 days.
   - After saving, the reply shows "Noted: … · Undo"; it can later be edited or deleted under "Memory" on the right.
   - A failed or rejected automatic save does not affect the reply.

Every write path (including edits) rejects sensitive information: street addresses, phone numbers, emails, ID numbers, bank cards, account passwords and income. Transit lines such as "Line 7" / "Bus 7", dates and prices are not misclassified.

Under "Memory" at the bottom of the "Requirements" panel on the right, the user can see, edit and delete every memory for this project and across projects.

| Category | What it can hold | Scope |
| --- | --- | --- |
| `language` | "Answer in English from now on" | Project or cross-project |
| `communication_preference` | "Keep answers short, conclusion first" | Project or cross-project |
| `stable_preference` | A preference the user states explicitly and wants kept, e.g. "I have a cat" | Project or cross-project |
| `decision` | A decision reason in this project, e.g. "Dropped LIC because the commute has too many transfers" | Project only |
| `discussion_summary` | A discussion summary the user asked to save | Project only |

**Never written to long-term memory**:

- Preferences inferred from clicks, dwell time, photos or browsing history.
- Tool results, market figures and listing facts (they go stale; they belong to layer 2 or must be queried again).
- Addresses, IDs, income, account numbers and other sensitive information.
- "User preferences" summarised by the model itself, unless the user has seen and explicitly confirmed saving them.

**Long-term memory cannot override the requirements contract**: stable preferences are only conversation background; to become a filter they must go through "proposal → user confirmation" into the requirements contract. Cross-project memories are visible across projects only when the user explicitly sets the scope to "all my projects".

## Context size per turn

Every model call resends everything gathered so far in the turn: fixed instructions of about 37,000 characters (task rules about 20,000), tool definitions of 2,000–8,000, project context up to 16,000, the market data cache up to 36,000, and then up to 32,000 more for each tool result.

- Over 120,000 characters: the host stops calling tools and finishes the answer with the results it has (no error).
- Over 160,000 characters: the turn fails and its progress is saved, with no automatic retry.
- No model-written summary compression for now: the current limits are enough, and summaries lose sources and numbers. If real Traces show the wrap-up triggering often, the first step is to make the market data cache keep only numeric rows.

## Resuming across days

A project keeps its confirmed address and search progress. A normal search reuses the address; the temporary map location is refreshed only when coordinates are needed. If it matches a previously confirmed place it carries on; if candidates are ambiguous it asks the user.

## To do

- The evidence ledger's main database fingerprint currently uses file size and modification time; switch to the build hash once the data pipeline outputs an official one.
