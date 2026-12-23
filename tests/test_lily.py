import dataclasses
import html
import re
import shutil

import pytest

from chordout.lily import (chord_bars, chord_token, engrave, melody_bars, quantise,
                           to_lilypond)
from chordout.names import FLATS, INTERVALS, SHARPS, chord_name
from chordout.song import Chord, Note, Song

needs_lilypond = pytest.mark.skipif(not shutil.which("lilypond"), reason="LilyPond not installed")

BEATS = [float(i) for i in range(8)]
def song(**changes):
    base = Song('He said "hi"', "C", False, 60.0, BEATS, [0.0, 4.0],
        [Chord(0, 4, "A:min9"), Chord(4, 6, "F:maj7"), Chord(6, 8, "G:7")], [Note(3, 5, 60)])
    return dataclasses.replace(base, **changes)

def test_quantise():
    assert quantise([Note(0, 1, 64), Note(1.02, 1.49, 65)], BEATS) == [(0, 4, 64), (4, 2, 65)]

def test_quantise_overlap_is_trimmed():
    assert quantise([Note(0, 1.3, 64), Note(1, 2, 65)], BEATS) == [(0, 4, 64), (4, 4, 65)]

def test_quantise_keeps_very_short_notes():
    assert quantise([Note(1, 1.05, 64)], BEATS) == [(4, 1, 64)]

def test_quantise_keeps_the_longer_of_two_notes_that_start_together():
    assert quantise([Note(1, 1.1, 64), Note(1.1, 2, 65)], BEATS) == [(4, 4, 65)]
    assert quantise([Note(1, 1.12, 64), Note(1.12, 1.2, 65)], BEATS) == [(4, 1, 64)]

def test_quantise_follows_uneven_beats():
    assert quantise([Note(2, 3, 64)], [0.0, 1.0, 3.0]) == [(6, 2, 64)]

def test_quantise_clips_to_the_song():
    beats = [1.0, 2.0, 3.0]          # the last beat ends at 4
    notes = [Note(0, .5, 60), Note(.5, 1.5, 62), Note(3.5, 9, 64), Note(9, 10, 65)]
    assert quantise(notes, beats) == [(0, 2, 62), (10, 2, 64)]

@pytest.mark.parametrize("label, flats, expected", [
    ("C:maj", False, "c4"), ("A:min9", False, "a4:m9"), ("C:maj7", False, "c4:maj7"),
    ("B:hdim7", False, "b4:m7.5-"), ("G:sus4(b7)", False, "g4:7sus4"),
    ("A#:maj", True, "bf4"), ("F#:min", False, "fs4:m"), ("C:maj/3", False, "c4/e"),
    ("C:min/b7", True, "c4:m/bf"), ("N", False, "r4"),
    ("D:maj/3", True, "d4/fs"), ("Ab:min/b3", True, "af4:m/cf"),
])
def test_chord_token(label, flats, expected):
    assert chord_token(label, "4", flats) == expected

def test_note_is_tied_over_the_bar_line():
    assert melody_bars(song()) == ["r2. c'4 ~", "c'4 r2."]

def test_odd_length_is_tied_within_the_bar():
    assert melody_bars(song(notes=[Note(0, 1.25, 58)], flats=True)) == ["bf4 ~ bf16 r2 r8.", "r1"]

def test_no_notes_are_invisible_rests():
    assert melody_bars(song(notes=[])) == ["s1", "s1"]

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
    odd = to_lilypond(song(
        title=r'เพลง "\{ %#$', beats=[float(i) for i in range(17)], downbeats=[1., 5., 6., 8., 11., 16.],
        chords=[Chord(i, i + 1, f"{root}:min/b3") for i, root in enumerate(SHARPS)],
        notes=[Note(i * .9, i * .9 + .7, 30 + 3 * i) for i in range(20)]))
    keys = [to_lilypond(song(beats=BEATS[:1], downbeats=[0.0], key=name + minor, flats=names is FLATS))
            for names in (SHARPS, FLATS) for name in names for minor in ("", "m")]
    # One run for all of them.
    engrave("\n".join([odd, *(key[key.index(r"\score"):] for key in keys)]), tmp_path)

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
