# Dwellwise prompt maintenance

This directory holds the prompt material used by the hosted model. Editing these files does not change the fixed text on existing pages.

- `system.md`: role and stable task principles.
- `constraints.md`: facts, permissions and requirement boundaries; exported together with `system` for offline A/B comparisons.
- `steps/`: a separate template for each current task.
- `schemas/response.json`: output contract for the final answer; tool outputs keep using their formal types.
- `compiler.py`: assembles system, task, constraints, examples and output schema; the context is injected separately as data, and no model is called here.
- `response_style.md`: the main place to edit; controls naturalness, length, how questions are asked and how things are explained.
- `response_style_baseline.md`: the control style for A/B tests; keeps the same business rules.
- `response_examples.jsonl`: independently written synthetic phrasing examples, not taken from development eval answers or grading rules.
- `manifest.json`: defines which files each compared version combines. Every exported eval input saves the file contents and SHA-256, so editing a source file does not change old eval snapshots.

To improve wording, edit `response_style.md` first, change one clear problem at a time, then compare the versions before and after. Rules about permissions, budgets or evidence belong in the business contracts and code; they must not rely on the style prompt alone.

The `avoid` entries in `response_examples.jsonl` are counter-examples, not answers to imitate. The current eval export only includes `user_input`, `evidence` and `preferred_response`, and does not send the counter-example notes. Do not copy grading criteria, reference answers or human ratings from `evals` into prompts.

Offline export and blind human review are described in the [eval notes](../../../evals/human_review/README.md).
