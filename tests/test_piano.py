import time

import pytest

from chordout.piano import _delay, snap_hands, split_hands
from chordout.song import Note

BEATS = [float(i) for i in range(16)]       # at 60 BPM


def pitches(notes):
    return [note.midi for note in notes]


def times(notes):
    return [(note.start, note.end) for note in notes]


def snapped(right, left=(), beats=BEATS, edges=(0,)):
    return snap_hands(list(right), list(left), beats, list(edges))


def test_melody_and_bass_go_to_their_hands():
    tune = [Note(i / 4, i / 4 + .2, 72 + i % 5) for i in range(32)]
    bass = [Note(i / 2, i / 2 + .4, 45 + 4 * (i % 4)) for i in range(16)]
    assert split_hands(sorted(tune + bass, key=lambda note: note.start)) == (tune, bass)


def test_the_split_follows_hands_that_move():
    # Both climb two octaves: the left hand ends where the right hand began.
    right = [Note(i / 2, i / 2 + .5, 64 + i) for i in range(25)]
    left = [Note(i / 2, i / 2 + .5, 47 + i) for i in range(25)]
    assert split_hands([note for pair in zip(left, right) for note in pair]) == (right, left)


def test_a_hand_never_takes_what_it_cannot_reach():
    wide = [Note(i, i + 1, midi) for i in range(8) for midi in (48, 60, 64, 76)]
    right, left = split_hands(wide)
    assert set(pitches(right)) == {64, 76} and set(pitches(left)) == {48, 60}


def test_one_hand_alone_and_nothing_at_all():
    high = [Note(i / 2, i / 2 + .5, 76 + i % 3) for i in range(8)]
    assert split_hands(high) == (high, [])
    assert split_hands([]) == ([], [])
    assert snapped([]) == ([], [])


def test_notes_struck_together_stay_together():
    # A rolled chord in one hand, and the other hand a little early.
    right, left = snapped([Note(1.0, 2, 64), Note(1.024, 2, 67), Note(1.054, 2, 72)], [Note(.98, 2, 48)])
    assert times(right) == [(1, 2)] * 3
    assert times(left) == [(1, 2)]


def test_quick_notes_are_not_a_chord():
    right, _ = snapped([Note(1 + i / 8, 1.1 + i / 8, 72 + i) for i in range(9)])
    assert [note.start for note in right] == [1 + i / 8 for i in range(9)]


def test_a_constant_delay_is_measured_and_removed():
    beats = [i / 2 for i in range(20)]          # a sixteenth is 125 ms
    # The second sixteenth of each beat is another 20 ms late, nearer to the next one than to its own.
    late = [Note(i / 8 + .045 + .02 * (i % 4 == 1), i / 8 + .15, 72 + i % 3) for i in range(40)]
    right, _ = snapped(late, beats=beats)
    assert [note.start for note in right] == [i / 8 for i in range(40)]
    assert right[0].heard == (late[0].start, late[0].end)


def test_a_note_lasts_until_the_next_in_its_hand():
    right, left = snapped([Note(0, .3, 72), Note(.5, .6, 74), Note(1, 1.7, 76)], [Note(0, 1.1, 48), Note(2, 2.4, 50)])
    assert times(right) == [(0, .5), (.5, 1), (1, 1.5)]
    assert times(left) == [(0, 2), (2, 2.5)]


def test_a_long_silence_stays():
    right, _ = snapped([Note(0, 1.1, 72), Note(8, 9, 72)])
    assert times(right) == [(0, 1), (8, 9)]


def test_a_held_note_survives_under_a_moving_line():
    tune = [Note(i / 2, i / 2 + .45, 76 + i) for i in range(4)]
    right, _ = snapped([Note(0, 1.95, 64), *tune])
    assert (0, 2, 64) in [(note.start, note.end, note.midi) for note in right]
    assert [note.end for note in right if note.midi > 64] == [.5, 1, 1.5, 2]


def test_a_note_ends_before_its_key_is_struck_again_by_either_hand():
    right, left = snapped([Note(1, 2, 60)], [Note(0, .98, 60), Note(2, 3, 55)])
    assert times(left) == [(0, 1), (2, 3)]
    assert times(right) == [(1, 2)]


