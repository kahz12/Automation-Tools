"""Pure-Python FLAC header parsing, spectral wall detection, and verdict logic.

Contains the dependency-free STREAMINFO decoder, frequency-band analysis,
high-resolution deficit check, and verdict rules so audio heuristics stay
decoupled from ffmpeg subprocess execution and Rich terminal rendering.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

_FLAC_MAGIC = b"fLaC"
_STREAMINFO_BYTES = 34

# Where the sweep starts. Low enough to catch the wall a 64 kbps encoder
# leaves, high enough that the first band is still loud in ordinary music and
# can serve as the reference.
_SWEEP_START_HZ = 11000
_BAND_HZ = 1000

# A band quieter than this holds nothing worth measuring.
_FLOOR_DB = -70.0

# What separates a codec wall from a recording that is simply dull.
#
# A lossy encoder truncates: the spectrum is flat and then it is gone, a drop
# of 15 to 50 dB between two neighbouring 1 kHz bands. A quiet or old
# recording rolls off instead, a few dB per band, accelerating smoothly — and
# measured over the whole sweep that roll-off also adds up to tens of dB,
# which is why a total-drop test calls genuine lossless files fake. So the
# wall has to be a concentrated drop coming off a flat stretch — and measured
# across a short window, because at 1 kHz resolution a real encoder's wall
# lands between two bands and reads as two large steps rather than one.
_WALL_DB = 20.0        # cumulative drop across the window that counts as a wall
_WALL_SPAN = 2         # bands the drop may be spread over
_SLOPE_DB = 4.0        # one-step drop that is just a roll-off
_PLATEAU_BANDS = 3     # flat bands required in front of a wall

# What lies above a wall is nothing at all: an encoder writes zeroes, so the
# remaining bands sit flat against each other and far under the music. A
# roll-off keeps declining instead, and never flattens out.
_TAIL_FLAT_DB = 4.0    # spread allowed among the bands above a wall
_TAIL_DEPTH_DB = 25.0  # how far under the reference that floor must sit
# When the wall lands at the top of the sweep there is no floor left to look
# at, so the drop has to bottom out in outright silence to count.
_SILENCE_DB = -75.0

# Seconds of audio to analyse, taken from the middle of the track: intros are
# often quiet, and a quiet passage has no treble to measure either way.
_ANALYSIS_SECONDS = 30

# FLAC's stored MD5 covers the raw samples at exactly the declared depth.
_PCM_FORMATS = {8: "u8", 16: "s16le", 24: "s24le", 32: "s32le"}

# Cutoff (Hz) -> the encoder that leaves one there. The bands are 1 kHz wide,
# so neighbouring bitrates cannot be told apart and the labels say so rather
# than naming a number the measurement does not support.
_LOSSY_PROFILES: Tuple[Tuple[int, str], ...] = (
    (13000, "MP3 64 kbps or a heavily compressed stream"),
    (15000, "MP3 96-112 kbps or AAC ~64 kbps"),
    (16000, "MP3 128 kbps or AAC ~96 kbps"),
    (17000, "MP3 128-160 kbps"),
    (18000, "MP3 ~160 kbps or AAC ~112 kbps"),
    (19000, "MP3 192 kbps or AAC 128 kbps"),
    (20000, "MP3 256-320 kbps or LAME V2"),
    (21000, "MP3 320 kbps or LAME V0"),
)
_PROFILE_TOL_HZ = 600

# CD audio's ceiling, and the band boundary that stands in for it. Anything
# claiming a higher rate has to justify it with content above this line.
_CD_NYQUIST_HZ = 22050
_CD_BAND_EDGE = 22000
# How far the above-CD bands may sit below the rest before the extra sample
# rate is decoration. A resampler leaves a shallow skirt there; genuine 96 kHz
# content is as loud up there as it is below.
_HIRES_DEFICIT_DB = 10.0

AUTHENTIC = "authentic"
TRANSCODED = "transcoded"
UPSCALED = "upscaled"
CORRUPT = "corrupt"
INCONCLUSIVE = "inconclusive"
UNREADABLE = "unreadable"

# The verdicts that make a run fail.
FAILING = (TRANSCODED, UPSCALED, CORRUPT, UNREADABLE)


@dataclass(slots=True)
class StreamInfo:
    """What a FLAC says about itself in its own header."""
    sample_rate: int
    channels: int
    bits: int
    samples: int
    md5: str = ""          # "" when the encoder stored no checksum

    @property
    def nyquist(self) -> int:
        """Highest frequency the sample rate can hold, in Hz."""
        return self.sample_rate // 2

    @property
    def duration(self) -> float:
        """Length in seconds, or 0 if the sample rate is unknown."""
        if not self.sample_rate:
            return 0.0
        return self.samples / float(self.sample_rate)


@dataclass(slots=True)
class FlacReport:
    """Everything one file's analysis found."""
    path: str
    status: str
    stream: Optional[StreamInfo] = None
    cutoff_hz: Optional[int] = None
    likely_source: Optional[str] = None
    md5_ok: Optional[bool] = None      # None: not stored, or not checked
    dead_low_bits: int = 0
    measurable: bool = False           # was there any treble to judge?
    floor_observed: bool = False       # was there silence above the wall to see?
    hires_deficit_db: Optional[float] = None
    notes: List[str] = field(default_factory=list)

    @property
    def format_label(self) -> str:
        """Bit depth and sample rate, such as '16-bit / 44.1 kHz'."""
        if not self.stream:
            return "?"
        s = self.stream
        return f"{s.bits}-bit / {s.sample_rate / 1000:g} kHz"

    @property
    def cutoff_label(self) -> str:
        """Detected frequency cutoff in kHz, or a dash when there is none."""
        if self.cutoff_hz is None:
            return "—"
        return f"{self.cutoff_hz / 1000:g} kHz"


