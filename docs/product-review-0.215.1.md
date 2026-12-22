# Product review for FlacFlow 0.215.1

Reviewed [850e907](https://github.com/gianlucameloni/flacflow/tree/850e90711cd6198d8e12490c8909a51bc079f1fc)
against the [product principles](PRODUCT.md). These are recommendations
for the reviewed version. The review covers source, translations, guides
and test scenarios. It does not measure user confusion or reproduce
workflows in a running browser.

## Priorities

### 1. Describe the signal without certifying the recording

A collector comparing two purchases can see “Authentic Hi-Res” or
“Hi-Res autentico” on the strength of a spectral heuristic. The short
“Fake 24-bit?” badge retains a question mark that the analysis title
drops. Both suggest a conclusion about provenance. Someone choosing which
edition to keep needs to know what FlacFlow measured.

[Analysis](../backend/flacflow/core/analysis.py) uses the spectrum and
sample bits. The [quality guide](guide/quality.md#spectral-analysis)
explains limitations that the labels omit. Compare the verdict, badge
and analysis title in [English](../frontend/src/i18n/en.ts) and
[Italian](../frontend/src/i18n/it.ts).

Apply the transparency principle first here. Describe the observed
high-frequency content or unused bits and leave interpretation in the
details. Preserve the verdict codes. Use the existing [analysis cases](../backend/tests/test_analysis.py)
to check both languages across the album badge, track details and report.
Check that a short label alone makes no claim about the original master.

### 2. Say what “Better” measures

In Tools → Compare, “Better” / “Migliore” can sound like a listening
recommendation. The [verdict logic](../backend/flacflow/core/compare/verdict.py)
compares fidelity to the source under a tolerance. The [audio badge](../frontend/src/components/CompareDetail.tsx)
omits that reference even though the detailed view includes the measurements.

Use “Closer to source” / “Più fedele alla sorgente” for this result.
Keep metadata separate. Extend the [comparison scenario](../frontend/e2e/compare.spec.ts)
with a fidelity improvement and a within-tolerance pair. Check that the
summary agrees with the detailed result and never ranks artistic quality.

### 3. Identify where a private playlist lives

In Now playing, [the save form](../frontend/src/components/PlayerCollections.tsx)
offers “Save queue as playlist” beside “Share queue as playlist”. The
shared option explains server visibility in its dialog. The save label
leaves the browser boundary implicit. A listener changing devices may
expect to find a private playlist on the same installation.

Make local storage explicit at save time, for example “Save in this
browser”. Preserve the separate sharing decision. In the [two-browser
scenario](../frontend/e2e/library-shared.spec.ts), check the storage cue
before saving and confirm that only the shared copy reaches the second
browser. This is a discoverability concern. The test already covers
separation of the two collections.

## Decisions worth keeping

| Path reviewed | Product decision and evidence |
| --- | --- |
| Inbox → Workspace → Export → Cleanup | The [first purchase](guide/getting-started.md#the-main-path) keeps provider rules and filenames reviewable. [Cleanup cases](../frontend/e2e/cleanup-review.spec.ts) distinguish a missing copy from a safe removal from Workspace. Keep deletion separate. |
| Settings → Automation | [Provider automation](../backend/flacflow/core/automatic.py) limits what unattended work may change. Keep [simulation and assisted review](../frontend/e2e/automatic-simulation.spec.ts) alongside it. |
| Workspace, Library and Tools | Comparing [editions](guide/quality.md#compare-two-editions), reviewing a [library replacement](guide/tools.md#library) and comparing an encode to a [reference](guide/tools.md#compare) answer different questions. Keep the targets explicit. A single comparison wizard would add a choice to each path. |
| Export history, Folder check and maintenance | [History](guide/export.md#export-history) records past runs. [Folder check](guide/tools.md#folder-check) examines current files. [Restructuring](../frontend/e2e/restructure.spec.ts) can rewrite them. Preserve the distinction between reading and writing. |
| Library → listening and devices | [Player transfer](../frontend/e2e/player-copy.spec.ts) copies files. [Subsonic](../frontend/e2e/subsonic.spec.ts) grants playback access. Both serve an owned collection. Keep device setup out of the first export. |

## Open question

Can a collector who starts with an existing library find the right
comparison without trying several screens? The [routes](../frontend/src/router.tsx)
and [settings groups](../frontend/src/pages/settingsSections.ts) show where
features live, but cannot establish how easily people find them. Before
changing navigation, ask someone to compare two purchases and then check
an exported copy against a reference. Record the first choice and any
backtracking in each task.

This review sampled representative paths. It did not exercise real devices,
network services, each encoder or failure recovery on disk.
