# Tools

Use Tools to [check tag coverage](workspace.md#tag-coverage-and-online-fill) in an open workspace, compare files, check folders, apply structure and tags, copy to a player or open export history.
You can open any tool from the menu or *All tools*. If Compare or Tag coverage
needs a workspace, follow the link to open one.

Open a tool from the *Tools* menu or see the available tools under *All tools*. The old `#/compare`, `#/export?view=verify` and `#/export?view=history` addresses redirect to their current pages.

## Recent checks

Start a check on your phone and open *Tools → All tools → Recent checks* on
another device connected to the same FlacFlow server. Choose a check by name
and start time. The jobs bar shows progress while you use other pages. Closing
the page leaves the check running. Choose *Stop* to interrupt it.

The list includes checks of indexed files, export audits, comparisons with
existing audio and previews for Export, Cleanup and transfers to a player.
Anyone with management access can see these results, including paths and tag
differences. An export audit opened here is a report. To prepare replacement
copies, review the current plan in Export.

By default you have 24 hours from the end of each check to reopen it. Change
this period in [Settings → System → Performance](settings.md). The server
keeps the latest 20 reports (including player transfer previews) and the latest
20 Export and Cleanup previews. New results can therefore displace older ones
before they expire.

Completed results survive a server restart. Checks still running when the
server stops need to start again. FlacFlow removes expired results automatically
from `recent-checks.db` in the configuration folder. Configuration backups
exclude this file. Keep the same workspace open for checks that use it. Opening a result never starts a transfer or confirms a deletion.
Recheck files if you change the collection or reconnect a drive.

## Library

Open *Library* in the main menu, even with no workspace open. Choose *Add folder*
and pick an export or reference folder. If you have a FLAC collection and a
smaller copy for your phone, start with the FLAC folder. Indexing both gives
you a separate result for each copy.

Open *Library home* for the album of the day. Play it, add it to the queue,
or choose *Surprise me* to play a random album. Pick a genre or decade to
browse matching albums. *Recently added* uses the first scan date. Albums
indexed before FlacFlow started recording that date stay out of this list.
Refreshing a folder keeps the date. Removing the folder and adding it again
creates new entries.

In *Settings → Library → Home and browsing*, choose whether the Library opens on Home or
goes straight to browsing. Move sections up or down and hide any you don't
use. These choices and your local favorites belong to this device.

*Continue listening* shows your current Library track and position. With
profile history enabled, it also offers the first unfinished track of each
partly played album. *Rediscover* looks for albums last played at least 30
days ago. *Still to explore* lists albums without a play in the retained
history. Excluding this browser hides these suggestions.

Choose *Artists* to see an artist’s albums by year. In the cover grid, use the
slider next to search to resize the covers. Your browser remembers the size.
Play an album from its cover or open it to inspect individual tracks.

Search for a track, guest, album or edition. You can use names in the original script
or their international forms if both are in the files. Refresh an older index once to
pick up the additional tags.

Pick several values in a filter to include any of them. A second filter narrows the
results. For example, choose *Jazz* and *Fusion*, then *FLAC*. Use the browser’s Back and Forward buttons to retrace your steps through artists,
tags, folders and views. The browser remembers the search, selection and scroll
position for each visit in this tab. Switch between album
covers, a list of albums and a track table without losing your filters. Use *Save view* beside *Filters*
to repeat the search in this browser. On a small screen, open *Views* first. Open *Smart playlists* to play any saved view.
Every time you start it, FlacFlow runs the search again across the whole index.
Newly indexed tracks that match the filters join the playlist automatically.

Select albums or tracks to show playback and queue actions above the player.
You can keep scrolling to select more results. *Clear selection* closes the bar.

Open an album to play the matching tracks or the whole record. Select a track
to see its tags, audio details and file path. You can bookmark the page with
that track open. Go back to the library to pick up your search where you left off.

Select an artist in the album heading or track list to search for that name.
The heading shows genres present on more than half the tracks. A count such as
*8/9* means eight of nine tracks carry that genre.

In *Metadata*, search by tag name or value. In *List*, choose a category and combine it with a filter.
For example, *Artistic credits* and *Partial* show a choir credited on some songs.
*Different* compares the ordered values on tracks that carry the tag.
*Custom* covers keys outside the built-in categories, even when your schema requires them.

*Issues* shows missing required tags and conflicting values for fields marked as album-wide in your tag schema.
*Notes* flags recommended tags present on only some tracks. A partial credit alone needs no correction.
Expand a tag to see which tracks share each value. Unreadable files are excluded from these checks.
In *Matrix*, choose columns and compare tracks side by side. Highlights mark missing required values and
album values that differ from the majority. An info icon marks missing recommended values.
Select a cell to inspect the track.

*Files and information* lists audio files and companion files such as booklets
and cover images. FlacFlow reads tags from the audio files when you inspect
a track, metadata or files. If a file has changed or is offline, you can still
see indexed details. FlacFlow excludes unverified tracks from comparisons.
Inspecting and copying values leaves your files unchanged.

After an export, FlacFlow refreshes the indexed
export folders it wrote to. It reuses metadata for unchanged files. If you add or
move music outside FlacFlow, choose *Refresh index* in *Indexed folders*.
Expand *Indexed folders* to choose a folder and see its counts alongside the
library totals. Each main artist counts once in the total, even if they appear
in several folders. Albums and tracks count each indexed copy.

FlacFlow keeps a SHA-256 checksum for each indexed file. For unchanged files
that FlacFlow exported, it reuses the checksum from the verified export. It has to read
other files in full the first time, which can take a while on a NAS. Later scans
reuse the saved checksums, including after a server restart. A file moved to another
disk is read again. Refresh while the original files are still available, before
moving storage.

If a file changes on disk, open the album to see why it cannot play. Check
the mount and folder permissions before refreshing. A byte-for-byte copy at
the same path keeps its track ID after refresh if FlacFlow can verify it
against the saved checksum. Playlists, favorites and listening history keep
their links. Editing tags changes the file and gives it a new ID. Refreshing
cannot recover links to IDs that a previous scan already replaced.

A track can play while its path, size and modification time match the index.
Network and pooled storage, such as an Unraid share, can assign new device and
inode numbers after a restart or when files move between disks. Your library stays
available when that happens. If you edit a file with a tool that preserves both its
size and modification time, refresh the index to pick up the new tags.

If the folder's device or inode has changed, the next refresh logs the old and new
numbers and looks for the indexed tracks. If it recognizes none, the previous index
stays in place. Check the mount before trying again. If only some are missing, for
example because one disk is offline, they stay in the index as unavailable. Reconnect
the disk, or [remove the missing tracks](#remove-missing-tracks-from-the-index) if you
deleted them. Removing a folder and adding it again assigns new IDs.

After a scan ends, you can close its message. It stays closed in this browser
after you reload the page. A new scan can show its own message.

The *Remove from index* button beside a folder forgets the entire folder and
leaves its files on disk.

When you open a new purchase, the workspace checks the last scan for possible
matches. Expand the notice to see up to 12 matches per album and open the copy you
already own. The same artist and title can appear on different masters.
An audio match uses the checksums in the FLAC headers. For a fresh check
of decoded audio across a folder, use [Folder check](#folder-check).

Choose *Check indexed files* to see paths that have changed or gone offline and
possible duplicates with matching FLAC audio signatures. The check leaves the index
and files untouched. Use the *Missing* filter to find incomplete tags or missing artwork.

### Credits

In Library, open *Metadata* and expand *Credits* to see artists and engineers by role. Names shared by the whole album appear once. Expand a name with a track count to see where it appears, or open a single track for its credits. The panel reads local tags on demand. A mastering engineer credit alone cannot identify a remaster. For separate credit values use FLAC or ID3v2.4. The ID3v2.3 export joins multiple names with a slash.

### Editions and preferred copies

FlacFlow checks original and international album names when looking for related copies. A shared store album ID can also suggest a comparison. The first supported store fields are QOBUZ_ALBUM_ID, QOBUZ_ALBUM_NUMERIC_ID and QOBUZ_TRACK_ID. Each ID has its own scope. An album ID must agree across all tracks. These comparisons run locally, without contacting the store. A later scan can recover only what remains in the exported files.

After upgrading, refresh indexed folders to read publication tags from existing files. In an album, open *Metadata → Release details* to see each source tag, including aliases. A missing value on some tracks or conflicting values remain visible. In Workspace, *Compare purchase* puts the two releases side by side. A shared barcode or Discogs release ID suggests a comparison without joining albums.

Open *Compare track lists* inside *Manage editions* or *Compare purchase*. The two columns
show the track order, duration and format of each copy. A positive time difference means
the track on side B is longer. Filter by *Renumbered* to find tracks that moved, or by
*Musical differences* to skip changes in numbering and format alone.

FlacFlow checks FLAC header signatures, recording and store IDs, then position and title.
Original and international titles count too. An ISRC can span different masters.
When a title adds a version name, such as *Night (Acoustic Version)*, FlacFlow can suggest
a comparison with *Night*. It checks artists, duration and nearby matches for context.
Two tracks can share a base title and still be different recordings. Open *Evidence and
pairing* to inspect identifiers, mastering notes and credits. Ambiguous candidates stay
under *Needs review*.

Use *Listen A/B* to compare the same time range on both sides. Choose a start and length,
then start the loop. If the recordings have different lead-ins, the music can be out of
sync. Closing the player releases the loop and resumes the previous queue if it was playing.

Suggestions stay separate from the paired count until you choose *Pair tracks*.
To correct a pair, open *Evidence and pairing* and choose another track. Unpair a track
first if you need it for a different row. In Library, corrections last until you reset
or close the comparison. In Workspace, check the selected tracks before *Save pairing*.
A suggestion alone never selects a file for replacement.

In *Albums*, *Group formats* shows compatible exports of each edition on one card.
For example, *LUX* has 15 tracks on *Standard Edition* and 18 on *Complete Works*.
With FLAC and MP3 exports of both, you see two cards. Choose separate formats to see all four copies.

Open an album and choose *Review* beside possible editions, or *Manage editions* for an existing group. When the only suggestions are formats already available for playback or previously dismissed matches, open *Files and information* to compare copies or restore suggestions. Switching formats leaves grouping unchanged. When the review lists several formats together,
your decision applies to all listed copies on both sides. Clear *Apply the decision to all listed
formats of each edition* to review copies individually. Partial exports stay separate for review.
If the track counts differ, look under *More options* for the same-edition choice. Check the folders and track lists before linking them. Choose *Add as another edition* for a release with a different track list or master, such as an Expanded Edition. Use *Same edition, different copy* for a second resolution or format of the same release. A higher sample rate alone says nothing about the master. *Different album* hides a suggestion. You can restore it later or use *Separate album* to undo a link.

Turn on *Group editions* in the album browser to see one card per confirmed group. Turn it off to browse individual albums again. Search results use a matching edition, so a bonus track can take you straight to the expanded release. Switching editions changes the artwork, tags and complete track list. When copies of an edition have different mastering notes, choose *Mastering* before choosing the resolution and format. The notes come from `MASTERING`, `REMASTERDATE` or an explicit remaster label in the edition or album title. An unknown mastering stays unspecified.

Grouping applies to the shared index. *Prefer for my profile* chooses a copy for your own listening profile. If it is unavailable, open the album and select an available copy yourself. Changing the preference leaves existing queues, playlists, history and files untouched. FlacFlow retains the title and file identity of a linked copy when you remove its folder. A new scan can reconnect it when the complete set of files matches unambiguously.

### Remove missing tracks from the index

For an unavailable album, open it or select it and choose *Review missing files*.
You can also select individual tracks. For a library-wide review, choose
*Check indexed files* in *Indexed folders*, then *Review missing files*.

Check the paths before choosing *Remove from index*. FlacFlow checks them again
and removes only confirmed missing entries. If a folder is offline, reconnect it
first. Changed files need *Refresh index*. An album disappears when its last
indexed track is removed. Your files, playlists and listening history stay intact.
Playlist entries may become unavailable. If music returns later, refresh the
folder and add the new entries to your playlists.

### Compare a purchase

Expand the library notice in the workspace and choose *Compare purchase*. Each row pairs at most one library track with a purchase track. A matching FLAC header is evidence about audio. A shared edition ID, position or title alone does not establish an audio match. Unpair a track before assigning it elsewhere. Expand a row to compare the tags on each side, including fields present on one side only. Opening a comparison reads available FLAC and supported lossy file tags on demand. Check the artwork thumbnails above the tracks. File lists include artwork and documents next to the tracks.

*Save pairing* keeps the selection in the workspace. *Skip by default* leaves this purchase unticked when exporting the whole workspace. *Keep both* suggests a new folder suffix. Enter the suffix, choose an export profile and select *Preview paths* to see the proposed filenames, conflicts and any missing tags. The preview uses the formats enabled in that profile. Check the final selection in Export before writing. A manual selection can override these defaults. If the files change or a root goes offline, refresh the index and compare again.

### Complete an existing album

Choose *Preview additions* in a comparison with an indexed export. Pair at least one track first. Check the target folder and select the missing tracks, external artwork or documents to add. The audio extension must match the indexed tracks. Converted lossless sources are added as FLAC. Supported lossy files are copied without re-encoding. The preview uses the source filenames. It marks existing names as conflicts. You can choose only the booklet or artwork. Confirm the same edition only after checking track positions and release information.

FlacFlow verifies the audio, tags and supported pictures before publishing each new track. Lossy copies use the front cover. Existing files are left untouched. For separate editions use *Keep both* and review the regular Export preview. For interrupted additions, refresh the index and preview the remaining files again. Reverse verified additions from *Library activity*. Adding files never authorizes cleanup of the purchase.

### Replace selected files

In *Compare purchase*, check each pairing and expand *Controlled replacement*. Choose the audio, tags or embedded artwork you want from the workspace. Leave tags unchecked to keep personal metadata. When you select tags, workspace values win and fields missing from the workspace stay in place. Expand *Personal fields to keep* and tick any library fields to preserve across the selected tracks. Changing the selection requires a new preview. Selecting artwork replaces all embedded pictures, including when the new set is empty.

Choose *Preview replacement*. Review the paths, changed fields and recovery space, then select individual files. A paired MP3 can become a FLAC when you choose workspace audio and the new path is free. Existing external artwork and documents can be selected separately. Tracks without a match stay in place. Confirm the edition and replacement before applying. Review external playlists if a filename changes.

### Library statistics

Open *Library statistics* to explore all indexed exports. The album, track,
main artist and duration totals count equivalent formats once, preferring
FLAC. Choose the release decade or the original decade. An absent date stays
unknown. A track with several genres counts in each genre.

The storage section counts each audio file, including the MP3 copies of FLAC
albums. Switch between file counts and bytes. The totals come from the last
scan and exclude external covers, playlists and filesystem overhead. Refresh
older indexes once to read original dates and bitrate data.

Select a bar to start a new filter. Add other filters and save the view to
play the matching tracks later.

### Browse by artist, tag or folder

*Artists* opens with *Album artist* selected unless you already chose a view.
It groups music by the names in `ALBUMARTISTS`, falling back to `ALBUMARTIST`.
Choose *Main artists* to include track artists, even on tracks without an
album artist. *Guest artists* shows featured performers.

Choose *All credits* to see each name across roles. Select the
name to find all appearances or a role to see only those tracks. For example,
a composer may also appear as a producer on a different album.

The index uses the names in the exported files, including original and
international variants where present. It can pick out an individual name in
a bilingual credit such as 陣内一真 (Kazuma Jinnouchi), RADWIMPS. Punctuation
alone doesn't split a band name. Two people with the same written credit can
appear together. Refresh older folders to read the additional credits.
 In *Tags*,
pick a sequence such as *Genre → Album artist → Year* or *Composer → Work →
Performer*. Click a value to narrow the results. Use the breadcrumbs to go back.
The *Folders* view follows the directories on disk. Switch to *Tracks* for a
list of the songs that match your choices.

### Choose a playback format

Library groups matching exports by default. If you have an album in FLAC
and MP3, you see one album and one row per track. Artist and tag counts
follow this view. In *Tracks*, the highlighted format is the one the Play
button uses. Choose another format on the row to play that copy once.

*Audio quality* shows the sample rate and bit depth for FLAC. For MP3 it
shows the bitrate, encoding mode (CBR, VBR or ABR) and sample rate when
available. A VBR track shows its average bitrate. Open an album to compare
formats. Each format shows only the details shared by all its tracks.

Set *Preferred Library format* under *Settings → Library → Playback*.
The choice stays on this device. *Automatic* prefers lossless files.
Choosing MP3 keeps FLAC-only albums in the results. The *Format* filter
limits the results to the formats you select. Open an album to change
the copy for that visit. Existing queues, saved tracks and Subsonic device
preferences keep their own choices.

Use *Formats → Show every format* to inspect separate copies.
Folder totals and storage statistics always count the indexed files.
If FLAC and MP3 files sit side by side in the same album directory,
refresh the folder once so the index can separate the copies. Exports in
separate directories already work with the existing index.

FlacFlow compares the artist, album, edition details, numbered positions,
titles, credits and durations. A shorter copy can supply individual tracks
when every position matches a longer copy. The remaining tracks play from
the longer copy. Conflicting editions, ambiguous positions, multiple copies
in the same format and reference folders stay separate. Matching tags do
not establish that the masters sound alike. Grouping leaves files untouched.

### Listen and manage the queue

Open *Now playing* in Library or click the title in the player bar. Use *Play next*
to put a track after the current one and *Add to queue* to put it at the end.
Drag a queue entry by its handle or use its arrow buttons. Each copy of a repeated track moves independently.
Choose *Lyrics*, *EQ* or *Audio* beside the queue. Drag an EQ point or use the arrow keys to change its frequency and gain. The curve includes the preamp. Open *EQ presets and controls* for exact values.
Hide the panel for a larger cover. In full screen, move the pointer or press Tab to reveal the controls.
Shuffle by album to keep discs and tracks together.

The browser remembers your Library queue and position. Playback resumes paused
after a reload. You can listen to a workspace track or an export preview and
return to your Library queue. Open the lyrics, EQ and spectrum controls from
*Now playing*. Media keys work in browsers that support Media Session.

ReplayGain is off by default. Choose track or album gain to use existing loudness
tags during playback.

*Gapless playback* is on by default for consecutive mono or stereo FLAC
tracks in a Library queue. It schedules the next track at the end of the
current one. Pauses recorded in the music stay intact. Change this setting
in *Now playing* or *Settings → Playback* on each device.

The player prepares one track ahead during the last 15 seconds. Each FLAC
must fit within 48 MiB on disk and 96 MiB of decoded audio. The player
uses standard playback for larger files, other formats and browsers that
cannot decode the FLAC in time. You may hear a pause in those cases.
Workspace playback and export previews use standard playback.

### Listening profiles

Every installation starts with *Default*. You can listen without creating an
account. To keep your plays separate from someone else's, open *Settings →
Library → Listening profiles* and choose *Add listening profile*. Both of you
see the same music. Anyone who can open FlacFlow can switch profiles and
manage them. Keep the management interface private.

With two or more profiles, choose a listener in Library or *Now playing*.
The browser remembers your choice. A new browser starts with the default.
If you switch during a track, the track stays with the person who started
it, even after a pause. The next track uses your new choice. The queue and
audio settings stay on the device.

Use *Private listening in this tab* in the player to stop sending listening
reports and Last.fm announcements and skip new entries in the browser's
recent list. Reloading the tab ends private listening. Earlier reports and
queued submissions can still reach Last.fm. This setting leaves the queue
and other devices alone.

*Profile details* lists linked devices and counts your saved plays, favorites
and playlists. Before deleting a profile, choose a different default and
reassign or revoke its devices. Deletion removes these records permanently.
It leaves shared collections, browser data and music files in place. The
original profile can be renamed and stays available for older clients and
Last.fm. Existing listening history stays together there and may include
plays by several people.

### Playlists and favorites

Save the queue as a named playlist in *Now playing*. The playlist keeps the
order and repeated entries you choose. You can rename, replace or remove it.
*Save playlist in this browser* and *Add to favorites* use this browser's storage.

Use *Save queue to profile*, *Copy to profile* beside a browser playlist
or *Add to profile favorites* to keep indexed exports with the selected
listener. Find them in *Library → Profile collections* and on Subsonic
devices linked to that profile. Browser lists stay local until you copy them.

Choose *Share queue as playlist*, *Share a copy* beside an existing playlist, or
*Add to shared favorites* to save indexed exports on the FlacFlow server.
Open *Library → Shared collections*. Choose *Shared playlists* to play, edit
or remove a playlist, or *Shared favorites* to manage favorite tracks. The same collections are available to other FlacFlow
browsers and Subsonic devices configured for shared collections. A playlist you share as a copy
has its own name and entries. Shared collections accept indexed exports.
For a playlist or favorite that includes reference tracks, use browser storage.

Download a playlist as M3U8 for a player that can read the same paths. If FlacFlow
runs in Docker, these are container paths. Check the skipped count for tracks that
moved, changed or went offline. The playlist contains paths and no audio.
The server prepares up to 50,000 entries per request. Keep the download page
open. Your private playlists stay out of *Recent checks*.

### Listening history

Open *Library → Listening history → Listening privacy* and enable server
history for the selected profile. Each new profile starts with recording off. The server stores listening dates, track details and
time measured by the web player in the FlacFlow database. Browser playback is
measured while indexed music advances. Pauses, seeks, previews and workspace
playback are excluded. Your browser's recent list and queue have their own
local storage.

*Recent plays* shows the file format saved with each new play. For Subsonic,
*Source* identifies the indexed file reported by the player. A transcoded
stream or offline copy may use another format. Older plays without a saved
format keep their original details.

*Listening statistics* ranks artists, albums and tracks by plays over the
selected period. Plays without a measured duration count toward plays only.
A note under *Measured time* tells you how many.

The calendar shows the current month and the previous two, independently of
the selected period. Use the arrows to browse retained history (up to 365 days).
Hover over a day, focus it with the keyboard or tap it to see plays and measured
minutes. Dates outside the available history are dimmed.

The time zone beside the calendar applies to daily, hourly and weekday charts.
Docker uses the configured `TZ`, and Desktop uses the system time zone. If the
configured zone is invalid, FlacFlow uses UTC. Changing zones regroups the
plays without changing their recorded timestamps.

The percentage counts distinct indexed
albums played in the period. Genre counts compare its two halves. A track
with several genres counts toward each. Only retained plays are available.
Equivalent format copies group together when the index identifies the same
edition. Repeated plays still count separately. *Rediscover* offers tracks with
no retained plays, tracks last played more than 30 days ago, and unfinished
tracks and albums. Profile and shared favorites saved at least 30 days ago also appear
if they have no recent play. A web play completes after at least 90% of the
track has been heard.

Use *Listening privacy* to exclude this browser or individual Subsonic devices,
stop recording, change the retention period, or clear the selected profile’s history.
Remove individual plays from *Recent plays*. Recording starts off. New
configurations keep plays *Forever* once you enable recording. Existing
installations keep their saved duration. To set a limit, choose *For*, enter
1 to 365 days and save. Confirming a shorter duration immediately deletes
older plays. FlacFlow also checks for expired plays at startup and daily,
even after you turn recording off.

Choosing *Forever* stops automatic expiry. It cannot restore deleted plays.
The calendar and charts still cover at most one year. Older plays remain
available in *Recent plays* and count toward rediscovery.

Before reverting to a version that only supports 1 to 365 days, back up
the configuration database. Older versions can interpret *Forever* as a
zero-day limit and delete listening history at startup.

In *Recent plays*, the **FlacFlow** badge marks web and desktop playback.
The **Subsonic** badge marks plays reported by a client. These count as plays,
but the report omits listening time and completion, so the row shows neither.
A now-playing notice, stream request or download alone does not count.

If a Subsonic play is missing, check the device's listener and *Listening
privacy*. Refresh the provider in the player after a Library scan. Search
the server logs for `Subsonic scrobble`. Error 70 means the track is no
longer available to that device. Error 10 means the request was invalid.
Check the phone clock if a timestamp falls outside the listening window.
At INFO level the server also reports disabled history, excluded devices
and duplicate submissions. DEBUG includes now-playing notices. These
diagnostics omit track names, paths, device identifiers and credentials.

### Scrobble to Last.fm

FlacFlow sends plays to Last.fm only when you use the original listening
profile to play music from Library in the web or desktop player. Changing
the default listener leaves this connection in place. Scrobbling starts off
and works with or without listening history.

1. Find the API key and shared secret of an application registered to your Last.fm
   account. You can reuse the pair from another player, such as Navidrome. Since
   1 December 2026, [Last.fm requires Pro](https://support.last.fm/t/api-update-pro-will-not-be-required-to-use-scrobbling-methods/121188)
   to create a key. The key keeps scrobbling after the subscription ends. The
   callback URL can stay empty.
2. Open *Settings → Library → Last.fm*. Enter both values under
   *Last.fm scrobbling* and choose *Save key*. On a server you can set
   [environment variables](deploy.md) instead.
3. Choose *Connect Last.fm*, open the link and allow access. Return to FlacFlow
   and choose *Complete connection*.
4. Turn on *Send plays to Last.fm*.

After a few seconds of playback, Last.fm shows the current track on the profile as
now playing. This happens even if you skip the track before it counts as a play.
If Last.fm is unavailable, FlacFlow drops this notice.

A track counts when it is longer than 30 seconds and you have heard half of it or
4 minutes, whichever comes first. FlacFlow sends the artist, title, album, album
artist, track number, duration and start time. File names and paths stay on your
device. Names come from the file tags, so an exported title such as `風 (Wind)` may
appear as a separate track on Last.fm.

If `ARTIST` or `ALBUMARTIST` has several values, FlacFlow sends the first one. Many
players do the same, so plays of the same file can end up under one album. A credit
written as a single value, such as “Kazuma Jinnouchi, RADWIMPS”, is sent whole. To
change which artist Last.fm receives, reorder the names in the tags and export the
album again.

Anyone using the original listening profile can send plays to the linked
Last.fm account. *Exclude this browser* under *Listening privacy* also
stops Last.fm submissions from that browser.

FlacFlow never forwards Subsonic plays to Last.fm. To send those plays,
enable Last.fm in your client if it supports scrobbling, or use a scrobbler
on the playback device. Choose one to avoid duplicate plays.

If Last.fm is unavailable, plays wait in the database for up to 14 days. Turning
scrobbling off, disconnecting or clearing the listening history discards plays that
are still waiting. Plays already on Last.fm must be removed there.

### Listen with a Subsonic client

Add your export folders to Library, then open *Settings → Library → Subsonic server*.
Turn the server on and add a device. Enter the server URL, username and password
in your player. Use the base URL without `/rest` and select token authentication.
The password appears once. If you lose it, remove that device and create another.

Submariner for macOS checks for OpenSubsonic extensions when it connects.
While the server is on, anyone who can reach it can see the FlacFlow name,
version and empty extension list. Browsing and playback still require device
credentials.
Requests for unsupported features return HTTP 501.

Choose a listening profile for each new device. Stars and playlists follow
that profile. Existing devices keep using shared collections and reporting
plays to the original profile until you edit them. You can also choose
*Shared collections · original history* explicitly. Switching the assignment
changes what the client sees without moving old playlists or plays.
Refresh the client cache after a change.

Devices can access all indexed exports by default. To limit a phone to MP3s,
index the MP3 and FLAC folders separately in Library. Edit the phone under
*Subsonic server*, choose *Selected folders only* and tick the MP3 folder.
The selection applies to every file in that folder, including other formats.
If you remove a selected folder from Library, select it again after adding it
back. A device cannot replace or delete a playlist with hidden entries.

In Symfonium, select *Subsonic / OpenSubsonic* and leave *Compatibility mode*
off for fast sync. FlacFlow returns
up to 1,000 songs per page. If the player finds no songs, check that the
device has access to the right export folders and that you can play a track
in Library. If a folder shows as unavailable after a storage change, check
the mount and its contents before rescanning the folder. Then refresh the
provider in Symfonium. FlacFlow returns an empty list when the player asks
for bookmarks. It doesn't save playback positions.

For offline listening in Symfonium, choose
original quality for downloads and enable automatic offline caching for that
provider. Sync again on your home Wi-Fi after adding music. The player manages
downloads and keeps its own copies. Changing folder access cannot erase files
already downloaded. Test a new album in airplane mode before leaving home.

In Submariner, *Scan Server Library* asks FlacFlow to refresh the index.
Any authenticated device can start a scan of its accessible export folders.
FlacFlow queues them alongside export refreshes and leaves the audio files
unchanged. Refresh the player's catalog afterwards to see new tracks.

Choose a default format for each device. For example, use FLAC on your desktop and MP3
on your phone. A format or bitrate requested by the player takes priority. If a
matching export exists, FlacFlow can stream that copy without encoding it again.
A player that requests `raw` gets the exact file it selected. Downloads also
return the original export. The player can request MP3, Opus, AAC (ADTS),
Ogg Vorbis or FLAC. Conversion depends on the encoders in your FFmpeg build.
FlacFlow won't convert a lossy source to FLAC. For a strict bitrate limit,
choose a lossy format. Changing the device preference may require refreshing
the player's cached library.

The server is disabled by default. It provides browsing, search, artwork,
downloads and streaming for indexed exports. A compatible client can create,
edit or remove a playlist in its assigned collections, or star and unstar an exported song. Listening history
records submitted plays if you enable it. Players that require legacy password
authentication or additional Subsonic features may not work.

**Keep administration private.** FlacFlow itself has no login. For remote use,
route only `/rest/` through a dedicated HTTPS reverse proxy. Keep the application
port private and omit query strings from proxy logs. Each device can access all indexed exports unless you limit its folders. Protect `subsonic-devices.json` in the configuration
directory and any copies of it. The server needs the device secrets to verify
Subsonic tokens. They are excluded from settings transfers. Removing a device
blocks new requests. A stream already in progress may finish.

### Find similar music

Choose *Similar albums → Find similar albums* on the album page, or go to Library › *Artists* › *Main artists*, pick a main
artist and choose *Find similar artists* under their name. You can cancel while waiting. A request
already sent to a service may finish. Leaving the page also cancels the search. Press Escape within
the panel to close it or cancel a retry.

FlacFlow checks up to ten suggestions against the local index. Each section keeps the original ranking.

- **In your library** opens the indexed album. Expand a row with several copies to pick an album,
  edition or format. The index can include offline folders.
- **Discover** lists the remaining suggestions. Choose Qobuz, iTunes, Spotify or Tidal once for the list.
  This browser remembers your choice. A magnifying glass opens a search. As MusicBrainz returns direct
  links, the action changes to *Open*. Qobuz opens its web player and may ask you to sign in.
  A direct link does not guarantee that you can buy the album in your country.

The comparison uses MusicBrainz release groups and main artist credits. Where IDs are missing,
FlacFlow also checks names and album titles. An ambiguous match can stay in *Discover* even when
you own the record. Check your editions before buying another copy.

[ListenBrainz](https://listenbrainz.org/) ranks artists by how often people play them in the same listening
session. It has no ranking for albums, so FlacFlow looks up music played alongside the album's tracks and groups
it by album. Lesser-known albums may have few matches. FlacFlow then adds popular albums by similar
artists, labeled as such.

If a service times out or limits requests, the panel names it and keeps any suggestions that arrived.
Choose *Retry* to search again. The previous list stays visible until a new list arrives.

*Export CSV* saves the original ranking, sources, MusicBrainz IDs, library matches, copy counts
and links for all four services. Each link has a column that says whether it opens a search or a page.
Only *Discover* results get direct links. Wait for the lookup to finish to include them all.

Nothing is sent until you start a search. FlacFlow then sends MusicBrainz IDs to ListenBrainz and MusicBrainz,
or the artist and album names to MusicBrainz if the tags have no ID. File names and listening history stay on
your server. No account or API key is needed.

If you have a Last.fm API key, you can combine both services. Save the key in *Settings → Library → Last.fm*
and turn on *Use Last.fm for similar albums and artists too*. If you previously enabled Last.fm
to fill short lists, turn it on again to allow its use on every search. You do not need to connect an account or turn on
scrobbling. Each search then also sends artist names to Last.fm, and every result shows which service suggested it.

- For artists, FlacFlow merges the two lists by position. An artist near the top of both moves up. One found by a
  single service can still appear, usually lower.
- Last.fm has no similar albums. An album suggested by ListenBrainz moves up if Last.fm considers its artist
  similar. When ListenBrainz finds fewer than ten albums from the tracks, popular albums by the artists Last.fm
  suggests join the list with less weight. If MusicBrainz or ListenBrainz is unavailable, FlacFlow can still
  ask Last.fm for suggestions using the artist name.

Last.fm answers these requests only if the owner of the key has
[Pro](https://support.last.fm/t/api-update-pro-will-not-be-required-to-use-scrobbling-methods/121188). Without it,
a notice explains why and you get the ListenBrainz ranking.

## Compare

Tools › *Compare* validates FlacFlow against what you did before (MP3s produced by other programs, FLACs cleaned up with scripts). It requires an open workspace. It never writes anything to the export folders or the sources.

1. Files to compare: three cards ask where the files are. *Reference folders* comes first and is the default when `FLACFLOW_REFERENCE_ROOTS` is configured; the card shows the mounted paths, and without reference roots it stays visible but disabled, with a hint on how to mount one. *Export folders* browses the `FLACFLOW_EXPORT_ROOTS` roots. Both are read-only browsers where you pick files or whole folders. *Upload from this computer* takes `.mp3`, `.flac`, `.opus` or `.m4a` files by drag and drop or file picker; they are streamed to `/config/tmp/compare/<session>/`, max 300 MB per file (the 25 MB limit on images is unchanged). The format is checked from the content, not from the extension.
2. Matching with the workspace tracks: by tag (album + disc + track), then similar title (similarity ≥ 0.85 after removing case, punctuation and suffixes like “(Album Version)”), finally duration (±1.5 s). Each row shows the confidence and the reason; you can correct it with the searchable dropdown or exclude it. Pairs with confidence under 50% start out excluded.
3. Comparison: you choose an export profile (for MP3 references the profile's MP3 settings apply, for FLAC the FLAC ones, for Opus, AAC and ALAC those of the Phone destination, cover and ReplayGain included). For Opus and AAC the verdict uses wider fidelity thresholds (ΔSNR 2.0 dB for Opus and 1.5 dB for AAC against 1.0 dB for MP3) and an average bitrate within 15%. FlacFlow produces each track's output with the same code as the export, within the `MAX_ENCODERS` limit, and compares it. The job runs in the background with progress and *Stop comparison*.
4. Results: a summary per album and one row per track with an *Audio* and a *Metadata* column; expanding it shows the *Format*, *Tags*, *Cover* and *Audio* tabs (format, tags, cover, audio; the last with the chart of the average spectrum of reference, FlacFlow and source). *Download JSON report* saves everything; *Discard session* deletes the temporary files (sessions expire after 24 hours anyway, and leftovers are deleted at startup).

If the reference files have the wrong tags, select **Match by sound**. FlacFlow compares the first 30 seconds locally, looking at how the sound changes across frequency bands. It checks tracks whose durations differ by at most 1.5 seconds. This works across formats, for example an MP3 and its source FLAC.

This replaces automatic matches and clears the previous report. Manual choices stay in place. Tick each suggested pair you want to compare. Similar introductions can be misleading, and silence, short clips or a changed intro can leave a track unmatched. Use the full comparison to check the rest of each track.

What is compared:

- *Format* for MP3: version/layer, sample rate, channels and stereo mode, CRC, Xing (VBR/ABR) or Info (CBR), frames, minimum/maximum/average bitrate and, from the LAME tag, encoder version, VBR method, `-V` level (from the preset field, falling back to the quality field), `-q`, lowpass, minimum bitrate or ABR, encoder delay and padding, tag and music CRC. For FLAC: sample rate, bits, channels, samples, STREAMINFO MD5, vendor.
- *Tags*: ID3 version, text encoding, each frame (TXXX by description) or Vorbis field: same / equivalent / different / only in the reference / only in FlacFlow. *Equivalent* flags differences of form only (date `2020` versus `2020-01-01`, trailing spaces, `3` versus `3/12`, multiple values joined by `/`); nothing is normalized behind the scenes. ID3v1 and APEv2 as well.
- *Cover*: presence, format, dimensions, size, type, identical sha256 or perceptual hash distance (aHash/dHash).
- *Audio*: for FLAC, equal MD5. For MP3, the reference, the FlacFlow output and the source are decoded to float32 at the same frequency (same rule as the encoder: 96/192 kHz → 48, 88.2/176.4 → 44.1). ffmpeg honors the encoder delay/padding of the LAME tag, then a fine alignment by cross-correlation (FFT, ±4096 samples, on a 10 s segment of the track) absorbs the residual differences, for example a reference without gapless info. The measurements are integrated loudness (LUFS) and true peak, the residual of the *null test* (reference − FlacFlow, in dBFS and relative to the signal), fidelity to the source (SNR of each MP3's residual against the FLAC), the cutoff frequency and the average spectrum.

Each track gets two separate judgments, so a tag difference never hides how the audio compares. *Closer to source* means the FlacFlow encode has a higher signal-to-noise ratio relative to the source than the reference does (ΔSNR > 1 dB for MP3), with no other audio differences outside tolerance. This measures fidelity to the source. Listening preferences can differ. *Audio* shows *Same* when the settings that matter are equal (mode, VBR quality, minimum bitrate or target, sample rate, channels) and |ΔSNR| ≤ 1 dB and |ΔLUFS| ≤ 0.2 LU; *Different* otherwise, with the causes listed (for example *different VBR quality*). *Metadata* is *Same* or *Different* (tags, cover or ID3 version; differences of form only, such as `2020` versus `2020-01-01`, count as the same). A track at +0.8 dB is *Same*, not worse: per-track ΔSNR varies with the material, so read the album's average fidelity card for the overall picture. The JSON report keeps the combined verdict too (`equivalent`, `metadata_differences`, `audio_differences`, `audio_better`) next to `audio` and `metadata`. The thresholds are constants in `backend/flacflow/core/compare/verdict.py`. Two MP3s from the same source are never byte-for-byte identical (dither, lame version): that is why fidelity to the source is used instead of file equality.

## Folder check

Choose **File integrity** to check decoding and checksums, or **Library consistency** to compare the files with your current settings. Both modes read files under the export and reference roots. The next check, including a scheduled integrity check, replaces the previous report on the server.

### Library consistency

Open *Tools › Folder check › Library consistency*. You can also follow *Library consistency* from an indexed folder or an album. Check the path before starting. The scan includes all supported audio in that folder and its subfolders, even when several albums share a directory.

1. Choose an export profile. If you use separate profiles for AAC, Opus or other formats, choose a profile for each format under *Choose a different profile by format*. Only enabled destinations apply. FlacFlow reads the codec inside M4A files. When both FLAC destinations are active you can pick one, or let the folder decide. An ambiguous match leaves destination checks undetermined.
2. Select the checks you want. Open *Rules and settings used* to see their sources. Links open the relevant common rule, profile, encoder or settings section. If the configuration changes before you start, review the refreshed settings and try again.
3. Start the check. You can leave the page and follow progress in the jobs bar. Stopping discards partial results. The scan reads metadata and artwork without decoding the music, editing files, updating the index, applying workspace changes or sending notifications. It works without the original purchase or an open workspace.

The percentage counts files with no findings among all scanned files. Files with only inapplicable checks do not count as passing. Each file has one summary status. A read error takes priority over a difference, then an undetermined result, then a review suggestion. Use *Summary by format* to see coverage. Filter by format, status, field or path and expand a file to see the values. A file can appear under several findings.

- **Names and folders** use the destination template and filename sanitisation with tags read from each copy. Paths are relative to the destination base when possible. Otherwise the chosen folder is the base. Choose the top of a collection outside the configured bases to avoid missing parent folders. Conflicts cover proposed names within this scan.
- **Tags** use the enabled common required, allowlist and exclusion rules. Rules linked to the schema use its current fields. Without a required rule, the defaults are TITLE, ARTIST and ALBUM. Optional fields need no value. Extra personal tags can warrant review. The format checks use tag formats, date precision and enabled common Unicode, number padding and genre rules. These are individual checks. Provider-specific transformations and the original order of manual edits cannot be inferred.
- **Multiple artists** uses the destination’s credit mode, MP3 encoder version and separator. Expand a track to inspect the stored values. A name such as AC/DC alone cannot establish where two names should split. A missing original credit or translation cannot be reconstructed reliably.
- **Albums** use the folder, disc folder pattern, format, destination and MusicBrainz release ID when present. Mixed editions in a single directory can require review. The common consistency rule selects album fields, falling back to the schema. The report includes duplicate numbers and numbers above declared totals.
- **Covers and gain** check embedded images, configured cover.jpg files, dimensions, portable size limits, ReplayGain and Opus R128 fields. Missing artwork or gain values can need review. The scan does not measure loudness or infer an original image’s quality.

Anyone using this installation can see the temporary report. Download JSON for the settings snapshot and full results or CSV for a list of findings and files. Settings links always open the current configuration. The report itself offers no write operation.

### File integrity

During the initial scan the jobs bar shows how many audio files have been found. You can stop the job during this step too. If a folder is empty or unreadable, check the report for the reason.

Tools › *Folder check › File integrity* checks a folder inside the export roots (you choose it with the same folder picker as the
exports, limited to the roots; folders inside `FLACFLOW_REFERENCE_ROOTS` are accepted too). It does not use the history and changes nothing. For each audio file (`.flac`, `.mp3`, `.opus`, `.m4a`):

- decoding: `flac -t` for FLACs (which also compares the STREAMINFO MD5; without an MD5 it is a warning), full decode with ffmpeg
  for MP3, Opus and M4A, with all the errors ffmpeg reports;
- required tags: those of the active *Check required tags* rule in the common rules (if there are several, the union
  of their tags; if the rule is missing or off, the rule's default list: `TITLE`, `ARTIST`, `ALBUM`). For MP3s the tag is looked up
  in the matching ID3 frame (`TITLE` → `TIT2`, and so on, otherwise `TXXX`);
- cover: embedded in the file, or an image file with one of the cover names (Settings › Workspace › Reading the source) in the folder;
- manifest: if an album folder contains a `flacflow.json`, the size and sha256 of each listed file must match; missing
  files and differences are in the report;
- checksum files: every `.ffp` (STREAMINFO MD5 of each FLAC) and `.md5` (MD5 of each whole file) found is verified line by line; mismatches, missing files and
  unreadable files are listed per checksum file and count as problems.

The report stays in memory (it is not saved) and downloads as JSON; the view shows the files with problems first. The job uses the same
`MAX_ENCODERS` slots as the others, stops with *Stop*, shows progress in the job bar and does not start during an export.
If it finds errors it sends the `audit_problems` notification (*Folder check: problems found*, folder check: problems found).

Select **Find identical audio** to group copies across the chosen folder and its subfolders. FlacFlow compares the SHA-256 of every decoded sample in 32-bit PCM, the sample rate and the number of channels. Tags, filenames and covers can differ. This takes an extra decode for FLAC files. A lossy conversion usually changes the samples, so use **Match by sound** in Compare for those pairs.

Expand a group to see every path, or download the report for the full list and fingerprints. A song on both an album and a compilation may belong in both places. These groups count separately from errors and FlacFlow keeps every file.

### Scheduled folder check

Choose a folder and decide whether to look for identical audio. Open **Scheduled folder check**, choose a daily or weekly interval and save. This sets one schedule for the server. Select **Turn off schedule** to stop future checks. Use **Stop** to interrupt a running check.

The first check starts 24 hours or seven days after you save. Leave FlacFlow running. If the server was off or busy, FlacFlow runs one overdue check when it can. An empty or unavailable folder is reported here and checked again at the next interval. As with a manual check, you can get [notifications](automation.md#notifications) for problems.

The latest scheduled summary survives a restart. Download the detailed report before the next manual or scheduled check replaces it.

## Copy to player

Mount your player or SD card as a drive and open *Tools › Copy to player*. Choose the folder holding the completed export and an existing folder on the player. Both must be in approved export roots and neither can contain the other. When running locally, use `--extra-export-root DIR` to make the mounted folder available in the picker. In a container, mount the card into the container and list that path in `FLACFLOW_EXPORT_ROOTS`.

Use *Save as new profile* to name the two folders for a player you use regularly. Later, choose that device profile to fill the folders again. Use *Update profile* to save new paths or rename it. Profiles are stored in the browser, and each transfer starts with a fresh preview and confirmation.

To transfer part of an export, open *Choose albums or playlists*. Select exported album folders, .m3u or .m3u8 playlists, or both. An album folder adds its audio files. A playlist adds the audio files it references within the selected export folder. Files selected more than once are copied once, and the playlist files themselves stay in the export folder. The preview reports skipped playlist entries.

Preview the transfer to see missing files, files with the same path and size, conflicts, and free space. Existing files are skipped, including those marked as conflicts. The preview compares sizes for matching paths. It verifies the bytes of each newly copied file.

Confirm to copy the missing audio files (`.flac`, `.mp3`, `.opus` and `.m4a`) and keep their folder structure. Watch progress or cancel in the job bar. Completed copies stay on the player after cancellation. If the mount or files change after preview, run a new preview. Eject the player through your operating system after the transfer finishes.

To update changed exports, check *Update changed exports previously copied to this player* before you preview. FlacFlow records verified transfers and identifies the player folder with a small hidden file. An update is offered when an export has changed and the player still holds the exact bytes FlacFlow transferred before. Copies that predate this feature and files you changed on the player are skipped. A transfer with updates asks you to confirm those replacements. Files present only on the player stay there.

When updating a file, FlacFlow moves the verified previous copy aside first. If another file takes that name while the update is running, both files are kept and the report gives the backup name.

On macOS, the built-in exFAT driver needs a different copy method. FlacFlow verifies a temporary copy, then creates the final file at an unused path and verifies it again. The final filename may be visible during the transfer, and the card needs enough space for both copies of the current file. Wait for the transfer to finish before playing the files or ejecting the card. If the card disconnects during a write, check the last file after reconnecting. Updates to existing files require an exclusive rename and are unavailable on macOS exFAT.


## Apply structure and tags

If you leave during a scan, return here and choose *Reopen last preview*
when it finishes. FlacFlow restores the folders and settings for that scan.
Select the changes you want again before confirming. The server keeps one
preview until you apply it, start another scan or restart FlacFlow.

Tools › *Apply structure and tags* brings files that were already exported up to date, without going through the workspace and without the originals. The processed FLACs (the output of the FLAC destination) are the single source of truth for tags and paths. It does not use the history: it looks only at the files that are there. Nothing is remembered between runs.

Typical use: the tag mapping of FlacFlow improved, or you changed a template, and the MP3, Phone and Reduced FLAC folders you already have should follow.

### What you choose

1. *Folders*: an export profile (it gives the templates of every destination and the writing options: ID3 version and ID3v1, cover mode, size and JPEG quality, ReplayGain mode), the *Processed FLAC folder* (an album, an artist or the whole FLAC base) and the *Derived folders*: one row for each destination the profile has enabled among MP3, Phone and Reduced FLAC, with a checkbox and a folder picker. Each row starts as the base path of that destination plus the same relative path the FLAC folder has inside the FLAC base, when that folder exists; you can change or clear it. All folders must be inside the export roots (reference roots, the source, the configuration folder, the staging area and the archive roots are refused) and must not overlap.
2. *What to do*: *Update the tags of the derived files* (needs at least one derived folder) and *Apply the folder structure* (FLAC and derived). At least one must be on.
3. *Analyse the folders* starts a background job (job bar, *Stop*; phases: reading the files, pairing, comparing tags). The *Preview* shows one plan for all folders, grouped by album, with counters on top.
4. *Apply* starts a second job and ends with a report on the page (also downloadable as JSON). The run also appears in the history, as information only. It does not start during an export, a folder check or the automatic mode (and vice versa); if any of the folders changed since the preview the start is refused and the preview must be regenerated.

### Pairing

Every derived file is paired with the FLAC it comes from:

1. By path: the destination's template is rendered with the FLAC's tags and the derived file's extension (same multi-disc rule and sanitization as the export); if the result equals the path of the derived file relative to the destination's base path, they are paired (`paired by path`). If the derived folder is outside that base path, the folder itself is the base.
2. By tags: the same album artist (or artist), album, disc number and track number (`paired by album, disc and track`), for example after a template change moved the paths. More than one FLAC with the same key is ambiguous.
3. Otherwise the file is unmatched.

A FLAC claimed by two derived files leaves both unmatched (ambiguous). Unmatched derived files and FLACs without a derived counterpart are listed in the preview and never touched. For each destination only the files it produces are considered (`.mp3`; `.opus` or `.m4a` according to the Phone codec of the profile; `.flac`).

### Tags

For each pair the tool builds what the export would write for that destination and compares it with the file:

- Tags: the Vorbis comments of the FLAC (the overlay the FLAC export wrote), without the tags no file ever gets (`SYNCEDLYRICS`). ReplayGain is not measured: the ReplayGain tags of the FLAC are copied as they are, according to the destination's mode (*off*: none, *track*: track gain and peak, *album*: also the album values; the reference loudness is never written). For Opus the `R128_TRACK_GAIN` / `R128_ALBUM_GAIN` are computed from those values like the export does. A FLAC without ReplayGain tags gives no ReplayGain tags (a loudness scan is the export's job).
- Cover: the front picture of the FLAC (the first picture if none is marked front), prepared with the cover options of the profile for that destination (resize to the maximum side, JPEG quality).
- The container is built by the same code as the export: ID3 frames with the profile's version (2.3 gives `TYER`/`TDAT`, 2.4 `TDRC`) and ID3v1, MP4 atoms, Opus Vorbis comments, FLAC metadata.

A file whose frames, atoms or comments and cover already equal the wanted ones is *up to date* and is not written (its modification time does not change). Otherwise the preview lists the differences (added, removed, changed, up to 20 per file, and whether the cover changes). Everything the file has that the export would not write (for example a leftover `TXXX:ARTISTSORT` next to the new `TSOP`) is removed.

Writing: the file is copied next to itself to a temporary `.fftmp-…` file, the tags are written on the copy, the copy is verified with the same check the export runs for that kind (a full decode and the duration against the FLAC for MP3, Opus and AAC, the decoded audio for ALAC and Reduced FLAC, then the tags and the cover read back) and only then it is renamed over the original. The audio is never re-encoded. On any failure the original is untouched and the report says why; the other files go on. The FLACs are never rewritten.

### Structure

With *Apply the folder structure*, the FLAC folder gets the new paths from the profile's FLAC template and the FLAC tags, and each derived folder the paths of its destination's template rendered with the tags of the paired FLAC (never with the derived file's own tags, which may be outdated). Only paired derived files move. The templates are relative to the base path of the destination, so you can choose a single album folder (for example `<FLAC base>/Artist/[2024] Album`) and preview and apply that album alone: its files may move to any folder below the destination's base path, also outside the folder you chose. A new path outside the chosen folder is checked against the disk at planning time (a file or folder already there, a file in the way of a folder, case-insensitively) and listed under conflicts; at run time nothing is ever overwritten. If the folder you chose is not inside the destination's base path, the folder itself is the base. `multidisc` and the disc number come from the FLAC tags (`DISCNUMBER`, `DISCTOTAL`) or, failing that, from the distinct discs found for the same album and the same album artist (also from a folder name such as `CD2`).

When an album's folder (or the folders of its discs) ends up in a single new folder, the related files follow it: images `.jpg` and `.png`, extras `.pdf`, `.cue`, `.log` and `.txt`, `flacflow.json`, the `.m3u8` playlists and the `.ffp` / `.md5` checksum files. Playlists, the manifest and the checksum files are rewritten with the new relative paths. A `.lrc` lyrics file with the same name as an audio file moves with that file and takes its new name. If the album does not move as a whole (deselected files, conflicts) the related files stay where they are; a related file whose new place is already taken does not move and the report says so. Conflicts (with a file that exists and does not move, or between two files being moved, case-insensitively), files with missing template variables, files already in place and unreadable files are listed apart, per folder.

On the same filesystem a move is a rename; across filesystems the file is copied, verified (size and sha256) and only then is the original deleted. Nothing is ever overwritten and symbolic links are skipped. Folders left empty are deleted up to the destination's base path, which is excluded, so the old album folder disappears even when it was the chosen one (in the single-folder mode, up to the chosen folder, which is excluded).

### The preview and the report

The preview lists, for each album, every file with its tag differences, its move (old path to new path) or *up to date*. By default only the differences are shown; *Show everything* adds the files that are already up to date. Each item and each album has a checkbox: what you untick is left alone. Below: derived files without a FLAC (with the reason), FLACs without a derived file, files already in place, missing variables, conflicts and unreadable files.

At run time the tag updates go first, then the moves: the FLAC folder, then each derived folder. The report counts the tags written, moves, files skipped and failed, each with its reason.

### Advanced: a custom template on a single folder

Under *Advanced*, *Custom template on a single folder* switches the page to the older single-folder mode: you choose one folder, any audio kind (`.flac`, `.mp3`, `.opus`, `.m4a`), and a template (that of a destination of a profile, or one written there with live validation; it starts as the FLAC template of the first profile). The tags come from the files themselves. No pairing and no tag writing: only the move, with the same related files, conflicts and report as above, and the path is relative to the chosen folder.

## Reference folders

Optional, to compare with files produced outside FlacFlow: a read-only volume, for example
`/mnt/user/Music/Vecchio:/reference:ro` (a volume mounted on `/reference` is used by itself;
`FLACFLOW_REFERENCE_ROOTS` overrides it for other paths). FlacFlow never writes
to these roots: no export, archive or cleanup path accepts them. At startup a root that
coincides or overlaps with `/source`, `/config`, the ZIP staging area, the export roots or the archive
roots is ignored, with a warning in the log.

## See also

[Export](export.md), [Deploy](deploy.md#environment-variables).

## Library activity

Open *Tools → Export history → Library activity*. Choose *Preview restore* to verify the current files, destinations and previous paths. *Confirm restore* reverses recorded moves, including supported playlist and manifest rewrites. New exports move into the private `library-recovery` folder under the configuration directory. Keep enough free space on that volume. The original source files are never moved by this action.

Before overwriting a file during a supported export, replacement or reorganization, FlacFlow saves a verified copy under `library-recovery`. Keep your configuration volume persistent across container upgrades. Copies expire after 30 days by default. Change *Days to keep new recovery copies* (1–365) here. Existing copies keep their original expiry dates. Check the restore preview for each deadline. Expired copies are cleaned up on startup and daily. Files moved aside when undoing a new export are kept separately without automatic expiry.

Restore the newest change to a file first. If a copy is missing or damaged, check your own backups. This feature does not undo source cleanup or changes made by external programs.

Exports to independent album directories can be restored separately. A shared output directory keeps the run together to protect shared artwork. The preview flags potential external playlist and CUE references in the affected folders. Check lists stored elsewhere manually. Shared and browser playlists and favorites refer to each indexed track by its stable ID. A managed move within its indexed root preserves this ID.

At startup FlacFlow checks unfinished operations against the files on disk. A verified move or restore can be recorded as complete without repeating it. When ownership is ambiguous, the group stays blocked for review.

The most recent 100 activity groups are listed independently from export reports. An unavailable path, external change, ambiguous interrupted write or occupied destination blocks the group. A restore interrupted between files can be previewed again. Already restored files are skipped. Operations completed before this feature was installed have no recovery record. Only the files shown in the preview are covered. Removing an informational history entry does not remove recovery data.

## Export history

Tools › *Export history* lists the runs FlacFlow recorded (date, workspace folder, profile, files written and removed per destination), expandable down to single files, and the originals moved or copied by *Archive originals*. It is for reference only. *Forget this run* and *Clear history* delete only the database entries. Details and retention are in [Export](export.md#export-history).
