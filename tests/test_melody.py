import copy

import librosa
import numpy as np
import pretty_midi
import pytest

from chordout.melody import frames_to_notes, has_singing, simplify, transcribe, write_midi
from chordout.song import Note

STEP = 0.01
HOP = 512 / 22050  # pyin's frame spacing, coarser than STEP


def notes_from(*parts):   # (midi pitch or None, seconds)
    midi = np.concatenate([np.full(round(s / STEP), np.nan if p is None else p) for p, s in parts])
    return frames_to_notes(librosa.midi_to_hz(midi), np.arange(len(midi)) * STEP)


def test_pitch_change_splits():
    notes = notes_from((60, .5), (64, .5))
    assert [n.midi for n in notes] == [60, 64]
    assert notes[1].start == pytest.approx(.5, abs=.03)


def test_silence_splits_same_pitch():
    assert [n.midi for n in notes_from((60, .5), (None, .2), (60, .5))] == [60, 60]


def test_vibrato_is_one_note():
    t = np.arange(0, 1, STEP)
    f0 = librosa.midi_to_hz(69 + .4 * np.sin(2 * np.pi * 5.5 * t))
    assert [n.midi for n in frames_to_notes(f0, t)] == [69]


def sung(midi):   # a pitch curve at pyin's frame spacing
    return frames_to_notes(librosa.midi_to_hz(midi), np.arange(len(midi)) * HOP)


TWO_SECONDS = np.arange(86) * HOP


@pytest.mark.parametrize("centre, depth", [(69.5, .2), (69.5, .4), (69.4, .4)])
def test_off_centre_vibrato_is_one_note(centre, depth):
    notes = sung(centre + depth * np.sin(2 * np.pi * 5.5 * TWO_SECONDS))
    assert len(notes) == 1
    assert notes[0].midi in (69, 70)
    assert notes[0].end - notes[0].start > 1.8


def test_off_centre_jitter_is_one_note():
    notes = sung(69.5 + .1 * np.random.default_rng(0).standard_normal(len(TWO_SECONDS)))
    assert len(notes) == 1
    assert notes[0].end - notes[0].start > 1.8


def test_semitone_step_splits():
    notes = sung(np.repeat([60., 61.], 30))
    assert [n.midi for n in notes] == [60, 61]
    assert notes[1].start == pytest.approx(30 * HOP, abs=.03)


@pytest.mark.parametrize("offset", [-.45, -.3, 0, .3, .45])
def test_singer_off_a440_keeps_semitone_steps(offset):
    notes = sung(np.repeat([60., 61., 62., 61., 64.], 20) + offset)
    assert [n.midi for n in notes] == [60, 61, 62, 61, 64]


def test_scoop_is_named_by_the_pitch_it_settles_on():
    steady = np.repeat([60., 64., 67.], 40)   # sets the tuning to A440
    scoop = np.concatenate([np.linspace(68.9, 69.7, 10), np.full(30, 69.7)])
    assert [n.midi for n in sung(np.concatenate([steady, scoop]))] == [60, 64, 67, 70]


def test_blip_is_dropped():
    assert notes_from((None, .3), (72, .04), (None, .3)) == []


def test_silence_has_no_notes():
    assert notes_from((None, 1)) == []


def test_run_shorter_than_filter_is_kept():
    assert [n.midi for n in notes_from((None, .2), (60, .12), (None, .2))] == [60]


def test_fast_glide_leaves_no_trail():
    midi = np.concatenate([np.full(20, 60), np.linspace(60, 67, 12), np.full(20, 67)])
    notes = frames_to_notes(librosa.midi_to_hz(midi), np.arange(len(midi)) * HOP)
    assert [n.midi for n in notes] == [60, 67]


def test_notes_touching_both_ends_are_plain_and_ordered():
    f0 = librosa.midi_to_hz(np.repeat([60., 62.], 20))
    first, second = frames_to_notes(f0, np.arange(40) * HOP)
    assert first.start == 0
    assert first.end <= second.start
    assert second.end == pytest.approx(40 * HOP)
    assert [type(v) for v in (first.start, first.end, first.midi)] == [float, float, int]


def test_real_tone():
    tone = .5 * np.sin(2 * np.pi * 440 * np.arange(22050) / 22050)
    assert [n.midi for n in transcribe(tone, 22050)] == [69]


