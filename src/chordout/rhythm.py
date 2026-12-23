"""The time signature, and notes moved onto the beats and into their chords."""

from bisect import bisect_left, bisect_right
from collections import Counter
from itertools import pairwise
from math import ceil
from statistics import median

import numpy as np

from chordout.sheet import PAUSE
from chordout.song import Note

STEPS = 24  # positions per beat: a 32nd is 3 of them and a triplet eighth is 8
MOVE = 10  # beat 1 moves only when this many more downbeats agree with its new place
AFRESH = .4  # the same after a long pause: a single downbeat is enough, even between two pauses
# How much closer, in beats, a note must be to one of these steps than to the beat to go there.
# The finest steps cost the most, so they are for notes that would otherwise share a step.
STRAIGHT = {0: 0, 12: .03, 6: .06, 18: .06, 3: .16, 9: .16, 15: .16, 21: .16}
TRIPLET = {0: 0, 8: .06, 16: .06, 4: .17, 12: .17, 20: .17}
SPREAD = .05  # how far, in beats, a sung note typically lands from the step it is meant for
CHANGE = 4  # evidence needed to go from straight notes to triplets or back; one triplet beat gives 3 at most
SPILL = 3 / 16  # beats; a note reaching less than this into another chord doesn't belong there


def _best_path(gains: np.ndarray, costs: np.ndarray) -> list[int]:
    """The state at each moment with the most gain, after the cost of each change of state.

    `costs` is one table for all changes, or one for each.
    """
    total, back = gains[0], []
    for gain, cost in zip(gains[1:], np.broadcast_to(costs, (len(gains) - 1, *costs.shape[-2:]))):
        options = total[:, None] - cost
        back.append(options.argmax(0))
        total = options.max(0) + gain
    path = [int(total.argmax())]
    for came_from in reversed(back):
        path.append(int(came_from[path[-1]]))
    return path[::-1]


def steady_bars(beats: list[float], downbeats: list[float], start: float, heard: list[float] = ()
                ) -> tuple[int | None, list[float]]:
    """Beats per bar, 3 or 4, and the beats that start a bar. The music starts at `start`.

    `heard` are the beats the model found. Where more than four of `beats` separate two of them, the music paused.
    """
    if len(beats) < 2 or not downbeats:
        return None, []

    def nearest(time: float) -> int:
        return int(np.abs(np.subtract(beats, time)).argmin())

    downs = sorted({nearest(time) for time in downbeats})
    gaps = [after - first for first, after in pairwise(downs)]
    pauses = [(first, after) for first, after in pairwise(np.searchsorted(beats, heard).tolist())
              if after - first > PAUSE]
    covered = Counter()
    for down, gap in zip(downs, gaps):
        if not any(down <= first and after <= down + gap for first, after in pauses):
            covered[gap] += gap
    meter = 3 if covered[3] + covered[6] > covered[2] + covered[4] + covered[8] else 4
    votes = Counter(beat % meter for beat in downs)
    place = max(votes, key=votes.get)
    held, bars = Counter(), 1  # the longest stretch of whole bars from each place
    for beat, gap in zip(downs[1:], gaps):
        bars = 1 if gap % meter else bars + 1
        held[beat % meter] = max(held[beat % meter], bars)
    # The model can't tell beat 1 from beat 3 where many downbeats are half a bar apart, so both count for either.
    # A few such gaps are real 2/4 bars, and so is a lasting move from one place to the other.
    other = (place + 2) % 4
    halves = (meter == 4 and 3 * gaps.count(2) >= len(gaps) and 3 * votes[other] >= votes[place]
              and min(held[place], held[other]) < MOVE)

    # A state is the beat of the bar, from 0. A bar can be cut short, at a cost, but never gets longer.
    gains = np.zeros((len(beats), meter))
    gains[downs, 0] = 1
    if halves:
        # The bars start with the music, or else on the place with more downbeats.
        gains[downs, 2] = .999
        gains[nearest(start), 0] += 1
    costs = np.full((meter, meter), np.inf)
    costs[:, 0] = MOVE
    for beat in range(meter):
        costs[beat, (beat + 1) % meter] = 0
    costs = np.repeat(costs[None], len(beats) - 1, axis=0)
    # Beats can't be counted through a pause, so its last bar is cut short where the next downbeats ask for it.
    for _, after in pauses:
        costs[after - meter : after, :-1, 0] = AFRESH
    return meter, [time for time, beat in zip(beats, _best_path(gains, costs)) if beat == 0]


def add_beats(beats: list[float], downbeats: list[float], meter: int, notes: list[Note]
              ) -> tuple[list[float], list[float]]:
    """With more beats and bars where notes lie outside them, to the end of the last note's bar."""
    gap = median(b - a for a, b in pairwise(beats))
    early = min((note.start for note in notes if note.end <= beats[0]), default=beats[0])
    before = ceil((beats[0] - early) / gap - 1e-6)
    # A quarter of a beat more is only the last note ringing on.
    after = max(0, ceil((max(note.end for note in notes) - beats[-1]) / gap - .25) - 1,
                int((max(note.start for note in notes) - beats[-1]) / gap + 1e-6))
    more = [*(max(0.0, beats[0] - gap * i) for i in range(before, 0, -1)), *beats]
    first, last = more.index(downbeats[0]), more.index(downbeats[-1])
    after += -(len(more) + after - last) % meter
    more += [beats[-1] + gap * i for i in range(1, after + 1)]
    return more, [*more[first % meter : first : meter], *downbeats, *more[last + meter :: meter]]


