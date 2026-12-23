"""Piano notes to a part for each hand."""

from bisect import bisect_left, bisect_right
from itertools import groupby, pairwise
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

# Beats; a note that sounds this far past the start of the next one in its hand is held on purpose. The tune at the
# top of the right hand and the bass at the bottom of the left are held sooner: inside, fingers often just overlap.
HELD_OUTSIDE = .15
HELD_INSIDE = 1
LATEST = .1  # seconds; no delay is longer
SURELY = .1  # beats; a longer delay needs clearly more notes on the beats, or it could be a sixteenth's distance
NEXT = 4  # beats; a note this close to the next one of its hand lasts until then


def _together(notes: list[Note]) -> list[list[Note]]:
    """Notes in order of start, in groups that are struck together."""
    groups: list[list[Note]] = []
    for note in notes:
        if (groups and note.start - groups[-1][-1].start <= SAME and note.start - groups[-1][0].start <= ROLL
                # A key struck again soon after is a trill or a repeat; at once, it is the other hand.
                and not any(n.midi == note.midi and note.start - n.start > SAME / 2 for n in groups[-1])):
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
    """How long after the beats the notes on them typically start, or 0 if that isn't clear."""
    beat = float(np.median(np.diff(beats)))
    after = np.interp(starts, beats, range(len(beats)))[:, None]

    def off(parts: int, delays: np.ndarray) -> np.ndarray:
        shifted = (after - delays) * parts
        return (shifted - np.round(shifted)) / parts

    farthest = min(LATEST / beat, .24)  # more than that, and half a beat early looks the same
    delays = np.linspace(-farthest, farthest, 61)
    # Most music has more notes on the beats, and then on the halves, than beside them.
    fit = (np.exp(-(off(1, delays) / .04) ** 2) + np.exp(-(off(2, delays) / .04) ** 2)).sum(0)
    delay = delays[fit.argmax()]
    if abs(delay) > SURELY and fit[abs(delays - delay) > .125].max(initial=0) * 1.5 > fit.max():
        # Late for its own step, or early for the next one? Only what is close can be trusted.
        fit[abs(delays) > SURELY] = 0
        delay = delays[fit.argmax()]
        if abs(delay) > SURELY - .01:
            return 0.0
    near = off(1, np.array([delay]))
    near = near[abs(near) < .06]
    return float(delay + np.median(near)) * beat if len(near) else 0.0


def _two_lines(hand: list[Note]) -> None:
    """Shorten held notes where a hand, in order of start, would play more than two lines at once."""
    ringing: list[Note] = []
    for start, group in groupby(hand, key=lambda note: note.start):
        struck = list(group)
        ringing = [note for note in ringing if note.end > start]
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
        ringing += struck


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

    taken = set()  # a key that both hands strike at once is played by the right

    def written(hand: list[Note], outward: int) -> list[Note]:
        moments: dict[float, list[Note]] = {}
        for note in hand:
            moments.setdefault(places[id(note)], []).append(note)
        starts = sorted(moments)
        stops = sorted({*starts, *halves})
        out = []
        ringing: list[Note] = []
        for start, following in pairwise([*starts, float("inf")]):
            ringing = [note for note in ringing if note.end - delay > start + HELD_OUTSIDE * beat] + moments[start]
            outside = max(outward * note.midi for note in (*ringing, *moments.get(following, [])))
            for note in moments[start]:
                if (start, note.midi) in taken:
                    continue
                taken.add((start, note.midi))
                end = note.end - delay
                held = HELD_OUTSIDE if outward * note.midi == outside else HELD_INSIDE
                if end > following + held * beat or following > start + NEXT * beat:
                    # At least a 32nd: `stops` can have the note's own start twice, a rounding error apart.
                    first = bisect_left(stops, start + beat / 10)
                    at = bisect_left(stops, end, first)
                    end = min(stops[max(first, at - 1) : at + 1], key=lambda time: abs(time - end),
                              default=max(end, start + beat / 4))
                else:
                    end = following
                again = struck[note.midi]
                end = min([end, *again[bisect_right(again, start) :][:1]])
                out.append(Note(start, end, note.midi, (note.start, note.end)))
        out.sort(key=lambda note: (note.start, note.midi))
        _two_lines(out)
        return out

    return written(right, 1), written(left, -1)
