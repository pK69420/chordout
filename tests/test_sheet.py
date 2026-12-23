import dataclasses

from chordout.sheet import Cell, bar_starts, cells, render_sheet, snap_chords
from chordout.song import Chord, Note, Song


def song(**changes):
    base = Song("My Song", "C", False, 60.0, [float(i) for i in range(16)],
        [0.0, 4.0, 8.0, 12.0],
        [Chord(0, 4, "A:min9"), Chord(4, 8, "C:maj7"), Chord(8, 10, "F:maj7"),
         Chord(10, 12, "G:7"), Chord(12, 16, "C:maj")],
        [Note(0, 1, 64), Note(1, 2, 67), Note(2, 3, 69), Note(4, 5, 71),
         Note(5, 6, 67), Note(8, 9, 69), Note(9, 10, 72), Note(12, 13, 71)])
    return dataclasses.replace(base, **changes)

def test_full_sheet():
    assert render_sheet(song()) == """\
My Song        Key: C (estimated)    Tempo: 60

0:00
Chords | Am9 . . . | Cmaj7 . . . | Fmaj7 . G7 . | C . . . |
Voice  | E4 G4 A4  | B4 G4       | A4 C5        | B4      |
"""

def test_no_singing_has_no_voice_line():
    assert "Voice" not in render_sheet(song(notes=[]))

def test_held_chord_is_repeated_at_each_bar():
    assert "| Am . . . | Am . . . |" in render_sheet(song(chords=[Chord(0, 16, "A:min")], notes=[]))

def test_nearest_beat():
    assert snap_chords([Chord(0, 1.9, "C:maj"), Chord(1.9, 4, "G:7")], [0., 1., 2., 3.]) == {0: "C:maj", 2: "G:7"}

def test_longer_chord_wins_a_shared_beat():
    assert snap_chords([Chord(0, 1.8, "C:maj"), Chord(1.8, 2.1, "D:min"), Chord(2.1, 4, "G:7")],
                       [0., 1., 2., 3.]) == {0: "C:maj", 2: "G:7"}

def test_waltz_with_pickup():
    beats = [float(i) for i in range(7)]
    assert bar_starts(beats, [1.0, 4.0]) == [0, 1, 4]
    sheet = render_sheet(song(beats=beats, downbeats=[1.0, 4.0], chords=[Chord(0, 7, "C:maj")], notes=[]))
    assert "| C | C . . | C . . |" in sheet

def test_cells_cover_whole_bars():
    assert cells(song())[2] == Cell(8.0, 12.0, "Fmaj7 . G7 .", "A4 C5")
    assert cells(song())[-1].end == 16.0      # last beat plus the median gap

def test_no_bars_falls_back_to_times():
    sheet = render_sheet(song(beats=[], downbeats=[], tempo=None))
    assert "No bars found" in sheet
    assert "0:04  Cmaj7" in sheet
    assert "Tempo" not in sheet

def test_silent_intro_does_not_hide_the_first_chord():
    chords = [Chord(0, 10, "N"), Chord(10, 12, "C:maj")]
    assert snap_chords(chords, [10.0, 11.0, 12.0]) == {0: "C:maj"}

def test_sliver_before_the_first_beat_loses():
    assert snap_chords([Chord(0, .19, "N"), Chord(.19, 2, "C:maj")], [.24, 1.24]) == {0: "C:maj"}

def test_chord_after_the_grid_is_dropped():
    assert snap_chords([Chord(0, 4, "C:maj"), Chord(9, 30, "N")], [0., 1., 2., 3.]) == {0: "C:maj"}

def test_repeated_label_is_not_a_change():
    assert snap_chords([Chord(0, 2, "C:maj"), Chord(2, 4, "C:maj")], [0., 1., 2., 3.]) == {0: "C:maj"}

def test_downbeat_off_the_beat_takes_the_nearest():
    assert bar_starts([0., 1., 2., 3.], [0.02, 1.97]) == [0, 2]

def test_uneven_bars_and_notes_outside_the_beats():
    got = cells(song(beats=[1., 2., 3., 4.], downbeats=[1., 2.], chords=[],
                     notes=[Note(0, .5, 60), Note(9, 10, 62)]))
    assert got == [Cell(1., 2., "N.C.", "C4"), Cell(2., 5., "N.C. . .", "D4")]
