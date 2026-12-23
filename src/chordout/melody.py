"""Sung pitch to notes, and notes to MIDI."""

from dataclasses import dataclass
from pathlib import Path
from statistics import median

import librosa
import numpy as np
import pretty_midi

from chordout.song import Note

SMOOTH = 0.15  # median window, wide enough to flatten vibrato
SHORTEST = 0.1
HOLD = 0.75  # semitones; over half, so a pitch between two keys doesn't flip between them
PITCH_SR = 22050
FAINT = 0.01  # 40 dB below the loudest second; leakage where nobody sings is fainter still
# For the simple melody: what counts as a stray leap, and as a slide or ornament.
STRAY = 0.35
STRAY_SEMITONES = 9
ORNAMENT = 0.18
ORNAMENT_GAP = 0.06
ORNAMENT_SEMITONES = 2
REPEAT_GAP = 0.08


def _loudest_second(audio: np.ndarray, sr: int) -> float:
    """RMS of the loudest second of mono or channels-first audio."""
    power = np.atleast_2d(audio**2).mean(axis=0)
    return float(np.sqrt(np.add.reduceat(power, np.arange(0, len(power), sr)).max() / sr))


def has_singing(vocals: np.ndarray, instrumental: np.ndarray) -> bool:
    """Whether separated stems (44.1 kHz) hold a voice, not just faint leakage."""
    return _loudest_second(vocals, 44100) > FAINT * _loudest_second(instrumental, 44100)


def frames_to_notes(f0: np.ndarray, times: np.ndarray) -> list[Note]:
    """Notes from a pitch track in Hz, evenly spaced, NaN where unvoiced."""
    if len(times) < 2:
        return []
    step = float(times[1] - times[0])
    half = round(SMOOTH / step) // 2
    midi = librosa.hz_to_midi(f0)
    voiced = ~np.isnan(midi)
    if not voiced.any():
        return []
    # How far the singer sits from A440, as the average angle around one semitone.
    midi -= np.angle(np.exp(2j * np.pi * midi[voiced]).mean()) / (2 * np.pi)
    pitch = np.full(len(midi), -1)  # -1 is silence
    for run in np.split(np.arange(len(midi)), np.flatnonzero(np.diff(voiced)) + 1):
        if voiced[run[0]]:
            padded = np.pad(midi[run], half, mode="edge")
            windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * half + 1)
            smooth = np.median(windows, axis=1)
            held = [round(smooth[0])]
            for value in smooth[1:]:
                held.append(round(value) if abs(value - held[-1]) > HOLD else held[-1])
            for part in np.split(np.arange(len(run)), np.flatnonzero(np.diff(held)) + 1):
                # By its median, as a note often starts with a scoop up to its pitch.
                pitch[run[part]] = round(np.median(smooth[part]))
    edges = [0, *(np.flatnonzero(np.diff(pitch)) + 1), len(pitch)]
    at = [*times.tolist(), float(times[-1]) + step]
    return [
        Note(at[a], at[b], int(pitch[a]))
        for a, b in zip(edges, edges[1:])
        # in frames, so float error in the times can't drop a note of exactly SHORTEST
        if pitch[a] >= 0 and b - a >= SHORTEST / step - 1e-6
    ]


def transcribe(vocals: np.ndarray, sr: int) -> list[Note]:
    """Notes sung in a mono vocal track."""
    y = librosa.resample(vocals, orig_sr=sr, target_sr=PITCH_SR)
    f0, _, _ = librosa.pyin(
        y, fmin=librosa.note_to_hz("C2"), fmax=librosa.note_to_hz("C6"), sr=PITCH_SR
    )
    level = librosa.feature.rms(y=y)[0]  # same frames as pyin by default
    f0[level < FAINT * _loudest_second(y, PITCH_SR)] = np.nan
    return frames_to_notes(f0, librosa.times_like(f0, sr=PITCH_SR))


@dataclass
class _Part:
    """A note being simplified."""

    start: float
    end: float
    midi: int
    # Whether a fold or drop made the boundary with the note before, or after.
    joins_before: bool = False
    joins_after: bool = False


def _without_strays(notes: list[Note]) -> list[_Part]:
    """Drop short notes far from the notes around them."""
    parts: list[_Part] = []
    dropped = False
    for i, note in enumerate(notes):
        around = notes[max(0, i - 4) : i] + notes[i + 1 : i + 5]
        near = [n.midi for n in around if abs(n.start - note.start) <= 3]
        if note.end - note.start < STRAY and near and abs(note.midi - median(near)) >= STRAY_SEMITONES:
            dropped = True
            if parts:
                parts[-1].joins_after = True
            continue
        parts.append(_Part(note.start, note.end, note.midi, joins_before=dropped))
        dropped = False
    return parts


def _leads(short: _Part, to: _Part) -> bool:
    """Whether a short note is only a slide or ornament on its neighbour."""
    # A repeat was sung again, and a run of short notes is the tune itself. A note that has
    # taken in a fold was long already, so the length covers that too.
    return 0 < abs(to.midi - short.midi) <= ORNAMENT_SEMITONES and to.end - to.start >= ORNAMENT


def _fold_one(parts: list[_Part]) -> bool:
    """Fold the shortest slide or ornament into the note it leads to, or else the one before."""
    for i in sorted(range(len(parts)), key=lambda i: parts[i].end - parts[i].start):
        short = parts[i]
        if short.end - short.start >= ORNAMENT:
            break
        after = parts[i + 1] if i + 1 < len(parts) else None
        before = parts[i - 1] if i else None
        if after and after.start - short.end <= ORNAMENT_GAP and _leads(short, after):
            after.start = short.start
            after.joins_before = True
        elif before and short.start - before.end <= ORNAMENT_GAP and _leads(short, before):
            before.end = short.end
            before.joins_after = True
        else:
            continue
        del parts[i]
        return True
    return False


def simplify(notes: list[Note]) -> list[Note]:
    """The tune without stray leaps, slides and ornaments. Notes must not overlap."""
    parts = _without_strays(sorted(notes, key=lambda n: n.start))
    while _fold_one(parts):
        pass
    joined: list[_Part] = []
    for part in parts:
        last = joined[-1] if joined else None
        # Only where folding made the repeat: notes really sung again stay apart.
        if (last and last.midi == part.midi and part.start - last.end <= REPEAT_GAP
                and (last.joins_after or part.joins_before)):
            last.end, last.joins_after = part.end, part.joins_after
        else:
            joined.append(part)
    return [Note(p.start, p.end, p.midi) for p in joined]


def write_midi(notes: list[Note], tempo: float | None, path: Path) -> None:
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo or 120)
    piano = pretty_midi.Instrument(program=0)
    piano.notes = [pretty_midi.Note(100, n.midi, n.start, n.end) for n in notes]
    midi.instruments.append(piano)
    midi.write(str(path))
