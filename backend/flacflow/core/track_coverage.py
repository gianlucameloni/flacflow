"""Report track coverage against independent source totals. No metadata changes."""

from collections import defaultdict

from . import external_ids
from . import tags as T


def totals(values, base):
    raw = T.get_values(values, base + "TOTAL") + T.get_values(values, "TOTAL" + base + "S")
    raw += [v.partition("/")[2] for v in T.get_values(values, base + "NUMBER") if "/" in v]
    return {
        int(v) for x in raw if (v := x.strip()).isascii() and v.isdigit() and len(v) <= 4 and int(v)
    }


def continuous_numbers(discs):
    if len(discs) < 2:
        return False
    start = 1
    for _, numbers in sorted(discs.items()):
        if set(numbers) != set(range(start, start + len(numbers))):
            return False
        start += len(numbers)
    return True


def coverage(tracks):
    groups = defaultdict(list)
    discs, current_discs = set(), set()
    for track in tracks:
        disc = (
            T.leading_int(T.get_first(track.current_tags, "DISCNUMBER"))
            or track.suggested_disc
            or 1
        )
        groups[disc].append(track)
        discs.update(totals(track.original_tags, "DISC"))
        current_discs.update(totals(track.current_tags, "DISC"))
    declared = discs | current_discs
    # Some tools number the entire release and repeat the album total on every disc.
    global_sequence = continuous_numbers({
        d: [T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")) for t in group]
        for d, group in groups.items()
    })
    rows = []
    offset = 0
    for disc, group in sorted(groups.items()):
        original = set().union(*(totals(t.original_tags, "TRACK") for t in group))
        current = set().union(*(totals(t.current_tags, "TRACK") for t in group))
        positions = [T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")) for t in group]
        numbers = {n for n in positions if n and n > 0}
        continuous = bool(
            offset and numbers and min(numbers) == offset + 1 and disc == len(rows) + 1
        )
        start = offset + 1 if continuous else 1
        total = next(iter(original), None)
        album_total = global_sequence and total == len(tracks)
        end = max(numbers, default=0)
        if total and not album_total and not (global_sequence and total > len(group)):
            end = max(end, start + total - 1)
        gaps = []
        for n in range(start, min(end, 9999) + 1):
            if n not in numbers:
                gaps.append(n)
                if len(gaps) == 10:
                    break
        if len(original) > 1 or len(current) > 1 or len(declared) > 1:
            state = "conflict"
            gaps = []
        elif (
            0 in positions
            or len(numbers) != len([n for n in positions if n is not None])
            or (total and total < len(group))
        ):
            state = "inconsistent"
            gaps = []
        elif not all(positions) or (disc > 1 and numbers and min(numbers) > 1 and not continuous):
            state = "unknown"
            gaps = []
        elif global_sequence and total and total > len(group) and not album_total:
            state = "unknown"
        elif gaps or (declared and max(declared) > len(groups)):
            state = "partial"
        elif current and original and current != original:
            state = "conflict"
        elif total and (len(group) == total or album_total):
            state = "complete"
        else:
            state = "unknown"
        rows.append(
            dict(
                disc=disc,
                count=len(group),
                original=sorted(original),
                current=sorted(current),
                missing=gaps,
                state=state,
                continuous=continuous,
            )
        )
        offset += len(group)
    catalog = [external_ids.from_track(t) for t in tracks]

    def common(field):
        values = {external_ids.numeric(t, field) for t in catalog}
        return next(iter(values)) if len(values) == 1 else None

    count = common("QOBUZ_ALBUM_TRACKS_COUNT")
    duration = common("QOBUZ_ALBUM_DURATION")
    different = [t.id for t, values in zip(tracks, catalog, strict=True)
                 if (seconds := external_ids.numeric(values, "QOBUZ_TRACK_DURATION"))
                 and t.duration and abs(seconds - t.duration) > 2]
    return dict(discs=sorted(discs), current_discs=sorted(current_discs), rows=rows,
                store_count=count, store_duration=duration, different_duration=different)
