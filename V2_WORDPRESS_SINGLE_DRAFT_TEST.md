# One explicitly approved WordPress test draft

Scope: V2 only, ponte-nene.net, one fixed non-commercial test draft dated 2026-12-01.
The user approved a single draft save after the successful read-only check.
This tests connectivity, not article generation or publication.

## Execution

First verify the full Python suite and real disposable WordPress/MySQL HTTP fixture.
Review the exact source tree, then deliberately create a same-tree V2 commit whose entire
message is PONTE_APPROVED_SINGLE_DRAFT_SMOKE_20261201.
This narrowly scoped push activation is used because the connector cannot dispatch workflows.
Ordinary commits do not connect. All workflow reruns skip the live job.
The activated job repeats offline tests before receiving only WordPress credentials.

## Bounds

- HTTPS root ponte-nene.net only; production public-IP validation and no redirects.
- At most 3 GETs and 1 held-draft POST. Fixed text, reason and stable request key across runs.
- Plugin 0.4.4, content-bound human approval and draft-only writer required before POST.
- Verify exact raw title/body, author, draft status and needs_review metadata.
- Redacted report and pending/uncertain/confirmed journal retained as 30-day artifacts.
- No generation/search API, publication, overwrite, deletion, main change or scheduling.

## Ambiguous result

A timeout may mean the draft saved without its response. Do not rerun, change the key,
or activate another fresh runner. Inspect the report, journal and site drafts first.
Known-ID recovery with the retained journal uses GET only.
Cross-runner recovery requires manually restoring the journal; it is not restored automatically.
Server-side stable-key/title protection supplements rather than replaces this inspection.

This check does not establish production article quality, medical/factual verification,
human editor approval, media deployment, free-tier identity or scheduled operation.
