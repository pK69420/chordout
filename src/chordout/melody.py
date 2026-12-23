"""The sung voice to notes, and notes to MIDI."""

from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from statistics import median

import librosa
import numpy as np
import pretty_midi

from chordout.names import chord_pitches, key_notes
from chordout.repeats import repeated_bars, settle
from chordout.song import Chord, Note

Sung = tuple[float, float, float]  # start, end and unrounded MIDI pitch


@dataclass
class Voiced(Note):
    pitch: float = 0.0  # before it was rounded to midi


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
STEADY_FRAMES = 5  # 80 ms; a scoop into a note can slow down for less
# In a slide or jump, the median can lie between the pitches sung.
# A pitch was sung if at least this share of the tracked ones is near it.
SUNG_SHARE = 0.3
SLIDE_SEMITONES = 2.5  # vibrato covers less
# A shorter note than this, in seconds, can be a slide between two notes of one syllable. Detailed keeps more of them.
SIMPLE_TRANSITION = 0.16
DETAILED_TRANSITION = 0.08
TRANSITION_SEMITONES = 2
TOUCHING = 0.05  # seconds; a smaller gap is no rest
# A new syllable shows as this dip in loudness, in dB, or this much new sound: most attacks have 4.5.
CLEAR_DIP = 6
CLEAR_ATTACK = 4
RATE, HOP = 22050, 128  # for the loudness and the attacks
# How well notes agree on a tuning, 0 to 1. Measured: singing 0.25 and up, speech 0.17 at most.
IN_TUNE = 0.2
# A leap that is short, far from the notes around it and unsure is a wrong pitch, not singing.
FAKE_SECONDS = 0.2
FAKE_SEMITONES = 8
FAKE_CONFIDENCE = 0.8
# A note outside the key and the chord must be this much nearer, in semitones, than the nearest one inside.
OUTSIDE_SEMITONES = 0.5
# With more of the singing than this clearly outside the key, the key is wrong for it.
# Measured: 4% in the right key and 17% and up in most others. The two a fifth away, 6% and 13%, pass too.
OUTSIDE_SHARE = 0.15
# A note is clear if STEADY_SHARE of its tracked pitches are this near the one written.
CLEAR_SEMITONES = 0.25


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


def _chord_notes(start: float, end: float, chords: list[Chord]) -> set[int]:
    """Pitch classes of the chord at the middle of a note."""
    middle = (start + end) / 2
    label = next((chord.label for chord in chords if chord.start <= middle < chord.end), "N")
    return {tone % 12 for tone in chord_pitches(label)}


def _fitted(notes: list[Sung], key: str, chords: list[Chord]) -> list[Note]:
    """The notes, with a pitch between two semitones written as the one in the key or the chord at that moment."""
    scale, fitted = key_notes(key), []
    for start, end, pitch in notes:
        inside = scale | _chord_notes(start, end, chords)
        near = range(round(pitch) - 1, round(pitch) + 2)
        midi = min(near, key=lambda m: abs(m - pitch) + OUTSIDE_SEMITONES * (m % 12 not in inside))
        fitted.append(Note(start, end, midi))
    return fitted


def _fits_key(notes: list[Sung], key: str) -> bool:
    """Whether little enough of the singing is clearly outside a key."""
    scale = key_notes(key)
    outside = sum(note.end - note.start for note in _fitted(notes, key, []) if note.midi % 12 not in scale)
    return outside <= OUTSIDE_SHARE * sum(end - start for start, end, _ in notes)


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


def _new_sound(voice: np.ndarray) -> np.ndarray:
    """How much the spectrum (FFT) of a voice at RATE gains at each HOP."""
    mel = librosa.feature.melspectrogram(
        y=voice, sr=RATE, n_fft=1024, hop_length=HOP, n_mels=96, fmin=80, fmax=9000)
    mel = librosa.power_to_db(mel, ref=np.max, top_db=60)
    # Neighbouring bands count as the same sound, so a slide or vibrato is no attack.
    return librosa.onset.onset_strength(S=mel, sr=RATE, hop_length=HOP, lag=4, max_size=3, center=False)


