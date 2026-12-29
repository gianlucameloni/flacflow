# FlacFlow interface

A user should be able to tell what a click will change. In Workspace, keep
proposals distinct from applied edits. Export shows which copies will be
written. Cleanup names the originals at risk and asks for confirmation.
Keep the safe action focused in destructive dialogs. Pair color with text,
a checkmark or another visible cue.

Follow the [product voice](PRODUCT.md#voice) when naming actions and explaining results.

## Choose a control

| Intent | Implementation | Feedback |
| --- | --- | --- |
| Run a command | Button, with iconOnly and label for an icon | Background or icon changes on hover |
| Navigate | Link with .link, or .card for a destination | Underline or highlighted card |
| Choose one option | Native radios or SelectableCard inside a named radiogroup | Checked marker or highlighted border and fill |
| Toggle an independent option | Native checkbox inside a label | Checkmark and pointer on the label |
| Choose one view or mode | Segmented | One filled segment, used for every exclusive choice |
| Filter a list | FilterChip | Filled chip with its count |
| Change panels | Tabs with TabPanel | Selected tab and arrow navigation |
| Read status | Badge or Alert | Text and tone, no pointer unless wrapped in an action |
| Enter a value | Field with .input or .select | Visible focus and an associated hint or error |
| Open a section from a side menu | NavItem | Selected fill that stays while hovered |
| Put a setting back to its default | ResetButton | Follows the field on the same line, through the Field action |
| Wait for data | QueryState | Loading indicator, or the error with Retry |
| Show a path in running text or a list | PathText | Wraps after each separator |

Use one primary action per area. A danger-ghost button opens a confirmation.
Reserve danger for the final destructive action. Keep labels visible during
loading, prevent duplicate actions and expose progress or errors.

In the jobs bar, keep each task's name, count and actions together. Show
tasks side by side when they fit and wrap each group as a unit. A spinner
marks an active task. Add a progress bar only when the total is known.
Report a background task there once, without repeating its progress in the page.
Keep periodic refreshes silent.

Enabled actions show a pointer. A row can highlight for reading while only
its title, cover and checkbox respond to clicks. Keep text, drag and resize
cursors on their respective targets. Disabled controls show an unavailable
cursor. An ARIA-disabled action also needs an event guard.

Hover must leave focus, selection and data unchanged. Keyboard focus uses
a 2 px outline with a 2 px gap. Inset the outline in clipped menus. Editable
grids and compound fields may indicate focus on their container. Tab enters
a radio group at the checked choice. Arrows select and focus the next enabled
choice. Tab then leaves the group.

Use manual activation for tabs that start playback, as in Equalizer & analysis.
Arrows, Home and End move focus. Enter or Space opens the focused tab.

Make hover actions available to touch and keyboard users. Respect reduced
motion.

### Optional numeric settings

Use a checkbox for an optional check and radios for a choice between *Forever*
and a fixed duration. Keep the input and unit visible. Disable the input when
the number does not apply. Use the controls in `OptionalNumber.tsx` to keep
zero as an internal value for these settings. A real zero, such as a compression
level, stays editable.

Restore the mode and its value together. When reducing a retention period
would remove records, name the affected history and ask for confirmation
before saving. Changing the duration invalidates that confirmation.

## Theme and layout

Use the semantic colors in frontend/src/themes.css for surfaces, selection,
accent, changes, success, warnings and danger. Default follows the system.
Archivio uses paper tones and serif headings. Console uses compact instrument
labels. Vetro uses translucent surfaces. Keep control behavior identical.
Theme preview artwork retains the palette and geometry it illustrates.

| Role | Style |
| --- | --- |
| Page title and subtitle | PageHeader, text-xl and text-sm |
| Section heading | Section, text-base semibold |
| Body and standard actions | text-sm |
| Secondary text and compact actions | text-xs |
| Dense counters and technical labels | text-caption, reserve smaller type for plot ticks or constrained markers |
| Paths, codes and precise values | font-mono or tabular-nums |

Library artist and album headings may scale with the viewport. Keep dense
editing tables readable by scrolling within the table. Use the shared spacing
scale, usually gap-2 for related controls, gap-3 for groups and p-4 for panels.
Let actions wrap before labels break into fragments. Use --radius-control for
fields and buttons, --radius-panel for cards, --radius-dialog for dialogs and
--radius-cover for artwork. The classes are rounded-control, rounded-panel,
rounded-dialog and rounded-cover. Use rounded-chip for small highlights in text
and rounded-badge for badges and pills. Circular indicators stay round.

Set font sizes in rem, so the page follows the text size of the browser. Check
200% on a phone. Every `summary` gets the same chevron from index.css. Use
`data-marker="none"` when the summary is only an icon. Technical text uses
`font-mono` or `var(--font-mono)`.

Buttons, icon buttons, fields and selects have two heights: --control-height
and --control-height-sm. The compact height grows on phones to leave room for
touch. Do not set a height or vertical padding on a single control.

Theme rules for .btn, .card, .input, .badge and .link belong to the components
layer, so a utility class or a page style can still adjust one element. Keep
them there when you add a theme. Use the accent Button variant for the suggested
step of a list row.

## Tables and dialogs

Column headers get their style from `thead th`. Do not restyle them in a page.
They stay on one line, so give a narrow column enough width for its label.
Review tables that use `RT.table` turn into cards on phones. Mark the cells with
`data-cell-role` (name, check or group) or `data-label`.

In a dialog footer, Close is a secondary button and the main action follows it.
Close is never the primary action. A section inside the review dialog puts its
actions in the same footer through ReviewFooter.

Checkboxes and radio buttons are drawn from the theme tokens in every browser.

## Automatic check

`npm run check:ui` runs before every build. It counts fixed corner radii, colors
outside the themes, font sizes in pixels and buttons with their own padding.
`frontend/scripts/ui-baseline.json` records the ones that already exist. A file
cannot add more. After removing some, run `npm run check:ui -- --update` and
commit the lower count. If a design needs an exception, add a variant to the
shared component first.

`e2e/ui-consistency.spec.ts` compares neighbouring controls in every theme.
Extend it when you add a shared control. CI also runs it in WebKit, the engine of
the macOS app. It covers long paths and failed requests, two states that are easy
to miss by hand.

## Verification

From frontend, build with `npm run build` and run
`npm run e2e -- ui-consistency.spec.ts ui-interactions.spec.ts ui-visual.spec.ts appearance.spec.ts mobile-accessibility.spec.ts library-discovery.spec.ts`.
The fixtures generate disposable audio and block external requests.
Run workflow tests for the screens you changed as well.

Compare desktop and mobile at 1440 and 390 CSS pixels in all four themes,
including light and dark Default. Check pointer, keyboard, touch, disabled
states and enlarged text. Inspect overflow inside cards and dialogs even
when the document fits. Check that long labels wrap and that focus stays visible.

The default visual test compares the rendered pixels before and during hover
in the same Chromium run. It also checks the restored fill and card position.

On a pull request, CI builds the base branch and the candidate in the same
container and compares 44 reference images. The job summary lists the screens
that changed and the `ui-references` artifact has the images. Changes do not fail
the job, so open the artifact and check that every difference is intended.

For a local comparison, set an absolute reference directory outside the worktree.
Generate the images on a reviewed build and run the second command against the
candidate using the same OS, fonts and Chromium.

```sh
export FLACFLOW_UI_REFERENCES="$HOME/.local/share/flacflow-ui/references"
npm run e2e -- ui-visual.spec.ts --update-snapshots
npm run e2e -- ui-visual.spec.ts
```

The views are Workspace, its discard confirmation, the track editor, export
preview, Library, Appearance, tag and equalizer settings, Normalize, the player
and the selection bar on a phone. Inspect differences in test-results before
accepting an update. Keep reference sets separate across platforms.

To run any spec in WebKit, install it once with `npx playwright install webkit`:

```sh
FLACFLOW_E2E_BROWSER=webkit npm run e2e -- ui-consistency.spec.ts
```
