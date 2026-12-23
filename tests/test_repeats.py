import pytest

from chordout.repeats import repeated_bars, settle
from chordout.song import Note

# Four bars of G major, two seconds each: (beat, pitch) for each note.
PHRASE = [
    [(1, 67), (2, 71), (3, 69), (4, 66)],
    [(1, 64), (2, 67), (2.5, 69), (3, 71)],
    [(1, 72), (2.5, 71), (3, 67), (4, 62)],
    [(1, 74), (1.5, 71), (3, 69), (4, 67)],
]
OTHER = [
    [(1.5, 74), (2.75, 79), (3.5, 60)],
    [(1.25, 60), (3.25, 76)],
    [(1.5, 79), (2.25, 62), (3.75, 74)],
    [(1.75, 60), (3.5, 79)],
]


def bars(count):
    return [2.0 * i for i in range(count + 1)]


def sing(*phrases, late=0.0):   # one after the other; the length of a note does not matter here
    return [Note(2 * bar + (beat - 1) / 2 + late, 2 * bar + (beat - 1) / 2 + late + .2, midi)
            for bar, notes in enumerate(notes for phrase in phrases for notes in phrase) for beat, midi in notes]


def changed(phrase, *changes):   # (bar, note, pitch), from 0
    phrase = [list(notes) for notes in phrase]
    for bar, i, midi in changes:
        phrase[bar][i] = phrase[bar][i][0], midi
    return phrase


def repeated(notes, starts):   # sung exactly as written
    return repeated_bars(notes, [float(note.midi) for note in notes], starts)[0]


def no_chord(note, midi):
    return False


def settled(phrases, unsure=(), clear=(), in_chord=no_chord):
    """The changes, by index of the note."""
    notes = sing(*phrases)
    starts = bars(4 * len(phrases))
    groups = repeated_bars(notes, [float(note.midi) for note in notes], starts)
    found = settle(notes, [i not in unsure for i in range(len(notes))], [i in clear for i in range(len(notes))],
                   starts, *groups, in_chord)
    return {i: midi for i, (note, midi) in enumerate(zip(notes, found)) if midi != note.midi}


def test_bars_of_a_repeated_phrase_belong_together():
    groups = repeated(sing(PHRASE, OTHER, PHRASE), bars(12))
    assert groups[:4] == groups[8:]
    assert len(set(groups)) == 8


def test_repeat_can_differ_a_little():
    second = changed(PHRASE, (0, 3, 67), (2, 0, 71), (3, 1, 74))
    groups = repeated(sing(PHRASE, second), bars(8))
    assert groups[:4] == groups[4:]


def test_different_phrases_do_not_repeat():
    assert len(set(repeated(sing(PHRASE, OTHER), bars(8)))) == 8


def shifted(phrase, semitones):
    return [[(beat, midi + semitones) for beat, midi in notes] for notes in phrase]


@pytest.mark.parametrize("semitones", [1, -1])
def test_phrase_moved_a_semitone_is_no_repeat(semitones):
    moved = shifted(PHRASE, semitones)
    assert settled([PHRASE, PHRASE, moved]) == {}
    groups = repeated(sing(PHRASE, OTHER, moved, OTHER, moved), bars(20))
    assert groups[8:12] == groups[16:]
    assert not set(groups[:4]) & set(groups[8:12])


def test_move_shows_in_the_measured_pitches_where_the_written_ones_hide_it():
    # Written in the old key, half of the notes seem to be the same.
    notes = sing(PHRASE, OTHER, PHRASE)
    pitches = [note.midi + (i >= 26) * (.55 if i % 2 else 1.4) for i, note in enumerate(notes)]
    for i, note in enumerate(notes):
        note.midi += i >= 26 and i % 2 == 0
    assert notes[26].start == 16.0
    groups, _ = repeated_bars(notes, pitches, bars(12))
    assert not set(groups[:4]) & set(groups[8:])


def test_same_notes_at_other_places_in_the_bar_do_not_repeat():
    moved = [[(beat + .25, midi) for beat, midi in notes] for notes in PHRASE]
    assert len(set(repeated(sing(PHRASE, moved), bars(8)))) == 8


def test_a_few_notes_are_no_phrase():
    lone = [[(1, 67)], [], [], [(3, 67)]]
    assert len(set(repeated(sing(lone, lone), bars(8)))) == 8


def test_a_rougher_likeness_does_not_count_beside_a_close_one():
    rough = changed(PHRASE, (0, 0, 60), (1, 1, 60), (2, 2, 60), (3, 3, 60))
    groups = repeated(sing(PHRASE, PHRASE, OTHER, rough), bars(16))
    assert groups[:4] == groups[4:8]
    assert not set(groups[:4]) & set(groups[12:])
    groups = repeated(sing(PHRASE, rough), bars(8))
    assert groups[:4] == groups[4:]


def test_unlike_bar_beside_a_repeat_is_no_part_of_it():
    unlike = changed(PHRASE, (0, 0, 60), (0, 1, 60), (0, 2, 60))
    groups = repeated(sing(PHRASE, OTHER, unlike), bars(12))
    assert groups[1:4] == groups[9:]
    assert groups[0] != groups[8]


def test_note_just_before_a_bar_belongs_to_it():
    early = sing(PHRASE, OTHER, PHRASE, late=-.05)
    early[0].start = 0.0
    groups = repeated(early, bars(12))
    assert groups[:4] == groups[8:]


