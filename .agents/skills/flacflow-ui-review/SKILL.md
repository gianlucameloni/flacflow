---
name: flacflow-ui-review
description: Audit FlacFlow screens for visual consistency, responsive layout and keyboard or pointer behavior across themes. Use for UI reviews and visual regression investigations.
---

# Review a FlacFlow workflow

Read the repository and frontend AGENTS.md files and docs/UI.md. For a review
alone, leave the checkout unchanged. Use a disposable copy if you need to build.
For approved changes, use the task worktree.

1. Record the revision, browser, language and fixture. Map affected routes in
   frontend/src/router.tsx and settings in frontend/src/pages/settingsSections.ts.
   Find a similar control in components/ui and an existing e2e scenario.
2. Build the unchanged UI and run the checks in docs/UI.md. Use the Playwright
   fixtures with generated samples. Keep screenshots outside tracked source.
3. Exercise the workflow before and after a selection, while disabled, and on
   cancellation. Include empty, pending, failure and success states where
   reachable. Check whether each action affects a preview, workspace or files.
4. Compare the same state and viewport across themes. Inspect the screenshots
   and computed cursor, outline, radius, typography and bounding boxes. Use
   real Tab, Shift+Tab, arrows, Escape and touch input. Check narrow widths,
   enlarged text, reduced motion and long translated labels.
5. For each finding give severity, user impact, reproduction, expected and
   actual behavior, evidence and the smallest shared fix. Separate confirmed
   issues from untested risks. Record the coverage matrix and gaps.
6. After an approved fix, repeat the same cases and inspect image differences.
   Keep the original references until the differences have been explained.
