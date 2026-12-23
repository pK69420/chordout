from chordout.piano import snap_hands, split_hands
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


def test_the_two_hands_share_no_time_or_note():
    right, left = snapped([Note(0, 1, 60), Note(.01, 1, 60)])
    assert pitches(right) == [60] and left == []
