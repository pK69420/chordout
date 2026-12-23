import dataclasses

import pytest

from chordout.sheet import Cell, bar_starts, cells, even_beats, render_sheet, snap_chords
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

def test_time_signature_is_an_estimate():
    assert render_sheet(song(meter=4)).startswith(
        "My Song        Key: C (estimated)    Time: 4/4 (estimated)    Tempo: 60\n")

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

def seconds(*gaps):
    return [float(sum(gaps[:i])) for i in range(len(gaps) + 1)]

def test_even_beats_are_unchanged():
    beats = seconds(*[.5, .52, .48] * 10)
    assert even_beats(beats) == beats

@pytest.mark.parametrize("gaps", [
    [1.0] * 6 + [.5] * 4,      # mostly the long level: the median is twice the short one
    [.5] * 6 + [1.0] * 4,      # mostly the short level
    [.5] * 5 + [1.0] * 5,
    [.5] * 8 + [1.0, 1.5, 2.0],   # up to four short levels are split
])
def test_mixed_beat_levels_are_evened(gaps):
    assert even_beats(seconds(*gaps)) == seconds(*[.5] * int(sum(gaps) / .5))

@pytest.mark.parametrize("gaps, filled", [
    ([.5] * 10 + [3.0] + [.5] * 10, [.5] * 26),
    ([1.0] * 6 + [3.0] + [.5] * 4, [.5] * 22),      # two beat levels
    ([16.0] + [.5] * 10, [.5] * 42),                # a stray beat before the song
    ([.5] * 10 + [16.0], [.5] * 42),
    ([.5] * 10 + [90.0] + [.5] * 10, [.5] * 200),
    ([.5] * 10 + [3.25] + [.5] * 10, [.5] * 10 + [3.25 / 6] * 6 + [.5] * 10),
    ([.5] * 10 + [2.2] + [.5] * 10, [.5] * 10 + [.55] * 4 + [.5] * 10),
    ([16.0] + [.64] * 8 + [.32] * 40, [.64] * 33 + [.32] * 40),     # the length nearby, not that of most beats
    ([.5] * 10 + [4.0] + [.5] + [4.0] + [.5] * 10, [.5] * 37),      # the other pause doesn't count as a beat
])
def test_long_pause_gets_beats_of_the_length_around_it(gaps, filled):
    beats = seconds(*gaps)
    got = even_beats(beats)
    assert got == pytest.approx(seconds(*filled))
    assert set(beats) <= set(got)

def test_long_pause_between_two_tempos():
    got = even_beats(seconds(*[.5] * 20, 6.0, *[.8] * 20))
    assert all(.49 < after - beat < .81 for beat, after in zip(got, got[1:]))

def test_up_to_four_missing_beats_stay_a_gap_in_a_song_of_one_level():
    beats = seconds(*[.5] * 10, 2.0, *[.5] * 10)
    assert even_beats(beats) == beats

@pytest.mark.parametrize("beats", [[], [1.0]])
def test_too_few_beats_to_even(beats):
    assert even_beats(beats) == beats

@pytest.mark.parametrize("gaps", [
    [.6] * 180 + [.3] * 20,      # a few quick beats in a song at 100 BPM
    [.8] * 20 + [.4] * 20,       # a change from 75 to 150 BPM
])
def test_beats_are_not_split_into_an_unrealistic_tempo(gaps):
    beats = seconds(*gaps)
    assert even_beats(beats) == beats

def test_half_speed_stretches_are_evened():
    got = even_beats(seconds(*[1.3] * 10, *[.65] * 10))
    assert got == pytest.approx(seconds(*[.65] * 30))

def test_a_piece_has_a_line_for_each_hand():
    piece = song(notes=[], right=[Note(0, 1, 72), Note(4, 5, 74), Note(4, 5, 78), Note(5, 6, 76), Note(12, 13, 72)],
                 left=[Note(0, 4, 48), Note(8, 12, 41)])
    assert render_sheet(piece) == """\
My Song        Key: C (estimated)    Tempo: 60

0:00
Chords | Am9 . . .    | Cmaj7 . . . |
Right  | C5           | (D5 F#5) E5 |
Left   | C3           |             |

0:08
Chords | Fmaj7 . G7 . | C . . .     |
Right  |              | C5          |
Left   | F2           |             |
"""

def test_a_piece_without_bars_lists_both_hands_by_time():
    piece = song(notes=[], downbeats=[], chords=[Chord(0, 4, "C:maj")], right=[Note(0, 1, 72)], left=[Note(0, 4, 48)])
    assert render_sheet(piece).endswith("0:00  C\n      Right: C5\n      Left: C3\n")