def _attacks(gain: np.ndarray) -> np.ndarray:
    """Seconds at which the voice clearly gains new sound, as at a new syllable."""
    peaks = librosa.util.peak_pick(gain, pre_max=6, post_max=6, pre_avg=20, post_avg=20, delta=1, wait=12)
    return peaks[gain[peaks] > 2] * HOP / RATE


def _split(notes: list[Sung], attacks: np.ndarray) -> list[Sung]:
    """The notes, cut at each attack inside them, without blips."""
    pieces = []
    for start, end, midi in notes:
        inside = attacks[(attacks > start + EDGE_SECONDS) & (attacks < end - EDGE_SECONDS)]
        # Rounded to the ms, or float error makes touching notes overlap.
        edges = [round(float(t), 3) for t in (start, *inside, end)]
        pieces += [(a, b, midi) for a, b in pairwise(edges) if round(b - a, 3) >= SHORTEST]
    return pieces


def _tracked(start: float, end: float, pitch) -> tuple[np.ndarray, int]:
    """The sure pitches in the middle of a note, and how many frames that middle has."""
    edge = 0.15 * (end - start)
    middle = (pitch.timestamps >= start + edge) & (pitch.timestamps < end - edge)
    return 69 + 12 * np.log2(pitch.pitch_hz[middle & (pitch.confidence > SURE)] / 440), int(middle.sum())


def _is_clear(note: Note, tuning: float, pitch) -> bool:
    """Whether a note was held in the middle of the semitone it is written as."""
    tracked, _ = _tracked(note.start, note.end, pitch)
    near = (abs(tracked - tuning - note.midi) <= CLEAR_SEMITONES).sum()
    return bool(near >= max(STEADY_FRAMES, STEADY_SHARE * len(tracked)))


def _sung_pitch(start: float, end: float, midi: float, pitch) -> float:
    """The median tracked pitch in the middle of a note, or `midi` without good evidence against it."""
    tracked, frames = _tracked(start, end, pitch)
    if len(tracked) < max(3, frames / 2):
        return midi
    found = float(np.median(tracked))
    # A slide or a consonant passes through many pitches; a note of its own stays on one.
    steady = (abs(tracked - found) <= STEADY_SEMITONES).sum()
    near_model = (abs(tracked - midi) <= STEADY_SEMITONES).sum()
    if np.ptp(tracked) > SLIDE_SEMITONES and steady < SUNG_SHARE * len(tracked) <= near_model:
        return midi
    if abs(found - midi) > CLOSE_SEMITONES and steady < max(STEADY_FRAMES, STEADY_SHARE * frames):
        return midi
    return found


def _dip(time: float, loudness: np.ndarray) -> float:
    """How far, in dB, the voice drops around `time`, below the softer of its two sides."""
    at = round(time * RATE / HOP)
    first = max(0, at - 9)  # about 50 ms before to 40 ms after
    low = first + int(loudness[first : at + 7].argmin())
    return min(loudness[max(0, low - 14) : low + 1].max(), loudness[low : low + 15].max()) - loudness[low]


def _join_transitions(notes: list[Note], limit: float, loudness: np.ndarray, gain: np.ndarray) -> list[Note]:
    """The notes, with each one shorter than `limit` that starts or ends no syllable of its own joined to a neighbour."""
    lengths = [round(note.end - note.start, 3) for note in notes]
    breaks = []
    for i, (note, following) in enumerate(pairwise(notes)):
        if (min(lengths[i : i + 2]) < limit and following.start - note.end < TOUCHING
                and abs(note.midi - following.midi) <= TRANSITION_SEMITONES):
            dip, at = _dip(following.start, loudness), round(following.start * RATE / HOP)
            # Up to where `_split` still takes an attack for this edge's own, but not into the next edge's attack.
            until = min(at + round(EDGE_SECONDS * RATE / HOP) + 1, round(following.end * RATE / HOP) - 6)
            if dip < CLEAR_DIP and gain[max(0, at - 6) : max(at + 7, until)].max() < CLEAR_ATTACK:
                breaks.append((dip, i))
    # The weakest breaks go first. A note that was joined, or that others joined, joins no further,
    # so one note takes in at most its two neighbours and a run never becomes one long note.
    joined, spans = set(), {}
    for _, i in sorted(breaks):
        short, long = sorted((i, i + 1), key=lambda j: lengths[j])
        if short not in joined and short not in spans and long not in joined:
            joined.add(short)
            first, last = spans.get(long, (long, long))
            spans[long] = min(first, short), max(last, short)
    return [replace(note, start=notes[spans[i][0]].start, end=notes[spans[i][1]].end) if i in spans else note
            for i, note in enumerate(notes) if i not in joined]


