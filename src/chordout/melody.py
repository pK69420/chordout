"""Sung pitch to notes, and notes to MIDI."""

from dataclasses import replace
from pathlib import Path
from statistics import median

import numpy as np
import pretty_midi

from chordout import models
from chordout.song import Note

FAINT = 0.01  # 40 dB below the loudest second; leakage where nobody sings is fainter still
FRAME = 0.016  # seconds between swift-f0's pitches
# How long a new pitch must last to become its own note, in ms; a leap needs half of it.
DETAILED_HOLD = 50
SIMPLE_HOLD = 120
# How well notes agree on a tuning, 0 to 1. Measured: singing 0.25 and up, speech 0.17 at most.
IN_TUNE = 0.2
# A leap that is short, far from the notes around it and unsure is a wrong pitch, not singing.
FAKE_SECONDS = 0.2
FAKE_SEMITONES = 8
FAKE_CONFIDENCE = 0.8


def _loudest_second(audio: np.ndarray, sr: int) -> float:
    """RMS of the loudest second of mono or channels-first audio."""
    power = np.atleast_2d(audio**2).mean(axis=0)
    return float(np.sqrt(np.add.reduceat(power, np.arange(0, len(power), sr)).max() / sr))


def has_singing(vocals: np.ndarray, instrumental: np.ndarray) -> bool:
    """Whether separated stems (44.1 kHz) hold a voice, not just faint leakage."""
    return _loudest_second(vocals, 44100) > FAINT * _loudest_second(instrumental, 44100)


def _tuning(notes: list[tuple[float, float, float]]) -> float:
    """How far the singer sits from A440 in semitones, or 0 when the notes don't agree on it."""
    if not notes:
        return 0.0
    # The average angle around one semitone, where longer notes count for more.
    angle = np.average([np.exp(2j * np.pi * pitch) for _, _, pitch in notes],
                       weights=[end - start for start, end, _ in notes])
    return float(np.angle(angle) / (2 * np.pi)) if abs(angle) >= IN_TUNE else 0.0


def _is_fake(notes: list[Note], i: int, confidence: np.ndarray) -> bool:
    note = notes[i]
    near = [n.midi for n in notes[max(0, i - 4) : i] + notes[i + 1 : i + 5]
            if abs(n.start - note.start) <= 3]
    return (
        note.end - note.start < FAKE_SECONDS
        and bool(near)
        and abs(note.midi - median(near)) >= FAKE_SEMITONES
        and confidence[round(note.start / FRAME) : round(note.end / FRAME)].mean() < FAKE_CONFIDENCE
    )


def transcribe(pitch) -> tuple[list[Note], list[Note]]:
    """The detailed and the simple melody in a song's `models.track_pitch`."""
    level = 10 ** (pitch.loudness_db / 20)
    faint = level < FAINT * _loudest_second(level, round(1 / FRAME))
    pitch = replace(pitch, confidence=np.where(faint, 0, pitch.confidence))
    detailed, simple = (models.split_notes(pitch, hold) for hold in (DETAILED_HOLD, SIMPLE_HOLD))
    tuning = _tuning(detailed)

    def named(sung: list[tuple[float, float, float]]) -> list[Note]:
        notes = [Note(start, end, round(midi - tuning)) for start, end, midi in sung]
        return [note for i, note in enumerate(notes) if not _is_fake(notes, i, pitch.confidence)]

    melodies = named(detailed), named(simple)
    # A voice too weak for one simple note is not singing.
    return melodies if melodies[1] else ([], [])


def write_midi(notes: list[Note], tempo: float | None, path: Path) -> None:
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo or 120)
    piano = pretty_midi.Instrument(program=0)
    piano.notes = [pretty_midi.Note(100, n.midi, n.start, n.end) for n in notes]
    midi.instruments.append(piano)
    midi.write(str(path))