def read_streaminfo(path: str) -> Optional[StreamInfo]:
    """Parses the STREAMINFO block, or None if this is not a readable FLAC.

    Skips any prepended ID3v2 tag (commonly added by taggers and accepted by
    libFLAC/ffmpeg) before checking the ``fLaC`` marker and verifying that
    metadata block 0 is indeed STREAMINFO (type 0).
    """
    try:
        with open(path, "rb") as handle:
            lead = handle.read(4)
            if lead.startswith(b"ID3"):
                rest = handle.read(6)
                if len(rest) < 6:
                    return None
                header = lead + rest
                flags = header[5]
                tag_size = (
                    ((header[6] & 0x7F) << 21)
                    | ((header[7] & 0x7F) << 14)
                    | ((header[8] & 0x7F) << 7)
                    | (header[9] & 0x7F)
                )
                if flags & 0x10:  # ID3v2.4 footer present
                    tag_size += 10
                handle.seek(10 + tag_size)
                lead = handle.read(4)
            if lead != _FLAC_MAGIC:
                return None
            block_header = handle.read(4)
            if len(block_header) < 4 or (block_header[0] & 0x7F) != 0:
                return None
            block = handle.read(_STREAMINFO_BYTES)
    except OSError:
        return None
    if len(block) < _STREAMINFO_BYTES:
        return None

    packed = int.from_bytes(block[10:18], "big")
    sample_rate = (packed >> 44) & 0xFFFFF
    channels = ((packed >> 41) & 0x7) + 1
    bits = ((packed >> 36) & 0x1F) + 1
    samples = packed & 0xFFFFFFFFF
    digest = block[18:34]
    if not sample_rate:
        return None
    return StreamInfo(
        sample_rate=sample_rate,
        channels=channels,
        bits=bits,
        samples=samples,
        md5="" if digest == b"\x00" * 16 else digest.hex(),
    )


def band_edges(nyquist: int) -> List[int]:
    """The band boundaries to sweep for a given Nyquist frequency.

    Every band is exactly _BAND_HZ wide. A narrower leftover band at the top
    would measure almost nothing simply because it is narrow, and a sweep
    cannot tell that apart from a codec wall, so the sweep stops at the last
    whole band instead.
    """
    ceiling = min(nyquist, _CD_NYQUIST_HZ + 4 * _BAND_HZ)
    edges = list(range(_SWEEP_START_HZ, ceiling + 1, _BAND_HZ))
    return edges if len(edges) >= 2 else []


def is_measurable(energies: Dict[Tuple[int, int], float]) -> bool:
    """Whether there is enough signal in the sweep to conclude anything.

    If even the lowest band is near silence the track has no treble to begin
    with — a solo piano, a 1950s master, a fade. There is nothing to measure,
    which is not the same as finding nothing wrong.
    """
    if not energies:
        return False
    return energies[sorted(energies)[0]] >= _FLOOR_DB


