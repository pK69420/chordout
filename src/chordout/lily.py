"""Sheet music: the sung melody on a staff with chord names above, drawn by LilyPond."""

import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path
from statistics import median

import numpy as np

from chordout.names import QUALITIES, chord_name, note_name
from chordout.rhythm import STEPS
from chordout.sheet import bar_starts, grid_end, snap_chords
from chordout.song import Note, Song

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
    \new Staff \new Voice \with { \consists Pitch_squash_engraver } {  %% centres the slashes
      %(clef)s\key %(key)s
      %(melody)s
    }
  >>
}
"""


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


def melody_bars(song: Song) -> list[str]:
    notes = steps(song.notes, song.beats)
    # The song as one row of (start, end, midi or None for a rest).
    row = []
    at = 0
    for start, length, midi in notes:
        row += [(at, start, None), (start, start + length, midi)]
        at = start + length
    row.append((at, STEPS * len(song.beats), None))
    # Beats with an edge that no straight note has.
    triplets = {edge // STEPS for start, end, _ in row for edge in (start, end) if edge % min(DURATIONS)}
    borders = sorted({STEPS * beat for first in triplets for beat in (first, first + 1)})
    bars = []
    for first, after in _bars(song):
        if not any(start < STEPS * after and start + length > STEPS * first for start, length, _ in notes):
            # A slash per beat, to show on which beat the chords change.
            slashes = " ".join(["b'4"] * (after - first))
            bars.append(rf"\improvisationOn {slashes} \improvisationOff")
            continue
        tokens = []
        for start, end, midi in row:
            begin, stop = max(start, STEPS * first), min(end, STEPS * after)
            if begin >= stop:
                continue
            name = "r"
            if midi is not None:
                octave = midi // 12 - 4
                name = _pitch(note_name(midi, song.flats).rstrip("-0123456789"))
                name += "'" * octave + "," * -octave
            for a, b in pairwise([begin, *(x for x in borders if begin < x < stop), stop]):
                triplet = a // STEPS in triplets
                if triplet and a % STEPS == 0:
                    tokens.append(r"\tuplet 3/2 {")
                # Three triplet eighths are written as three eighths.
                durations = _durations((b - a) * 3 // 2) if triplet else _durations(b - a, a)
                tokens.append((" " if midi is None else " ~ ").join(name + d for d in durations))
                if midi is not None and b < end:
                    tokens.append("~")
                if triplet and b % STEPS == 0:
                    tokens.append("}")
        bars.append(" ".join(tokens))
    return bars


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


def to_lilypond(song: Song) -> str:
    lengths = [after - first for first, after in _bars(song)]
    pickup = has_pickup(song)
    melody = []
    beats = 0
    for i, bar in enumerate(melody_bars(song)):
        length = lengths[1] if pickup and i == 0 else lengths[i]
        if length != beats:
            melody.append(rf"\time {length}/4")
            beats = length
        if pickup and i == 0:
            melody.append(rf"\partial 4*{lengths[0]}")
        melody.append(bar + " |")
    midis = [note.midi for note in song.notes]
    minor = song.key.endswith("m")
    return SCRIPT % {
        "title": _quoted(song.title),
        "meter": f'\n  meter = "Time: {song.meter}/4 (estimated)"' if song.meter else "",
        "names": NAMES,
        "chords": "\n      ".join(bar + " |" for bar in chord_bars(song)),
        "clef": '\\clef "treble_8" ' if midis and median(midis) < 60 else "",
        "key": _pitch(song.key.removesuffix("m")) + (r" \minor" if minor else r" \major"),
        "melody": "\n      ".join(melody),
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
