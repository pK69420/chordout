import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import pretty_midi
import pytest
from swift_f0 import PitchResult

from chordout.melody import has_singing, phrases, transcribe, write_midi
from chordout.song import Chord, Note

FRAME = 0.016   # swift-f0's frame spacing


SR = 22050


def track(midi, sure=1.0):   # a pitch curve, NaN where unvoiced
    midi = np.asarray(midi, dtype=float)
    unvoiced = np.isnan(midi)
    return PitchResult(np.arange(len(midi)) * FRAME, np.where(unvoiced, 100, 440 * 2 ** ((midi - 69) / 12)),
                       np.where(unvoiced, 0, sure), np.full(len(midi), -20.0))


def tone(seconds, midi=57):   # voice-like: a pitch with overtones
    time = np.arange(round(seconds * SR)) / SR
    return sum(np.sin(2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * k * time) / k for k in range(1, 20)) * .1


def quiet(seconds):
    return np.zeros(round(seconds * SR))


def melodies(detailed, simple=None, pitch=None, voice=None, key="C", chords=(), bars=()):
    """Transcribes notes as the model gives them; without `pitch` the tracker hears nothing."""
    pitch = track(np.full(1000, np.nan)) if pitch is None else pitch
    simple = detailed if simple is None else simple
    voice = quiet(16) if voice is None else voice
    return transcribe(voice, SR, pitch, [(0, len(voice))], [detailed], [simple], key, chords, bars)


def in_a_row(*parts, start=0.0):   # (midi, seconds) one after the other
    notes = []
    for midi, seconds in parts:
        notes.append((start, start + seconds, float(midi)))
        start += seconds
    return notes


def pitches(*args, **kwargs):   # of the detailed and the simple melody
    return tuple([n.midi for n in notes] for notes in melodies(*args, **kwargs))


def both(*midis):
    return [*midis], [*midis]


def test_repeated_note_on_a_new_syllable_stays_two_notes():
    for notes in melodies(in_a_row((60, .48), (60, .48))):
        assert notes == [Note(0, .48, 60), Note(.48, .96, 60)]


def test_versions_are_kept_apart():
    ornament = in_a_row((60, .48), (62, .128), (60, .48))
    assert pitches(ornament, [(0.0, 1.088, 60.0)]) == ([60, 62, 60], [60])


def syllables(seconds):   # one held pitch, sung again after a very short dip
    return np.concatenate([tone(seconds - .03), quiet(.03), tone(seconds)])


def test_new_attack_splits_a_note():
    for notes in melodies([(0.0, 2.0, 57.0)], voice=syllables(1)):
        assert [n.midi for n in notes] == [57, 57]
        assert notes[0].end == notes[1].start == pytest.approx(1, abs=.03)


@pytest.mark.parametrize("note", [(.95, 1.9, 57.0), (.1, 1.05, 57.0)])
def test_attack_at_the_edge_of_a_note_does_not_split_it(note):
    assert pitches([note], voice=syllables(1)) == both(57)


@pytest.mark.parametrize("semitones", [0, .4, 3])
def test_vibrato_and_slides_are_no_attacks(semitones):
    time = np.arange(3 * SR) / SR
    curve = 57 + semitones * np.sin(2 * np.pi * (5.5 if semitones < 1 else .3) * time)
    phase = 2 * np.pi * np.cumsum(440 * 2 ** ((curve - 69) / 12)) / SR
    voice = sum(np.sin(k * phase) / k for k in range(1, 20)) * .1
    assert pitches([(0.0, 3.0, 57.0)], voice=voice) == both(57)


def simple(*args, **kwargs):
    return [(n.start, n.end, n.midi) for n in melodies(*args, **kwargs)[1]]


def spoken(*levels):   # one held tone, (seconds, level) after the other
    level = np.concatenate([np.full(round(seconds * SR), level) for seconds, level in levels])
    return tone(len(level) / SR) * level


def test_short_note_inside_a_syllable_joins_the_long_one():
    assert simple(in_a_row((58, .13), (59, .4)), voice=tone(1)) == [(0, .53, 59)]
    assert simple(in_a_row((59, .4), (57, .13)), voice=tone(1)) == [(0, .53, 59)]


def test_two_short_notes_take_the_pitch_of_the_longer():
    assert simple(in_a_row((58, .1), (59, .13)), voice=tone(1)) == [(0, .23, 59)]


