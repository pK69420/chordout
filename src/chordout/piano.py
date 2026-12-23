"""Piano notes to a part for each hand."""

from bisect import bisect_right
from itertools import pairwise
from statistics import median

import numpy as np

from chordout.rhythm import snap
from chordout.song import Note

Hands = tuple[list[Note], list[Note]]  # right and left

SAME = .05  # seconds; notes closer than this are struck together
ROLL = .1  # seconds; the longest a rolled chord takes

# The pitch where the hands meet moves with them. What it costs to put it somewhere, tried on 14 scores and one
# recording; twice or half of any of these changes the result by about 1 note in 100.
NEAR = 2  # right on the notes of the last and next second
FADE = 2  # semitones; how quickly NEAR gets less with distance
AROUND = 1.2  # seconds
TOO_WIDE = 3  # for each semitone that a hand has to reach beyond REACH
REACH = 11
MOVE = 1  # for each semitone since the last place
OFF_CENTRE = .001  # for the square of the semitones from CENTRE
CENTRE = 62

HELD = 1  # beats; a note that sounds this far past the start of the next one of its hand is held on purpose
NEXT = 4  # beats; a note this close to the next one of its hand lasts until then


def _together(notes: list[Note]) -> list[list[Note]]:
    """Notes in order of start, in groups that are struck together."""
    groups: list[list[Note]] = []
    for note in notes:
        if groups and note.start - groups[-1][-1].start <= SAME and note.start - groups[-1][0].start <= ROLL:
            groups[-1].append(note)
        else:
            groups.append([note])
    return groups


def split_hands(notes: list[Note]) -> Hands:
    """Each note to one hand: the right has all that is above a pitch, which moves along with the music."""
    if not notes:
        return [], []
    groups = _together(sorted(notes, key=lambda note: note.start))
    starts, ends, pitches = np.array([(n.start, n.end, n.midi) for n in notes], float).T
    places = np.arange(min(*pitches, CENTRE), max(*pitches, CENTRE) + 2) - .5
    nearness = np.exp(-abs(places[:, None] - pitches) / FADE)
    fixed = OFF_CENTRE * (places - CENTRE) ** 2
    move = MOVE * abs(places[:, None] - places)

    total, back = np.zeros(len(places)), []
    for group in groups:
        away = abs(starts - group[0].start)
        weights = np.exp(-2 * away / AROUND) * (away < AROUND)
        cost = fixed + NEAR * (nearness @ weights) / weights.sum()
        down = np.sort(pitches[(starts <= group[-1].start) & (ends > group[-1].start)])
        if len(down):
            split = np.searchsorted(down, places)
            below = down[np.maximum(split - 1, 0)] - down[0]
            above = down[-1] - down[np.minimum(split, len(down) - 1)]
            cost += TOO_WIDE * (np.maximum(below - REACH, 0) + np.maximum(above - REACH, 0))
        options = total[:, None] + move
        back.append(options.argmin(0))
        total = options.min(0) + cost
    at, right, left = int(total.argmin()), [], []
    for group, came_from in zip(reversed(groups), reversed(back)):
        for note in reversed(group):
            (right if note.midi > places[at] else left).append(note)
        at = int(came_from[at])
    return right[::-1], left[::-1]


def _delay(starts: list[float], beats: list[float]) -> float:
    """How long after the beats the notes on them typically start."""
    grid = np.array(beats)
    off = np.array([start - grid[abs(grid - start).argmin()] for start in starts])
    # Further away than this is a sixteenth beside the beat.
    on_beat = off[abs(off) < np.median(np.diff(grid)) / 8]
    return float(np.median(on_beat)) if len(on_beat) else 0.0


def _two_lines(hand: list[Note]) -> None:
    """Shorten held notes where a hand would play more than two lines at once."""
    starts = sorted({note.start for note in hand})
    for start, following in pairwise([*starts, float("inf")]):
        struck = [note for note in hand if note.start == start]
        ringing = [note for note in hand if note.start < start < note.end]
        # The line that began first stays: usually the bass or a long melody note.
        lines = sorted({(note.start, -note.end) for note in ringing})
        for note in ringing:
            if (note.start, -note.end) in lines[1:]:
                note.end = start
        longest = max(note.end for note in struck)
        shortest = min(note.end for note in struck)
        for note in struck:
            if lines or note.end < longest:
                note.end = shortest


def snap_hands(right: list[Note], left: list[Note], beats: list[float], edges: list[int]) -> Hands:
    """Both hands on the beats, with chords kept together and each note as long as it would be written.

    `edges` are the beats, by index, on which the chord changes.
    """
    notes = sorted(right + left, key=lambda note: note.start)
    if not notes:
        return [], []
    delay = _delay([note.start for note in notes], beats)
    groups = _together(notes)
    moments = snap([Note(median(n.start for n in group) - delay, max(n.end for n in group) - delay, 0)
                    for group in groups], beats, edges)
    places = {id(note): moment.start for group, moment in zip(groups, moments) for note in group}
    struck: dict[int, list[float]] = {}  # by pitch
    for note in notes:
        struck.setdefault(note.midi, []).append(places[id(note)])
    beat = median(b - a for a, b in pairwise(beats))
    halves = sorted({*beats, *((a + b) / 2 for a, b in pairwise(beats)), beats[-1] + beat})

    def written(hand: list[Note]) -> list[Note]:
        starts = sorted({places[id(note)] for note in hand})
        out = {}
        for note in hand:
            start, end = places[id(note)], note.end - delay
            following = next(iter(starts[bisect_right(starts, start):]), float("inf"))
            if end > following + HELD * beat or following > start + NEXT * beat:
                later = [time for time in (*starts, *halves) if time > start]
                end = min(later, key=lambda time: abs(time - end), default=end)
            else:
                end = following
            again = struck[note.midi]
            end = min([end, *again[bisect_right(again, start):]])
            out[start, note.midi] = Note(start, end, note.midi, (note.start, note.end))
        hand = [out[key] for key in sorted(out)]
        _two_lines(hand)
        return hand

    return written(right), written(left)
