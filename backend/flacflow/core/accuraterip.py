"""Zero-offset AccurateRip checks against a caller-supplied dBAR reference.

TOC, binary record layout and v1/v2 arithmetic follow the operator's published reference:
https://forum.dbpoweramp.com/forum/other-topics/developers-corner/20117-accuraterip-crc-calculation
"""

from __future__ import annotations

import itertools
import shutil
import struct
import subprocess
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from mutagen import MutagenError
from mutagen.flac import FLAC

from ..i18n import LocalizedError, Msg
from .export.mp3_encoder import ProcessRegistry

DECODERS = ProcessRegistry()

SAMPLES_PER_SECTOR = 588
DISCARD = SAMPLES_PER_SECTOR * 5
MAX_DBAR_SIZE = 1024 * 1024
MASK = 0xFFFFFFFF
HEADER = struct.Struct("<BIII")
ENTRY = struct.Struct("<BII")


class AccurateRipError(LocalizedError):
    pass


@dataclass(frozen=True)
class Disc:
    count: int
    id1: int
    id2: int
    cddb: int

    @property
    def filename(self) -> str:
        return f"dBAR-{self.count:03d}-{self.id1:08x}-{self.id2:08x}-{self.cddb:08x}.bin"


def disc_id(lengths: Sequence[int]) -> Disc:
    """CD track lengths in stereo sample frames, including gaps and the lead-out boundary."""
    if not 1 <= len(lengths) <= 99 or any(n <= 0 or n % SAMPLES_PER_SECTOR for n in lengths):
        raise AccurateRipError(Msg("accuraterip.ineligible"))
    offsets = [0, *itertools.accumulate(n // SAMPLES_PER_SECTOR for n in lengths)]
    summed = sum(offsets) & MASK
    weighted = sum(i * max(offset, 1) for i, offset in enumerate(offsets, 1)) & MASK
    cddb_sum = sum(int(digit) for offset in offsets[:-1] for digit in str((offset + 150) // 75))
    cddb = (cddb_sum % 255) << 24 | (offsets[-1] // 75) << 8 | len(lengths)
    return Disc(len(lengths), summed, weighted, cddb)


def flac_lengths(paths: Sequence[Path]) -> list[int]:
    lengths = []
    for path in paths:
        try:
            info = FLAC(path).info
        except (OSError, MutagenError) as exc:
            raise AccurateRipError(Msg("accuraterip.unreadable")) from exc
        if (info.sample_rate, info.bits_per_sample, info.channels) != (44100, 16, 2):
            raise AccurateRipError(Msg("accuraterip.ineligible"))
        lengths.append(info.total_samples)
    return lengths


def checksums(blocks: Iterator[bytes], samples: int, first: bool, last: bool) -> tuple[int, int]:
    """Multiply little-endian stereo words at their 1-based position in the track."""
    lo = DISCARD if first else 1
    hi = samples - DISCARD if last else samples
    if hi < lo:
        raise AccurateRipError(Msg("accuraterip.ineligible"))
    start = 1
    sum_low = sum_high = 0
    for block in blocks:
        values = np.frombuffer(block, dtype="<u4")
        stop = start + len(values)
        left, right = max(lo, start), min(hi + 1, stop)
        if left < right:
            products = np.arange(left, right, dtype=np.uint64) * values[left - start : right - start]
            sum_low = (sum_low + int((products & MASK).sum())) & MASK
            sum_high = (sum_high + int((products >> 32).sum())) & MASK
        start = stop
    if start - 1 != samples:
        raise AccurateRipError(Msg("accuraterip.unreadable"))
    return sum_low, (sum_low + sum_high) & MASK


def flac_checksums(path: Path, samples: int, first: bool, last: bool) -> tuple[int, int]:
    flac = shutil.which("flac")
    if flac is None:
        raise AccurateRipError(Msg("cue.flac_missing"))
    cmd = [flac, "--silent", "--decode", "--stdout", "--force-raw-format",
           "--endian=little", "--sign=signed", "--", str(path)]
    try:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            DECODERS.add(process)
            assert process.stdout is not None
            try:
                crcs = checksums(iter(lambda: process.stdout.read(1024 * 1024), b""), samples, first, last)
                if process.wait():
                    raise AccurateRipError(Msg("accuraterip.unreadable"))
            except BaseException:
                process.kill()
                raise
            finally:
                DECODERS.remove(process)
    except (OSError, ValueError) as exc:
        raise AccurateRipError(Msg("accuraterip.unreadable")) from exc
    return crcs


def read_dbar(blob: bytes | bytearray, disc: Disc) -> list[list[tuple[int, int]]]:
    """Each record is one pressing, with a confidence and track checksum per track."""
    records = []
    expected = (disc.count, disc.id1, disc.id2, disc.cddb)
    if not blob or len(blob) > MAX_DBAR_SIZE:
        raise AccurateRipError(Msg("accuraterip.invalid"))
    offset = 0
    while offset < len(blob):
        if len(blob) - offset < HEADER.size:
            raise AccurateRipError(Msg("accuraterip.invalid"))
        header = HEADER.unpack_from(blob, offset)
        start = offset + HEADER.size
        offset = start + header[0] * ENTRY.size
        if not 1 <= header[0] <= 99 or offset > len(blob):
            raise AccurateRipError(Msg("accuraterip.invalid"))
        if header == expected:
            records.append([(n, crc) for n, crc, _ in ENTRY.iter_unpack(blob[start:offset])])
    if not records:
        raise AccurateRipError(Msg("accuraterip.wrong_disc"))
    return records


def match(checks: Sequence[tuple[int, int]], records: Sequence[Sequence[tuple[int, int]]]) -> tuple[int | None, list[int]]:
    """Require every track to agree on one pressing and one algorithm for a disc match."""
    options = []
    for record in records:
        if len(record) != len(checks):
            continue
        for version in (0, 1):
            confidence = [n if crc != 0 and n > 0 and checksum[version] == crc else 0
                          for checksum, (n, crc) in zip(checks, record, strict=True)]
            options.append((confidence, version + 1))
    confidence, version = max(options, key=lambda x: (sum(n > 0 for n in x[0]), sum(x[0]), x[1]), default=([], 0))
    return (version if confidence and all(confidence) else None), confidence