def test_transition_joins_across_the_weaker_break():
    softer = .02, .6     # about 4 dB down
    before = spoken((.39, 1), softer, (1, 1))
    after = spoken((.49, 1), softer, (1, 1))
    row = in_a_row((60, .4), (61, .1), (62, .4))
    assert simple(row, voice=before) == [(0, .4, 60), (.4, .9, 62)]
    assert simple(row, voice=after) == [(0, .5, 60), (.5, .9, 62)]


def test_level_of_the_voice_changes_no_joins():
    voice = spoken((.39, 1), (.02, .6), (.38, 1), (.03, .1), (1, 1))
    row = in_a_row((60, .4), (61, .1), (62, .3), (62, .1), (62, .4))
    joined = simple(row, voice=voice)
    assert 1 < len(joined) < len(row)
    assert simple(row, voice=voice * .05) == joined


def test_transition_between_two_long_notes_does_not_join_them():
    assert len(simple(in_a_row((60, .4), (60, .1), (60, .4)), voice=tone(1))) == 2


def test_fast_syllables_on_one_pitch_stay():
    voice = spoken(*[(.1, 1), (.03, .1)] * 6)
    row = in_a_row(*[(57, .13)] * 6)
    assert [n[2] for n in simple(row, voice=voice)] == [57] * 6


@pytest.mark.parametrize("edge", [.3, .24, .22])   # the attack is at .3
def test_short_syllable_with_an_attack_but_no_dip_stays(edge):
    dull = np.sin(2 * np.pi * 220 * np.arange(round(.3 * SR)) / SR)
    bright = tone(1)
    voice = np.concatenate([dull * bright.std() / dull.std(), bright])
    row = [(0.0, edge, 57.0), (edge, edge + .12, 57.0)]
    assert simple(row, voice=voice) == [(0, edge, 57), (edge, pytest.approx(edge + .12), 57)]


@pytest.mark.parametrize("notes", [
    [(0.0, .1, 60.0), (.1, .5, 63.0)],     # a real step, not a slide into the note
    [(0.0, .1, 60.0), (.16, .5, 60.0)],    # a rest between them
    [(0.0, .16, 60.0), (.16, .5, 60.0)],   # long enough for a syllable
])
def test_not_a_transition(notes):
    assert len(simple(notes, voice=tone(1))) == 2


@pytest.mark.parametrize("slide", [.07, .08, .09])
def test_attack_of_the_next_note_does_not_keep_a_slide_before_it(slide):
    dull = np.sin(2 * np.pi * 220 * np.arange(round((.4 + slide) * SR)) / SR)
    bright = tone(1)
    voice = np.concatenate([dull * bright.std() / dull.std(), bright])
    found = simple(in_a_row((60, .4), (61, slide), (62, .4)), voice=voice)
    assert [(start, midi) for start, _, midi in found] == [(0, 60), (pytest.approx(.4 + slide), 62)]


def test_run_of_short_notes_does_not_become_one_long_note():
    row = in_a_row(*[(60 + i, .1) for i in range(9)])
    found = simple(row, voice=tone(1))
    assert len(found) >= 3
    assert all(end - start < .31 for start, end, _ in found)
    assert found[0][0] == 0 and found[-1][1] == pytest.approx(.9)
    assert all(a[1] == b[0] for a, b in zip(found, found[1:]))   # no time is lost


def test_detailed_melody_joins_only_the_shortest():
    detailed = melodies(in_a_row((59, .1), (60, .4), (61, .07)), voice=tone(1))[0]
    assert detailed == [Note(0, .1, 59), Note(.1, .57, 60)]


def test_pitch_comes_from_the_tracker():
    assert pitches([(0.0, .48, 48.0)], pitch=track([60] * 40)) == both(60)


def test_pitch_ignores_the_slides_at_both_ends():
    curve = np.concatenate([np.linspace(55, 60, 5), np.full(20, 60), np.linspace(60, 65, 5)])
    assert pitches([(0.0, .48, 59.0)], pitch=track(curve)) == both(60)


CONSONANT = [None, 52, 53, 54, 55, 56, 57] + [None] * 57   # a scoop in the first 0.1 s of a note


