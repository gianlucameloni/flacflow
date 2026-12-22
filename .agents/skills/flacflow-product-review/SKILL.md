---
name: flacflow-product-review
description: Assess a FlacFlow proposal against product principles or audit collector workflows for scope creep, overlap, confusing terms and avoidable complexity. Use flacflow-ui-review for visual and interaction checks.
---

# Review a product decision

Read AGENTS.md and docs/PRODUCT.md at the repository root. Keep a review
read-only unless the user requested a report file or approved changes.

For a proposal, describe the collector's decision before and after the
change. Compare extending the current flow, adding a separate surface and
leaving it alone. Recommend the smallest option that solves the problem.
Flag any boundary change and explain the benefit and safeguards it needs.

For an audit, record the revision and scope. Map frontend/src/router.tsx
and frontend/src/pages/settingsSections.ts against the guide and the
workflow table in PRODUCT.md. Include background jobs and external clients.
Follow a first purchase and an existing collection. Look for duplicated
decisions, isolated tools, confusing names and expert options on the
common path. Distinguish shortcuts and different comparison targets from
real duplication.

Trace representative actions through implementation, translations and
tests. Identify what changes in the browser, database, originals, exports
or shared storage. Check previews, consent, failure and recovery against
docs/DESIGN.md and documented exceptions. Use disposable files for live
checks. Distinguish source inspection from observed runtime behavior.

Rank findings by potential loss of control, impact on decisions and reach.
For each, give the task, evidence, principle, consequence, smallest remedy
and a way to verify it. Separate open questions from confirmed findings.
Include what to preserve and any coverage gaps. Keep recommendations
separate from authorization to change the product.
