# Rules

The rule types available in provider rules and in the common rules, and how the initial rules are set up.

## Rule types

| Type | What it does |
|---|---|
| `tag_from_path` | Derives tags from a file or folder name with a named-group regex (`disc`, `track`, `title`…); *Only if empty* or *Overwrite* |
| `normalize_unicode` | NFC form on values (composed accents, as macOS and SMB expect), cleanup of double spaces and of leading or trailing spaces, target tags of your choice (default all). Option *Full-width → ASCII*: converts only Latin letters, digits and punctuation in full width (`Ａ１！` → `A1!`) and the ideographic space; it is not NFKC, so CJK, `㈱`, `½` and superscripts are left intact. Option to normalize tag names too |
| `split_values` | [Split tag values](#split-tag-values) on a separator you choose for specific tags |
| `canonicalize_genres` | Optional [GENRE cleanup](#standardise-genres) with your aliases, whitespace cleanup, deduplication and optional splitting on semicolons |
| `normalize_date` | Writes the date tags as `YYYY-MM-DD` (tags: default `DATE`, `ORIGINALDATE`). ISO timestamps lose the time and the zone (`2014-03-07T12:34:56.000Z` → `2014-03-07`); `YYYY/MM/DD`, `YYYY.MM.DD` and `YYYYMMDD` are converted when they are a real date. Option *Midnight of January 1st = year only* (on by default): a timestamp at `00:00` on January 1st, which is how stores write a release whose day is unknown, becomes just `YYYY`; a plain `YYYY-01-01` without a time is never reduced. `YYYY`, `YYYY-MM`, `YYYY-MM-DD` and anything the rule does not recognise are left as they are, without a warning. Multi-value tags are handled value by value |
| `normalize_keys` | Tag names in upper case (`Artist` → `ARTIST`), merging of duplicates |
| `split_total` | `3/12` → `3` + `TRACKTOTAL=12` (same for the disc); if the total exists and differs: warning |
| `strip_patterns` | Removes suffixes/text (literal or regex) from the chosen tags, e.g. `(192kHz24bit)` |
| `tag_whitelist` | Keeps listed tags and recognized original and international names |
| `tag_blacklist` | Removes the listed tags |
| `tag_replace` | Regex search and replace in values (specific tags or `*`) |
| `tag_case` | Title Case / lower case / UPPER CASE / sentence case, with exceptions; CJK text is left untouched |
| `tag_set` | Sets a tag to a value that can be a template, e.g. `{artist}`; *Only if empty* or *Overwrite* |
| `compute_totals` | when missing: `TRACKTOTAL` per disc, `DISCTOTAL`, `DISCNUMBER` (single disc or disc folder) and `ALBUMARTIST` (the main artist all tracks share; `feat.` / `ft.` / `featuring` guests, bare or in `()` / `[]`, are ignored, `A & B` is not split; the `compilation` rule runs first and wins when artists differ) |
| `parse_work_movement` | Optional [work and movement extraction](#extract-work-and-movement) from a numbered title |
| `pad_numbers` | Adds or removes leading zeros in `TRACKNUMBER` / `DISCNUMBER` |
| `picture_policy` | Keep only the front cover / remove all / keep all |
| `split_feat` | Detects guests in `ARTIST` (`A feat. B`, `A (ft. B)`, `A [featuring B]`; configurable markers, whole words, case-insensitive; optional `with`, `&`, `x`, `vs.`; also `ALBUMARTIST`). Modes: title (`ARTIST` = main artist, `TITLE` + ` (feat. B)` if not already there), ARTISTS (multi-value tag `[main, B…]`, guests separated by `,`, `&`, `and`, `e`, `、`) or warning only. It is not in the seeds: you enable it from the rules you want (with `tag_whitelist` in the common rules, put it before or add `ARTISTS` to the kept tags) |
| `sort_tags` | Fills `ARTISTSORT` and `ALBUMARTISTSORT` when missing, moving a leading article to the end (`The Beatles` → `Beatles, The`, `Il Volo` → `Volo, Il`, `L'Amour` → `Amour, L'`). The article list is a parameter (default: The, A, An, Il, Lo, La, Gli, Le, L'; `I` is left out because of names such as `I Am Kloot`, add it if you need it). Case-insensitive, the original spelling is kept; a word article needs a space after it. Multi-value tags are handled value by value, existing sort tags are never overwritten, and a sort tag is written only when an article was actually moved. Option *Also COMPOSERSORT* |
| `compilation` | Album level. When the tracks have different `ARTIST` values (a `feat.` guest does not count) and no track has an `ALBUMARTIST` (and none says `COMPILATION=0`), sets `ALBUMARTIST` to a value of your choice (default `Various Artists`) and `COMPILATION=1` on every track. When some track already has `COMPILATION=1`, makes sure `ALBUMARTIST` is set (the value other tracks have, else the configured one) and adds `COMPILATION=1` where it is missing. Single-artist albums are left alone |
| `check_consistency` | Warnings only: album tags (ALBUM, ALBUMARTIST, DATE, DISCTOTAL, GENRE, LABEL, COMPILATION) with different values across tracks, or differing only in case, spaces or Unicode form; suggests the most frequent value with the *Unify to “X”* button (unify to "X"; in the album warnings: sets the tag on all tracks in a single undoable changeset). *Missing* counts as a difference only for the chosen tags (default ALBUM, ALBUMARTIST, DATE) |
| `check_required` | Warnings only: tracks that lack the listed tags (a missing `TRACKNUMBER` blocks the export, the others are decisions) |
| `check_numbering` | Warnings only: missing or duplicate tracks per disc, inconsistent totals. A `DISCTOTAL` above the number of discs is not reported by this rule: it is an always-on album check, see [Disc total larger than the discs present](quality.md#disc-total-larger-than-the-discs-present) |

Each rule has its own form and a live test on an album in the workspace.

In the *Apply rules* preview, select *Show rule trace* to see each rule that changes tags in execution order. Each step shows the affected files and the value before and after the rule, including removals and intermediate changes that a later rule reverses. The preview runs the whole album through the rules and shows the trace for the tracks you selected.

In *Settings › Workspace › Tags*, expand *Keep tags by group* to add missing fields without moving existing required or recommended tags. New installations include recognized store IDs. Credits, copyright and descriptions are optional. Removing a field from the schema can prevent a future scan of exported files from recovering it. A custom whitelist still uses its own list.

With *Use the tag schema* enabled, the whitelist preserves all three lists in *Settings › Workspace › Tags*, along with the tags FlacFlow’s tools manage. A missing required tag raises a warning and a missing recommended tag appears as a note. New installations keep publication identifiers, source aliases and mastering information when present. Upgrading leaves your schema unchanged. In *Settings › Workspace › Tags*, expand *Keep publication metadata supplied with the files* to review and add missing tags. Save your changes to apply them to rules that follow the schema. Manual whitelists keep their own lists.

## Strip patterns

Open *Settings › Workspace › Rules › Common rules › Strip patterns*.
Each row has a checkbox for each tag. The initial rules target track titles
(`TITLE`). Existing rules keep their configured tags.

To change *Happier Than Ever (Explicit)* to *Happier Than Ever*, add
`(Explicit)` and check `ALBUM` on that row. Leave `TITLE` checked if you
also want to remove it from track titles. Use the checkbox in a column
heading to select or clear that tag for all patterns. A row with no tags
has no effect.

*Add tag to all patterns* adds a column for a custom tag. Clear the boxes
for any rows that should leave that tag alone. You can edit the list as
text when all patterns target the same tags.

Patterns run from top to bottom. Put longer matches first, such as
`(Album Version (Explicit))` before `(Explicit)`. Literal matches ignore
case and can occur anywhere. To match only a suffix, use a regular
expression such as `regex:\s*\(Explicit\)$`.

## Split tag values

In *Settings › Workspace › Rules*, add *Split tag values* to one provider or to *Common rules*. Choose the tag names and one separator per rule. The rule starts with `GENRE` and a semicolon. For `Pop, Rock`, select *Comma* to write two FLAC comments, `GENRE=Pop` and `GENRE=Rock`. Existing values stay in order. When splitting, FlacFlow trims spaces, skips empty parts and keeps the first copy of each exact value.

Use a separate rule for credits such as `COMPOSER` if they use another separator. Check that the whitelist keeps those fields. A comma can split a name like `Doe, Jane` and a slash can split `Pop/Rock`. Review the changes in *Prepare album* before applying them. Put this rule before *Standardize genres* to apply aliases to each genre. Neither rule runs on a new installation until you add it.

## Standardise genres

In *Settings › Workspace › Rules › Common rules*, add *Standardise genres* to enable it. The rule starts with an empty alias list. Enter one literal pair per line, for example `Hip Hop = Hip-Hop`. Matching ignores case and folds repeated spaces. Map each spelling directly to its final form. Conflicting or chained aliases are rejected.

The rule trims whitespace and keeps the first occurrence of each genre, ignoring case when comparing duplicates. Turn on *Split on semicolons* to convert `Jazz; Soul` into two values before matching aliases. Slashes and commas stay intact, so `Pop/Rock` remains one value. Unfamiliar genres are kept. Use *Apply rules* to preview the changes and *Undo* to revert the application. The [side panel](workspace.md#genre-suggestions) can also suggest a single correction without adding a rule.

## Save a replacement from the tag grid

In the grid’s *Find and replace* dialog, choose a single tag and check the preview on the current rows. Select *Save as provider rule…*, choose the provider, and confirm with *Save provider rule*. The rule is added to the end of that provider’s list and runs on the target tag when you next apply the provider’s rules. To edit the current rows immediately, use *Apply* in the replacement dialog.

## Extract work and movement

Add *Extract work and movement* to the Common rules to split titles like `Suite: II. Adagio` or `Score: 2. Departure`. The rule expects a single colon followed by a space, a positive number (one to three decimal digits or uppercase Roman I–XCIX), a period and a space. It fills `WORK`, `MOVEMENTNUMBER` and `MOVEMENT` only if all three are absent. It leaves `TITLE` and `GROUPING` intact. The rule skips unnumbered titles and multiple title values.

Add the fields to *Keep* if your pipeline uses a whitelist. Review the rule trace in *Apply rules* and use *Undo* to revert the application. For playback on a portable player, see [Works, movements and score cues](destinations.md#works-movements-and-score-cues).

## Pattern builder

The pattern builder opens from the `tag_from_path` form with *Build from the file name*.
In the dialog you pick an example from the open workspace (file name, folder or path, according to *Apply to*, apply to), select
a part (by dragging, by double-clicking a block of digits or letters, or with the arrow keys
and Shift+arrows) and assign it to Disc, Track, Title, Artist, Album, Year or another tag; the
rest stays literal. The app generates the regex with named groups (`\d+` for disc and track, `\d{4}` for
the year, `.+?` for text and `.+` for the last text group, with `^…$`) and shows the preview on all
files of the album or workspace: the extracted values and the files that do not match, highlighted.
*Generalise the separators* makes spaces, hyphens and `_` interchangeable. *Use this regex* fills in the
rule field (it is then saved with *Save*).

## Initial providers and common rules

Initial providers: OTOTOY, Bandcamp, HDtracks (`tag_from_path` regex on the file name), Qobuz (empty).
The initial common rules normalizes Unicode (NFC) and spaces, normalizes tag names, splits `3/12`, strips suffixes like `(Album Version)`, writes dates as `YYYY-MM-DD` (`normalize_date`),
keeps only the essential tags, computes totals and checks album consistency and required tags.
On existing installations a migration adds `normalize_unicode` (first) and
`check_consistency` (before `check_required`) to the common rules if they are missing.

`normalize_date` sits right before `tag_whitelist` in the seeded common rules. On existing installations a migration inserts it there (at the end when there is no
`tag_whitelist`), enabled and with its default parameters, if the common rules have no `normalize_date` yet; the downgrade removes it.

New installations get `compilation` (before the whitelist) and `sort_tags` (after `compute_totals` so newly filled album artists get sort keys) enabled in the common
rules, and the whitelist also keeps `COMPILATION`, `ARTISTSORT` and `ALBUMARTISTSORT`. Existing installations are not
changed: *Settings › Workspace › Rules › Common rules* shows once a card, "New rules available: Compilation, Sort tags", with
*Add to the common rules* (places compilation after the whitelist and sort tags after totals, when present) and *Dismiss*. The choice is
remembered.

The seeded whitelist also keeps `LYRICS` and `SYNCEDLYRICS`, the tags filled by *Fetch lyrics…* (see [Lyrics](workspace.md#lyrics)). A migration adds them to the
`tag_whitelist` rules that already exist, if they are not in the list; if you build your own whitelist, add them or the next time the rules are applied removes the lyrics.

The whitelist always keeps [international titles](workspace.md#international-titles), including
`ARTIST_INTL`, `ALBUMARTIST_INTL`, `ARTISTS_INTL`, `ALBUMARTISTS_INTL`, `ALBUM_INTL` and `TITLE_INTL`.
*Find and replace* and *Normalize Unicode* skip these fields when applied to all tags.
FlacFlow updates the international artist lists when you change the credits.

## See also

[Providers and provider detection](workspace.md#providers-and-the-common-rules), [Export templates](templates.md).