def test_scoop_before_an_attack_keeps_the_pitch_of_the_whole_note():
    voice = np.concatenate([tone(.1), quiet(.03), tone(1)])
    curve = track([np.nan if m is None else m for m in CONSONANT], sure=.6)
    assert pitches([(0.0, 1.1, 59.0)], pitch=curve, voice=voice) == both(59, 59)


def test_real_quick_pitch_change_at_an_attack_survives():
    voice = np.concatenate([tone(.15), quiet(.03), tone(1)])
    curve = track([55] * 11 + [59] * 60)
    assert pitches([(0.0, 1.1, 59.0)], pitch=curve, voice=voice) == both(55, 59)


def test_scoop_that_slows_down_before_an_attack_is_no_note():
    voice = np.concatenate([tone(.1), quiet(.03), tone(1)])
    curve = track([56.3, 55.8, 55.4, 55.3, 55.6, 56.8, 57.9] + [59] * 60)
    assert pitches([(0.0, 1.1, 59.0)], pitch=curve, voice=voice) == both(59, 59)


def test_a_few_sure_frames_do_not_decide_a_long_note():
    curve = np.full(130, np.nan)
    curve[60:63] = 53
    assert pitches([(0.0, 2.0, 59.0)], pitch=track(curve)) == both(59)


def test_slide_through_a_note_does_not_decide_its_pitch():
    assert pitches([(0.0, .48, 59.0)], pitch=track(np.linspace(50, 60, 30))) == both(59)


def test_model_pitch_is_used_where_the_tracker_is_unsure():
    assert pitches([(0.0, .48, 48.0)], pitch=track([60] * 40, sure=.4)) == both(48)


@pytest.mark.parametrize("offset", [-.45, -.3, 0, .3, .45])
def test_singer_off_a440_keeps_semitone_steps(offset):
    midis = 60, 61, 62, 61, 64
    wobble = .1, -.1, .1, -.1, 0      # takes some past the half semitone
    assert pitches(in_a_row(*((m + offset + w, .48) for m, w in zip(midis, wobble)))) == both(*midis)


def test_both_versions_share_one_tuning():
    detailed = in_a_row((60.3, .48), (62.3, .48), (64.6, .1))
    assert pitches(detailed, detailed[2:]) == ([60, 62, 64], [64])


def test_no_tuning_is_removed_when_pitches_do_not_agree_on_one():
    # Four cancel out, so the last one alone would shift them all by .45.
    spoken = in_a_row((60.1, .48), (63.35, .48), (66.6, .48), (69.85, .48), (72.45, .24))
    assert pitches(spoken) == both(60, 63, 67, 70, 72)


IN_G = (67, .48), (69, .48), (71, .48), (72, .48), (74, .48), (76, .48), (78, .48), (79, .48)   # in tune, so no offset


def held(row):   # a voice that holds each note
    return track(np.concatenate([np.full(round((end - start) / FRAME), midi) for start, end, midi in row]))


def in_g(pitch, curve=None, **kwargs):   # how a pitch among clear notes of G major is written, in both versions
    curve = np.full(30, pitch) if curve is None else np.asarray(curve)
    row = in_a_row(*IN_G, (pitch, len(curve) * FRAME), *IN_G)
    clear = np.repeat([midi for midi, _ in IN_G], 30)
    voice = track(np.concatenate([clear, curve, clear]))
    detailed, simple = pitches(row, pitch=voice, **{"key": "G"} | kwargs)
    assert detailed == simple and len(detailed) == len(row)
    assert detailed[:8] == detailed[9:] == [midi for midi, _ in IN_G]
    return detailed[8]


def under(label):
    return {"chords": [Chord(0, 20, label)]}


@pytest.mark.parametrize("sung, written", [
    (69.6, 69), (70.4, 71), (69.7, 69), (70.3, 71),
    (69.9, 70), (70, 70), (70.15, 70), (72.9, 73),    # clearly outside, so really sung
    (69.4, 69), (71.45, 71), (71.55, 72),             # between two that fit, the nearer
])
def test_pitch_between_two_notes_goes_to_the_one_in_the_key(sung, written):
    assert in_g(sung) == written
    assert in_g(sung, key="Em") == written


@pytest.mark.parametrize("sung", [
    np.linspace(68, 72, 30),                        # a slide through it
    np.r_[np.full(15, 68.6), np.full(15, 70.1)],    # reached late
])
def test_pitch_outside_the_key_that_is_not_held_goes_to_one_inside(sung):
    assert in_g(70, sung) == 71


