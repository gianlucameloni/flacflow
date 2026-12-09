"""Per-track verdict and album summary.

Thresholds (constants, documented):

``SNR_TOLERANCE_DB``
    |SNR(reference vs source) - SNR(FlacFlow vs source)| up to this is "same fidelity".
``LUFS_TOLERANCE``
    |integrated loudness reference - FlacFlow| up to this (LU) is "same loudness".
``CODEC_TOLERANCES``
    the same two tolerances per codec: MP3 uses the two above, AAC and Opus wider ones.

Verdicts
    ``equivalent``          (ALAC: the decoded PCM of the reference and of FlacFlow's file is identical,
                            sample rate, depth and channels equal) settings equal on what matters (VBR mode / quality / minimum bitrate or
                            CBR-ABR bitrate, sample rate, channels; for Opus / AAC the channels and
                            the average bitrate within 15%, for AAC also sample rate and profile), audio within both tolerances,
                            tags and cover without real differences (``equivalent`` formatting
                            variants of a tag are accepted) and the same ID3 version;
    ``metadata_differences`` audio equivalent but tags, cover or ID3 version differ;
    ``audio_differences``   a critical setting differs, or fidelity / loudness out of tolerance
                            (the causes are listed);
    ``audio_better``        the only audio difference is FlacFlow's fidelity (SNR) being better than the
                            reference beyond the tolerance: an improvement, not a defect.

The combined verdict stays in the report; the interface shows its two axes separately:
``audio`` (``better`` / ``same`` / ``different``) and ``metadata`` (``same`` / ``different``), so a
metadata difference never hides how the audio compares.
"""

from __future__ import annotations

from typing import Any

from ...i18n import Msg
from .covercmp import SIMILAR_DISTANCE  # noqa: F401
from .fmt import critical_causes
from .tagscmp import tags_have_real_differences

SNR_TOLERANCE_DB = 1.0
LUFS_TOLERANCE = 0.2
# Codec-specific tolerances (SNR dB, loudness LU). MP3 keeps the base values. AAC and Opus are not
# waveform-matching codecs: the SNR against the source depends much more on the encoder and on the
# signal than for MP3 (Opus even more than AAC), and the Opus decoder output differs slightly in
# level between encoders, so their tolerances are wider (DESIGN 12.4-B).
CODEC_TOLERANCES: dict[str, tuple[float, float]] = {
    "mp3": (SNR_TOLERANCE_DB, LUFS_TOLERANCE),
    "aac": (1.5, 0.2),
    "opus": (2.0, 0.3),
}

VERDICT_LABEL = {v: f"cmp.verdict.{v}" for v in ("equivalent", "metadata_differences", "audio_differences", "audio_better", "error")}


def audio_causes(kind: str, audio: dict[str, Any]) -> list[Any]:
    causes: list[Any] = []
    if kind == "flac":
        if not audio.get("md5_equal") and not (audio.get("metrics") or {}).get("identical_pcm"):
            causes.append(Msg("cmp.cause_md5"))
        return causes
    if kind == "alac":  # lossless: the decoded PCM is the same, or it is not (DESIGN 17.8)
        if not audio.get("pcm_equal") and not (audio.get("metrics") or {}).get("identical_pcm"):
            causes.append(Msg("cmp.cause_pcm"))
        return causes
    snr_tol, lufs_tol = CODEC_TOLERANCES.get(kind, (SNR_TOLERANCE_DB, LUFS_TOLERANCE))
    m = audio.get("metrics") or {}
    a, b = m.get("snr_ref_db"), m.get("snr_ours_db")
    if a is not None and b is not None:
        d = b - a
        audio["delta_snr_db"] = round(d, 2)
        if d > snr_tol:
            audio["snr_better"] = True
            causes.append(Msg("cmp.cause_snr_better", d=f"{d:+.1f}"))
        elif d < -snr_tol:
            causes.append(Msg("cmp.cause_snr_worse", d=f"{d:+.1f}"))
    ll = audio.get("loudness") or {}
    lr, lo = (ll.get("ref") or {}).get("lufs"), (ll.get("ours") or {}).get("lufs")
    if lr is not None and lo is not None:
        d = lo - lr
        audio["delta_lufs"] = round(d, 2)
        if abs(d) > lufs_tol:
            causes.append(Msg("cmp.cause_loudness", d=f"{d:+.2f}"))
    pr, po = (ll.get("ref") or {}).get("true_peak_db"), (ll.get("ours") or {}).get("true_peak_db")
    if pr is not None and po is not None:
        audio["delta_peak_db"] = round(po - pr, 2)
    return causes