@pytest.mark.parametrize("wrong", [65, 64, 59, 71])
def test_a_clear_majority_of_the_repeats_decides(wrong):
    assert settled([PHRASE, changed(PHRASE, (0, 3, wrong)), PHRASE]) == {19: 66}


def test_no_clear_majority_decides_nothing():
    assert settled([PHRASE, changed(PHRASE, (0, 3, 64))]) == {}
    two, three = changed(PHRASE, (0, 3, 64)), changed(PHRASE, (0, 3, 62))
    assert settled([PHRASE, PHRASE, two, three]) == {}
    assert settled([PHRASE, PHRASE, PHRASE, two, three]) == {51: 66, 67: 66}


def test_unsure_notes_do_not_vote():
    scoop = changed(PHRASE, (0, 3, 61))
    assert settled([PHRASE, scoop, scoop, scoop, PHRASE], unsure=[19, 35, 51]) == {19: 66, 35: 66, 51: 66}
    assert settled([PHRASE, scoop, scoop], unsure=[19, 35]) == {3: 61}


def test_one_doubt_at_several_places_is_decided_once():
    # At the last note of the bar the repeats are split one to one, but not at the note before it.
    low, high, elsewhere = (changed(PHRASE, (0, 2, a), (0, 3, b)) for a, b in ((66, 66), (67, 67), (67, 62)))
    assert settled([low, high, elsewhere]) == {2: 67, 3: 67}
    assert settled([changed(low, (0, 2, 69)), changed(high, (0, 2, 69)), changed(elsewhere, (0, 2, 69))]) == {}


def test_a_note_elsewhere_in_the_bar_is_no_vote():
    # The third note is 66 in all of them, so nobody doubts it there.
    low, high = (changed(PHRASE, (0, 2, 66), (0, 3, last)) for last in (66, 67))
    assert settled([low, high]) == {}


def test_own_place_decides_before_the_others():
    # G at the third note and the last of two repeats, but two of three have F# at the last.
    a, b, c = (changed(PHRASE, (0, 2, x), (0, 3, y)) for x, y in ((67, 67), (67, 66), (66, 66)))
    assert settled([a, b, c]) == {3: 66, 34: 67}


def test_note_of_its_own_chord_is_not_outvoted_under_other_chords():
    low = changed(PHRASE, (0, 3, 65))
    first = lambda note, midi: midi == 65 and 8 < note.start < 10     # only under the changed note
    assert settled([PHRASE, low, PHRASE], in_chord=first) == {}
    assert settled([PHRASE, low, PHRASE], in_chord=lambda note, midi: midi == 65) == {19: 66}
    assert settled([PHRASE, low, PHRASE], in_chord=lambda note, midi: midi == 66) == {19: 66}


def test_note_between_two_others_is_left_alone():
    low, high = changed(PHRASE, (0, 3, 65)), changed(PHRASE, (0, 3, 67))
    assert settled([PHRASE, low, low, high, high]) == {}


def test_clearly_sung_note_stays():
    low = changed(PHRASE, (0, 3, 65))
    assert settled([PHRASE, low, PHRASE]) == {19: 66}
    assert settled([PHRASE, low, PHRASE], clear=[19]) == {}


# Five notes in each bar; the second bar repeats the first.
RIFF = [[(1, 71), (1.5, 71), (2.5, 67), (3, 69), (4, 64)]] * 2 + [[(1, 72), (2, 74), (3, 76), (3.5, 74), (4, 72)], [(1, 79)]]


def test_a_phrase_that_repeats_itself_votes_together():
    low = changed(RIFF, (0, 4, 62))
    assert settled([low, RIFF]) == {4: 64}
    assert settled([low, RIFF, OTHER, OTHER]) == {4: 64}


def test_an_ending_that_its_own_repeats_agree_on_stays():
    # Three like bars, of which the first always ends lower. The other two would outvote it.
    riff = [RIFF[0]] * 3 + [RIFF[3]]
    ending = changed(riff, (0, 4, 62))
    assert settled([ending, ending]) == {}
    assert settled([ending, riff]) == {4: 64}


def test_a_like_bar_of_a_later_phrase_does_not_vote():
    first, later = [RIFF[0], *OTHER[1:]], [*OTHER[:3], RIFF[0]]
    notes = sing(first, first, OTHER, OTHER, later, later)
    groups, wider = repeated_bars(notes, [float(note.midi) for note in notes], bars(24))
    for found in groups, wider:
        assert found[0] == found[4] != found[19] == found[23]


def test_a_bar_that_follows_a_semitone_higher_does_not_join():
    phrase = [RIFF[0], *shifted([RIFF[0]], 1), *OTHER[2:]]
    notes = sing(phrase, phrase)
    groups, wider = repeated_bars(notes, [float(note.midi) for note in notes], bars(8))
    assert groups == wider and groups[:4] == groups[4:]
    assert groups[0] != groups[1]


def test_no_bars_or_notes_change_nothing():
    assert repeated_bars([], [], []) == ([], [])
    assert settle(sing(PHRASE), [True] * 16, [False] * 16, [], [], [], no_chord) == [n.midi for n in sing(PHRASE)]
    assert settle([], [], [], bars(8), *repeated_bars([], [], bars(8)), no_chord) == []


def test_notes_outside_the_bars_are_left_alone():
    notes = sing(PHRASE, PHRASE, PHRASE)
    alone = list(range(2))
    assert settle(notes, [True] * 48, [False] * 48, bars(2), alone, alone, no_chord) == [n.midi for n in notes]
