import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import pretty_midi
import pytest
from swift_f0 import PitchResult

from chordout.melody import has_singing, transcribe, write_midi
from chordout.song import Note

FRAME = 0.016   # swift-f0's frame spacing


def track(midi, sure=1.0, db=-20.0):   # a pitch curve, NaN where unvoiced
    midi = np.asarray(midi, dtype=float)
    unvoiced = np.isnan(midi)
    return PitchResult(np.arange(len(midi)) * FRAME, np.where(unvoiced, 100, 440 * 2 ** ((midi - 69) / 12)),
                       np.where(unvoiced, 0, sure), np.where(unvoiced, -80, db))


def sung(*parts):   # (midi pitch or None, seconds, confidence, dB), the last two optional
    rows = [(np.nan if midi is None else midi, *(rest or (1.0, -20.0)))
            for midi, seconds, *rest in parts for _ in range(round(seconds / FRAME))]
    return track(*np.array(rows).T)


def pitches(pitch):   # of the detailed and the simple melody
    return tuple([n.midi for n in notes] for notes in transcribe(pitch))


def both(*midis):
    return [*midis], [*midis]


def test_pitch_change_splits():
    for notes in transcribe(sung((60, .48), (64, .48))):
        assert [n.midi for n in notes] == [60, 64]
        assert notes[1].start == pytest.approx(.48, abs=.001)


def test_silence_splits_same_pitch():
    assert pitches(sung((60, .5), (None, .2), (60, .5))) == both(60, 60)


TWO_SECONDS = np.arange(125) * FRAME


@pytest.mark.parametrize("centre, depth", [(69, .4), (69.5, .2), (69.5, .4), (69.4, .4)])
def test_vibrato_is_one_note(centre, depth):
    for notes in transcribe(track(centre + depth * np.sin(2 * np.pi * 5.5 * TWO_SECONDS))):
        assert len(notes) == 1
        assert notes[0].midi in (69, 70)
        assert notes[0].end - notes[0].start > 1.8


def test_off_centre_jitter_is_one_note():
    jitter = .1 * np.random.default_rng(0).standard_normal(len(TWO_SECONDS))
    assert [len(notes) for notes in transcribe(track(69.5 + jitter))] == [1, 1]


@pytest.mark.parametrize("offset", [-.45, -.3, 0, .3, .45])
def test_singer_off_a440_keeps_semitone_steps(offset):
    midis = 60, 61, 62, 61, 64
    wobble = .1, -.1, .1, -.1, 0      # takes some past the half semitone
    assert pitches(sung(*((midi + offset + w, .48) for midi, w in zip(midis, wobble)))) == both(*midis)


def test_no_tuning_is_removed_when_pitches_do_not_agree_on_one():
    # Four cancel out, so the last one alone would shift them all by .45.
    spoken = sung((60.1, .48), (63.35, .48), (66.6, .48), (69.85, .48), (72.45, .24))
    assert pitches(spoken) == both(60, 63, 67, 70, 72)


def test_scoop_is_named_by_the_pitch_it_settles_on():
    steady = np.repeat([60., 64., 67.], 50)   # sets the tuning to A440
    scoop = np.concatenate([np.linspace(68.9, 69.7, 10), np.full(40, 69.7)])
    assert pitches(track(np.concatenate([steady, scoop]))) == both(60, 64, 67, 70)


def test_silence_has_no_notes():
    assert pitches(sung((None, 1))) == both()


WEAK = .08, .7, -20.0       # enough for a detailed note, too little for a simple one
UNSURE = .16, .75, -20.0    # enough for both


@pytest.mark.parametrize("parts", [
    [(60, *WEAK)],
    [(60, *UNSURE), (None, .2), (70, *UNSURE), (None, .2), (62, *WEAK)],   # two leaps that drop each other
])
def test_no_simple_notes_is_no_singing(parts):
    assert pitches(sung(*parts)) == both()


def test_faint_leakage_between_phrases_is_not_a_note():
    leak = (64, .5, 1.0, -65.0)
    assert pitches(sung(leak, (69, 1), leak)) == both(69)


def test_notes_are_plain_ordered_and_do_not_overlap():
    for first, second in transcribe(sung((60, .48), (62, .48))):
        assert first.start == 0
        assert first.end <= second.start
        assert second.end == pytest.approx(.96)
        assert [type(v) for v in (first.start, first.end, first.midi)] == [float, float, int]


@pytest.mark.parametrize("leap, dropped", [
    ((69, .16, .75), True),
    ((53, .16, .75), True),
    ((70, .16, .9), False),       # sure, so really sung
    ((70, .24, .75), False),      # long
    ((68, .16, .75), False),      # 7 semitones is a normal leap
])
def test_fake_leaps_are_dropped(leap, dropped):
    around = (60, .48), (62, .48)
    expected = [60, 62, *([] if dropped else [leap[0]]), 60, 62]
    assert pitches(sung(*around, (*leap, -20.0), *around)) == both(*expected)


def test_leap_without_neighbours_is_kept():
    alone = (70, .16, .75, -20.0)
    assert pitches(sung((60, .48), (None, 4), alone, (None, 4), (60, .48))) == both(60, 70, 60)


def test_simple_melody_leaves_out_ornaments():
    assert pitches(sung((60, .48), (61, .128), (60, .48))) == ([60, 61, 60], [60])


@pytest.mark.parametrize("midis", [(60, 62, 64, 65, 67, 69, 71, 72), range(60, 72)])
def test_simple_melody_keeps_fast_runs(midis):
    assert pitches(sung(*((midi, .144) for midi in midis))) == both(*midis)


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


def test_swift_f0_does_not_send_usage_data():
    code = ("import os, sys, chordout.models as m; assert 'onnxruntime' not in sys.modules; "
            "print(os.environ['ORT_DISABLE_TELEMETRY'])")
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    assert subprocess.check_output([sys.executable, "-c", code], env=env, text=True) == "1\n"


def test_installed_onnxruntime_still_knows_the_telemetry_setting():
    binary, = (Path(find_spec("onnxruntime").origin).parent / "capi").glob("onnxruntime_pybind11_state*.so")
    assert b"ORT_DISABLE_TELEMETRY" in binary.read_bytes()