@pytest.mark.parametrize("midi, semitones", [(70, .4), (70, .6), (71, .4), (71, .6)])   # outside the key and in it
@pytest.mark.parametrize("seconds", [.19, .32, .48, .72])
def test_vibrato_keeps_its_middle_in_and_outside_the_key(midi, seconds, semitones):
    time = np.arange(round(seconds / FRAME)) * FRAME
    for phase in np.arange(8) / 8:
        assert in_g(midi, midi + semitones * np.sin(2 * np.pi * (5.5 * time + phase))) == midi


@pytest.mark.parametrize("frames", [5, 6, 7, 8])
def test_short_note_outside_the_key_stays_if_all_of_it_is_steady(frames):
    assert in_g(70, [70] * frames) == 70


def test_few_sure_pitches_outside_the_key_do_not_decide():
    row = in_a_row(*IN_G, (71, .48), *IN_G)
    voice = held(row)
    voice.pitch_hz[240:246] = track([70] * 6).pitch_hz
    voice.confidence[246:270] = 0
    assert pitches(row, pitch=voice, key="G")[0][8] == 71


def test_climb_out_of_a_note_outside_the_key_reaches_the_one_in_it():
    assert in_g(70, [70] * 16 + [72] * 14) == 72


@pytest.mark.parametrize("label, sung, written", [
    ("B:maj", 74.6, 75), ("B:7", 75.4, 75), ("E:min", 74.6, 74), ("N", 74.6, 74),
    ("E:maj/3", 67.6, 68), ("B:maj", 69.6, 69),
])
def test_notes_of_the_chord_fit_too(label, sung, written):
    assert in_g(sung, **under(label)) == written


def test_the_chord_is_the_one_at_the_middle_of_the_note():
    start = 8 * .48
    chords = [Chord(0, start + .1, "G:maj"), Chord(start + .1, start + .5, "B:maj"), Chord(start + .5, 20, "G:maj")]
    assert in_g(74.6, chords=chords) == 75


@pytest.mark.parametrize("curve, written", [
    ([66.2] * 6 + [65.5, 65, 64.5, 64.2, 64, 63.8] + [*np.linspace(63.6, 60, 13)], 66),   # held, then falls away
    ([62.2] * 7 + [*np.linspace(62.5, 64, 6)] + [64] * 4 + [62.3] * 13, 62),              # a bump inside it
    (np.linspace(64.2, 61.7, 8), 62),                                                       # only slides down to it
])
def test_note_of_the_chord_that_a_voice_leaves_or_falls_to_is_written(curve, written):
    assert in_g(64, curve, **under("D:maj")) == written
    assert in_g(64, curve, **under("E:min")) == 64


@pytest.mark.parametrize("curve", [
    [66] * 6 + [64] * 24,                        # from the note before
    [64] * 30,
    64 + .5 * np.sin(np.arange(30) * .55),       # vibrato
    [*np.linspace(61.2, 62.9, 6), 63.2, 64, 64],  # a scoop up into it
    [60] * 5 + [63.2] * 6 + [62, 61, 60],        # rests above the chord's note, then falls away
    np.linspace(64.6, 61.9, 8),                  # mostly nearer to its own pitch
])
def test_note_outside_the_chord_stays_if_the_voice_did_not_leave_the_chord_for_it(curve):
    assert in_g(64, curve, **under("D:maj")) == 64


def test_chord_does_not_decide_if_the_key_does_not_fit_the_singing():
    slide = np.linspace(64.2, 61.7, 8)
    assert in_g(64, slide, **under("D:maj")) == 62
    assert in_g(64, slide, key="C#", **under("D:maj")) == 63


def test_key_that_does_not_fit_the_singing_changes_nothing():
    row = in_a_row(*IN_G, (69.4, .48), (70.4, .48), *IN_G)
    expected = [67, 69, 71, 72, 74, 76, 78, 79]
    assert pitches(row, pitch=held(row), key="G") == both(*expected, 69, 71, *expected)
    assert pitches(row, pitch=held(row), key="C#") == both(*expected, 69, 70, *expected)


