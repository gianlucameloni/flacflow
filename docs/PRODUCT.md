# FlacFlow product identity

FlacFlow helps people care for the digital music they own. A collector can
prepare a purchase, keep the edition they want, and listen on the devices
they use. They decide what happens to their files.

A first-time buyer should be able to turn a download into a well-tagged
album without learning about encoders. Someone maintaining years of
purchases on a home server needs to compare editions, repeat decisions
across a batch and recover from an interrupted job. Both should be able
to answer “Which copy am I looking at, and what will change?”

## Principles

- **Music first.** Show the album, edition and tracks involved. Include
  paths when they help distinguish copies or explain a file operation.
- **Collector first.** Start with a decision someone has to make about
  their collection. Preserve deliberate choices such as personal credits
  when offering metadata from another source.
- **Safe by design.** Keep original purchases intact during editing and
  export. Separate cleanup from export. Explain what can be recovered
  before replacing a library copy or removing an original.
- **Preview before commit.** Show the affected files, changes and
  conflicts before a write. Recheck assumptions if the files change.
  Let people review a rule once for repeated work under the limits below.
- **Local first.** Keep the core path from local files to exported copies
  usable without an online account. Say when a lookup sends information
  elsewhere and who can see data saved on a shared installation.
- **Progressive complexity.** Give the first album a clear path through
  the defaults. Put specialist choices near the decision they affect.
  A new encoder option should cost a first-time buyer no extra steps.
- **Trust through transparency.** Distinguish a measurement from an
  inference. A matching title can suggest an edition. Explain the evidence
  before asking someone to replace their copy.

## Where work belongs

Follow the object the collector wants to change. Reuse its existing
review and recovery path wherever possible.

| Collector's question | Home | Effect |
| --- | --- | --- |
| What arrived? | Inbox | Defer, ignore or mark a purchase as processed without moving files. |
| Is this the edition I want? | Workspace | Review tracks, artwork, quality and proposed edits. Applied edits stay in the local database. |
| What will I get on each device? | Export | Preview names, formats and destinations, then write and verify copies. |
| What happens to the purchase? | Cleanup | Keep, archive or explicitly delete eligible originals. |
| What do I already own? | Library | Find, compare and play existing copies. Review replacements against a purchase. |
| How do I maintain existing copies? | Tools | Check folders, compare a reference, update exports or copy music to a player. |
| Which choices should carry over? | Settings | Save reusable rules, profiles and installation preferences. |

Library can be the starting point for an existing collection. Listening,
playlists and rediscovery belong there when they help people use their
own music. A shortcut from another screen should keep the selected album
and lead to the same decision.

Keep the Inbox useful for collectors who store original purchases alongside new downloads.
Remember completed sources when the collector keeps the originals after export.
Leave partially processed folders visible. A collector can review earlier exports
or mark a purchase as processed and restore it later. These shared decisions
never grant permission to move, replace or delete files.

## Boundaries and exceptions

Keep playback and client access focused on the collection. A general
media server, streaming catalog or recommendation service would introduce
a different audience and operating model. Leave recording and mastering
to audio editors. File operations need a music-specific purpose. Before
adding another tool, explain why the existing workflow cannot do the job.

Collectors can start a check on one device and review it on another.
[Recent checks](guide/tools.md#recent-checks) shares temporary results,
including paths and tag differences, with everyone who can manage the same
installation. Completed checks stay in a separate local database for 24 hours
by default. Managers can choose a period from 15 minutes to seven days.
Keep private playlists and listening history out of these
reports. Opening a check never grants permission to replace or delete files.

Listening profiles let people keep their listening history, favorites and
playlists separate while using one collection. Every installation starts with
one profile and works without an account. Choosing a listener grants no
permissions. Anyone with access to the management interface can switch
profiles. Keep shared collections available and ask before copying anything
from browser storage to the server. A new listener must opt in separately
to recording history or sending plays to an outside service.

Last.fm scrobbling sends listening data to an outside service. It serves
collectors who already keep their listening record there. It starts off and needs
the installation owner's own API key and an authorized profile. Only plays that
start after it is turned on are sent, with track details and never paths. The
current track is announced after a few seconds, before it counts as a play. No
files change. Turning it off discards plays that are still waiting. FlacFlow ships
no Last.fm key. Scrobbling reads nothing back.

Similar albums and artists help a collector decide what to look for next. This is
a limited exception to the boundary on recommendations. A search starts only when
someone asks for it from an album or artist in their Library, and returns at most
ten results. It sends MusicBrainz IDs or the artist and album names to ListenBrainz
and MusicBrainz, never paths or listening history. FlacFlow checks those results against the
local index. Matching albums open in Library. Other suggestions link to Qobuz,
iTunes, Spotify or Tidal. The browser remembers the service the collector chose. FlacFlow does not
play, buy or download anything from them, and no files change.

Collectors who already have a Last.fm key can combine its ranking with the one from
ListenBrainz. This choice starts off and is separate from scrobbling. When it is on,
each search also sends artist names to Last.fm, never plays. Every result names the
services that contributed to its rank. Anyone who opted in to filling short lists
must turn this option on again before sending names on every search.

In album normalization, collectors can look up genres independently of their
edition choice. Only an explicit genre search sends the displayed artist and
album title to the selected services. Last.fm requires its own opt-in for this
search, separate from artist suggestions and scrobbling. Each genre names its
sources. The collector chooses which values to add or replace before applying
the draft. No playback data or audio leaves the device for a genre search.

Two cases qualify the usual review path.

- [Automatic mode](guide/automation.md#automatic-mode) lets a collector
  authorize a provider and profile in advance. Keep the originals in place
  or move them under the selected archive policy. Keep both files on a
  name conflict. Never delete originals or overwrite archive conflicts
  unattended.
- [Library maintenance](guide/tools.md#apply-structure-and-tags) can change
  an existing export without reopening its purchase. Identify the source
  of the tags, preview affected copies and state the recovery limits.

If an approved decision changes a boundary, record the use case, affected
files and safeguards here. Keep individual release plans elsewhere.

## Voice

Write as a careful listener who understands the tools. Name the action
and its target. “Remove from workspace” and “Delete original files” must
lead to different expectations in every language. Reserve interruptions
for decisions that need attention. Give a specific next step when a job
stops.

For a sharp cutoff, a useful explanation is “The spectrum drops sharply
near 22 kHz. This alone cannot establish whether the track was upsampled.”
Keep the uncertainty visible even in a short badge.

## Deciding on a change

Name the collector's task and its current home. Compare extending that
flow with leaving it alone. What extra decisions would a first-time buyer
face? What could change on disk or leave the machine? How would someone
check the outcome or recover? If the benefit requires a new product
boundary, raise that decision explicitly before implementation.

Use [DESIGN.md](DESIGN.md) to check how data moves and [UI.md](UI.md)
to choose controls and feedback.
