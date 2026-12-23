import dataclasses
import html
import re
import shutil

import pytest

from chordout.lily import (chord_bars, chord_token, engrave, hand_bars, melody_bars, steps, to_lilypond)
from chordout.names import FLATS, INTERVALS, SHARPS, chord_name
from chordout.piano import snap_hands
from chordout.rhythm import snap
from chordout.song import Chord, Note, Song

needs_lilypond = pytest.mark.skipif(not shutil.which("lilypond"), reason="LilyPond not installed")

BEATS = [float(i) for i in range(8)]
SLASHES = r"\improvisationOn b'4 b'4 b'4 b'4 \improvisationOff"
def song(**changes):
    base = Song('He said "hi"', "C", False, 60.0, BEATS, [0.0, 4.0],
        [Chord(0, 4, "A:min9"), Chord(4, 6, "F:maj7"), Chord(6, 8, "G:7")], [Note(3, 5, 60)])
    return dataclasses.replace(base, **changes)

def test_steps_are_clipped_to_the_song():
    beats = [1.0, 2.0, 3.0]          # the last beat ends at 4
    notes = [Note(0, .5, 60), Note(.5, 1.5, 62), Note(3.5, 9, 64), Note(9, 10, 65)]
    assert steps(notes, beats) == [(0, 12, 62), (60, 12, 64)]

def test_steps_follow_uneven_beats():
    assert steps([Note(2, 3, 64)], [0.0, 1.0, 3.0]) == [(36, 12, 64)]

@pytest.mark.parametrize("label, flats, expected", [
    ("C:maj", False, "c4"), ("A:min9", False, "a4:m9"), ("C:maj7", False, "c4:maj7"),
    ("B:hdim7", False, "b4:m7.5-"), ("G:sus4(b7)", False, "g4:7sus4"),
    ("A#:maj", True, "bf4"), ("F#:min", False, "fs4:m"), ("C:maj/3", False, "c4/e"),
    ("C:min/b7", True, "c4:m/bf"), ("N", False, "r4"),
    ("D:maj/3", True, "d4/fs"), ("Ab:min/b3", True, "af4:m/cf"),
])
def test_chord_token(label, flats, expected):
    assert chord_token(label, "4", flats) == expected

def test_bars_are_exactly_full():
    beats = [float(i) for i in range(14)]
    # pickup of two beats, then bars of four, three and five
    notes = [Note(i * .65, i * .65 + .3 + i % 3 * .3, 60 + i % 5) for i in range(21)]
    odd = song(beats=beats, downbeats=[2.0, 6.0, 9.0], notes=snap(notes, beats, [0]))
    sizes = {"1": 96, "2.": 72, "2": 48, "4.": 36, "4": 24, "8.": 18, "8": 12, "16.": 9, "16": 6, "32": 3}
    lengths = [sum(sizes[d] for d in re.findall(r"(?:r|[a-g][sf]?[',]*)(\d+\.?)", bar))
               for bar in melody_bars(odd)]
    assert lengths == [48, 96, 72, 120]

def test_note_is_tied_over_the_bar_line():
    assert melody_bars(song()) == ["r2. c'4 ~", "c'4 r2."]

def test_odd_length_is_tied_within_the_bar():
    assert melody_bars(song(notes=[Note(0, 1.25, 58)], flats=True)) == [
        "bf4 ~ bf16 r8. r2", SLASHES]

def test_bar_without_notes_has_a_slash_for_each_beat():
    assert melody_bars(song(notes=[])) == [SLASHES, SLASHES]
    assert melody_bars(song(notes=[Note(1, 2, 60)])) == ["r4 c'4 r2", SLASHES]
    waltz = song(beats=BEATS[:4], downbeats=[1.0], notes=[])
    assert [bar.count("b'4") for bar in melody_bars(waltz)] == [1, 3]

