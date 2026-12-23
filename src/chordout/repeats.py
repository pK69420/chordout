"""Where a sung phrase repeats, a clear majority of its repeats settles a note they differ on."""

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
# The middle difference between the measured pitches of a phrase and its repeat, in semitones. After a key change it is 1.
SAME_KEY = 0.5
MAJORITY = 0.6  # of the votes on a note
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


def repeated_bars(notes: list[Note], pitches: list[float], bars: list[float]) -> tuple[list[int], list[int]]:
    """A group number for each bar; bars that repeat each other share one. Then the same, but wider:
    groups that are alike and belong to one phrase share one too.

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
    return groups, _joined(groups, steps, sizes)


def _joined(groups: list[int], steps: dict[tuple[int, int], list[float]], sizes: list[int]) -> list[int]:
    """The groups, with those that are alike joined where they belong to one phrase, which repeats itself."""
    sets = defaultdict(list)
    for bar, group in enumerate(groups):
        sets[group].append(bar)
    for first, second in combinations([bars for bars in sets.values() if len(bars) > 1], 2):
        pairs = [(min(a, b), max(a, b)) for a in first for b in second]
        together = [step for pair in pairs for step in steps[pair]]
        share = median(2 * len(steps[a, b]) / max(sizes[a] + sizes[b], 1) for a, b in pairs)
        # A later phrase that is alike can be in another key.
        near = {bar for pair in pairs if pair[1] - pair[0] <= STRETCH for bar in pair}
        if len(near) == len(first) + len(second) and share >= SIMILAR and abs(median(together)) < SAME_KEY:
            groups = [groups[first[0]] if group == groups[second[0]] else group for group in groups]
    return groups


def settle(notes: list[Note], sure: list[bool], clear: list[bool], bars: list[float], groups: list[int],
           wider: list[int], in_chord: Callable[[Note, int], bool]) -> list[int]:
    """The pitch to write for each note, where `groups` and `wider` are from `repeated_bars`.

    The repeats of a note at its place in the bar vote on it, itself included: first the `sure` ones of the wider group,
    then, if they have no clear majority, all of its own group. If those have none either, and a repeat is a semitone
    away, all places in the bar that are split between the same two pitches decide.
    These notes stay as they are: a `clear` one, one that the sure ones of its own group agree on,
    and one `in_chord` where it is sung but not where its rivals are.
    """
    placed = _by_bar(notes, bars)
    partners, distant = defaultdict(list), defaultdict(list)
    for a, b in combinations(range(len(placed)), 2):
        if wider[a] == wider[b]:
            for i, j in _partners(placed[a], placed[b]):
                for found in (partners, distant) if groups[a] == groups[b] else (distant,):
                    found[i].append(j)
                    found[j].append(i)

    def majority(voters: list[int]) -> int | None:
        votes = Counter(notes[i].midi for i in voters)
        midi, most = max(votes.items(), key=lambda vote: vote[1], default=(None, 0))
        return midi if most >= max(2, MAJORITY * len(voters)) else None

    doubts, splits = {}, defaultdict(list)
    for group, bar in zip(groups, placed):
        for _, i in bar:
            near = {notes[j].midi for j in partners[i] if abs(notes[j].midi - notes[i].midi) == 1}
            for midi in near:
                splits[group, min(midi, notes[i].midi)].append(i)
            # With repeats a semitone below and others above, it is no choice between two.
            if len(near) == 1:
                doubts[i] = group, min(*near, notes[i].midi)
    midis = [note.midi for note in notes]
    for i, others in distant.items():
        own, place = notes[i].midi, [i, *partners[i]]
        if clear[i] or majority([j for j in place if sure[j]]) == own:
            continue
        for voters in [j for j in (i, *others) if sure[j]], place, splits[doubts.get(i)]:
            if (midi := majority(voters)) is not None:
                rivals = [notes[j] for j in place if notes[j].midi == midi]
                if not in_chord(notes[i], own) or any(in_chord(rival, own) for rival in rivals):
                    midis[i] = midi
                break
    return midis
