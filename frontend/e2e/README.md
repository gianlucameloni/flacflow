# Regression scenarios

For a bug in one of these workflows, first run the regression on the affected revision with disposable files. Record the first incorrect result. Run the same case after the fix and check the outcome the user relies on. For export, read the output file and compare the source with its original bytes.

| Scenario | What to check | Tests |
| --- | --- | --- |
| A Latin purchase and a Japanese edition share an iTunes ID across US and JP | Choose JP with US first in settings. Save and reopen the draft, apply, export with `intl_keep` and check all four primary and original tags. | [One Voice](one-voice.spec.ts), [store selection](../../backend/tests/test_itunes_metadata.py) |
| Discogs lists the artist only at album level | Pair both fills the missing international role on tracks with the same solo artist. A manual choice, a conflicting spelling or a collaboration prevents automatic reuse. | [Discogs draft and apply](normalization-case.spec.ts), [matching rules](../tests/normalizationDecisions.test.mjs) |
| The artist has a saved solo confirmation | Keep both names after confirming the credit. Preserve explicit edits and distinguish them from catalog suggestions. | [Names grid](normalization-case.spec.ts), [draft decisions](../tests/normalizationDecisions.test.mjs) |
| A catalog takes time to respond | Show progress on the active control during automatic search, retry and advanced search. Remove it when the response arrives. | [Normalization](normalization.spec.ts) |
| One copy is set aside | Check both views, hidden selections, rule scope and the albums in the export plan. | [Versions](versions.spec.ts), [selection scope](review-scope.spec.ts) |
| A folder contains artwork or a booklet | Check the artwork warning before export and identify files without an identical copy before deletion. | [Export](export-return.spec.ts), [cleanup](cleanup-review.spec.ts) |

The One Voice test uses a short sample FLAC and synthetic catalog responses. It exercises the app's HTTP routes and proposal logic. The test catalog replaces the Apple request in [catalog_app.py](catalog_app.py). A live provider may change its listings independently.

From `frontend`, run `npm run build` and then `npm run e2e -- one-voice.spec.ts` to check the full export path.