@pytest.mark.parametrize("start, length, expected", [
    (.25, 1, "r16 c'8. ~ c'16 r8. r2"),
    (.5, 1.5, "r8 c'8 ~ c'4 r2"),
    (.75, 3.25, "r8. c'16 ~ c'2."),
    (1, 1.5, "r4 c'4. r8 r4"),
    (.125, 1.125, "r32 c'32 ~ c'8. ~ c'16 r8. r2"),
])
def test_off_beat_pieces_stop_at_the_next_beat(start, length, expected):
    assert melody_bars(song(notes=[Note(start, start + length, 60)]))[0] == expected

def test_chord_bars():
    assert chord_bars(song()) == ["a1:m9", "f2:maj7 g2:7"]

def test_chord_is_carried_forward_from_no_chord():
    assert chord_bars(song(chords=[Chord(2, 8, "C:maj")])) == ["r2 c2", "c1"]

def test_five_beat_bar():
    five = song(beats=BEATS[:5], downbeats=[0.0], chords=[Chord(0, 5, "C:7")], notes=[])
    assert chord_bars(five) == ["c1:7 c4:7"]

def test_script():
    ly = to_lilypond(song())
    assert r'title = "He said \"hi\""' in ly
    assert r"\key c \major" in ly and r"\time 4/4" in ly
    assert "estimated" not in ly
    assert '"Time: 4/4 (estimated)"' in to_lilypond(song(meter=4))

def test_waltz_with_pickup():
    ly = to_lilypond(song(beats=BEATS[:7], downbeats=[1.0, 4.0], chords=[Chord(0, 7, "C:maj")], notes=[]))
    assert r"\time 3/4" in ly and r"\partial 4" in ly

def test_time_only_when_it_changes():
    ly = to_lilypond(song(beats=[float(i) for i in range(14)], downbeats=[0.0, 4.0, 8.0, 10.0]))
    assert re.findall(r"\\time (\S+)", ly) == ["4/4", "2/4", "4/4"]
    assert r"\partial" not in ly

def test_low_voice_clef():
    assert "treble_8" in to_lilypond(song(notes=[Note(0, 1, 48)]))
    assert "treble_8" not in to_lilypond(song(notes=[Note(0, 1, 67)]))

@needs_lilypond
def test_lilypond_accepts_every_chord(tmp_path):
    labels = ["C:" + q for q in """maj min dim aug 7 maj7 min7 dim7 hdim7 9 maj9 min9 11 13 sus2 sus4
        sus4(b7) maj/2 maj/3 maj/5 maj/b7 min/2 min/b3 min/5 min/b7""".split()] + ["N"]
    beats = [float(i) for i in range(len(labels) * 4)]
    chords = [Chord(i * 4, i * 4 + 4, x) for i, x in enumerate(labels)]
    pages = engrave(to_lilypond(song(beats=beats, downbeats=beats[::4], chords=chords)), tmp_path)
    assert pages and "<svg" in pages[0]
    assert (tmp_path / "sheet.pdf").stat().st_size > 0

@needs_lilypond
def test_printed_chord_names_match_the_text_sheet(tmp_path):
    # Naturals only: LilyPond draws sharps and flats as shapes, not text.
    labels = [f"D:{q}" for q in INTERVALS] + ["D:maj/2", "D:min/b3", "D:maj/5", "D:min/b7",
              "D:weird", 'D:"odd\\/5', "N"]
    beats = [float(i) for i in range(len(labels))]
    chords = [Chord(i, i + 1, x) for i, x in enumerate(labels)]
    pages = engrave(to_lilypond(song(title="", beats=beats, downbeats=[0.0], chords=chords,
                                     notes=[])), tmp_path)

    # The SVG lists its texts in no useful order, so read them from left to right.
    texts = re.findall(r'translate\((\S+), \S+\)[^<]*<text[^>]*>\s*<tspan>(.*?)</tspan>', pages[0], re.S)
    printed = "".join(html.unescape(text) for _, text in sorted(texts, key=lambda t: float(t[0])))
    assert "".join(chord_name(x, False) for x in labels) in printed

