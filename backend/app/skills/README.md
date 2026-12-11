# Developer-approved skill library

This directory only holds reusable Skills that the project developer has explicitly approved. Published Skills are registered in [manifest.json](manifest.json); only entries with an approval record can be read by `load_skill`:

| Skill | Version | Purpose |
| --- | --- | --- |
| [listing_page_reading](listing_page_reading/SKILL.md) | 4 | Instructions for the hosted search model: how to reach unit/floor-plan pages to find prices, how to judge availability by publisher type, and how to split the budget (approved 2026-11-25) |
| [listing_page_fetch](listing_page_fetch/SKILL.md) | 3 | Fixed host procedure: read listing pages step by step, "read the page source → render in a headless browser → use the page the search already opened" (approved 2026-11-25) |

Skills whose `kind` is `host_procedure` are run by code and never sent to the model; the others are attached as prompt text to the matching request. The local admin console ("Evaluations → Skills") shows the registered Skills and their full text.

- User projects, user memory and user databases never store Skill content.
- Clicks, preferences, conversations, human ratings or a single success are never turned into a capability automatically.
- Before adding or changing a specific Skill, show its method, inputs and outputs, boundaries and validation results, and get the developer's approval.
- Approved methods are saved as versioned files in the code repository; a prompt or model output cannot grant permission to publish.
