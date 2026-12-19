# Export templates

The template syntax used for export paths, the functions available and how each path segment is sanitized.

The template describes the path of each file (without the extension, which is added).

| Element | Example | Meaning |
|---|---|---|
| Variable | `{album}` | Tag value (case-insensitive) or derived variable |
| Number format | `{track:02}` | Zero-padding |
| Fallback | `{albumartist\|artist}` | First non-empty value |
| Conditional | `{multidisc?Disc {disc}/}` | Text included only if the condition is true / non-empty; may contain variables |
| Negation | `{!multidisc?…}` | The opposite |
| Literals | `[`, `]`, `(`, `-` | Plain text; `{{` and `}}` for literal braces |

Derived variables: `year` (first 4 digits of `DATE`), `disc`, `disctotal`, `track`, `tracktotal`,
`multidisc` (true if the album has more than one disc), `compilation` (true when the tags have `COMPILATION=1`, also `true`
or `yes`; use `{compilation?Compilations/}` to put compilations in their own folder), `ext`, `provider`, `samplerate`, `bitdepth`.

International titles (see [International titles on export](export.md#international-titles)): `title_intl`, `album_intl`, `artist_intl`, `albumartist_intl` (the value of the matching
`*_INTL` tag, empty when the track has none) and `title_orig`, `album_orig`, `artist_orig`, `albumartist_orig` (the original, whatever the destination option). `{title}`, `{album}`, `{artist}` and `{albumartist}`
follow the destination's *International titles in exported files* option. A path that should always have the international name when there is one: `{album_intl|album_orig}`.

Default template and result:

```
{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}
→ Ryuichi Sakamoto/[1983] Coda/01. Coda.flac
→ Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.mp3
```

- `{year?[{year}] }` adds `[1983] ` only if the year is present.
- `{multidisc?Disc {disc}/}` creates the `Disc N` subfolder only for albums with more than one disc.

## Ready-made naming templates

In *Settings › Export › Export profiles*, open *Ready-made naming templates* under a destination’s path template. The examples show the same track with and without the year at the start of the album folder name. The third option adds an A–Z folder above the artist. Each example includes a disc folder because the sample album has two discs.

*Use template* puts the selected template in that destination’s draft. Edit it in the path template field if needed, then save. With a workspace open, the live preview also shows how it renders on your tracks.

## Functions

A variable can be followed by functions after a pipe, chained left to right (`{artist|initial|upper}`).
They run before the path is sanitized, so the sanitization still applies to the final value of each segment.

| Function | Example | Result |
|---|---|---|
| `upper`, `lower`, `title` | `{artist\|upper}` | `THE BEATLES`; `title` gives Title Case |
| `left:N`, `right:N` | `{artist\|left:1}`, `{album\|right:4}` | First or last N characters (N from 1 to 255) |
| `replace:old:new` | `{title\|replace: (Remastered):}` | Replaces every occurrence of `old` (not empty); `new` may be empty |
| `regex:pattern:replacement` | `{title\|regex:\s*\(.*\)$:}` | Python regular expression; `\1` in the replacement is group 1 |
| `pad:N` | `{track\|pad:3}` | Zero-pads a number to N digits (up to 20); other text is unchanged |
| `initial` | `{artist\|initial}` | First letter for A-Z folders, skipping a leading article (`The`, `A`, `An`, `Il`, `Lo`, `La`, `I`, `Gli`, `Le`, `L'`, `Un`, `Una`, `Uno`); digits give `0-9`; accents are dropped on Latin letters; other alphabets are kept as is |
| `first` | `{genre\|first}` | First value of a multi-value tag (use it first in the chain) |
| `default:Text` | `{artist\|default:Unknown}` | `Text` when the value is empty |

- Fallbacks and functions mix: in `{albumartist|artist|initial}` the fallback chooses the value (`albumartist`, otherwise
  `artist`) and `initial` transforms it. A variable after a function is used when the value so far is empty.
- A pipe segment that is a function name (after the first segment) is a function; anything else is a fallback variable.
  To read a tag that is named like a function (a tag called `FIRST`, say) write `{tag:first}`.
- Arguments are separated by `:`. To use `:`, `|`, `}`, `{`, `?` or `\` inside an argument put a backslash before it
  (`{title|replace:a\:b:c}`); a backslash before any other character is kept as it is (`\d` in a regular expression).
- Multi-value tags are joined with `, ` before a function runs (except `first`).
- Mistakes (wrong number of arguments, a number that is not valid, a regular expression that does not compile) are
  shown as errors with their position in the live preview, in Settings › Export › Export profiles and in *Apply structure*; the list of functions is under the template field.

## Path sanitization

In *Settings › Export › File names*, two switches control how export and restructuring
format paths. Both are on by default. They leave the tags in your files alone.

- **Remove trailing dots** turns `[2017] Your Name.` into `[2017] Your Name`. Turn it off
  to keep the dot on file systems that support it. Check the share and the devices you use
  to read it, since Windows and some SMB shares may shorten or reject the name.
  A track named `Your Name.` then becomes `Your Name..flac`.
- **Replace repeated spaces** turns two or more spaces into one. Leading and trailing
  spaces are always removed.

By default, FlacFlow replaces `/ \ : * ? " < > |` with their fullwidth equivalents
`／ ＼ ： ＊ ？ ＂ ＜ ＞ ｜`. For example, the artist tag `AC/DC` produces one folder named
`AC／DC`. A slash in the template itself still separates folders.

Edit either the replacement or its Unicode code. Changing one updates the other.
For example, enter `U+FF0F` for `／` or `U+0020 U+002D` for a space followed by a hyphen.
Clear either field to remove the original character. You can edit all nine replacements
and add or remove custom rows. Duplicate characters and invalid codes block saving.

FlacFlow keeps your saved table when you upgrade. To switch to the new defaults,
choose **Defaults** and save. This also removes custom rows and turns both switches on.
Check the preview before exporting or applying a structure. Changing the table alone
leaves existing files in place.

The dot row applies only to template values made entirely of periods. For example,
a track titled `...` becomes `01. ．．．.flac` with the template `{track:02}. {title}`.
The TITLE tag stays `...`. The rule leaves `A.B` and the separator after `01` alone.
Edit the replacement (`．`, U+FF0E) or clear it to disable this rule. A custom rule
for all periods takes precedence. Both export and *Apply structure* use these settings.

FlacFlow removes control characters, skips empty or dots-only segments and limits each
name to 255 UTF-8 bytes including the extension. A segment that starts with `.` (hidden folders/files) has its leading dots
replaced by `_`. If the value of a non-empty variable becomes empty after sanitization (for
example `...` with the dot rule disabled), the track gets a blocking error in the preview instead of silently losing the segment. The live previews under the template fields (Settings › Export › Export profiles, *Apply structure*) show real tracks.

Export paths are always normalized to NFC (even if the tags are NFD), and name collisions
are checked on case-insensitive NFC keys.

## See also

[Export](export.md), [Apply structure](tools.md#apply-structure-and-tags), [Settings](settings.md).
