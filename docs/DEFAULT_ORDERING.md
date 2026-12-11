# Default ordering rules and saved-listing question hints

Design note dated 2026-11-25. See the implementation references at the end. Values marked "provisional" are initial values that can be adjusted; changing them requires a new rule version.

**Implementation status (2026-11-25)**: D3, D4, D5 and D6 are implemented in `backend/app/domain/recommendations/engine.py`; D1, D2, the verification shortlist and saved-listing question hints are not implemented yet. In recommendation results, `default_order_policy` records the rule ID, version, enabled tiers and skip reasons (D1 and D2 report `not_implemented`); `default_order` records each candidate's band in each tier; and the end of the recommendation explanation adds an "Ordering basis" sentence.

This document defines two things:

1. **Default ordering rules v1**: public, fixed, versioned rules. When the user has given no explicit priorities, they decide the display order of qualifying candidates and which ones are sent first for individual commute verification.
2. **Saved-listing question hints**: temporary hints generated within a project from the listings the user saved. A hint is only used to trigger one question, and becomes a requirement only after the user confirms.

Neither is a personal fit score; neither learns from dwell time, photos, scrolling or opening details, and neither enters long-term memory.

## 1. Default ordering rules v1

Rule ID: `dwellwise.default_order.v1`.

### Scope

- Only orders within the groups the recommendation executor has already formed: the qualifying, slightly-over-budget and to-check groups each use the same rules; the excluded group is not ordered.
- Used in two places: display order, and choosing the verification shortlist (see below).
- The interface always shows one sentence: "Ordered by public default rules, not a fit score." Each candidate comes with its ordering basis.

### Priority order

1. The user's explicit, confirmed priorities between soft goals (the existing `priorities`).
2. Full dominance on the user's confirmed soft goals (the existing Pareto comparison).
3. Candidate pairs the two steps above cannot separate are compared tier by tier using D1–D5 in the table below.
4. Only when D1–D5 are all equal are they ordered by listing ID (D6), with a note that this tier says nothing about which is better.

The default rules only replace the executor's existing step of "order by ID when not comparable"; they never override preferences the user stated or any hard-condition result.

### Bands

When the data or user condition a tier needs does not exist, the whole tier is skipped, adding or subtracting nothing for any candidate.

**D1 Building records** (source: HPD violation records in the main database, covering only the imported time window)

| Band | Condition | What the user is told |
| --- | --- | --- |
| 1 | No open class C violation found in the imported records | "No open serious violations were found in HPD records from X to Y" |
| 2 | Has an open class C violation | "HPD records show N open serious violations; check the latest status" |

- The current HPD import only has violation records, not a building list; buildings without violations and small buildings outside HPD's remit never appear. Band 1 therefore cannot be described as "no violations" or "a good building".
- When the address cannot be matched reliably to HPD records, it goes in band 1 with "could not be matched" stated; it is never treated as checked.
- After importing PLUTO or the HPD building registry, upgrade to three bands in v2: matched with no problems / not matched (unknown) / has problems. Normalise by number of residential units at that point (provisional: more than 1 open class B or C violation per 10 units counts as a problem).
- Violation records only represent history and status in public records, with a lag; they do not say whether a building is safe now.

**D2 Commute** (enabled only when the user has confirmed a destination and travel mode and set an ideal commute or commute cap)

| Band | Condition |
| --- | --- |
| 1 | Verified by Google Routes as meeting the target |
| 2 | Estimate ≤ 80% of the target (provisional) |
| 3 | Estimate between 80% and 110% of the target (provisional) |
| 4 | Cannot be estimated |
| 5 | Estimate > 110% of the target |

- The target is the ideal commute; with only a cap, the cap is used.
- v1 estimate (transit only, provisional): walk to the nearest subway station (straight-line distance × 1.3 ÷ 80 m/min) + subway leg (straight-line distance ÷ 20 km/h) + a fixed 5-minute wait. Stations come from the MTA static GTFS in the main database. For walking, use straight-line distance × 1.3 ÷ 80 m/min. Driving and cycling go in band 4 in v1.
- Estimate parameters can be calibrated against Google-verified results. What is calibrated is a parameter shared by all users, never per person; changing parameters requires a new rule version.
- Physical lower-bound check: when the straight-line distance exceeds "target minutes × 0.5 km" (about 30 km/h), the candidate is marked "almost certainly cannot meet the target" and does not enter the verification shortlist. Without a Google verification result this is not a failure: under a hard commute cap it stays in the to-check group with the reason stated.
- Estimates are only used for ordering and choosing what to verify; they can never be presented to the user as "the commute is met".

