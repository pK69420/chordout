"""Sheet music: the sung melody or a piano piece with chord names above, drawn by LilyPond."""

import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path
from statistics import mean, median

import numpy as np

from chordout.names import QUALITIES, chord_name, note_name
from chordout.rhythm import STEPS
from chordout.sheet import bar_starts, grid_end, snap_chords
from chordout.song import Note, Song

Part = tuple[int, int, str]  # start and end in steps, and the note, chord or rest as LilyPond calls it

# In steps; a beat is a quarter note.
DURATIONS = {96: "1", 72: "2.", 48: "2", 36: "4.", 24: "4", 18: "8.", 12: "8", 9: "16.", 6: "16", 3: "32"}
# How chords are entered in LilyPond, by our quality.
MODIFIERS = {quality: ":" + name for quality, name in QUALITIES.items()} | {
    "maj": "", "hdim7": ":m7.5-",
}
# Print the names of chords.txt instead of LilyPond's symbols, such as a triangle for maj7.
NAMES = "\n  ".join(
    f'c1{MODIFIERS[quality]} \\named "{name}"' for quality, name in QUALITIES.items() if name
)
SCRIPT = r"""\version "2.26.0"
\language "english"

\header {
  title = %(title)s%(meter)s
  tagline = ##f
}

%% Shrinks a title that is wider than the page. Thai has no spaces to wrap at.
#(define-markup-command (shrink-to-page layout props text) (markup?)
   (let* ((drawn (interpret-markup layout props text))
          (width (interval-length (ly:stencil-extent drawn X)))
          (scale (min 1 (/ (ly:output-def-lookup layout 'line-width) (max width 1)))))
     (ly:stencil-scale drawn scale scale)))

\paper {
  markup-system-spacing.padding = #3  %% room between the title and the first chords
  bookTitleMarkup = \markup \column {
    \fill-line { \shrink-to-page \huge \larger \larger \bold \fromproperty #'header:title }
    \small \fromproperty #'header:meter
  }
}

%% A plain -\markup is not allowed after a chord such as c1:m7.
named = #(define-event-function (name) (markup?) #{ -\markup #name #})
chordNamesAsText = \chordmode {
  %(names)s
}

\score {
  <<
    \new ChordNames \with {
      chordChanges = ##t
      chordNameExceptions = #(sequential-music-to-chord-exceptions
        (ly:music-property chordNamesAsText 'element) #t)  %% inside what \chordmode wraps around it
    } \chordmode {
      %(chords)s
    }
    %(music)s
  >>
}
"""


MELODY = r"""\new Staff \new Voice \with { \consists Pitch_squash_engraver } {  %% centres the slashes
      %(clef)s\key %(key)s
      %(melody)s
    }"""


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", r"\\").replace('"', r"\"") + '"'


def _pitch(name: str) -> str:
    """`Bb` to `bf`, `F#` to `fs`."""
    return name[0].lower() + name[1:].replace("#", "s").replace("b", "f")


