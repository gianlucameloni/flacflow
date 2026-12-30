"""Translate a bounded list of local store fields into suggestions, never edits."""
from . import publication, recordings, tags
from .external_ids import from_track as local_tags


def recording_hints(tracks, allowed):
    result = {}
    for track in tracks:
        values = local_tags(track)
        if not tags.get_values(values, "QOBUZ_TRACK_ISRC"):
            continue
        data = publication.evidence([values], "ISRC", store=True)
        current = tags.get_values(values, "ISRC")
        if len(tags.get_values(values, "QOBUZ_TRACK_ISRC")) != 1:
            data["conflict"] = True
        if data["value"]:
            _, invalid = recordings.identifiers({"ISRC": [data["value"]]})
            if invalid:
                data["conflict"] = True
        if current and not data["conflict"]:
            continue
        if current or data["conflict"] or "ISRC" not in allowed or tags.get_values(track.original_tags, "ISRC"):
            data["value"] = None
        result[f"ISRC:{track.id}"] = {**data, "tag": "ISRC", "ids": [track.id]}
    return result
