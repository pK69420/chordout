"""Where a sung phrase repeats, its repeats settle a note they differ on by one semitone."""

from collections import Counter, defaultdict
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
SAME_PLACE = 0.0375  # bars; 0.15 beat in 4/4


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


def repeated_bars(notes: list[Note], bars: list[float]) -> list[int]:
    """A group number for each bar; bars that repeat each other share one. `bars` are the times where bars start."""
    placed = _by_bar(notes, bars)
    sizes = [len(bar) for bar in placed]
    alike = {(a, b): 2 * sum(abs(notes[i].midi - notes[j].midi) <= 1 for i, j in _partners(placed[a], placed[b]))
             for a, b in combinations(range(len(placed)), 2)}
    likeness, closest = defaultdict(float), defaultdict(float)
    for a, b in combinations(range(len(placed) - STRETCH + 1), 2):
        pairs = [(a + i, b + i) for i in range(STRETCH)]
        sung = sum(sizes[a : a + STRETCH] + sizes[b : b + STRETCH])
        share = sum(alike[pair] for pair in pairs) / max(sung, 1)
        if sung >= 2 * STRETCH and share >= SIMILAR:
            for pair in pairs:
                likeness[pair] = max(likeness[pair], share)
                for bar in pair:
                    closest[bar] = max(closest[bar], share)
    groups = list(range(len(placed)))
    for (a, b), share in likeness.items():
        if share >= max(closest[a], closest[b]) - RIVAL and alike[a, b] >= BAR_SIMILAR * (sizes[a] + sizes[b]):
            groups = [groups[a] if group == groups[b] else group for group in groups]
    return groups


def settle(notes: list[Note], pitches: list[float], clear: list[bool], bars: list[float], groups: list[int],
           write: Callable[[Note, float], int]) -> list[int]:
    """The pitch to write for each note, where `groups` says which bars repeat each other.

    Bars that repeat each other can be split between the same two neighbouring pitches at one place or several.
    All notes at those places decide together: one changes only if the median of their unrounded `pitches`,
    written by `write` for that note, is also how most of them are written. A `clear` note stays as it is.
    """
    placed = _by_bar(notes, bars)
    doubts = defaultdict(set)
    for a, b in combinations(range(len(placed)), 2):
        if groups[a] == groups[b]:
            for i, j in _partners(placed[a], placed[b]):
                if abs(notes[i].midi - notes[j].midi) == 1:
                    for k in (i, j):
                        doubts[k].add((groups[a], min(notes[i].midi, notes[j].midi)))
    splits = defaultdict(list)
    for i, found in doubts.items():
        # With repeats a semitone below and others above, it is no choice between two.
        if len(found) == 1:
            splits[found.pop()].append(i)
    midis = [note.midi for note in notes]
    for (_, low), split in splits.items():
        together = min(max(median(pitches[i] for i in split), low), low + 1)
        written = Counter(notes[i].midi for i in split)
        for i in split:
            midi = write(notes[i], together)
            if not clear[i] and 2 * written[midi] > len(split):
                midis[i] = midi
    return midis
