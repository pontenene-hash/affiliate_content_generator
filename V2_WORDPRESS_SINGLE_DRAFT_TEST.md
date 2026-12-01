# One explicitly approved WordPress test draft

## Verified result — 2026-12-01 (Japan)

The production WordPress check succeeded. Test draft **1062** is saved as **draft**
with **needs_review**, and its raw title/body and author match the request.
Title: 【動作確認・公開しない】PONTE 下書き保存テスト（2026-12-01）.

- [Open the test draft](https://ponte-nene.net/wp-admin/post.php?post=1062&action=edit)
- [Live check run](https://github.com/pontenene-hash/affiliate_content_generator/actions/runs/46603590956)
- [Offline checks](https://github.com/pontenene-hash/affiliate_content_generator/actions/runs/46603382926)
- Redacted evidence: validation_evidence/wordpress_single_draft_46603590956.json

Exactly 1 held-draft POST and 3 GET attempts were made. No generation or search API
was called. No approval, publication, deletion, automatic retry or schedule activation
was performed. The test draft is retained for review. Main was not changed.

The tested source is 0af59c912a4da2f9dede5b1420310a5f4b6ac593; the deliberate activation
commit 5ab144de45b798cc275c328fe1c7974c77b7fae5 has the identical source tree.
Offline validation passed: 1,058 Python tests on 3.11/3.12, 67 PHP scenarios,
23 real WordPress core scenarios, and disposable MySQL/HTTP tests including this exact
test copy and confirmation of needs_review metadata. The activated job repeated
all 1,058 Python tests successfully before receiving WordPress credentials.

## Scope and execution bounds

V2 only, ponte-nene.net, one fixed non-commercial test draft dated 2026-12-01.
The user approved a single draft save after the successful read-only check.
This tests connectivity, not article generation or publication.

The one-off workflow activates only for the exact deliberate commit message
PONTE_APPROVED_SINGLE_DRAFT_SMOKE_20261201 on V2. Ordinary commits and all workflow
reruns skip the live job. The connector cannot dispatch workflows, so this deliberate
same-tree push was used for the authorized single action after all offline checks passed.
Do not activate it again: the approved test is complete.

- HTTPS root ponte-nene.net only; production public-IP validation; redirects forbidden.
- At most 3 GETs and 1 held-draft POST; fixed text/reason and stable request key across runs.
- Plugin 0.4.4, content-bound human approval and draft-only writer required before POST.
- Verify raw title/body, author, draft status and needs_review metadata.
- Redacted report and pending/uncertain/confirmed journal retained as 30-day run artifacts.
- No generation/search credentials are supplied to the live step.

## Recovery

A timeout may mean the draft saved without its response. Do not rerun, change the key
or activate another fresh runner. Inspect the report, journal and WordPress drafts first.
Known-ID recovery with the retained journal uses GET only. Cross-runner recovery requires
restoring the journal manually; it is not restored automatically. Server key/title protection
supplements rather than replaces inspection. There was no ambiguous result in this test.

## Next verification

Review the actual saved test draft in the WordPress editor. Separately verify one existing
real article's facts, medical expressions, actual sources, PR label and links before saving
it as another held draft. Preserve the publication barrier. This check does not establish
five production articles, human editor approval, media deployment, generation/search free-tier
identity or scheduled operation. No additional generation or publication has been authorized
by this connectivity result.