def test_tuning_is_taken_off_before_the_key():
    row = in_a_row(*((midi + .3, seconds) for midi, seconds in (*IN_G, (69.6, .48), *IN_G)))
    assert pitches(row, key="G")[0][8] == 69


VERSE = 67, 71, 69, 66, 64, 67, 69, 71, 72, 71, 67, 62, 74, 71, 69, 67   # four bars of two seconds


def verses(*fourth, chords=(), sung=lambda seconds, midi: np.full(round(seconds / FRAME), midi)):
    """The verse once for each pitch of its fourth note, how that is written, and everything else that is."""
    row = in_a_row(*[(pitch, .5) for last in fourth for pitch in (*VERSE[:3], last, *VERSE[4:])])
    # Whole frames between the edges, or the curve drifts away from the notes.
    curve = np.concatenate([sung((round(end / FRAME) - round(start / FRAME)) * FRAME, midi) for start, end, midi in row])
    found = melodies(row, pitch=track(curve), voice=quiet(8 * len(fourth)), key="G", chords=chords,
                     bars=[2.0 * i for i in range(4 * len(fourth) + 1)])
    for notes in found:
        assert [(n.start, n.end) for n in notes] == [(start, end) for start, end, _ in row]
        assert all(type(n) is Note for n in notes)
        assert [n.midi for i, n in enumerate(notes) if i % 16 != 3] == [m for i, m in enumerate(VERSE * len(fourth)) if i % 16 != 3]
    return [[n.midi for n in notes[3::16]] for notes in found]


def test_repeats_of_a_phrase_agree_on_a_doubtful_note():
    assert verses(66.9, 66.4, 66.8) == [[67, 67, 67]] * 2


def test_third_of_the_chord_is_kept_among_repeats_with_another_chord():
    chords = [Chord(0, 8, "E:min"), Chord(8, 16, "D:maj"), Chord(16, 24, "E:min")]
    assert verses(66.9, 66.4, 66.8, chords=chords) == [[67, 66, 67]] * 2
    assert verses(66.9, 66.4, 66.8, chords=[Chord(0, 24, "D:maj")]) == [[67, 67, 67]] * 2


def test_clear_variation_between_repeats_stays():
    assert verses(66.9, 66.1, 66.8) == [[67, 66, 67]] * 2
    assert verses(66.9, 65.1, 66.8) == [[67, 65, 67]] * 2


def test_repeats_also_settle_a_larger_difference():
    assert verses(66.9, 64.6, 66.8) == [[67, 67, 67]] * 2


def test_note_that_only_slides_takes_the_pitch_of_its_repeats():
    def sung(seconds, midi):
        frames = round(seconds / FRAME)
        return np.linspace(55, 66, frames) if midi == 64.2 else np.full(frames, midi)

    assert verses(66.9, 64.2, 64.2, 64.2, 66.8, sung=sung) == [[67] * 5] * 2


def test_pitch_between_the_ones_sung_is_no_pitch():
    # The tracker drops for a moment, so the median is on the slide between.
    assert in_g(71, [71] * 3 + [67.5] * 11 + [69.4, 69.6, 69.8] + [71] * 13) == 71


def test_vibrato_keeps_the_pitch_it_swings_around():
    curve = 60 + 1.2 * np.sin(2 * np.pi * 5.5 * np.arange(60) * FRAME)
    assert pitches([(0.0, .96, 61.1)], pitch=track(curve)) == both(60)


@pytest.mark.parametrize("model, curve, written", [
    (70, [69] * 16 + [70] + [71] * 13, 71),                      # climbs into the note
    (70, [71] * 4 + [69] * 12 + [71] * 14, 71),                  # dips inside it
    (70, [71] * 12 + [*np.linspace(71, 65, 18)], 71),            # falls away at its end
    (69, [71] * 4 + [*np.linspace(71, 69, 4)] + [69] * 22, 69),  # comes down from the note before
])
def test_note_gets_the_pitch_the_voice_reaches(model, curve, written):
    assert in_g(model, curve) == written


@pytest.mark.parametrize("rise", [np.linspace(71, 73, 12), np.linspace(71, 73, 15), [72.4] * 11])
def test_rise_at_the_end_does_not_change_a_held_note(rise):
    assert in_g(71, [71] * (30 - len(rise)) + [*rise]) == 71


