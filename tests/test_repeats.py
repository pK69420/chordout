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


def nearest(note, pitch):
    return round(pitch)


def settled(phrases, sung=None, clear=(), write=nearest):
    """The changes, by index of the note; `sung` has the pitches measured that differ from the written ones."""
    notes = sing(*phrases)
    pitches = [(sung or {}).get(i, float(note.midi)) for i, note in enumerate(notes)]
    found = settle(notes, pitches, [i in clear for i in range(len(notes))],
                   bars(4 * len(phrases)), repeated_bars(notes, bars(4 * len(phrases))), write)
    return {i: midi for i, (note, midi) in enumerate(zip(notes, found)) if midi != note.midi}


def test_bars_of_a_repeated_phrase_belong_together():
    groups = repeated_bars(sing(PHRASE, OTHER, PHRASE), bars(12))
    assert groups[:4] == groups[8:]
    assert len(set(groups)) == 8


def test_repeat_can_differ_a_little():
    second = changed(PHRASE, (0, 3, 67), (2, 0, 71), (3, 1, 74))
    groups = repeated_bars(sing(PHRASE, second), bars(8))
    assert groups[:4] == groups[4:]


def test_different_phrases_do_not_repeat():
    assert len(set(repeated_bars(sing(PHRASE, OTHER), bars(8)))) == 8


def test_same_notes_at_other_places_in_the_bar_do_not_repeat():
    moved = [[(beat + .25, midi) for beat, midi in notes] for notes in PHRASE]
    assert len(set(repeated_bars(sing(PHRASE, moved), bars(8)))) == 8


def test_a_few_notes_are_no_phrase():
    lone = [[(1, 67)], [], [], [(3, 67)]]
    assert len(set(repeated_bars(sing(lone, lone), bars(8)))) == 8


def test_a_rougher_likeness_does_not_count_beside_a_close_one():
    rough = changed(PHRASE, (0, 0, 60), (1, 1, 60), (2, 2, 60), (3, 3, 60))
    groups = repeated_bars(sing(PHRASE, PHRASE, OTHER, rough), bars(16))
    assert groups[:4] == groups[4:8]
    assert not set(groups[:4]) & set(groups[12:])
    groups = repeated_bars(sing(PHRASE, rough), bars(8))
    assert groups[:4] == groups[4:]


def test_unlike_bar_beside_a_repeat_is_no_part_of_it():
    unlike = changed(PHRASE, (0, 0, 60), (0, 1, 60), (0, 2, 60))
    groups = repeated_bars(sing(PHRASE, OTHER, unlike), bars(12))
    assert groups[1:4] == groups[9:]
    assert groups[0] != groups[8]


def test_note_just_before_a_bar_belongs_to_it():
    early = sing(PHRASE, OTHER, PHRASE, late=-.05)
    early[0].start = 0.0
    groups = repeated_bars(early, bars(12))
    assert groups[:4] == groups[8:]


def test_repeats_decide_a_doubtful_note_together():
    low = changed(PHRASE, (0, 3, 65))
    assert settled([PHRASE, low, PHRASE], {3: 65.9, 19: 65.4, 35: 66.1}) == {19: 66}


def test_one_doubt_at_several_places_is_decided_once():
    # At the last note of the bar the repeats are split one to one, but not at the note before it.
    low, high, elsewhere = (changed(PHRASE, (0, 2, a), (0, 3, b)) for a, b in ((66, 66), (67, 67), (67, 62)))
    sung = {2: 66.4, 3: 66.3, 18: 67.0, 19: 66.7, 34: 67.0}
    assert settled([low, high, elsewhere], sung) == {2: 67, 3: 67}
    assert settled([changed(low, (0, 2, 69)), changed(high, (0, 2, 69)), changed(elsewhere, (0, 2, 69))],
                   {3: 66.3, 19: 66.7}) == {}


def test_two_that_disagree_decide_nothing():
    assert settled([PHRASE, changed(PHRASE, (0, 3, 65))], {3: 65.9, 19: 65.4}) == {}


def test_written_and_measured_pitches_must_agree():
    low = changed(PHRASE, (0, 3, 65))
    assert settled([PHRASE, low, PHRASE], {3: 65.51, 19: 64.6, 35: 65.52}) == {19: 66}
    assert settled([PHRASE, low, PHRASE], {3: 65.4, 19: 64.6, 35: 65.4}) == {}


def test_two_semitones_are_variation():
    assert settled([PHRASE, changed(PHRASE, (0, 3, 64)), PHRASE]) == {}


def test_note_between_two_others_is_left_alone():
    low, high = changed(PHRASE, (0, 3, 65)), changed(PHRASE, (0, 3, 67))
    assert settled([PHRASE, low, low, high, high]) == {}


def test_clearly_sung_note_stays():
    low = changed(PHRASE, (0, 3, 65))
    assert settled([PHRASE, low, PHRASE]) == {19: 66}
    assert settled([PHRASE, low, PHRASE], clear=[19]) == {}


def test_each_note_is_written_to_fit_its_own_chord():
    low = changed(PHRASE, (0, 3, 65))
    notes = sing(PHRASE, low, PHRASE)
    assert settled([PHRASE, low, PHRASE], write=lambda note, pitch: 65 if note is notes[19] else 66) == {19: 66}
    assert settled([PHRASE, low, PHRASE], write=lambda note, pitch: 65 if note == notes[19] else 66) == {}


def test_no_bars_or_notes_change_nothing():
    assert repeated_bars([], []) == []
    assert settle(sing(PHRASE), [60.0] * 16, [False] * 16, [], [], nearest) == [n.midi for n in sing(PHRASE)]
    assert settle([], [], [], bars(8), repeated_bars([], bars(8)), nearest) == []


def test_notes_outside_the_bars_are_left_alone():
    notes = sing(PHRASE, PHRASE, PHRASE)
    assert settle(notes, [60.0] * 48, [False] * 48, bars(2), repeated_bars(notes, bars(2)), nearest) == [
        n.midi for n in notes]
