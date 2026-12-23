"""Sheet music: the sung melody on a staff with chord names above, drawn by LilyPond."""

import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

import numpy as np

from chordout.names import QUALITIES, chord_name, note_name
from chordout.sheet import bar_starts, grid_end, snap_chords
from chordout.song import Note, Song

STEPS = 4  # per beat; a beat is a quarter note
DURATIONS = {16: "1", 12: "2.", 8: "2", 6: "4.", 4: "4", 3: "8.", 2: "8", 1: "16"}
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
  title = %(title)s
  tagline = ##f
}
\paper { markup-system-spacing.padding = #3 }  %% room between the title and the first chords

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
    \new Staff {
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


def _durations(steps: int) -> list[str]:
    out = []
    for size, name in DURATIONS.items():
        out += [name] * (steps // size)
        steps %= size
    return out


def quantise(notes: list[Note], beats: list[float]) -> list[tuple[int, int, int]]:
    """Notes as (start, length, midi) in sixteenths from the first beat, one at a time."""
    grid = [*beats, grid_end(beats)]
    total = STEPS * len(beats)

    def step(time: float) -> int:
        return round(STEPS * float(np.interp(time, grid, range(len(grid)))))

    longest: dict[int, Note] = {}
    for note in notes:
        start = step(note.start)
        if note.end <= grid[0] or start >= total:
            continue
        if start not in longest or note.end - note.start > longest[start].end - longest[start].start:
            longest[start] = note
    starts = sorted(longest)
    return [
        (start, min(max(step(longest[start].end) - start, 1), after - start), longest[start].midi)
        for start, after in zip(starts, [*starts[1:], total])
    ]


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


def melody_bars(song: Song) -> list[str]:
    notes = quantise(song.notes, song.beats)
    rest = "r" if notes else "s"
    # The song as one row of (start, end, midi or None for a rest).
    row = []
    at = 0
    for start, length, midi in notes:
        row += [(at, start, None), (start, start + length, midi)]
        at = start + length
    row.append((at, STEPS * len(song.beats), None))
    bars = []
    for first, after in _bars(song):
        tokens = []
        for start, end, midi in row:
            begin, stop = max(start, STEPS * first), min(end, STEPS * after)
            if begin >= stop:
                continue
            if midi is None:
                tokens += [rest + d for d in _durations(stop - begin)]
                continue
            name = _pitch(note_name(midi, song.flats).rstrip("-0123456789"))
            octave = midi // 12 - 4
            name += "'" * octave + "," * -octave
            tokens.append(" ~ ".join(name + d for d in _durations(stop - begin)))
            if stop < end:
                tokens.append("~")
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
    pickup = len(lengths) > 1 and lengths[0] < lengths[1]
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
        "names": NAMES,
        "chords": "\n      ".join(bar + " |" for bar in chord_bars(song)),
        "clef": '\\clef "treble_8" ' if midis and median(midis) < 60 else "",
        "key": _pitch(song.key.removesuffix("m")) + (r" \minor" if minor else r" \major"),
        "melody": "\n      ".join(melody),
    }


def _run(form: str, folder: str) -> None:
    done = subprocess.run(
        ["lilypond", "-dno-point-and-click", "--loglevel=WARN", f"--{form}", "sheet.ly"],
        cwd=folder,
        # LilyPond translates its warnings, and we look for one below.
        env={**os.environ, "LANGUAGE": "en"},
        capture_output=True, encoding="utf-8", errors="replace",
    )
    failed_check = any("warning:" in x and "bar check" in x for x in done.stderr.lower().splitlines())
    if done.returncode or failed_check:
        raise RuntimeError(done.stderr.strip() or f"LilyPond stopped with code {done.returncode}")


def engrave(ly: str, folder: Path) -> list[str]:
    """Write `sheet.ly` and `sheet.pdf`, and return the pages as SVG."""
    (folder / "sheet.ly").write_text(ly, encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="chordout-") as temporary:
        drawn = Path(temporary) / "sheet.ly"
        drawn.write_text(ly, encoding="utf-8")
        with ThreadPoolExecutor() as pool:
            list(pool.map(_run, ("pdf", "svg"), [temporary] * 2))
        (folder / "sheet.pdf").write_bytes(drawn.with_suffix(".pdf").read_bytes())
        # By length first, so that page 10 comes after page 9.
        pages = sorted(drawn.parent.glob("*.svg"), key=lambda page: (len(page.name), page.name))
        return [page.read_text(encoding="utf-8") for page in pages]