def test_pitch_reached_far_from_the_model_must_be_held():
    assert in_g(69, np.linspace(67, 75, 30)) == 69
    assert in_g(69, [69] * 14 + [71] * 16) == 71


def test_sliding_up_into_notes_does_not_change_the_tuning():
    slides = [midi + rise for midi, _ in IN_G for rise in [0] * 18 + [.3] * 12]
    row = in_a_row(*IN_G, (71.6, .48))
    assert pitches(row, pitch=track(slides + [71.6] * 30))[0][-1] == 72


def test_no_notes():
    assert pitches([]) == both()


def test_no_simple_notes_is_no_singing():
    assert pitches([(0.0, .1, 60.0)], []) == both()


def test_simple_notes_that_are_all_fake_are_no_singing():
    far = [(0.0, .16, 60.0), (.4, .56, 70.0)]   # two unsure leaps that drop each other
    assert pitches([(1.0, 1.5, 60.0)], far) == both()


def test_blips_are_dropped():
    assert pitches(in_a_row((60, .48), (62, .04), (64, .05), (67, .48))) == both(60, 64, 67)


def test_notes_are_plain_ordered_and_do_not_overlap():
    uneven = [(i / 3, (i + 1) / 3, np.float32(60)) for i in np.arange(9)]
    for notes in melodies(uneven):
        assert len(notes) == 9
        assert all(a.end <= b.start for a, b in zip(notes, notes[1:]))
        assert {type(v) for n in notes for v in (n.start, n.end)} == {float}
        assert {type(n.midi) for n in notes} == {int}


@pytest.mark.parametrize("leap, dropped", [
    ((69, .16, .75), True),
    ((53, .16, .75), True),
    ((36, .2, .1), True),
    ((70, .16, .9), False),       # sure, so really sung
    ((70, .24, .75), False),      # long
    ((68, .16, .75), False),      # 7 semitones is a normal leap
])
def test_fake_leaps_are_dropped(leap, dropped):
    midi, seconds, sure = leap
    parts = (60, .48), (62, .48), (midi, seconds), (60, .48), (62, .48)
    curve = np.concatenate([np.full(round(length / FRAME), m) for m, length in parts])
    expected = [60, 62, *([] if dropped else [midi]), 60, 62]
    assert pitches(in_a_row(*parts), pitch=track(curve, np.where(curve == midi, sure, 1))) == both(*expected)


def test_leap_without_neighbours_is_kept():
    assert pitches([(0.0, .48, 60.0), (4.5, 4.66, 69.0), (8.7, 9.2, 60.0)]) == both(60, 69, 60)


def spans(*parts):   # phrases in seconds
    return [(first / SR, last / SR) for first, last in phrases(np.concatenate(parts), SR)]


def test_phrases_split_at_silence_with_a_margin():
    first, second = spans(quiet(1), tone(1), quiet(1), tone(1), quiet(1))
    assert first == pytest.approx((.9, 2.1), abs=.15)
    assert second == pytest.approx((2.9, 4.1), abs=.15)


def test_short_pause_does_not_split_a_phrase():
    assert len(spans(tone(1), quiet(.25), tone(1))) == 1


def test_long_singing_is_cut_where_it_is_quietest_and_heard_from_both_sides():
    first, second = spans(tone(16), tone(.5) * .1, tone(10))   # soft, but no silence
    assert first[0] == 0
    assert (first[1] + second[0]) / 2 == pytest.approx(16.25, abs=.25)
    assert first[1] - second[0] == pytest.approx(2, abs=.01)
    assert second[1] == pytest.approx(26.5, abs=.01)


def test_short_pauses_are_where_long_singing_is_cut():
    found = spans(*[tone(6), quiet(.25)] * 7)
    assert len(found) == 3
    assert all(last - first <= 22 for first, last in found)
    assert all((a[1] + b[0]) / 2 % 6.25 == pytest.approx(6.125, abs=.1) for a, b in zip(found, found[1:]))


def joined(left, right):   # two phrases that both hear 9 to 11 s
    voice = quiet(20)
    notes = [left, right]
    simple = transcribe(voice, SR, track([np.nan]), [(0, 11 * SR), (9 * SR, 20 * SR)], notes, notes, "C", [], [])[1]
    return [(n.start, n.end) for n in simple]


