"""Chords and notes laid out in bars, as text."""

from bisect import bisect_right
from dataclasses import dataclass
from itertools import groupby
from statistics import median, median_low

from chordout.names import chord_name, note_name
from chordout.song import Chord, Song


# Beats are never split faster than this: above it, the short gaps are more likely not the beat.
FASTEST_SPLIT_BPM = 140
PAUSE = 4  # a gap of more beats than this is a pause


@dataclass
class Cell:
    start: float
    end: float
    chords: str
    notes: str  # of the voice
    right: str = ""
    left: str = ""


def _nearest(beats: list[float], time: float) -> int:
    return min(range(len(beats)), key=lambda i: abs(beats[i] - time))


def grid_end(beats: list[float]) -> float:
    """The last beat lasts as long as a typical one."""
    return beats[-1] + median([b - a for a, b in zip(beats, beats[1:])] or [0])


def _fill_pauses(beats: list[float]) -> list[float]:
    """Put beats as long as those nearby in every gap of more than four beats."""
    gaps = [b - a for a, b in zip(beats, beats[1:])]
    typical = median_low(gaps)
    out = []
    for i, (start, gap) in enumerate(zip(beats, gaps)):
        parts = 1
        if gap / typical > PAUSE:
            near = [other for other in gaps[max(0, i - 8) : i + 9] if other / typical <= PAUSE]
            parts = max(1, round(gap / median_low(near or [typical])))
        out += [start + gap * part / parts for part in range(parts)]
    return [*out, beats[-1]]


def even_beats(beats: list[float]) -> list[float]:
    """Where the beat model mixed two levels, split the long gaps so all beats are at the short one. Fill long pauses."""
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
        return _fill_pauses(beats)
    out = []
    for start, gap in zip(beats, gaps):
        parts = max(1, round(gap / short))
        if parts > PAUSE:  # not missed beats
            parts = 1
        out += [start + gap * i / parts for i in range(parts)]
    return _fill_pauses([*out, beats[-1]])


def snap_chords(chords: list[Chord], beats: list[float]) -> dict[int, str]:
    """Beat index to label, for the beats where the chord changes."""
    if not beats:
        return {}
    end = grid_end(beats)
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


def has_bars(song: Song) -> bool:
    return len(song.beats) >= 2 and bool(song.downbeats)


def cells(song: Song) -> list[Cell]:
    """One per bar, or one per chord when there are no bars."""
    if has_bars(song):
        changes = snap_chords(song.chords, song.beats)
        starts = bar_starts(song.beats, song.downbeats)
        times = [*song.beats, grid_end(song.beats)]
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
        for part in ("notes", "right", "left"):
            for start, struck in groupby(getattr(song, part), key=lambda note: note.start):
                names = [note_name(note.midi, song.flats) for note in struck]
                text = names[0] if len(names) == 1 else f"({' '.join(names)})"
                cell = out[max(0, bisect_right(begins, start) - 1)]
                setattr(cell, part, f"{getattr(cell, part)} {text}".lstrip())
    return out


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def render_sheet(song: Song) -> str:
    header = f"{song.title}        Key: {song.key} (estimated)"
    if song.meter:
        header += f"    Time: {song.meter}/4 (estimated)"
    if song.tempo is not None:
        header += f"    Tempo: {song.tempo:.0f}"
    bars = cells(song)
    blocks = [header]
    parts = {"Voice": "notes", "Right": "right", "Left": "left"}
    parts = {name: part for name, part in parts.items() if getattr(song, part)}
    if has_bars(song):
        # Two hands need more room than a voice.
        per_row = 2 if song.is_piece else 4
        lines_of = {"Chords": "chords"} | parts
        widths = [max(len(getattr(c, part)) for c in bars[i::per_row] for part in lines_of.values())
                  for i in range(min(per_row, len(bars)))]
        for i in range(0, len(bars), per_row):
            row = bars[i:i + per_row]
            lines = [clock(row[0].start)]
            for name, part in lines_of.items():
                padded = " | ".join(getattr(c, part).ljust(w) for c, w in zip(row, widths))
                lines.append(f"{name.ljust(6)} | {padded} |")
            blocks.append("\n".join(lines))
    else:
        lines = ["No bars found: chords are listed by time."]
        for cell in bars:
            lines.append(f"{clock(cell.start)}  {cell.chords}")
            for name, part in parts.items():
                if text := getattr(cell, part):
                    lines.append(f"      {name}: {text}" if song.is_piece else f"      {text}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"