def decide(
    kind: str, fmt: dict[str, Any], tags: dict[str, Any], cover: dict[str, Any], audio: dict[str, Any]
) -> dict[str, Any]:
    causes = critical_causes(fmt)
    acauses = audio_causes(kind, audio)
    meta: list[Any] = []
    if tags_have_real_differences(tags):
        meta.append(Msg("cmp.meta_tags"))
    if cover["status"] not in ("identical", "none"):
        meta.append(Msg("cmp.meta_cover"))
    id3 = next((r for r in fmt["rows"] if r["key"] == "id3_version"), None)
    if id3 and id3["status"] == "different":
        meta.append(Msg("cmp.meta_id3"))
    only_better = not causes and len(acauses) == 1 and bool(audio.get("snr_better"))
    if only_better:
        verdict = "audio_better"
    elif causes or acauses:
        verdict = "audio_differences"
    elif meta:
        verdict = "metadata_differences"
    else:
        verdict = "equivalent"
    audio_axis = "better" if only_better else "different" if (causes or acauses) else "same"
    return {"verdict": verdict, "label": Msg(VERDICT_LABEL[verdict]),
            "audio": audio_axis, "metadata": "different" if meta else "same",
            "audio_causes": causes + acauses, "metadata_causes": meta}  # fmt: skip


_AXES_FROM_VERDICT = {
    "equivalent": ("same", "same"),
    "metadata_differences": ("same", "different"),
    "audio_differences": ("different", None),
    "audio_better": ("better", None),
}


def axes(v: dict[str, Any]) -> tuple[str, str | None]:
    """(audio, metadata) of a verdict; sessions stored before the split are derived from the combined verdict."""
    if "audio" in v:
        return v["audio"], v.get("metadata")
    audio_axis, meta = _AXES_FROM_VERDICT.get(v.get("verdict", "error"), ("error", None))
    if meta is None and audio_axis != "error":
        meta = "different" if v.get("metadata_causes") else "same"
    return audio_axis, meta


def album_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"equivalent": 0, "metadata_differences": 0, "audio_differences": 0, "audio_better": 0, "error": 0}
    audio_counts = {"better": 0, "same": 0, "different": 0, "error": 0}
    metadata_counts = {"same": 0, "different": 0}
    snr_d, lufs_d, snr_ref, snr_ours = [], [], [], []
    for it in items:
        v = it.get("verdict", {})
        counts[v.get("verdict", "error")] += 1
        audio_axis, meta = axes(v)
        audio_counts[audio_axis] += 1
        if meta in metadata_counts:
            metadata_counts[meta] += 1
        a = it.get("audio") or {}
        if a.get("delta_snr_db") is not None:
            snr_d.append(a["delta_snr_db"])
        if a.get("delta_lufs") is not None:
            lufs_d.append(a["delta_lufs"])
        m = a.get("metrics") or {}
        if m.get("snr_ref_db") is not None:
            snr_ref.append(m["snr_ref_db"])
        if m.get("snr_ours_db") is not None:
            snr_ours.append(m["snr_ours_db"])

    def mean(v: list[float]) -> float | None:
        return round(sum(v) / len(v), 2) if v else None

    total = len(items)
    return {
        "tracks": total, "counts": counts, "audio_counts": audio_counts, "metadata_counts": metadata_counts,
        "equivalent_pct": round(100 * counts["equivalent"] / total) if total else 0,
        "mean_delta_snr_db": mean(snr_d), "worst_delta_snr_db": max(snr_d, key=abs) if snr_d else None,
        "mean_delta_lufs": mean(lufs_d), "worst_delta_lufs": max(lufs_d, key=abs) if lufs_d else None,
        "mean_snr_ref_db": mean(snr_ref), "mean_snr_ours_db": mean(snr_ours),
    }  # fmt: skip