@needs_lilypond
def test_lilypond_accepts_every_key_and_an_odd_song(tmp_path):
    beats = [float(i) for i in range(17)]
    notes = [Note(i * .9, i * .9 + .7, 30 + 3 * i) for i in range(15)]
    thirds = [Note(13 + i / 3, 13 + (i + 1) / 3, 60) for i in range(12)]
    odd = to_lilypond(song(
        title=r'เพลง "\{ %#$', beats=beats, downbeats=[1., 5., 6., 8., 11., 16.], meter=4,
        chords=[Chord(i, i + 1, f"{root}:min/b3") for i, root in enumerate(SHARPS)],
        notes=snap(notes + thirds, beats, [0])))
    assert "tuplet" in odd
    keys = [to_lilypond(song(beats=BEATS[:1], downbeats=[0.0], key=name + minor, flats=names is FLATS))
            for names in (SHARPS, FLATS) for name in names for minor in ("", "m")]
    # One run for all of them.
    engrave("\n".join([odd, *(key[key.index(r"\score"):] for key in keys)]), tmp_path)

@needs_lilypond
def test_second_sheet_has_its_own_name(tmp_path):
    pages = engrave(to_lilypond(song()), tmp_path, "sheet-detailed")
    assert "<svg" in pages[0]
    assert {p.name for p in tmp_path.iterdir()} == {"sheet-detailed.ly", "sheet-detailed.pdf"}

@needs_lilypond
def test_pages_come_back_in_order(tmp_path):
    pages = engrave(r'\version "2.26.0" \pointAndClickOff ' + r"\pageBreak ".join(
        rf'\markup "page{i}." ' for i in range(1, 12)), tmp_path)
    assert [re.search(r"page\d+\.", page)[0] for page in pages] == [f"page{i}." for i in range(1, 12)]

@needs_lilypond
@pytest.mark.parametrize("script", [r'\version "2.26.0" { \time 4/4 c2 | c1 }', r"\nonsense"])
def test_failure_keeps_only_the_script(tmp_path, monkeypatch, script):
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")      # LilyPond translates its warnings
    with pytest.raises(RuntimeError):
        engrave(script, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["sheet.ly"]
    assert (tmp_path / "sheet.ly").read_text() == script

@needs_lilypond
@pytest.mark.parametrize("notes", [[], [Note(4, 5, 48)]])      # treble, and an octave down
def test_slashes_sit_on_the_middle_line(tmp_path, notes):
    page = engrave(to_lilypond(song(title="", key="F", flats=True, notes=notes)), tmp_path)[0]
    lines = sorted({float(y) for y in re.findall(r'translate\(\S+, (\S+)\)">\s*<line', page)})
    assert len(lines) == 5
    paths = re.findall(r'translate\(\S+, (\S+)\)">\s*<path [^>]* d="([^"]*)"', page)
    # Four or eight of one shape, all on the middle line.
    slashes = [y for y, shape in paths if [s for _, s in paths].count(shape) == (4 if notes else 8)]
    assert len(slashes) == (4 if notes else 8)
    assert [float(y) for y in slashes] == pytest.approx([lines[2]] * len(slashes), abs=.01)

@needs_lilypond
@pytest.mark.parametrize("title", ["A Very Long Song Name (Official Music Video) " * 3, "เพลงรักน้ำตา" * 7])
def test_long_title_fits_on_the_page(tmp_path, title):
    def fitted(name):
        page = engrave(to_lilypond(song(title=name)), tmp_path)[0]
        scale, x = re.search(r'(?:scale\((\S+), \S+\)">\s*<g transform=")?translate\((\S+), \S+\)">\s*'
                             r'<text[^>]*bold', page).groups()
        return float(x), float(scale or 1)
    assert fitted("Short")[1] == 1
    x, scale = fitted(title)
    assert x > 0 and scale < 1

@pytest.mark.parametrize("program", [None, "#!/bin/sh\nexit 0\n", "not a program"])
def test_lilypond_that_cannot_draw_is_a_failure(tmp_path, monkeypatch, program):
    bin = tmp_path / "bin"
    bin.mkdir()
    if program:
        (bin / "lilypond").write_text(program)
        (bin / "lilypond").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin))
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(RuntimeError):
        engrave("script", out)
    assert [p.name for p in out.iterdir()] == ["sheet.ly"]