def test_a_hand_plays_two_lines_at_most():      # more can't be written or read
    held = [Note(i / 2, 3.9, 48 + 4 * i) for i in range(4)]
    _, left = snapped([], held)
    assert times(left) == [(0, 4), (.5, 1), (1, 1.5), (1.5, 4)]
    _, left = snapped([], [Note(0, .5, 48), Note(0, 1.9, 52), Note(0, 3, 55), Note(.5, 1, 50)])
    assert sorted(times(left)) == [(0, .5), (0, .5), (0, 3), (.5, 1)]


def test_a_note_struck_twice_at_once_is_written_once():
    right, _ = snapped([Note(0, 1, 60), Note(.01, 1, 60)])
    assert pitches(right) == [60]


def test_the_two_hands_never_strike_the_same_key_at_once():
    right, left = snapped([Note(0, 1, 60), Note(1, 2, 64)], [Note(.01, 1, 60), Note(1, 2, 48)])
    assert (pitches(right), pitches(left)) == ([60, 64], [48])


def test_a_quarter_note_tune_is_held_over_quicker_notes_in_the_same_hand():
    for parts in (2, 4):
        tune = [Note(i, i + .95, 76 + i % 3) for i in range(4)]
        inner = [Note(i / parts, (i + .9) / parts, 60 + i % 4) for i in range(4 * parts) if i % parts]
        right, left = snapped(tune + inner), snapped([], [Note(n.start, n.end, 108 - n.midi) for n in tune + inner])
        for hand, outer in ((right[0], range(76, 79)), (left[1], range(30, 33))):
            assert [(n.start, n.end) for n in hand if n.midi in outer] == [(i, i + 1) for i in range(4)]
            assert {n.end - n.start for n in hand if n.midi not in outer} == {1 / parts}


def test_fingers_that_overlap_inside_a_hand_hold_nothing():
    inner = [Note(i / 2, i / 2 + .95, midi) for i, midi in enumerate([48, 55, 52, 60, 57, 64])]
    _, left = snapped([], [Note(0, 3, 40), *inner])
    assert [(n.start, n.end) for n in left if n.midi > 40][:5] == [(i / 2, i / 2 + .5) for i in range(5)]


def test_no_note_is_left_without_length():
    # Between beats that are no round numbers, half a beat can be a hair after the note that starts on it.
    beats = [.06 + i * .61 for i in range(40)]
    for beat in range(38):
        for part in (.25, .5, .75):
            start = beats[beat] + part * .61
            right, _ = snapped([Note(start, start + .03, 72)], beats=beats)
            assert right[0].end - right[0].start > .06, (beat, part)
    after, _ = snapped([Note(17.95, 17.97, 72), Note(30.02, 30.05, 74)])     # beyond the last beat
    assert all(note.end - note.start > .06 for note in after)


@pytest.mark.parametrize("bpm", [60, 100, 140, 180, 220])
@pytest.mark.parametrize("delay", [-.03, 0, .03, .058])
def test_a_delay_is_found_at_any_tempo_where_beats_carry_the_music(bpm, delay):
    beat = 60 / bpm
    steps = [step for step in range(160) if step % 4 == 0 or step % 8 == 2 or step % 16 == 7]
    notes = [Note(s * beat / 4 + delay + 1, s * beat / 4 + delay + 1.1, 72) for s in steps]
    right, _ = snapped(notes, beats=[1 + i * beat for i in range(41)])
    assert [round((note.start - 1) / beat * 4, 3) for note in right] == steps


def test_a_delay_that_could_be_either_is_left_alone():
    # Nothing but sixteenths: 58 ms late, or 49 ms early?
    beat = 60 / 140
    beats = [i * beat for i in range(40)]
    assert _delay([i * beat / 4 + .058 for i in range(100)], beats) == 0


def test_a_long_piece_is_quick():
    notes = [Note(i / 4, i / 4 + .2, 60 + i % 13) for i in range(6000)]
    began = time.perf_counter()
    snapped(notes[::2], notes[1::2], beats=[float(i) for i in range(1501)])
    assert time.perf_counter() - began < 5


def test_a_quick_trill_keeps_its_notes():       # two of them can't be one chord
    trill = [Note(1 + i * .045, 1.04 + i * .045, 72 + i % 2 * 2) for i in range(8)]
    right, _ = snapped(trill)
    assert sorted(pitches(right)) == [72] * 4 + [74] * 4
