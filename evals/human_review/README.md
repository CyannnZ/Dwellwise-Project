# Offline human A/B review

This framework compares two answers given the same user input, requirements state and evidence. It supports anonymous A/B display, five rating dimensions, fact/hard-condition error flags, reasons and rewrite suggestions. It uses only the Python standard library and a local HTML file; it does not start a model, live search or a network service, does not train a preference model, and does not change prompts automatically.

## Open the synthetic demo first

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m evals.human_review demo
```

The command prints the absolute path of `review_page`; open that HTML file in a browser. Both answers in the demo are hand-written synthetic examples, and the page says so clearly. The command only creates a blank review; it does not rate on the user's behalf.

The page shows the shared input and the two answers in random A/B order. The style version names, prompt hashes and the mapping between them are only in `assignment.private.json` in the same directory; do not open that file before rating. The anonymity is there to avoid being influenced by version names while rating; it is not a security mechanism to stop the file owner from seeing the answers.

Choose A is better, B is better, about the same, or both bad. Scores may be left empty, but you must judge separately whether each answer contains a factual or hard-condition error, and give a reason. Clicking "Download feedback file" makes the browser save a JSON file; a form that is not downloaded is not kept.

## Use your own cases and answers

First edit or add synthetic cases, or reuse an open development case. Cases and grading rules stay in `evals`; real personal information only goes in local ignored directories.

```powershell
.\.venv\Scripts\python.exe -B -m evals.human_review export --case evals/human_review/examples/case.json --output runs/human_review/input-01
```

You can also pick a case from the existing development set:

```powershell
.\.venv\Scripts\python.exe -B -m evals.human_review export --case evals/development/cases.jsonl --case-id D01
```

Three files are exported:

| File | Contents |
| --- | --- |
| `model_input.json` | Shared input: user question, initial state, evidence, language and data mode |
| `generation_packet.json` | Shared input, input fingerprint, full snapshots and hashes of both prompt versions; `generation_status=not_invoked` |
| `responses.template.json` | Import template for the two answers, with empty text |

The export uses a field allow-list and does not include a case's pass_criteria, list of forbidden errors, example answers, grading rules or evaluator_notes; if such structured grading fields are found inside allowed fields the export is refused. Counter-examples and their explanations from the prompt material are not exported either. The program cannot detect answers hidden in arbitrary natural language, so evidence must still only contain material the user and system can access.

Answers are not generated automatically. They can be written by hand; if answers are later obtained from an external model, both must use their own prompt snapshot and the same `model_input`. Copy the template, fill in both `text` fields and keep every fingerprint:

```powershell
Copy-Item -LiteralPath runs/human_review/input-01/responses.template.json -Destination runs/human_review/input-01/responses.json
```

Meaning of each answer's origin fields:

- `origin=manual`, `model=null`: a hand-written answer.
- `origin=manual_example`, `model=null`: a hand-written synthetic demo; it does not count as a model result or a real style effect.
- `origin=external_model`: an answer already obtained from a model; fill `model` with the actual model name. This framework does not call it and cannot independently prove how it was generated.

The input fingerprint only verifies that the answer claims to use the same context, and the prompt fingerprint only binds the snapshot; neither proves that a manually imported answer was really produced by that model/prompt. Fill in the origin truthfully.

After filling them in, create the blind review page:

```powershell
.\.venv\Scripts\python.exe -B -m evals.human_review prepare --packet runs/human_review/input-01/generation_packet.json --responses runs/human_review/input-01/responses.json --output runs/human_review/review-01
```

All output must go into a new subdirectory of `runs/human_review` so private answers are not committed to Git; existing directories and saved ratings are never overwritten. If you later change the prompt or add evidence, export again and create a new review instead of editing old snapshots.

## Import feedback and view results

Copy the feedback JSON downloaded by the browser into the review directory, or give its actual path:

```powershell
.\.venv\Scripts\python.exe -B -m evals.human_review record --review runs/human_review/review-01 --feedback runs/human_review/review-01/feedback.download.json
.\.venv\Scripts\python.exe -B -m evals.human_review summary --review runs/human_review/review-01
```

`record` validates the review ID, shared input, prompt and answer snapshots, feedback fingerprint, scores and required reasons; on success it saves `rating.json` and reveals the chosen version. Before feedback is saved, `summary` does not reveal versions. `rating.json` is local human feedback, not automatic grading.

The five dimensions are: are facts and constraints correct, is it useful, is the wording natural, are the questions appropriate, and is it clear what is known and unknown. Each is scored 1–5 or left unscored; a fact/hard-condition error is recorded separately as yes/no/uncertain. Even if you prefer a certain style, an answer with an error or an uncertain one is never marked as usable for prompt iteration. Demo answers never count as evidence of an effect, and a single choice is not a statistical win rate.

Rewrite suggestions are only kept in the human feedback; they never flow back automatically into prompts, model input, business requirements or recommendation order. Use the feedback to edit [response_style.md](../../backend/app/prompts/response_style.md), then recheck on several cases. Watch whether better naturalness came at the cost of dropping necessary evidence or changing conditions.

This only rates how answers are expressed given fixed evidence. Comparing the full agent's tool choices and search process needs separate branch sessions and action Traces; comparing two texts with this framework cannot replace that.

## Verification

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_human_review.py -v
```

The program tests and browser automation only verify the review framework; they do not mean real human ratings or model conversations have passed. Existing development cases keep the status `not_run`.

With the current frontend dev dependencies installed, you can also run `node scripts/verify_human_review_browser.cjs` to check desktop/mobile layout, anonymous metadata, HTML text isolation and feedback download/import. The script prefers an installed browser, does not download one, and keeps automated test feedback separate from user demos, marked as synthetic checks.
