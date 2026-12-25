# FlacFlow frontend

Read [UI.md](../docs/UI.md) before changing screens or controls. Start with
`src/components/ui`, `src/index.css` and `src/themes.css`. Extend existing
components when the interaction is the same. Keep shared behavior out of
page stylesheets. If a design needs an exception, add a variant to the shared
component instead of overriding its size, radius or color in one place. Document
new conventions and intentional exceptions in UI.md.

Check the affected flow with a mouse, keyboard and touch at desktop and mobile
widths. Cover Default in both system schemes, Archivio, Console and Vetro.
Run the relevant Playwright tests and add regression coverage for new patterns.
Run `ui-consistency.spec.ts` in Chromium and WebKit, with the commands in UI.md.
On the pull request, open the `ui-references` artifact and explain each difference.
For a broader audit use `$flacflow-ui-review`. The repository rules on approval,
worktrees and disposable audio still apply.
