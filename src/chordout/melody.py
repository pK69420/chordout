"""Sung pitch to notes, and notes to MIDI."""

from pathlib import Path

import librosa
import numpy as np
import pretty_midi

from chordout.song import Note

SMOOTH = 0.15  # median window, wide enough to flatten vibrato
SHORTEST = 0.1
HOLD = 0.75  # semitones; over half, so a pitch between two keys doesn't flip between them
PITCH_SR = 22050


def frames_to_notes(f0: np.ndarray, times: np.ndarray) -> list[Note]:
    """Notes from a pitch track in Hz, evenly spaced, NaN where unvoiced."""
    if len(times) < 2:
        return []
    step = float(times[1] - times[0])
    half = round(SMOOTH / step) // 2
    midi = librosa.hz_to_midi(f0)
    voiced = ~np.isnan(midi)
    pitch = np.full(len(midi), -1)  # -1 is silence
    for run in np.split(np.arange(len(midi)), np.flatnonzero(np.diff(voiced)) + 1):
        if voiced[run[0]]:
            padded = np.pad(midi[run], half, mode="edge")
            windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * half + 1)
            smooth = np.median(windows, axis=1)
            held = round(smooth[0])
            for i, value in zip(run, smooth):
                if abs(value - held) > HOLD:
                    held = round(value)
                pitch[i] = held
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
    return frames_to_notes(f0, librosa.times_like(f0, sr=PITCH_SR))


def write_midi(notes: list[Note], tempo: float | None, path: Path) -> None:
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo or 120)
    piano = pretty_midi.Instrument(program=0)
    piano.notes = [pretty_midi.Note(100, n.midi, n.start, n.end) for n in notes]
    midi.instruments.append(piano)
    midi.write(str(path))
