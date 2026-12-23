"""Chords and sung notes laid out in bars, as text."""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from statistics import median, median_low

from chordout.names import chord_name, note_name
from chordout.song import Chord, Song


# Beats are never split faster than this: above it, the short gaps are more likely not the beat.
FASTEST_SPLIT_BPM = 140


@dataclass
class Cell:
    start: float
    end: float
    chords: str
    notes: str


def _nearest(beats: list[float], time: float) -> int:
    return min(range(len(beats)), key=lambda i: abs(beats[i] - time))


def _grid_end(beats: list[float]) -> float:
    """The last beat lasts as long as a typical one."""
    return beats[-1] + median([b - a for a, b in zip(beats, beats[1:])] or [0])


def even_beats(beats: list[float]) -> list[float]:
    """Where the beat model mixed two levels, split the long gaps so all beats are at the short one."""
    gaps = [b - a for a, b in zip(beats, beats[1:])]
    if not gaps:
        return beats
    # median_low is a gap that occurs, so an even mix of the levels doesn't average to neither.
    typical = median_low(gaps)

    def common(length: float) -> bool:
        return sum(abs(gap / length - 1) <= 0.2 for gap in gaps) >= 0.05 * len(gaps)

    for short in (typical / 2, typical):
        if short >= 60 / FASTEST_SPLIT_BPM and common(short) and common(2 * short):
            break
    else:
        return beats
    out = []
    for start, gap in zip(beats, gaps):
        parts = max(1, round(gap / short))
        if parts > 4:  # a pause, not missed beats
            parts = 1
        out += [start + gap * i / parts for i in range(parts)]
    return [*out, beats[-1]]


def even_bars(beats: list[float], downbeats: list[float]) -> list[float]:
    """Downbeats, on their beats, with two neighbouring half bars merged into one."""
    if not beats:
        return []
    starts = sorted({_nearest(beats, time) for time in downbeats})
    lengths = [after - first for first, after in zip(starts, [*starts[1:], len(beats)])]
    covered = Counter()
    for length in lengths:
        covered[length] += length
    main = max(covered, key=covered.get, default=0)
    kept = []
    i = 0
    while i < len(starts):
        kept.append(beats[starts[i]])
        halves = lengths[i : i + 2]
        i += 2 if len(halves) == 2 and halves[0] * 2 == halves[1] * 2 == main else 1
    return kept


def snap_chords(chords: list[Chord], beats: list[float]) -> dict[int, str]:
    """Beat index to label, for the beats where the chord changes."""
    if not beats:
        return {}
    end = _grid_end(beats)
    won: dict[int, tuple[float, str]] = {}
    for chord in chords:
        if len(beats) > 1 and chord.start >= end:
            continue
        beat = _nearest(beats, chord.start)
        # Only time on the grid counts, so a long silent intro can't beat the first chord.
        length = max(0, min(chord.end, end) - max(chord.start, beats[0]))
        if beat not in won or length >= won[beat][0]:
            won[beat] = length, chord.label
    changes: dict[int, str] = {}
    previous = None
    for beat in sorted(won):
        label = won[beat][1]
        if label != previous:
            changes[beat] = previous = label
    return changes


def bar_starts(beats: list[float], downbeats: list[float]) -> list[int]:
    """Index of the first beat of each bar. Beats before the first downbeat are a pickup bar."""
    if not beats or not downbeats:
        return []
    return sorted({0} | {_nearest(beats, time) for time in downbeats})


def _has_bars(song: Song) -> bool:
    return len(song.beats) >= 2 and bool(song.downbeats)


def cells(song: Song) -> list[Cell]:
    """One per bar, or one per chord when there are no bars."""
    if _has_bars(song):
        changes = snap_chords(song.chords, song.beats)
        starts = bar_starts(song.beats, song.downbeats)
        times = [*song.beats, _grid_end(song.beats)]
        out = []
        label = "N"
        for first, after in zip(starts, [*starts[1:], len(song.beats)]):
            tokens = []
            for beat in range(first, after):
                label = changes.get(beat, label)
                changed = beat == first or beat in changes
                tokens.append(chord_name(label, song.flats) if changed else ".")
            out.append(Cell(times[first], times[after], " ".join(tokens), ""))
    else:
        out = [Cell(c.start, c.end, chord_name(c.label, song.flats), "") for c in song.chords]

    if out:
        begins = [cell.start for cell in out]
        for note in song.notes:
            cell = out[max(0, bisect_right(begins, note.start) - 1)]
            cell.notes = f"{cell.notes} {note_name(note.midi, song.flats)}".lstrip()
    return out


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def render_sheet(song: Song) -> str:
    header = f"{song.title}        Key: {song.key} (estimated)"
    if song.tempo is not None:
        header += f"    Tempo: {song.tempo:.0f}"
    bars = cells(song)
    blocks = [header]
    if _has_bars(song):
        widths = [max(len(text) for c in bars[i::4] for text in (c.chords, c.notes))
                  for i in range(min(4, len(bars)))]
        for i in range(0, len(bars), 4):
            row = bars[i:i + 4]
            lines = [_clock(row[0].start)]
            voices = [("Chords", [c.chords for c in row])]
            if song.notes:
                voices.append(("Voice ", [c.notes for c in row]))
            for name, texts in voices:
                padded = " | ".join(t.ljust(w) for t, w in zip(texts, widths))
                lines.append(f"{name} | {padded} |")
            blocks.append("\n".join(lines))
    else:
        lines = ["No bars found: chords are listed by time."]
        for cell in bars:
            lines.append(f"{_clock(cell.start)}  {cell.chords}")
            if cell.notes:
                lines.append(f"      {cell.notes}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"
