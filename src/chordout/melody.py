"""The sung voice to notes, and notes to MIDI."""

from dataclasses import dataclass, replace
from itertools import pairwise
from math import ceil
from pathlib import Path
from statistics import median

import librosa
import numpy as np
import pretty_midi
from numpy.lib.stride_tricks import sliding_window_view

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
EDGE_SHARE = 0.2  # of a note, left out at each end, where the voice comes from or goes to another pitch
SURE = 0.5  # swift-f0's confidence that a frame is sung
# A voice often slides up into a note, dips inside it or falls away at its end. Then it is at the note where it is
# highest, for this share of it. Not so where it holds the note for most of its time and only then rises out of it.
REACHED_SHARE = 0.5
VIBRATO_SEMITONES = 1.2  # between the lowest and the highest pitch; dips and slides are mostly wider
# A tracked pitch further than this from the model's own must be held.
CLOSE_SEMITONES = 1.5
STEADY_SEMITONES = 0.5
STEADY_SHARE = 0.7
STEADY_FRAMES = 5  # 80 ms; a scoop into a note can slow down for less
START_SEMITONES = 0.3  # between the lowest and the highest pitch where a voice rests on a note before it leaves it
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
# A note is clear on a semitone if its pitch is this near.
CLEAR_SEMITONES = 0.25
# This share of a note outside the key, and this many frames or all of them, must be near its semitone.
OUTSIDE_NEAR = 0.45  # vibrato of 0.7 semitones to each side leaves half
OUTSIDE_FRAMES = 7
# With more of the singing than this clearly outside the key, the key is wrong for it.
# Measured: 5% in the right key and 18% and up in most others. The two a fifth away, 6% and 14%, pass too.
OUTSIDE_SHARE = 0.15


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


def _near(tracked: np.ndarray, midi: int) -> int:
    """How many of the pitches are near a semitone."""
    return int((abs(tracked - midi) <= STEADY_SEMITONES).sum())


def _fitted(note: Sung, key: str, chords: list[Chord], tracked: np.ndarray) -> int:
    """The semitone to write for a note: in the key or the chord at that moment, unless one outside is sung clearly.

    `tracked` has all pitches of the note, because a short one has too few without its ends.
    """
    start, end, pitch = note
    inside = key_notes(key) | _chord_notes(start, end, chords)
    if len(tracked) >= STEADY_FRAMES:
        centre = float(np.median(tracked))
        sung = round(centre)
        enough = min(len(tracked), max(OUTSIDE_FRAMES, OUTSIDE_NEAR * len(tracked)))
        # A voice that reaches another note only came from this one.
        if (sung % 12 not in inside and _near(tracked, sung) >= enough
                and abs(centre - sung) <= CLEAR_SEMITONES and abs(pitch - sung) <= CLOSE_SEMITONES):
            return sung
    nearest = round(pitch)
    if nearest % 12 in inside:
        return nearest
    return min((m for m in (nearest - 1, nearest + 1) if m % 12 in inside), key=lambda m: abs(m - pitch))


def _fits_key(notes: list[Sung], key: str) -> bool:
    """Whether little enough of the singing is clearly outside a key."""
    scale = key_notes(key)
    outside = sum(end - start for start, end, pitch in notes
                  if round(pitch) % 12 not in scale and abs(pitch - round(pitch)) <= CLEAR_SEMITONES)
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


def _tracked(start: float, end: float, pitch, edge_share: float = EDGE_SHARE) -> np.ndarray:
    """The sure pitches in the middle of a note, or none where fewer than half are sure."""
    edge = edge_share * (end - start)
    middle = (pitch.timestamps >= start + edge) & (pitch.timestamps < end - edge)
    sure = middle & (pitch.confidence > SURE)
    return 69 + 12 * np.log2(pitch.pitch_hz[sure & (2 * sure.sum() >= middle.sum())] / 440)


def _is_held(tracked: np.ndarray, midi: float, near: float = STEADY_SEMITONES, share: float = 1) -> bool:
    """Whether a pitch is held for most of a note, or of a `share` of it."""
    return bool((abs(tracked - midi) <= near).sum() >= max(STEADY_FRAMES, STEADY_SHARE * share * len(tracked)))