@pytest.mark.parametrize("left, right, expected", [
    # A note across the cut, heard whole from both sides.
    ([(8.0, 9.5), (9.5, 10.4), (10.4, 11.0)], [(9.0, 9.5), (9.52, 10.41), (10.41, 12.0)],
     [(8, 9.5), (9.5, 10.4), (10.41, 12)]),
    # An edge right at the cut, a little to the other side in each.
    ([(9.0, 9.99), (9.99, 10.5)], [(9.0, 10.01), (10.01, 10.5), (10.5, 12.0)], [(9, 9.99), (9.99, 10.5), (10.5, 12)]),
    ([(9.0, 10.01), (10.01, 10.5)], [(9.0, 9.99), (9.99, 10.5), (10.5, 12.0)], [(9, 10.01), (10.01, 10.5), (10.5, 12)]),
    # Longer than what both sides hear.
    ([(7.0, 11.0)], [(9.0, 13.0), (13.0, 14.0)], [(7, 13), (13, 14)]),
    # Only one side hears an edge.
    ([(9.0, 9.8), (9.8, 10.3)], [(9.0, 9.8), (9.8, 12.0)], [(9, 9.8), (9.8, 10.3), (10.3, 12)]),
    # Nothing sung at the cut.
    ([(8.0, 9.5)], [(9.0, 9.5), (10.5, 12.0)], [(8, 9.5), (10.5, 12)]),
    ([], [(9.5, 12.0)], [(9.5, 12)]),
    ([(8.0, 10.5)], [], [(8, 10.5)]),
])
def test_notes_at_a_cut_are_kept_once_and_whole(left, right, expected):
    assert joined([(*n, 60.0) for n in left], [(*n, 60.0) for n in right]) == expected


def test_phrases_stay_inside_the_audio():
    voice = tone(1)
    assert phrases(voice, SR) == [(0, len(voice))]


def test_faint_leakage_between_phrases_is_not_a_phrase():
    leak = tone(1) * .005
    (first, last), = spans(leak, tone(1), leak)
    assert (first, last) == pytest.approx((.9, 2.1), abs=.15)


def test_faint_leakage_is_not_singing():
    noise = np.random.default_rng(0).normal(0, .1, (2, 44100))
    assert has_singing(noise, noise)
    assert not has_singing(noise * .003, noise)
    assert not has_singing(noise * 0, noise * 0)


def test_one_sung_second_in_a_long_song_is_singing():
    noise = np.random.default_rng(0).normal(0, .1, (2, 60 * 44100))
    vocals = np.zeros_like(noise)
    vocals[:, -44100:] = noise[:, -44100:] * .02
    assert has_singing(vocals, noise)


def test_midi_round_trip(tmp_path):
    write_midi({"": [Note(.5, 1, 60)]}, 92, tmp_path / "m.mid")
    note = pretty_midi.PrettyMIDI(str(tmp_path / "m.mid")).instruments[0].notes[0]
    assert (note.pitch, note.start) == (60, pytest.approx(.5, abs=.01))


def test_midi_tempo_defaults_to_120(tmp_path):
    write_midi({"": [Note(.5, 1, 60)]}, None, tmp_path / "m.mid")
    assert pretty_midi.PrettyMIDI(str(tmp_path / "m.mid")).get_tempo_changes()[1][0] == 120


def test_midi_has_a_named_track_for_each_hand(tmp_path):
    write_midi({"Right hand": [Note(0, 1, 72), Note(0, 1, 76)], "Left hand": [Note(0, 2, 48)]}, 92, tmp_path / "m.mid")
    tracks = pretty_midi.PrettyMIDI(str(tmp_path / "m.mid")).instruments
    assert [(t.name, [n.pitch for n in t.notes]) for t in tracks] == [("Right hand", [72, 76]), ("Left hand", [48])]


def test_onnxruntime_does_not_send_usage_data():
    code = ("import os, sys, chordout.models as m; assert 'onnxruntime' not in sys.modules; "
            "print(os.environ['ORT_DISABLE_TELEMETRY'])")
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    assert subprocess.check_output([sys.executable, "-c", code], env=env, text=True) == "1\n"


def test_installed_onnxruntime_still_knows_the_telemetry_setting():
    binary, = (Path(find_spec("onnxruntime").origin).parent / "capi").glob("onnxruntime_pybind11_state*.so")
    assert b"ORT_DISABLE_TELEMETRY" in binary.read_bytes()