def _durations(steps: int, start: int = 0) -> list[str]:
    """From `start`, stopping at the next beat when that is off the beat, so the beat stays visible."""
    to_beat = min(steps, -start % STEPS)
    if to_beat:
        # The shortest first, so that the rest falls on a plainer step.
        return [*reversed(_durations(to_beat)), *_durations(steps - to_beat)]
    out = []
    for size, name in DURATIONS.items():
        out += [name] * (steps // size)
        steps %= size
    return out


def steps(notes: list[Note], beats: list[float]) -> list[tuple[int, int, int]]:
    """Snapped notes as (start, length, midi) in steps from the first beat, without any outside the beats."""
    grid = [*beats, grid_end(beats)]
    row = []
    for note in notes:
        start, end = (round(STEPS * float(np.interp(time, grid, range(len(grid)))))
                      for time in (note.start, note.end))
        if start < end:
            row.append((start, end - start, note.midi))
    return row


def chord_token(label: str, duration: str, flats: bool) -> str:
    """`A:min9` for a quarter to `a4:m9`."""
    if label == "N":
        return "r" + duration
    # Our own name has the root and bass already spelled.
    name, _, bass = chord_name(label, flats).partition("/")
    root = _pitch(name[:2] if name[1:2] in ("#", "b") else name[0])
    quality = label.partition(":")[2].partition("/")[0]
    if quality not in MODIFIERS:
        text = _quoted(chord_name(label, flats))
        return rf"\once \override ChordName.text = {text} {root}{duration}"
    return root + duration + MODIFIERS[quality] + (f"/{_pitch(bass)}" if bass else "")


def _bars(song: Song) -> list[tuple[int, int]]:
    """First beat of each bar, and of the bar after it."""
    starts = bar_starts(song.beats, song.downbeats)
    return list(zip(starts, [*starts[1:], len(song.beats)]))


def has_pickup(song: Song) -> bool:
    """Whether the first bar is short, which LilyPond doesn't count as bar 1."""
    lengths = [after - first for first, after in _bars(song)]
    return len(lengths) > 1 and lengths[0] < lengths[1]


def _written(midi: int, flats: bool) -> str:
    """60 to `c'`."""
    octave = midi // 12 - 4
    return _pitch(note_name(midi, flats).rstrip("-0123456789")) + "'" * octave + "," * -octave


def _chord(midis: list[int], flats: bool) -> str:
    names = [_written(midi, flats) for midi in sorted(midis)]
    return names[0] if len(names) == 1 else f"<{' '.join(names)}>"


def _filled(notes: list[Part], first: int, last: int) -> list[Part]:
    """With rests from `first` to `last`."""
    row = []
    for start, end, name in notes:
        row += [(first, start, "r"), (start, end, name)]
        first = end
    return [part for part in (*row, (first, last, "r")) if part[0] < part[1]]


def _row_bars(song: Song, row: list[Part]) -> list[str]:
    """One voice, bar by bar."""
    # Beats with an edge that no straight note has.
    triplets = {edge // STEPS for start, end, _ in row for edge in (start, end) if edge % min(DURATIONS)}
    borders = sorted({STEPS * beat for first in triplets for beat in (first, first + 1)})
    pickup = has_pickup(song)
    bars = []
    for first, after in _bars(song):
        tokens = []
        for start, end, name in row:
            begin, stop = max(start, STEPS * first), min(end, STEPS * after)
            if begin >= stop:
                continue
            silent = name in ("r", "s")
            whole = (begin, stop) == (STEPS * first, STEPS * after) and not (pickup and first == 0)
            if name == "r" and song.is_piece and whole:
                tokens.append(f"R4*{after - first}")  # centred in the bar, which LilyPond refuses in a pickup
                continue
            for a, b in pairwise([begin, *(x for x in borders if begin < x < stop), stop]):
                triplet = a // STEPS in triplets
                if triplet and a % STEPS == 0:
                    tokens.append(r"\tuplet 3/2 {")
                # Three triplet eighths are written as three eighths.
                durations = _durations((b - a) * 3 // 2) if triplet else _durations(b - a, a)
                tokens.append((" " if silent else " ~ ").join(name + d for d in durations))
                if not silent and b < end:
                    tokens.append("~")
                if triplet and b % STEPS == 0:
                    tokens.append("}")
        bars.append(" ".join(tokens))
    return bars


def melody_bars(song: Song) -> list[str]:
    notes = [(start, start + length, _written(midi, song.flats))
             for start, length, midi in steps(song.notes, song.beats)]
    bars = _row_bars(song, _filled(notes, 0, STEPS * len(song.beats)))
    for i, (first, after) in enumerate(_bars(song)):
        if not any(start < STEPS * after and end > STEPS * first for start, end, _ in notes):
            # A slash per beat, to show on which beat the chords change.
            slashes = " ".join(["b'4"] * (after - first))
            bars[i] = rf"\improvisationOn {slashes} \improvisationOff"
    return bars


def hand_bars(song: Song, hand: list[Note]) -> list[list[str]]:
    """One voice, or an upper and a lower one where a note is held under or over others.

    A hand has two lines at most, as `snap_hands` leaves it.
    """
    chords: dict[tuple[int, int], list[int]] = {}
    for start, length, midi in steps(hand, song.beats):
        chords.setdefault((start, start + length), []).append(midi)
    # Stretches from one moment where nothing is held to the next.
    stretches = []
    for start, end in sorted(chords):
        if not stretches or start >= max(last for lane in stretches[-1] for _, last in lane):
            stretches.append(([], []))
        lanes = [lane for lane in stretches[-1] if not lane or lane[-1][1] <= start]
        # Straight after its last chord where possible, so that a line stays in one voice.
        max(lanes, key=lambda lane: lane[-1][1] if lane else -1).append((start, end))

    def pitch(lane: list[tuple[int, int]]) -> float:
        return mean(midi for chord in lane for midi in chords[chord])

    upper, lower, at = [], [], 0
    total = STEPS * len(song.beats)
    for lanes in stretches:
        lanes = sorted((lane for lane in lanes if lane), key=pitch, reverse=True)
        first = min(start for lane in lanes for start, _ in lane)
        last = max(end for lane in lanes for _, end in lane)
        rows = [_filled([(*chord, _chord(chords[chord], song.flats)) for chord in lane], first, last)
                for lane in lanes]
        upper += [*_filled([], at, first), *rows[0]]
        if len(rows) > 1:
            lower += [(lower[-1][1] if lower else 0, first, "s"), *rows[1]]
        at = last
    upper += _filled([], at, total)
    if not lower:
        return [_row_bars(song, upper)]
    voices = _row_bars(song, upper), _row_bars(song, [*lower, (lower[-1][1], total, "s")])
    # Stems point away from the other voice for whole bars, so that no beam changes sides.
    shared = [any(start < STEPS * after and end > STEPS * first and name != "s" for start, end, name in lower)
              for first, after in _bars(song)]
    for i, (now, before) in enumerate(zip(shared, [False, *shared])):
        if now != before:
            voices[0][i] = (r"\voiceOne " if now else r"\oneVoice ") + voices[0][i]
    voices[1][0] = r"\voiceTwo " + voices[1][0]
    return list(voices)


def chord_bars(song: Song) -> list[str]:
    changes = snap_chords(song.chords, song.beats)
    bars = []
    label = "N"
    for first, after in _bars(song):
        edges = [first, *(beat for beat in changes if first < beat < after), after]
        tokens = []
        for beat, end in zip(edges, edges[1:]):
            label = changes.get(beat, label)
            tokens += [chord_token(label, d, song.flats) for d in _durations(STEPS * (end - beat))]
        bars.append(" ".join(tokens))
    return bars


def _in_time(song: Song, bars: list[str]) -> str:
    """The bars with their time signatures, wherever those change."""
    lengths = [after - first for first, after in _bars(song)]
    pickup = has_pickup(song)
    lines = []
    beats = 0
    for i, bar in enumerate(bars):
        length = lengths[1] if pickup and i == 0 else lengths[i]
        if length != beats:
            lines.append(rf"\time {length}/4")
            beats = length
        if pickup and i == 0:
            lines.append(rf"\partial 4*{lengths[0]}")
        lines.append(bar + " |")
    return "\n      ".join(lines)


def _piano_staff(song: Song, key: str) -> str:
    staves = []
    for clef, hand in (("treble", song.right), ("bass", song.left)):
        first, *second = hand_bars(song, hand)
        # The time signatures of one voice count for all.
        voices = [_in_time(song, first), *("\n      ".join(bar + " |" for bar in bars) for bars in second)]
        staves.append(rf"\new Staff << \clef {clef} \key {key}" + "".join(
            f"\n      \\new Voice {{\n      {voice}\n      }}" for voice in voices) + "\n    >>")
    return "\\new PianoStaff <<\n    " + "\n    ".join(staves) + "\n    >>"


def to_lilypond(song: Song) -> str:
    midis = [note.midi for note in song.notes]
    minor = song.key.endswith("m")
    key = _pitch(song.key.removesuffix("m")) + (r" \minor" if minor else r" \major")
    return SCRIPT % {
        "title": _quoted(song.title),
        "meter": f'\n  meter = "Time: {song.meter}/4 (estimated)"' if song.meter else "",
        "names": NAMES,
        "chords": "\n      ".join(bar + " |" for bar in chord_bars(song)),
        "music": _piano_staff(song, key) if song.is_piece else MELODY % {
            "clef": '\\clef "treble_8" ' if midis and median(midis) < 60 else "",
            "key": key,
            "melody": _in_time(song, melody_bars(song)),
        },
    }


def _run(form: str, folder: str, name: str) -> None:
    try:
        done = subprocess.run(
            ["lilypond", "-dno-point-and-click", "--loglevel=WARN", f"--{form}", f"{name}.ly"],
            cwd=folder,
            # LilyPond translates its warnings, and we look for one below.
            env={**os.environ, "LANGUAGE": "en"},
            capture_output=True, encoding="utf-8", errors="replace",
        )
    except OSError as error:
        raise RuntimeError(f"can't start it: {error}") from error
    failed_check = any("warning:" in x and "bar check" in x for x in done.stderr.lower().splitlines())
    if done.returncode or failed_check:
        raise RuntimeError(done.stderr.strip() or f"LilyPond stopped with code {done.returncode}")
    if not list(Path(folder).glob(f"*.{form}")):
        raise RuntimeError(f"it wrote no {form.upper()}")


def engrave(ly: str, folder: Path, name: str = "sheet") -> list[str]:
    """Write `name.ly` and `name.pdf`, and return the pages as SVG."""
    (folder / f"{name}.ly").write_text(ly, encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="chordout-") as temporary:
        drawn = Path(temporary) / f"{name}.ly"
        drawn.write_text(ly, encoding="utf-8")
        with ThreadPoolExecutor() as pool:
            list(pool.map(_run, ("pdf", "svg"), [temporary] * 2, [name] * 2))
        (folder / f"{name}.pdf").write_bytes(drawn.with_suffix(".pdf").read_bytes())
        # By length first, so that page 10 comes after page 9.
        pages = sorted(drawn.parent.glob("*.svg"), key=lambda page: (len(page.name), page.name))
        return [page.read_text(encoding="utf-8") for page in pages]