**D3 Soft goals met** (counts only the user's confirmed soft goals)

First compare the number missed, fewer first; then the number met, more first. Unknown counts on neither side.

**D4 Budget headroom** (enabled only when the user has set an ideal budget or a budget cap)

| Band | Condition |
| --- | --- |
| 1 | More than 10% below the target (provisional) |
| 2 | 0–10% below the target |
| 3 | Cannot be compared: price unknown, different currency, or compared on the full monthly cost with incomplete fees |
| 4 | Above the target (ideal budget not met, or in the slightly-over-budget group) |

- The target is the ideal budget; with only a cap, the cap is used. Candidates that cannot be compared form their own band 3 and are treated as neither cheap nor expensive.
- Without a budget, cheaper is not assumed to be better. Bands are used rather than continuous amounts so a difference of a few dozen dollars does not outweigh other factors.

**D5 Information completeness**

Count which of these are known: monthly rent, layout, bathroom count, an address down to the street number, the full monthly cost, and the listing or observation time. More known items come first. The reasoning is that the more complete the information, the more likely verification gives a definite answer.

- "Down to the street number" in v1 only checks whether the address starts with a street number (e.g. `145 Borinquen Place`); street-only addresses do not count. This does not mean the address has been verified.
- Observation time only counts in current-listing mode and needs the host to pass a reference time `as_of`; within 30 days of the reference time counts as fresh (provisional). Historical sample mode has 5 items, current mode 6.

**D6 Listing ID**: a stable fallback that says nothing about which is better.

### Verification shortlist

- Take candidates from the qualifying group in the order above; if it is short, take from the slightly-over-budget group, labelling each.
- At most 1 per building (same address, or coordinates within 30 metres).
- At most 5 per turn (provisional). When the local Google quota runs out, stop immediately and mark the remaining candidates "not verified", with no automatic retry.
- Verification results are written back into D2 and the list is reordered; verification results are the only basis for "meets / exceeds / unknown".
- On project restore, expired verification results are not reused, and verification requests are not replayed by default.

### Factors not used

- Protected attributes such as race, religion, ethnicity, nationality and population composition, and data that may act as a proxy for them. v1 uses no crime data.
- Popularity, historical enquiries, clicks, dwell time, photo content.
- Judgements, scores or rankings from the model.
- Saved-listing question hints (hints only trigger questions; see below).

### Versions and records

Recommendation results carry the rule ID, version and each candidate's band in each tier; the Trace records the rule version, enabled tiers and skip reasons, but not addresses or the user's words. Changing any threshold, parameter or tier order requires a new version.

## 2. Saved-listing question hints

### Signal source

v1 only uses the project wishlist (`wishlist`, stored per project in the private database).

- "Add to comparison" is currently only kept in page state and lost on refresh, so v1 does not use it.
- A "Not interested" button has not been built, so v1 does not use it. When it is added, actions with a reason label will produce requirement proposals directly from what the user said, not by inference.
- Dwell time, viewing photos, scrolling, opening details and photo content are not used.

### Observable attributes

Only fields from listing facts, not from photos and not protected attributes: layout, in-unit laundry, laundry in the building, elevator, parking, cats or dogs allowed, air conditioning, accessibility features, plus price bands relative to the user's budget and D2 commute estimate bands.

Amenity fields in historical samples only have "mentioned" and "unknown", with no reliable "does not have". So v1 can only discover "the saved listings all have some amenity", never infer "the user does not want some amenity".

### Trigger conditions (all must hold)

1. At least 3 (provisional) listings on the wishlist share the same attribute, making up more than 75% (provisional) of the wishlist.
2. Among the project's current candidates, the share with that attribute is at most 50% (provisional), ruling out the coincidence that most listings have it anyway.
3. The field in the requirements contract has not been set, skipped or withdrawn; once the user has answered a question about the same attribute it is not triggered again.

### Asking

- The host generates the question card from a fixed template rather than letting the model improvise, e.g. "All 4 listings you saved have in-unit laundry. Is that a must, or a coincidence?" with the options "Must have", "Nice to have" and "Doesn't matter".
- At most 1 per turn, and at most 3 (provisional) per project per day.
- Choosing "Must have" or "Nice to have" produces a requirement change proposal of the matching strength, which takes effect through the reducer only after the user clicks confirm on the confirmation card.
- Choosing "Doesn't matter" stops questions about that attribute within the project.
- If the user does not answer or closes the card, the hint expires on schedule.

### Storage and boundaries

- Stored in the private database `data/private/app_state.sqlite3`, in its own table, belonging only to that project; never in long-term memory, never across projects, never written to the public market database.
- Only the attribute name, related listing references, counts, status and times are stored, never the user's words.
- Unasked hints are kept for at most 7 days (provisional); after asking, the hint is deleted and only an "answered, do not ask again" flag is kept.
- When a listing is removed from the wishlist the hints are recomputed, and hints that no longer meet the conditions are deleted immediately.
- Hints do not affect ordering, filtering or recommendations and are not sent to the model; only what the user confirms into the requirements contract affects results.
- The user can turn this feature off in project settings.

## Open questions

1. Whether D1 building records should come before D2 commute (current proposal: yes, putting risk warnings first).
2. The D2 80% / 110% thresholds and the v1 estimate parameters.
3. The trigger thresholds for saved-listing hints (3 listings, 75%, 50%) and the daily question limit.

## Where it is implemented

| Content | Location |
| --- | --- |
| Default bands and verification shortlist | `backend/app/domain/recommendations/engine.py`: D3–D6 have replaced the old ID fallback ordering; the qualifying, to-check and slightly-over-budget groups are all ordered by these rules; tests in `tests/test_recommendation_v2.py` |
| HPD address matching, GTFS station lookup | Read-only queries in `data_pipeline`, exposed through `backend/app/tools` |
| Saved-listing hint computation and storage | `backend/app/domain/` (rules), `backend/app/repositories/private_store.py` (table) |
| Question card | `frontend/src/features/agent/` |
| Evaluation | `evals/benchmark`: whether the ordering reason is clear, whether unknowns are handled correctly, whether hints only trigger when the conditions hold |
