"""The sung voice to notes, and notes to MIDI."""

from itertools import pairwise
from pathlib import Path
from statistics import median

import librosa
import numpy as np
import pretty_midi

from chordout.song import Note

Sung = tuple[float, float, float]  # start, end and unrounded MIDI pitch

FAINT = 0.01  # 40 dB below the loudest second; leakage where nobody sings is fainter still
FRAME = 0.016  # seconds between swift-f0's pitches
PAUSE_SECONDS = 0.3  # a shorter silence does not end a phrase
PHRASE_SECONDS = 20  # no phrase is longer, because the model's memory grows with the square of it
MARGIN_SECONDS = 0.1  # kept around a phrase, so that soft starts and ends are heard
SHORTEST = 0.05  # seconds; anything shorter is a blip
# A new attack this close to a note's start or end is that edge itself.
EDGE_SECONDS = 0.09
SURE = 0.5  # swift-f0's confidence that a frame is sung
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


def _tuning(notes: list[Sung]) -> float:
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
        round(note.end - note.start, 3) <= FAKE_SECONDS
        and bool(near)
        and abs(note.midi - median(near)) >= FAKE_SEMITONES
        and confidence[round(note.start / FRAME) : round(note.end / FRAME)].mean() < FAKE_CONFIDENCE
    )


def phrases(voice: np.ndarray, sr: int) -> list[tuple[int, int]]:
    """First and last sample of each stretch of singing in mono audio."""
    window, hop = 4096, 1024
    longest = PHRASE_SECONDS * sr
    spans = []
    for start, end in librosa.effects.split(voice, top_db=30, frame_length=window, hop_length=hop).tolist():
        if spans and start - spans[-1][1] < PAUSE_SECONDS * sr and end - spans[-1][0] < longest:
            start = spans.pop()[0]
        while end - start > longest:
            level = librosa.feature.rms(y=voice[start : start + longest], frame_length=window, hop_length=hop)[0]
            half = len(level) // 2
            quietest = start + (half + int(level[half:-1].argmin())) * hop
            spans.append((start, quietest))
            start = quietest
        spans.append((start, end))
    margin = round(MARGIN_SECONDS * sr)
    # Phrases that touch share the gap, or their notes would overlap.
    middles = [(a[1] + b[0]) // 2 for a, b in pairwise(spans)]
    return [(max(start - margin, low), min(end + margin, high))
            for (start, end), low, high in zip(spans, [0, *middles], [*middles, len(voice)])]


def _attacks(voice: np.ndarray, sr: int) -> np.ndarray:
    """Seconds at which the voice's spectrum (FFT) clearly gains new sound, as at a new syllable."""
    rate, hop = 22050, 128
    voice = librosa.resample(voice, orig_sr=sr, target_sr=rate)
    mel = librosa.feature.melspectrogram(
        y=voice, sr=rate, n_fft=1024, hop_length=hop, n_mels=96, fmin=80, fmax=9000)
    mel = librosa.power_to_db(mel, ref=np.max, top_db=60)
    # Neighbouring bands count as the same sound, so a slide or vibrato is no attack.
    flux = librosa.onset.onset_strength(S=mel, sr=rate, hop_length=hop, lag=4, max_size=3, center=False)
    peaks = librosa.util.peak_pick(flux, pre_max=6, post_max=6, pre_avg=20, post_avg=20, delta=1, wait=12)
    return peaks[flux[peaks] > 2] * hop / rate


def _split(notes: list[Sung], attacks: np.ndarray) -> list[Sung]:
    """The notes, cut at each attack inside them, without blips."""
    pieces = []
    for start, end, midi in notes:
        inside = attacks[(attacks > start + EDGE_SECONDS) & (attacks < end - EDGE_SECONDS)]
        # Rounded to the ms, or float error makes touching notes overlap.
        edges = [round(float(t), 3) for t in (start, *inside, end)]
        pieces += [(a, b, midi) for a, b in pairwise(edges) if round(b - a, 3) >= SHORTEST]
    return pieces


def _sung_pitch(start: float, end: float, midi: float, pitch) -> float:
    """The median tracked pitch in the middle of a note, or `midi` if the tracker is unsure there."""
    edge = 0.15 * (end - start)
    middle = ((pitch.timestamps >= start + edge) & (pitch.timestamps < end - edge)
              & (pitch.confidence > SURE))
    if middle.sum() < 3:
        return midi
    return float(69 + 12 * np.log2(np.median(pitch.pitch_hz[middle]) / 440))


def transcribe(
    voice: np.ndarray, sr: int, pitch, detailed: list[Sung], simple: list[Sung]
) -> tuple[list[Note], list[Note]]:
    """The detailed and the simple melody of a mono voice.

    `pitch` is its `models.track_pitch`; `detailed` and `simple` are from `models.split_notes`.
    """
    attacks = _attacks(voice, sr)
    detailed, simple = (
        [(a, b, _sung_pitch(a, b, midi, pitch)) for a, b, midi in _split(notes, attacks)]
        for notes in (detailed, simple)
    )
    tuning = _tuning(detailed)

    def named(sung: list[Sung]) -> list[Note]:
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
