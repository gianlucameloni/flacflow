"""Spectral analysis and hi-res authenticity heuristics (DESIGN 12.2).

Everything here is read-only: a few short windows of the source are decoded with ffmpeg (raw
``s32le``, no resampling, no dither), then

* an averaged power spectrum (Welch, Hann) gives the **cutoff frequency** and how **steep** it is;
* the integer samples give the **effective bit depth** (a 16-bit signal stored as 24 bit has its
  lowest 8 bits always zero);
* a rule table turns both into a **verdict** with a confidence level and an Italian explanation.

The verdict is a heuristic and never a proof: when the material is quiet or the evidence is weak the
result is ``inconclusive`` rather than an accusation.

Spectral levels are expressed as "white-noise-equivalent dBFS": for white noise of RMS ``r`` dBFS
every spectral band reads ``r`` dB, independently of the FFT size. A 16-bit quantisation floor is
about -98 dB, a 24-bit one about -146 dB.
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .export.mp3_encoder import ProcessRegistry

ANALYSIS_VERSION = 1

# ---------------------------------------------------------------------------- parameters
WINDOWS = 5  # analysis windows spread over the track
WINDOW_SECONDS = 4.0
EDGE_SKIP = 0.05  # first / last 5 % of the track are ignored
MIN_WINDOW_SECONDS = 1.0
NPERSEG = 8192
BAND_HZ = 100.0  # spectral band width after averaging
TOP_FRACTION = 0.08  # the top 8 % of the band estimates the noise floor
FULL_BAND_DYNAMIC_DB = 30.0  # mid band less than this above the top band: no floor reached
CONTENT_MARGIN_DB = 10.0  # "content" = more than this above the floor
MIN_RUN_BANDS = 3  # a contiguous region of at least 3 bands (300 Hz)
BRICK_DROP_DB = 20.0  # drop between two 300 Hz spans that makes a cutoff "brick wall"
BRICK_SPAN_BANDS = 3
MAX_RANGE_DB = 80.0  # content more than this below the mid band is not counted (resampler images)
MIN_RMS_DB = -50.0  # quieter material is not judged
MIN_MID_LEVEL_DB = -80.0  # nothing in 1-8 kHz above this: not enough content to judge
PAD_FRACTION = 0.999  # share of samples with zeroed low bits that means "padded"
MIN_NONZERO_SAMPLES = 2000

HIRES_MIN_RATE = 88200
HIRES_MIN_CUTOFF = 26000.0  # content above this in a hi-res file = real hi-res
UPSAMPLE_MAX_CUTOFF = 27500.0  # wall up to here = converted (weak resamplers end near 26 kHz)
UPSAMPLE_SURE_CUTOFF = 24500.0
LOSSY_MIN = 15500.0
LOSSY_MAX = 20500.0
CD_OK_CUTOFF = 20000.0

VERDICTS = ("hires_ok", "cd_ok", "inconclusive", "upsampled", "lossy_source", "fake_24bit")
SUSPECT = ("lossy_source", "upsampled", "fake_24bit")  # worst first
TITLES = {
    "hires_ok": "Hi-Res autentico",
    "cd_ok": "Qualità CD coerente",
    "inconclusive": "Analisi non conclusiva",
    "upsampled": "Probabile upsampling",
    "lossy_source": "Probabile sorgente lossy",
    "fake_24bit": "Falso 24 bit",
}
CONF_IT = {"high": "alta", "medium": "media", "low": "bassa"}
HEURISTIC_NOTE = "È un'indicazione euristica, non una certezza."

Decoder = Callable[[float, float], np.ndarray]  # (start_s, length_s) -> int32 array (n, channels)


class AnalysisError(Exception):
    pass


# ---------------------------------------------------------------------------- decoding


def plan_windows(duration: float) -> list[tuple[float, float]]:
    """``(start, length)`` of each window: evenly spread over the middle 90 % of the track,
    shrinking (and finally reducing in number) for short tracks."""
    if duration <= 0:
        return []
    usable = duration * (1 - 2 * EDGE_SKIP)
    n, length = WINDOWS, WINDOW_SECONDS
    if usable < n * length:
        length = usable / n
        if length < MIN_WINDOW_SECONDS:
            n = max(1, int(usable // MIN_WINDOW_SECONDS))
            length = min(WINDOW_SECONDS, usable / n)
    first = duration * EDGE_SKIP
    return [(first + (i + 0.5) * usable / n - length / 2, length) for i in range(n)]


def ffmpeg_decoder(
    path: Path,
    channels: int,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
) -> Decoder:
    """A decoder producing native-rate ``s32le`` samples of a window of ``path``."""
    ch = max(1, channels or 2)

    def decode(start: float, length: float) -> np.ndarray:
        cmd = [
            "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t",
            f"{length:.3f}", "-i", str(path), "-vn", "-map", "0:a:0", "-f", "s32le",
            "-c:a", "pcm_s32le", "-",
        ]  # fmt: skip
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
        except OSError as exc:
            raise AnalysisError(f"Impossibile avviare ffmpeg: {exc}") from exc
        if registry is not None:
            registry.add(proc)
        try:
            out, err = proc.communicate()
        finally:
            if registry is not None:
                registry.remove(proc)
        if cancel is not None and cancel.is_set():
            raise InterruptedError
        if proc.returncode != 0:
            if proc.returncode < 0:
                raise AnalysisError(f"ffmpeg terminato dal segnale {-proc.returncode}")
            raise AnalysisError(err.decode(errors="replace").strip()[-300:] or "ffmpeg ha fallito")
        usable = len(out) // (4 * ch) * (4 * ch)
        return np.frombuffer(out[:usable], dtype="<i4").reshape(-1, ch)

    return decode


# ---------------------------------------------------------------------------- spectrum


@dataclass
class Spectrum:
    freqs: np.ndarray  # band centres, Hz
    edges: np.ndarray  # band edges, Hz (len = bands + 1)
    level: np.ndarray  # dB
    segments: int
    rms_db: float


def power_spectrum(windows: list[np.ndarray], sample_rate: int) -> Spectrum | None:
    """Averaged power spectrum (mean of the per-segment powers, channels summed) in bands."""
    shortest = min((len(w) for w in windows if len(w)), default=0)
    nperseg = NPERSEG
    while nperseg > 1024 and nperseg > shortest:
        nperseg //= 2
    if shortest < nperseg:
        return None
    hop = nperseg // 2
    win = np.hanning(nperseg + 1)[:-1]  # periodic Hann
    wn = float(np.sum(win**2))
    acc = np.zeros(nperseg // 2 + 1)
    nseg = 0
    energy = 0.0
    samples = 0
    for arr in windows:
        for c in range(min(arr.shape[1], 2)):
            x = arr[:, c].astype(np.float64) / 2147483648.0
            if len(x) < nperseg:
                continue
            seg = np.lib.stride_tricks.sliding_window_view(x, nperseg)[::hop]
            for i in range(0, len(seg), 64):
                chunk = seg[i : i + 64]
                live = np.mean(chunk**2, axis=1) > 1e-16  # skip digital silence
                if not live.any():
                    continue
                chunk = chunk[live]
                p = np.abs(np.fft.rfft(chunk * win, axis=1)) ** 2 / wn
                acc += p.sum(axis=0)
                nseg += len(chunk)
                energy += float(np.sum(chunk[:, :hop] ** 2))
                samples += chunk.shape[0] * hop
    if nseg == 0:
        return None
    acc /= nseg
    binw = sample_rate / nperseg
    bpb = max(2, round(BAND_HZ / binw))
    nb = (len(acc) - 1) // bpb
    if nb < 20:
        return None
    band = acc[1 : 1 + nb * bpb].reshape(nb, bpb).mean(axis=1)  # skip DC
    edges = (1 + np.arange(nb + 1) * bpb - 0.5) * binw
    freqs = (edges[:-1] + edges[1:]) / 2
    level = 10 * np.log10(np.maximum(band, 1e-30))
    rms_db = 10 * np.log10(max(energy / max(samples, 1), 1e-30))
    return Spectrum(freqs, edges, level, nseg, rms_db)


def _median3(a: np.ndarray) -> np.ndarray:
    p = np.pad(a, 1, mode="edge")
    return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


def find_cutoff(sp: Spectrum, sample_rate: int) -> dict[str, Any]:
    """Cutoff frequency, steepness and floor of an averaged spectrum."""
    nyq = sample_rate / 2
    f, lv = sp.freqs, sp.level
    top = f >= (1 - TOP_FRACTION) * nyq
    if top.sum() < 5:
        top = np.arange(len(f)) >= len(f) - 5
    floor = float(np.median(lv[top]))
    mid = (f >= 1000) & (f <= min(8000.0, 0.4 * nyq))
    ref = float(np.median(lv[mid])) if mid.any() else float(lv.max())
    dyn = ref - floor
    out: dict[str, Any] = {
        "floor_db": round(floor, 1), "mid_db": round(ref, 1), "dynamic_db": round(dyn, 1),
        "cutoff_hz": None, "steepness_db_khz": None, "brick_wall": False, "reached_top": False,
    }  # fmt: skip
    if dyn < FULL_BAND_DYNAMIC_DB:  # the top band is as loud as the mids: content up to Nyquist
        out.update(cutoff_hz=round(nyq), reached_top=True)
        return out
    sm = _median3(lv)
    above = sm > max(floor + CONTENT_MARGIN_DB, ref - MAX_RANGE_DB)
    above &= f >= 1000
    end = -1
    run = 0
    for i in range(len(above)):  # the highest run of >= MIN_RUN_BANDS
        run = run + 1 if above[i] else 0
        if run >= MIN_RUN_BANDS:
            end = i
    if end < 0:
        return out
    cut = float(sp.edges[end + 1])
    out["cutoff_hz"] = round(cut)
    out["reached_top"] = cut >= 0.9 * nyq
    k = BRICK_SPAN_BANDS
    best = 0.0
    lo = int(np.searchsorted(f, cut - 1200))
    for i in range(max(k, lo), min(len(lv) - k, end + 4)):
        d = float(np.mean(lv[i - k : i]) - np.mean(lv[i : i + k]))
        best = max(best, d)
    span_khz = k * (f[1] - f[0]) / 1000
    out["steepness_db_khz"] = round(best / span_khz) if best > 0 else 0
    out["brick_wall"] = bool(best >= BRICK_DROP_DB and not out["reached_top"])
    out["drop_db"] = round(best, 1)
    return out


# ---------------------------------------------------------------------------- bit depth


def effective_bits(windows: list[np.ndarray], bit_depth: int) -> dict[str, Any]:
    """How many of the nominal bits carry information. ``padded_bits`` = low bits (of the nominal
    word) that are zero in at least 99.9 % of the non-zero samples."""
    out: dict[str, Any] = {
        "nominal": bit_depth, "effective": None, "padded_bits": None, "common_zero_bits": None,
        "nonzero_samples": 0, "padded_fraction": None,
    }  # fmt: skip
    if not windows or bit_depth <= 0 or bit_depth > 32:
        return out
    x = np.concatenate([w.reshape(-1) for w in windows]).astype(np.int64)
    x = x[x != 0]
    out["nonzero_samples"] = int(x.size)
    if x.size < MIN_NONZERO_SAMPLES:
        return out
    shift = 32 - bit_depth
    word = x >> shift  # the sample as the nominal-depth integer
    common = int(np.bitwise_or.reduce(word & 0xFFFFFFFF))
    out["common_zero_bits"] = (common & -common).bit_length() - 1
    padded = 0
    frac = 1.0
    for k in range(1, bit_depth - 7):  # keep at least 8 bits
        fk = float(np.mean((word & ((1 << k) - 1)) == 0))
        if fk >= PAD_FRACTION:
            padded, frac = k, fk
        else:
            break
    out["padded_bits"] = padded
    out["effective"] = bit_depth - padded
    out["padded_fraction"] = round(frac, 5)
    return out


# ---------------------------------------------------------------------------- verdict


def _khz(hz: float | None) -> str:
    return "?" if hz is None else f"{hz / 1000:.1f}".replace(".", ",")


def decide(sample_rate: int, bit_depth: int, spec: dict[str, Any] | None, bits: dict[str, Any]):
    """Rule table: ``(verdict, confidence, findings, explanation)``. See the module docstring."""
    cut = spec.get("cutoff_hz") if spec else None
    brick = bool(spec and spec.get("brick_wall"))
    top = bool(spec and spec.get("reached_top"))
    drop = float(spec.get("drop_db") or 0) if spec else 0.0
    dyn = float(spec.get("dynamic_db") or 0) if spec else 0.0
    strong = dyn >= 40
    findings: list[str] = []
    conf = "medium"
    why: list[str] = []
    hires = sample_rate >= HIRES_MIN_RATE

    if spec is None or cut is None:
        why.append(spec["reason"] if spec and spec.get("reason") else "Segnale insufficiente per valutare lo spettro.")
        spectral = "inconclusive"
        conf = "low"
    elif hires:
        if cut >= HIRES_MIN_CUTOFF and not (brick and cut <= UPSAMPLE_MAX_CUTOFF):
            spectral = "hires_ok"
            conf = "high" if top else "medium"
            why.append(
                f"Lo spettro arriva fino a circa {_khz(cut)} kHz, oltre i 22–24 kHz di una "
                "sorgente CD: coerente con un vero hi-res."
            )
        elif brick and cut <= UPSAMPLE_MAX_CUTOFF and cut >= LOSSY_MIN:
            lossy = cut < 19000
            spectral = "lossy_source" if lossy else "upsampled"
            findings = ["upsampled"] + (["lossy_source"] if cut < LOSSY_MAX else [])
            if lossy:
                findings = ["lossy_source", "upsampled"]
            conf = "high" if (cut >= 20000 or lossy) and cut <= UPSAMPLE_SURE_CUTOFF and drop >= 35 and strong else "medium"
            why.append(
                f"Il contenuto termina nettamente a circa {_khz(cut)} kHz (caduta di {drop:.0f} dB in "
                f"300 Hz) in un file a {sample_rate / 1000:g} kHz: tipico di un master a "
                "44,1/48 kHz convertito"
                + (" o di una sorgente lossy." if cut < LOSSY_MAX else ".")
            )
        else:
            spectral = "inconclusive"
            conf = "low"
            why.append(
                f"Il contenuto arriva a circa {_khz(cut)} kHz senza un taglio netto riconoscibile: "
                "non basta per concludere."
            )
    elif sample_rate >= 44100:
        if top or cut >= CD_OK_CUTOFF:
            spectral = "cd_ok"
            conf = "high" if (top or cut >= 21000) else "medium"
            why.append(f"Contenuto fino a circa {_khz(cut)} kHz: coerente con una sorgente CD senza tagli.")
            if brick:
                why.append("Il taglio è netto ma a ridosso del limite del CD (filtri tipici di un master a 20 kHz).")
        elif brick and LOSSY_MIN <= cut < CD_OK_CUTOFF:
            spectral = "lossy_source"
            findings = ["lossy_source"]
            conf = "high" if (cut < 19000 and drop >= 30 and strong) else ("medium" if cut < 19000 else "low")
            why.append(
                f"Il contenuto termina nettamente a circa {_khz(cut)} kHz (caduta di {drop:.0f} dB in "
                "300 Hz): tipico del filtro passa-basso di MP3/AAC."
            )
            if cut >= 19000:
                why.append("Un taglio simile può avere anche un master digitale filtrato: confidenza ridotta.")
        else:
            spectral = "inconclusive"
            conf = "low"
            why.append(
                f"Il contenuto arriva a circa {_khz(cut)} kHz"
                + (" con un taglio netto fuori dagli intervalli tipici." if brick else " con un calo graduale, compatibile con il materiale musicale.")
            )
    else:
        spectral = "inconclusive"
        conf = "low"
        why.append(f"Frequenza di campionamento ({sample_rate} Hz) inferiore a quella del CD: nessun verdetto.")

    if spectral in ("lossy_source", "upsampled") and not findings:
        findings = [spectral]
    if spectral in ("hires_ok", "cd_ok"):
        findings = [spectral]

    eff = bits.get("effective")
    pb = bits.get("padded_bits")
    fake = bool(bit_depth > 16 and eff is not None and eff <= 16 and pb)
    if fake:
        findings.append("fake_24bit")
        # a file with padded bits is not "authentic" whatever the spectrum says
        findings = [x for x in findings if x not in ("hires_ok", "cd_ok")]
        fconf = "high" if bits.get("nonzero_samples", 0) >= 50000 else "medium"
        why.append(
            f"Gli ultimi {pb} bit sono a zero nel {bits['padded_fraction'] * 100:.2f}% dei campioni: "
            f"il segnale ha al più {eff} bit effettivi su {bit_depth} (16 bit imbottito)."
        )
        if not any(x in ("lossy_source", "upsampled") for x in findings):
            spectral, conf = "fake_24bit", fconf
        elif conf == "low":
            conf = fconf
    elif eff is not None and bit_depth > 16:
        why.append(f"Bit effettivi: {eff} su {bit_depth}.")

    verdict = "inconclusive"
    order = SUSPECT
    if hires and cut and cut >= 19000:
        order = ("upsampled", "lossy_source", "fake_24bit")  # a 20 kHz wall in 96 kHz = upsampling
    for v in order:
        if v in findings:
            verdict = v
            break
    else:
        if findings:
            verdict = findings[0]
    if verdict == "inconclusive":
        conf = "low"
    if verdict == "fake_24bit" and spectral != "fake_24bit":
        conf = "high" if bits.get("nonzero_samples", 0) >= 50000 else "medium"
    if not findings:
        findings = ["inconclusive"]
    return verdict, conf, findings, " ".join(why)


def analyze_samples(windows: list[np.ndarray], sample_rate: int, bit_depth: int) -> dict[str, Any]:
    """The whole analysis of already decoded windows."""
    bits = effective_bits(windows, bit_depth)
    sp = power_spectrum(windows, sample_rate)
    spec: dict[str, Any] | None
    if sp is None:
        spec = {"reason": "Audio troppo breve o silenzioso per l'analisi spettrale."}
        rms = None
    else:
        rms = round(sp.rms_db, 1)
        spec = find_cutoff(sp, sample_rate)
        if sp.rms_db < MIN_RMS_DB:
            spec["reason"] = f"Segnale molto debole (RMS {sp.rms_db:.0f} dBFS): materiale troppo quieto per giudicare lo spettro."
            spec["cutoff_hz"] = None
        elif spec["mid_db"] < MIN_MID_LEVEL_DB:
            spec["reason"] = "Poco contenuto alle medie frequenze (materiale quasi solo grave o silenzioso): lo spettro non è valutabile."
            spec["cutoff_hz"] = None
    verdict, conf, findings, text = decide(sample_rate, bit_depth, spec, bits)
    spec = spec or {}
    return {
        "version": ANALYSIS_VERSION,
        "sample_rate": sample_rate,
        "bit_depth": bit_depth,
        "windows": len(windows),
        "segments": sp.segments if sp else 0,
        "rms_db": rms,
        "cutoff_hz": spec.get("cutoff_hz"),
        "steepness_db_khz": spec.get("steepness_db_khz"),
        "brick_wall": bool(spec.get("brick_wall")),
        "reached_top": bool(spec.get("reached_top")),
        "floor_db": spec.get("floor_db"),
        "mid_db": spec.get("mid_db"),
        "dynamic_db": spec.get("dynamic_db"),
        "bits": bits,
        "verdict": verdict,
        "confidence": conf,
        "findings": findings,
        "title": TITLES[verdict],
        "explanation": f"{text} {HEURISTIC_NOTE}".strip(),
    }


def analyze_file(
    path: Path,
    sample_rate: int,
    bit_depth: int,
    channels: int,
    duration: float,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
    decoder: Decoder | None = None,
) -> dict[str, Any]:
    decode = decoder or ffmpeg_decoder(path, channels, registry, cancel)
    wins: list[np.ndarray] = []
    for start, length in plan_windows(duration):
        if cancel is not None and cancel.is_set():
            raise InterruptedError
        w = decode(start, length)
        if len(w):
            wins.append(w)
    if not wins:
        raise AnalysisError("Nessun campione decodificato")
    return analyze_samples(wins, sample_rate, bit_depth)


# ---------------------------------------------------------------------------- aggregation


def album_summary(statuses: list[tuple[str, dict[str, Any] | None]]) -> dict[str, Any]:
    """Album level: ``statuses`` = (effective status, analysis JSON) per track."""
    counts = {v: 0 for v in VERDICTS}
    by_finding = {v: 0 for v in VERDICTS}
    out: dict[str, Any] = {
        "total": len(statuses), "done": 0, "pending": 0, "running": 0, "error": 0,
        "suspects": 0, "worst": None, "majority": None,
    }  # fmt: skip
    for st, data in statuses:
        if st == "done" and data:
            out["done"] += 1
            v = data.get("verdict", "inconclusive")
            counts[v if v in counts else "inconclusive"] += 1
            for fnd in data.get("findings", []):
                if fnd in by_finding:
                    by_finding[fnd] += 1
            if v in SUSPECT:
                out["suspects"] += 1
        else:
            out[st if st in out else "pending"] += 1
    out["counts"] = counts
    out["by_finding"] = by_finding
    for v in SUSPECT:
        if counts[v]:
            out["worst"] = v
            break
    if out["done"]:
        out["majority"] = max(VERDICTS, key=lambda v: (counts[v], -VERDICTS.index(v)))
    return out