def find_cutoff(energies: Dict[Tuple[int, int], float]) -> Tuple[Optional[int], bool]:
    """Where a lossy encoder truncated the audio, and how sure we can be.

    Looks for a large drop that comes off a flat stretch. Both halves matter:
    size alone convicts any recording with a steep roll-off, since a smooth
    slope eventually adds up to the same total drop.

    Returns (frequency, floor_observed). The flag is the difference between
    evidence and a guess. A wall in the middle of the sweep leaves bands above
    it to inspect, and an encoder's silence up there is unmistakable. A wall in
    the last band leaves nothing to inspect, and around 20 kHz a high-bitrate
    MP3 and a steeply filtered CD master look exactly alike.
    """
    if not is_measurable(energies):
        return None, False
    bands = sorted(energies)
    levels = [energies[band] for band in bands]
    reference = levels[0]

    for index in range(1, len(levels)):
        window = levels[index:index + _WALL_SPAN]
        bottom = min(window)
        if levels[index - 1] - bottom < _WALL_DB:
            continue

        # Look back over the run-up. A wall stands at the end of a plateau; a
        # roll-off has already been falling for a while by the time it drops
        # this far, so its first big step is the end of a curve, not a wall.
        start = max(1, index - _PLATEAU_BANDS)
        run_up = [levels[j - 1] - levels[j] for j in range(start, index)]
        if not all(previous < _SLOPE_DB for previous in run_up):
            return None, False

        # And look at what is left above it. An encoder writes silence up
        # there, flat and deep; a recording that is merely dark keeps sloping.
        tail = levels[index + window.index(bottom) + 1:]
        if len(tail) >= 2:
            if max(tail) - min(tail) > _TAIL_FLAT_DB:
                return None, False
            if sum(tail) / len(tail) > reference - _TAIL_DEPTH_DB:
                return None, False
            return bands[index][0], True
        if bottom > _SILENCE_DB:
            return None, False
        return bands[index][0], False
    return None, False


def hires_deficit(energies: Dict[Tuple[int, int], float]) -> Optional[float]:
    """How far the content above CD's ceiling sits below the rest, in dB.

    The question a "96 kHz" file has to answer. Upsampling leaves a decaying
    skirt up there instead of audio, and a skirt measures tens of dB down.
    """
    below = [level for band, level in energies.items() if band[1] <= _CD_BAND_EDGE]
    above = [level for band, level in energies.items() if band[0] >= _CD_BAND_EDGE]
    if not below or not above:
        return None
    return sum(below) / len(below) - sum(above) / len(above)


def match_profile(cutoff_hz: int) -> Optional[str]:
    """The encoder a given cutoff points at, if any is a close enough fit."""
    for frequency, name in _LOSSY_PROFILES:
        if abs(cutoff_hz - frequency) <= _PROFILE_TOL_HZ:
            return name
    return None


def _decide(report: FlacReport) -> None:
    """Turns the measurements into a verdict, worst finding first."""
    stream = report.stream
    if stream is None:
        report.status = UNREADABLE
        return

    if report.md5_ok is False:
        report.status = CORRUPT
        report.notes.append(
            "The audio does not match the checksum the file carries."
        )
        return

    if not report.measurable:
        report.status = INCONCLUSIVE
        report.notes.append(
            "Too little high-frequency content to judge. Normal for quiet, "
            "sparse or old recordings, and for silence."
        )
        return

    cutoff = report.cutoff_hz
    if cutoff is not None and report.floor_observed:
        report.status = TRANSCODED
        report.likely_source = match_profile(cutoff)
        where = (f"where {report.likely_source} stops"
                 if report.likely_source else "where no lossless source would")
        report.notes.append(
            f"Audio stops dead at {cutoff / 1000:g} kHz, {where}, and there is "
            "nothing but silence above it."
        )
        return
    if cutoff is not None:
        # The wall is in the last band the sweep can see, so there is no
        # silence above it to confirm. Say what was measured and stop there.
        report.status = INCONCLUSIVE
        report.likely_source = match_profile(cutoff)
        report.notes.append(
            f"Content stops abruptly at {cutoff / 1000:g} kHz. That is where "
            f"{report.likely_source or 'a high-bitrate encoder'} cuts, but also "
            "where a steeply filtered CD master ends, and the sweep cannot see "
            "past it. Check the spectrogram."
        )
        return

    # A rate above CD has to be paid for in content above CD's ceiling.
    deficit = report.hires_deficit_db
    if (stream.sample_rate > 48000 and deficit is not None
            and deficit > _HIRES_DEFICIT_DB):
        report.status = UPSCALED
        report.notes.append(
            f"Declared {stream.sample_rate / 1000:g} kHz, but above 22 kHz the "
            f"signal is {deficit:.0f} dB down: resampled from a 44.1 or 48 kHz "
            "source."
        )
        return
    if stream.bits > 16 and report.dead_low_bits >= 8:
        report.status = UPSCALED
        report.notes.append(
            f"Declared {stream.bits}-bit but the low 8 bits are always zero: "
            "padded from 16-bit."
        )
        return

    report.status = AUTHENTIC
