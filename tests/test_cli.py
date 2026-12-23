import json

import numpy as np
import pytest
import soundfile

from chordout import cli, models
from chordout.cli import main
from chordout.song import Chord, Song


def small_song(title):
    return Song(title, "C", False, 120.0, [0.0, 0.5, 1.0, 1.5], [0.0],
                [Chord(0.0, 2.0, "C:maj")], [])


@pytest.fixture
def mp3(tmp_path, monkeypatch):
    path = tmp_path / "เพลง v1.2.mp3"
    path.touch()
    monkeypatch.setattr(cli, "analyse", lambda p: small_song(p.stem))
    return path


def wav(path, seconds=2.0, level=0.5):
    t = np.arange(int(22050 * seconds)) / 22050
    soundfile.write(path, level * np.sin(2 * np.pi * 440 * t), 22050)
    return path


def test_writes_folder_named_after_song(mp3):
    assert main([str(mp3)]) == 0
    folder = mp3.parent / "เพลง v1.2"
    assert "Chords |" in (folder / "chords.txt").read_text(encoding="utf-8")
    text = (folder / "song.json").read_text(encoding="utf-8")
    assert "เพลง" in text
    assert json.loads(text)["chords"][0]["start"] == 0


def test_relative_path(mp3, monkeypatch):
    monkeypatch.chdir(mp3.parent)
    assert main([mp3.name]) == 0
    assert (mp3.parent / "เพลง v1.2" / "chords.txt").is_file()


def test_existing_folder_is_untouched(mp3, capsys):
    folder = mp3.parent / "เพลง v1.2"
    folder.mkdir()
    (folder / "chords.txt").write_text("my edits")
    assert main([str(mp3)]) == 1
    assert (folder / "chords.txt").read_text() == "my edits"
    assert "already exists" in capsys.readouterr().err


def test_missing_file(tmp_path, capsys):
    assert main([str(tmp_path / "no.mp3")]) == 1
    assert "not found" in capsys.readouterr().err


def test_not_audio(tmp_path, capfd):           # uses the real analyse; capfd sees the C decoders
    bad = tmp_path / "bad.mp3"
    bad.write_text("hello")
    assert main([str(bad)]) == 1
    err = capfd.readouterr().err
    assert "can't read" in err
    assert len(err.splitlines()) == 1
    assert list(tmp_path.iterdir()) == [bad]


@pytest.mark.parametrize("seconds, level", [(2.0, 0.0), (2.0, 1e-4), (0.0, 0.0)])
def test_silent_audio_is_refused_quietly(tmp_path, capsys, recwarn, seconds, level):
    quiet = wav(tmp_path / "quiet.wav", seconds, level)
    assert main([str(quiet)]) == 1
    err = capsys.readouterr().err
    assert "silent" in err
    assert len(err.splitlines()) == 1
    assert not recwarn.list
    assert list(tmp_path.iterdir()) == [quiet]


def test_models_finding_nothing_still_writes(tmp_path, monkeypatch):
    tone = wav(tmp_path / "tone.wav")
    monkeypatch.setattr(models, "recognise_chords", lambda path: [])
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([], []))
    assert main([str(tone)]) == 0
    assert "No bars found" in (tmp_path / "tone" / "chords.txt").read_text(encoding="utf-8")
    song = json.loads((tmp_path / "tone" / "song.json").read_text(encoding="utf-8"))
    assert song["tempo"] is None
    assert song["chords"] == song["beats"] == []


def test_analyse_gives_models_mono_audio_and_takes_tempo_from_beats(tmp_path, monkeypatch):
    stereo = tmp_path / "stereo.wav"
    soundfile.write(stereo, np.full((22050, 2), 0.1), 22050)

    def beats(audio, sr):
        assert audio.shape == (22050,) and sr == 22050
        return [0.0, 0.5, 1.0, 1.6], [0.0]

    monkeypatch.setattr(models, "recognise_chords", lambda path: [])
    monkeypatch.setattr(models, "find_beats", beats)
    assert cli.analyse(stereo).tempo == pytest.approx(120)


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
def test_interrupted_save_leaves_nothing(mp3, monkeypatch, error):
    def fail(song):
        raise error
    monkeypatch.setattr(cli, "render_sheet", fail)
    with pytest.raises(error):
        main([str(mp3)])
    assert list(mp3.parent.iterdir()) == [mp3]