def test_faint_leakage_between_phrases_is_not_a_note():
    tone = .5 * np.sin(2 * np.pi * 440 * np.arange(22050) / 22050)
    leak = .0005 * np.sin(2 * np.pi * 330 * np.arange(22050) / 22050)
    assert [n.midi for n in transcribe(np.concatenate([leak, tone, leak]), 22050)] == [69]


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
    write_midi([Note(.5, 1, 60)], 92, tmp_path / "m.mid")
    note = pretty_midi.PrettyMIDI(str(tmp_path / "m.mid")).instruments[0].notes[0]
    assert (note.pitch, note.start) == (60, pytest.approx(.5, abs=.01))


def test_midi_tempo_defaults_to_120(tmp_path):
    write_midi([Note(.5, 1, 60)], None, tmp_path / "m.mid")
    assert pretty_midi.PrettyMIDI(str(tmp_path / "m.mid")).get_tempo_changes()[1][0] == 120


def line(*parts):   # (start, end, midi)
    return [Note(*part) for part in parts]


@pytest.mark.parametrize("sung, simple", [
    # a scoop into a note
    ([(0, .1, 59), (.1, .6, 60)], [(0, .6, 60)]),
    # a flick at the end of a phrase goes into the note before it
    ([(0, .5, 60), (.5, .6, 62), (2, 2.5, 67)], [(0, .6, 60), (2, 2.5, 67)]),
    # one slide in two steps
    ([(0, .1, 58), (.1, .17, 59), (.17, 1, 60)], [(0, 1, 60)]),
    # the two halves of a note around a wobble are joined
    ([(0, .5, 60), (.5, .6, 61), (.6, 1, 60)], [(0, 1, 60)]),
])
def test_simplify_folds_slides_and_ornaments(sung, simple):
    assert simplify(line(*sung)) == line(*simple)


@pytest.mark.parametrize("sung", [
    [(0, .5, 59), (.5, 1, 60)],                                   # a slow note
    [(0, .5, 60), (.5, .6, 65)],                                  # short, but 5 semitones away
    [(0, .5, 60), (1, 1.1, 62), (2, 2.5, 60)],                    # short, but nothing near in time
    [(0, .5, 60), (.5, 1, 60), (1.05, 1.5, 60)],                  # really sung again
    [(0, .5, 60), (.6, 1.1, 72), (1.2, 1.7, 60)],                 # a long leap
    [(0, .5, 60), (10, 10.2, 72), (20, 20.5, 60)],                # a short leap with no neighbours
    [(0, 1, 60)],
    [],
])
def test_simplify_keeps(sung):
    assert simplify(line(*sung)) == line(*sung)


def test_simplify_drops_a_stray_leap():
    sung = line((0, .5, 60), (.5, 1, 62), (1, 1.2, 74), (1.2, 1.7, 62), (1.7, 2, 64))
    assert simplify(sung) == [*sung[:2], *sung[3:]]


def test_simplify_does_not_join_repeats_away_from_a_fold():
    sung = line((0, .5, 60), (.5, 1, 60), (1, 1.1, 61), (1.1, 1.5, 62))
    assert simplify(sung) == line((0, .5, 60), (.5, 1, 60), (1, 1.5, 62))


def test_simplify_leaves_its_input_alone():
    sung = line((0, .1, 59), (.1, .6, 60), (.6, .7, 61), (.7, 1, 60))
    before = copy.deepcopy(sung)
    simplify(sung)
    assert sung == before


@pytest.mark.parametrize("sung", [
    [(0, .15, 60), (.19, .34, 60)],                                       # a note sung twice, quickly
    [(0, .1, 60), (.1, .6, 60)],                                          # a short syllable, then a long one
    [(i * .15, i * .15 + .15, m) for i, m in enumerate([60, 62, 64, 65, 67, 69, 71, 72])],   # a fast scale
    [(i * .15, i * .15 + .15, 60 + i) for i in range(12)],                # a fast chromatic run
])
def test_simplify_keeps_repeats_and_fast_passages(sung):
    assert simplify(line(*sung)) == line(*sung)


def test_simplify_folds_a_slide_into_a_held_note():
    assert simplify(line((0, .1, 58), (.1, .2, 59), (.2, 1, 60))) == line((0, 1, 60))