def _sung_pitch(start: float, end: float, midi: float, pitch, share: float = REACHED_SHARE) -> float:
    """The median tracked pitch where a note is highest, for that share of it, or `midi` without good evidence.

    A note held at `midi` keeps it, and one that moves no more than vibrato gets the median of all of it.
    """
    tracked = _tracked(start, end, pitch)
    if len(tracked) < 3 or share < 1 and _is_held(tracked, midi, CLEAR_SEMITONES):
        return midi
    if np.ptp(tracked) <= VIBRATO_SEMITONES:
        share = 1
    highest = max(sliding_window_view(tracked, ceil(share * len(tracked))), key=np.median)
    found = float(np.median(highest))
    return found if abs(found - midi) <= CLOSE_SEMITONES or _is_held(tracked, found, share=share) else midi


def _rests(tracked: np.ndarray, semitones: float) -> bool:
    """Whether a voice stays within so many semitones for STEADY_FRAMES in a row. One that never does only slides."""
    return any(np.ptp(tracked[i : i + STEADY_FRAMES]) <= semitones for i in range(len(tracked) - STEADY_FRAMES + 1))


def _left_note(tracked: np.ndarray, midi: int, pitch: float, chord: set[int]) -> int:
    """The note of the chord that a voice rests on before it leaves it, or slides down to, or else `midi`."""
    if midi % 12 in chord or len(tracked) < STEADY_FRAMES:
        return midi
    start = tracked[: STEADY_FRAMES + 1]  # the first frame can still be on its way
    rest, below = round(float(np.median(start))), round(pitch) - 1
    if rest % 12 in chord and _rests(start, START_SEMITONES) and _near(tracked, rest) >= _near(tracked, midi):
        return rest
    if (below % 12 in chord and pitch <= below + 1 + CLEAR_SEMITONES and tracked[-1] <= below
            and not _rests(tracked, VIBRATO_SEMITONES)):
        return below
    return midi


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
    # From the middle pitches, because the highest ones are above the tuning wherever a voice slides.
    tuning = _tuning([(start, end, _sung_pitch(start, end, midi, pitch, share=1)) for start, end, midi in detailed])
    detailed, simple = ([(start, end, midi - tuning) for start, end, midi in notes] for notes in (detailed, simple))
    key_fits = _fits_key(detailed, key)

    def whole(note: Note) -> np.ndarray:
        return _tracked(note.start, note.end, pitch, edge_share=0) - tuning

    def written(note: Sung) -> int:
        if not key_fits:
            return round(note[2])
        return _fitted(note, key, chords, _tracked(*note[:2], pitch, edge_share=0) - tuning)

    def named(sung: list[Sung], transition: float) -> list[Voiced]:
        notes = [Voiced(start, end, written((start, end, midi)), pitch=midi) for start, end, midi in sung]
        notes = [note for i, note in enumerate(notes) if not _is_fake(notes, i, pitch.confidence)]
        notes = _join_transitions(notes, transition, loudness, gain)
        if not key_fits:
            return notes
        return [replace(note, midi=_left_note(whole(note), note.midi, note.pitch,
                                              _chord_notes(note.start, note.end, chords))) for note in notes]

    detailed, simple = named(detailed, DETAILED_TRANSITION), named(simple, SIMPLE_TRANSITION)
    # A voice too weak for one simple note is not singing.
    if not simple:
        return [], []
    # From the simple melody for both, because extra ornaments hide what repeats.
    groups, wider = repeated_bars(simple, [note.pitch for note in simple], bars)

    def in_chord(note: Note, midi: int) -> bool:
        return midi % 12 in _chord_notes(note.start, note.end, chords)

    def agreed(notes: list[Voiced]) -> list[Note]:
        clear = [_is_held(_tracked(note.start, note.end, pitch) - tuning, note.midi, CLEAR_SEMITONES)
                 for note in notes]
        sure = [_rests(whole(note), VIBRATO_SEMITONES) for note in notes]
        midis = settle(notes, sure, clear, bars, groups, wider, in_chord)
        return [Note(note.start, note.end, midi) for note, midi in zip(notes, midis)]

    return agreed(detailed), agreed(simple)


def write_midi(tracks: dict[str, list[Note]], tempo: float | None, path: Path) -> None:
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo or 120)
    for name, notes in tracks.items():
        piano = pretty_midi.Instrument(program=0, name=name)
        piano.notes = [pretty_midi.Note(100, n.midi, n.start, n.end) for n in notes]
        midi.instruments.append(piano)
    midi.write(str(path))
