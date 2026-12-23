"""Where a sung phrase repeats, its repeats settle a note they differ on by one semitone."""

from collections import defaultdict
from collections.abc import Callable
from itertools import combinations, pairwise
from statistics import median

from chordout.song import Note

STRETCH = 4  # bars that must be alike in a row
# The share of notes with a partner at most a semitone away, at the same place in the other stretch.
SIMILAR = 0.65
BAR_SIMILAR = 0.5  # the same for each bar, or an unlike bar beside a repeat would count as part of it
# A bar's closest repeat can be this much closer than the others. More than that, and the others are another phrase.
RIVAL = 0.15
# The middle difference between the measured pitches of a phrase and its repeat, in semitones. After a key change it is 1.
SAME_KEY = 0.5
# A note measured this far from the pitch its repeats agree on is nearer to one two semitones away: variation.
VARIATION = 1.5
SAME_PLACE = 0.0375  # bars: 0.15 beat in 4/4, 0.11 in 3/4


def _by_bar(notes: list[Note], bars: list[float]) -> list[list[tuple[float, int]]]:
    """For each bar, the place in it and the index of each note. A note just before a bar belongs to it."""
    found, i = [], 0
    for start, end in pairwise(bars):
        early = SAME_PLACE * (end - start)
        while i < len(notes) and notes[i].start < start - early:
            i += 1
        inside = []
        while i < len(notes) and notes[i].start < end - early:
            inside.append(((notes[i].start - start) / (end - start), i))
            i += 1
        found.append(inside)
    return found


def _partners(first: list[tuple[float, int]], second: list[tuple[float, int]]) -> list[tuple[int, int]]:
    """The notes at the same place in two bars, by index: each the nearest to the other."""
    pairs = []
    for place, i in first:
        other, j = min(second, key=lambda note: abs(note[0] - place), default=(9, 0))
        if abs(other - place) <= SAME_PLACE and min(first, key=lambda note: abs(note[0] - other))[1] == i:
            pairs.append((i, j))
    return pairs


def repeated_bars(notes: list[Note], pitches: list[float], bars: list[float]) -> list[int]:
    """A group number for each bar; bars that repeat each other share one.

    `pitches` are the notes' unrounded ones, `bars` the times where bars start.
    """
    placed = _by_bar(notes, bars)
    sizes = [len(bar) for bar in placed]
    # How far apart the notes that are alike were measured, for each two bars.
    steps = {(a, b): [pitches[j] - pitches[i] for i, j in _partners(placed[a], placed[b])
                      if abs(notes[i].midi - notes[j].midi) <= 1]
             for a, b in combinations(range(len(placed)), 2)}
    likeness, closest = defaultdict(float), defaultdict(float)
    for a, b in combinations(range(len(placed) - STRETCH + 1), 2):
        pairs = [(a + i, b + i) for i in range(STRETCH)]
        sung = sum(sizes[a : a + STRETCH] + sizes[b : b + STRETCH])
        together = [step for pair in pairs for step in steps[pair]]
        share = 2 * len(together) / max(sung, 1)
        if sung >= 2 * STRETCH and share >= SIMILAR and abs(median(together)) < SAME_KEY:
            for pair in pairs:
                likeness[pair] = max(likeness[pair], share)
                for bar in pair:
                    closest[bar] = max(closest[bar], share)
    groups = list(range(len(placed)))
    for (a, b), share in likeness.items():
        near = steps[a, b]
        if (share >= max(closest[a], closest[b]) - RIVAL and 2 * len(near) >= BAR_SIMILAR * (sizes[a] + sizes[b])
                and (not near or abs(median(near)) < SAME_KEY)):
            groups = [groups[a] if group == groups[b] else group for group in groups]
    return groups


def settle(notes: list[Note], pitches: list[float], clear: list[bool], bars: list[float], groups: list[int],
           write: Callable[[Note, float], int], in_chord: Callable[[Note, int], bool]) -> list[int]:
    """The pitch to write for each note, where `groups` says which bars repeat each other.

    Repeats split between two neighbouring pitches at one place decide it together: a note changes only if the median
    of their unrounded `pitches`, written by `write` for that note, is also how most of them are written. In a tie,
    all places in the bar that are split between the same two pitches decide. A `clear` note stays as it is, and so
    do one measured far from the new pitch and one `in_chord` where it is sung but not where its rivals are.
    """
    placed = _by_bar(notes, bars)
    partners, doubts = defaultdict(list), defaultdict(set)
    for a, b in combinations(range(len(placed)), 2):
        if groups[a] == groups[b]:
            for i, j in _partners(placed[a], placed[b]):
                partners[i].append(j)
                partners[j].append(i)
                if abs(notes[i].midi - notes[j].midi) == 1:
                    for k in (i, j):
                        doubts[k].add((groups[a], min(notes[i].midi, notes[j].midi)))
    # With repeats a semitone below and others above, it is no choice between two.
    between = {i for i, found in doubts.items() if len(found) > 1}
    splits = defaultdict(list)
    for i, found in doubts.items():
        if i not in between:
            splits[min(found)].append(i)
    midis = [note.midi for note in notes]
    for (_, low), split in splits.items():
        for i in split:
            place = [i, *(j for j in partners[i] if notes[j].midi in (low, low + 1) and j not in between)]
            tied = 2 * sum(notes[j].midi == low for j in place) == len(place)
            deciders = split if tied else place
            midi = write(notes[i], min(max(median(pitches[j] for j in deciders), low), low + 1))
            rivals = [notes[j] for j in deciders if notes[j].midi != notes[i].midi and not (tied and j in place)]
            own = in_chord(notes[i], notes[i].midi) and not any(in_chord(rival, notes[i].midi) for rival in rivals)
            if (not clear[i] and not own and abs(pitches[i] - midi) < VARIATION
                    and 2 * sum(notes[j].midi == midi for j in deciders) > len(deciders)):
                midis[i] = midi
    return midis