def transcribe(
    voice: np.ndarray, sr: int, pitch, spans: list[tuple[int, int]],
    detailed: list[list[Sung]], simple: list[list[Sung]], key: str, chords: list[Chord], bars: list[float],
) -> tuple[list[Note], list[Note]]:
    """The detailed and the simple melody of a mono voice.

    `pitch` is its `models.track_pitch`; `detailed` and `simple` are from `models.split_notes` for `spans`.
    `key` and `chords` settle a pitch between two semitones,
    and so do the repeats of a phrase, found with the times where `bars` start.
    """
    voice = librosa.resample(voice, orig_sr=sr, target_sr=RATE)
    gain = _new_sound(voice)
    attacks = _attacks(gain)
    loudness = librosa.amplitude_to_db(librosa.feature.rms(y=voice, frame_length=512, hop_length=HOP)[0], ref=np.max)

    def pitched(notes: list[Sung]) -> list[Sung]:
        return [(start, end, _sung_pitch(start, end, midi, pitch)) for start, end, midi in notes]

    # First whole notes, so that a piece without a clear pitch of its own keeps its note's.
    detailed, simple = (pitched(_split(pitched(_join(notes, spans, sr)), attacks)) for notes in (detailed, simple))
    tuning = _tuning(detailed)
    detailed, simple = ([(start, end, midi - tuning) for start, end, midi in notes] for notes in (detailed, simple))
    key_fits = _fits_key(detailed, key)

    def written(sung: list[Sung]) -> list[Note]:
        return _fitted(sung, key, chords) if key_fits else [Note(start, end, round(midi)) for start, end, midi in sung]

    def named(sung: list[Sung], transition: float) -> list[Voiced]:
        notes = [Voiced(note.start, note.end, note.midi, pitch=midi)
                 for note, (_, _, midi) in zip(written(sung), sung)]
        notes = [note for i, note in enumerate(notes) if not _is_fake(notes, i, pitch.confidence)]
        return _join_transitions(notes, transition, loudness, gain)

    detailed, simple = named(detailed, DETAILED_TRANSITION), named(simple, SIMPLE_TRANSITION)
    # A voice too weak for one simple note is not singing.
    if not simple:
        return [], []
    # From the simple melody for both, because extra ornaments hide what repeats.
    groups = repeated_bars(simple, [note.pitch for note in simple], bars)

    def in_chord(note: Note, midi: int) -> bool:
        return midi % 12 in _chord_notes(note.start, note.end, chords)

    def agreed(notes: list[Voiced]) -> list[Note]:
        midis = settle(notes, [note.pitch for note in notes], [_is_clear(note, tuning, pitch) for note in notes],
                       bars, groups, lambda note, midi: written([(note.start, note.end, midi)])[0].midi, in_chord)
        return [Note(note.start, note.end, midi) for note, midi in zip(notes, midis)]

    return agreed(detailed), agreed(simple)


def write_midi(tracks: dict[str, list[Note]], tempo: float | None, path: Path) -> None:
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo or 120)
    for name, notes in tracks.items():
        piano = pretty_midi.Instrument(program=0, name=name)
        piano.notes = [pretty_midi.Note(100, n.midi, n.start, n.end) for n in notes]
        midi.instruments.append(piano)
    midi.write(str(path))
