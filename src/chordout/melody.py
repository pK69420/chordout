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
PHRASE_SECONDS = 20  # longer singing is cut, because the model's memory grows with the square of it
OVERLAP_SECONDS = 1
MARGIN_SECONDS = 0.1  # kept around a phrase, so that soft starts and ends are heard
SHORTEST = 0.05  # seconds; anything shorter is a blip
# A new attack this close to a note's start or end is that edge itself.
EDGE_SECONDS = 0.09
SURE = 0.5  # swift-f0's confidence that a frame is sung
# A tracked pitch further than this from the model's own must hold steady for most of the note.
CLOSE_SEMITONES = 1.5
STEADY_SEMITONES = 0.5
STEADY_SHARE = 0.7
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
    """First and last sample to hear for each stretch of singing in mono audio.

    Stretches longer than PHRASE_SECONDS are cut, and both sides hear OVERLAP_SECONDS past the cut.
    """
    window, hop = 4096, 1024
    longest, overlap, margin = (round(s * sr) for s in (PHRASE_SECONDS, OVERLAP_SECONDS, MARGIN_SECONDS))
    stretches = []
    for start, end in librosa.effects.split(voice, top_db=30, frame_length=window, hop_length=hop).tolist():
        if stretches and start - stretches[-1][1] < PAUSE_SECONDS * sr:
            start = stretches.pop()[0]
        stretches.append((start, end))
    spans = []
    for start, end in stretches:
        first, last = max(start - margin, 0), min(end + margin, len(voice))
        while end - start > longest:
            level = librosa.feature.rms(y=voice[start : start + longest], frame_length=window, hop_length=hop)[0]
            half = len(level) // 2
            start += (half + int(level[half:-1].argmin())) * hop  # the quietest spot
            spans.append((first, min(start + overlap, last)))
            first = start - overlap
        spans.append((first, last))
    return spans


def _join(phrases: list[list[Sung]], spans: list[tuple[int, int]], sr: int) -> list[Sung]:
    """The notes of all phrases, with each note near a cut kept once, from the side it starts on."""
    joined = phrases[0]
    for notes, (_, heard_until), (heard_from, _) in zip(phrases[1:], spans, spans[1:]):
        cut = (heard_from + heard_until) / 2 / sr
        joined = [note for note in joined if note[0] < cut]
        notes = [note for note in notes if note[1] > cut]
        if joined and notes and joined[-1][1] > heard_until / sr - SHORTEST and notes[0][0] < cut:
            # The earlier side stopped hearing this note before it ended.
            joined[-1] = (joined[-1][0], notes[0][1], joined[-1][2])
        last = joined[-1][1] if joined else 0
        # The two sides can place the same edge a little apart, so compare middles.
        joined += [(max(start, last), end, midi) for start, end, midi in notes if (start + end) / 2 > last]
    return joined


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
    """The median tracked pitch in the middle of a note, or `midi` without good evidence against it."""
    edge = 0.15 * (end - start)
    middle = (pitch.timestamps >= start + edge) & (pitch.timestamps < end - edge)
    tracked = 69 + 12 * np.log2(pitch.pitch_hz[middle & (pitch.confidence > SURE)] / 440)
    if len(tracked) < max(3, middle.sum() / 2):
        return midi
    found = float(np.median(tracked))
    # A slide or a consonant passes through many pitches; a note of its own stays on one.
    steady = (abs(tracked - found) <= STEADY_SEMITONES).sum()
    if abs(found - midi) > CLOSE_SEMITONES and steady < max(4, STEADY_SHARE * middle.sum()):
        return midi
    return found


def transcribe(
    voice: np.ndarray, sr: int, pitch, spans: list[tuple[int, int]],
    detailed: list[list[Sung]], simple: list[list[Sung]],
) -> tuple[list[Note], list[Note]]:
    """The detailed and the simple melody of a mono voice.

    `pitch` is its `models.track_pitch`; `detailed` and `simple` are from `models.split_notes` for `spans`.
    """
    attacks = _attacks(voice, sr)

    def pitched(notes: list[Sung]) -> list[Sung]:
        return [(start, end, _sung_pitch(start, end, midi, pitch)) for start, end, midi in notes]

    # First whole notes, so that a piece without a clear pitch of its own keeps its note's.
    detailed, simple = (pitched(_split(pitched(_join(notes, spans, sr)), attacks)) for notes in (detailed, simple))
    tuning = _tuning(detailed)

    def named(sung: list[Sung]) -> list[Note]:
        notes = [Note(start, end, round(midi - tuning)) for start, end, midi in sung]
        return [note for i, note in enumerate(notes) if not _is_fake(notes, i, pitch.confidence)]

    melodies = named(detailed), named(simple)
    # A voice too weak for one simple note is not singing.
    return melodies if melodies[1] else ([], [])


def write_midi(tracks: dict[str, list[Note]], tempo: float | None, path: Path) -> None:
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo or 120)
    for name, notes in tracks.items():
        piano = pretty_midi.Instrument(program=0, name=name)
        piano.notes = [pretty_midi.Note(100, n.midi, n.start, n.end) for n in notes]
        midi.instruments.append(piano)
    midi.write(str(path))