def piece(right, left=(Note(0, 4, 48),), **changes):
    return song(notes=[], right=list(right), left=list(left), **changes)

def test_notes_of_a_hand_that_start_together_are_a_chord():
    hand = [Note(0, 1, 60), Note(0, 1, 64), Note(1, 2, 62), Note(3, 5, 59), Note(3, 5, 62)]
    assert hand_bars(piece(hand), hand) == [["<c' e'>4 d'4 r4 <b d'>4 ~", "<b d'>4 r2."]]

def test_a_held_note_and_a_moving_line_are_two_voices():
    hand = [Note(0, 2, 48), Note(.5, 1, 55), Note(1, 1.5, 60), Note(1.5, 2, 55), Note(2, 4, 50)]
    upper, lower = hand_bars(piece([], hand), hand)
    assert upper == [r"\voiceOne r8 g8 c'8 g8 d2", r"\oneVoice R4*4"]
    assert lower == [r"\voiceTwo c2 s2", "s1"]

def test_a_held_melody_note_is_the_upper_voice():
    hand = [Note(0, 4, 76), Note(0, 2, 60), Note(2, 4, 62)]
    upper, lower = hand_bars(piece(hand), hand)
    assert upper[0] == r"\voiceOne e''1" and lower[0] == r"\voiceTwo c'2 d'2"

def test_piano_staff():
    ly = to_lilypond(piece([Note(0, 4, 72)]))
    assert r"\new PianoStaff" in ly and ly.index(r"\clef treble") < ly.index(r"\clef bass")
    assert ly.index(r"\new ChordNames") < ly.index(r"\new PianoStaff")
    assert "PianoStaff" not in to_lilypond(song())

@pytest.mark.parametrize("meter, pickup", [(4, 1), (4, 2), (4, 3), (3, 1), (3, 2)])
def test_silence_in_a_pickup_bar_has_ordinary_rests(meter, pickup):     # LilyPond's bar check fails on R there
    beats = [float(i) for i in range(pickup + 2 * meter)]
    bars = dict(beats=beats, downbeats=[pickup, pickup + meter], meter=meter)
    end = pickup + 2 * meter
    # The second hand is silent, and the first one has a silent voice, until the last bar.
    held = [Note(end - 2, end, 40), Note(end - 2, end - 1, 47), Note(end - 1, end, 49)]
    rows = hand_bars(piece([], held, **bars), held)
    assert "R" not in rows[0][0] and rows[0][0].startswith("r")
    assert rows[0][1] == rf"R4*{meter}"
    ly = to_lilypond(piece([Note(0, end, 72)], held, **bars))
    assert rf"\partial 4*{pickup}" in ly and f"R4*{pickup} |" not in ly
    assert "R" not in melody_bars(song(notes=[Note(pickup, end, 60)], **bars))[0]

@needs_lilypond
def test_lilypond_accepts_a_pickup_with_a_silent_hand(tmp_path):
    ly = to_lilypond(piece([Note(0, 4, 72)], [Note(1, 5, 48)], beats=[float(i) for i in range(9)], downbeats=[1., 5.], meter=4))
    assert "<svg" in engrave(ly, tmp_path)[0]

@needs_lilypond
def test_lilypond_accepts_a_piece(tmp_path):
    beats = [float(i) for i in range(18)]
    thirds = [Note(6 + i / 3, 6 + (i + 1) / 3, 72 + i % 4) for i in range(12)]
    right, left = snap_hands(
        [Note(.25 * i, .25 * i + .2, 72 + i % 7) for i in range(24)] + thirds + [Note(3, 8, 84), Note(12, 17, 70)],
        [Note(i, i + 1.5 + i % 3, 40 + 3 * (i % 4)) for i in range(17)], beats, [0])
    ly = to_lilypond(piece(right, left, beats=beats, downbeats=[2., 6., 10., 14.], meter=4))
    assert "tuplet" in ly and "voiceTwo" in ly and r"\partial" in ly
    assert "<svg" in engrave(ly, tmp_path)[0]