def _in_triplets(starts: np.ndarray, first: int, beats: int) -> list[bool]:
    """For each of `beats` beats from `first`, whether the notes around it are in triplets."""
    def misfit(parts: int) -> np.ndarray:
        return (np.abs(starts * parts - np.round(starts * parts)) / parts / SPREAD) ** 2 / 2

    gains = np.zeros((beats, 2))
    np.add.at(gains[:, 1], np.floor(starts).astype(int) - first, misfit(4) - misfit(3))
    gains[0, 1] -= CHANGE
    return [state == 1 for state in _best_path(gains, np.array([[0, CHANGE], [CHANGE, 0]]))]


def _in_order(meant: list[tuple[float, float, float]], places: np.ndarray, pulls: np.ndarray) -> list[int]:
    """The closest places for all starts together, each after the one before. `meant` has start, end and next edge."""
    targets = np.array([start for start, _, _ in meant])
    room = 2  # beats on both sides of a note where it is looked for; more only where many notes crowd each other
    while True:
        lows = np.searchsorted(places, targets - room).tolist()
        highs = np.searchsorted(places, targets + room, "right").tolist()
        back = []
        best, low = np.zeros(1), 0  # for the note before, the lowest cost up to each of its places
        for i, ((start, _, edge), first, last) in enumerate(zip(meant, lows, highs)):
            total = np.zeros(last - first)
            if i:
                # The best place for the note before that is left of each place here.
                left = np.arange(first, last) - 1 - low
                total = np.where(left < 0, np.inf, best[np.clip(left, 0, len(best) - 1)])
            here = places[first:last]
            total = total + np.abs(here - start) + pulls[first:last] + (here >= edge)
            best = np.minimum.accumulate(total)
            choice = np.maximum.accumulate(np.where(total == best, np.arange(first, last), first))
            low = first
            back.append(choice)
        starts, at = [], len(places)
        for choice, first in zip(reversed(back), reversed(lows)):
            at = int(choice[min(at - 1 - first, len(choice) - 1)])
            starts.append(at)
        starts.reverse()
        # Where a note lies at the edge of what was looked at, a better place may lie beyond.
        cramped = not np.isfinite(best[-1]) or any(
            at == first > 0 or at == last - 1 < len(places) - 1 for at, first, last in zip(starts, lows, highs))
        if not cramped or room > len(places):
            return starts
        room *= 2


def snap(notes: list[Note], beats: list[float], edges: list[int]) -> list[Note]:
    """One line of notes, moved onto the beats' sixteenths or triplets and into their chords.

    `edges` are the beats, by index, on which the chord changes. No note is dropped or merged.
    """
    if not notes:
        return []
    # More beats of a typical length on both sides, with room for every note.
    gap = median(b - a for a, b in pairwise(beats))
    before = int(max(0, beats[0] - notes[0].start) / gap) + 2
    after = int(max(0, notes[-1].end - beats[-1]) / gap) + 2 + len(notes) // 6
    grid = [*(beats[0] - gap * i for i in range(before, 0, -1)), *beats,
            *(beats[-1] + gap * i for i in range(1, after + 1))]
    numbers = np.arange(-before, len(beats) + after)
    # Rounded, or a note that ends exactly on a chord change can seem to pass it.
    heard = np.interp([(note.start, note.end) for note in notes], grid, numbers).round(6)

    places, pulls = [], []
    for beat, triplets in zip(numbers.tolist(), _in_triplets(heard[:, 0], -before, len(numbers))):
        for part, pull in sorted((TRIPLET if triplets else STRAIGHT).items()):
            places.append(beat + part / STEPS)
            pulls.append(pull)
    times = np.interp(places, numbers, grid)
    places, pulls, times = (np.array(x)[times >= 0] for x in (places, pulls, times))

    # Which chord each note belongs to, and which it only touches.
    meant = []
    cut = None  # the chord change where the last note was trimmed, and where it really ended
    for start, end in heard.tolist():
        inside = edges[bisect_right(edges, start) : bisect_left(edges, end)]
        if inside and inside[0] - start <= min(SPILL, end - inside[0]):
            start = inside.pop(0)
        if cut and abs(start - cut[1]) <= SPREAD:  # joined to it
            start = cut[0]
        cut = None
        if inside and end - inside[-1] <= min(SPILL, inside[-1] - start):
            cut, end = (inside[-1], end), inside[-1]
        meant.append((start, end, next(iter(edges[bisect_right(edges, start):]), np.inf)))

    starts = _in_order(meant, places, pulls)
    out = []
    for note, (_, end, _), at, following in zip(notes, meant, starts, [*starts[1:], len(places) - 1]):
        edge = next(iter(edges[max(bisect_left(edges, end), bisect_right(edges, places[at])):]), np.inf)
        stops = np.arange(at + 1, following + 1)
        stops = stops[places[stops] <= edge]
        stop = int(stops[(np.abs(places[stops] - end) + pulls[stops]).argmin()])
        # A breath of a sixteenth is too short to be worth a rest.
        if places[stops[-1]] - places[stop] <= .25 and stops[-1] == following:
            stop = following
        out.append(Note(float(times[at]), float(times[stop]), note.midi, (note.start, note.end)))
    return out
