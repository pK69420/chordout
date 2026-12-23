import base64
import errno
import io
import json
import shutil
import subprocess
import webbrowser
from pathlib import Path

import numpy as np
import pretty_midi
import pytest
import soundfile
from swift_f0 import PitchResult

from chordout import cli, models
from chordout.cli import main
from chordout.lily import steps
from chordout.sheet import render_sheet, snap_chords
from chordout.song import Chord, Note, Song


def small_song(title, notes, simple=None):
    return Song(title, "C", False, 120.0, [0.0, 0.5, 1.0, 1.5], [0.0],
                [Chord(0.0, 2.0, "C:maj")], notes, notes if simple is None else simple)


def stems(seed=0):   # vocals and instrumental, one second of stereo noise each
    return np.random.default_rng(seed).normal(0, .1, (2, 2, 44100)).astype("float32")


@pytest.fixture(autouse=True)
def opened(monkeypatch):        # what the browser was asked to open; never a real browser
    urls = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: urls.append(url) or True)
    return urls


@pytest.fixture(autouse=True)
def lilypond(monkeypatch):      # present, but never run
    monkeypatch.setattr(cli.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(cli, "engrave", fake_engrave)


def fake_engrave(ly, folder, name="sheet"):
    (folder / f"{name}.ly").write_text(ly, encoding="utf-8")
    (folder / f"{name}.pdf").write_bytes(b"%PDF")
    return ["<svg/>"]


# A scoop up to middle C: two notes in the detailed melody, one in the simple one.
SCOOP = ([Note(0.0, 0.125, 59, (0.01, 0.1)), Note(0.125, 0.5, 60, (0.1, 0.48))],
         [Note(0.0, 0.5, 60, (0.01, 0.48))])


@pytest.fixture
def mp3_with_scoop(mp3, monkeypatch):
    monkeypatch.setattr(cli, "analyse", lambda p: (small_song(p.stem, *SCOOP), *stems(), 44100))
    return mp3


@pytest.fixture
def mp3(tmp_path, monkeypatch):
    path = tmp_path / "เพลง v1.2.mp3"
    path.touch()
    song = small_song(path.stem, [Note(0.0, 0.5, 60)])
    monkeypatch.setattr(cli, "analyse", lambda p: (song, *stems(), 44100))
    return path


@pytest.fixture
def mp3_without_notes(mp3, monkeypatch):
    monkeypatch.setattr(cli, "analyse", lambda p: (small_song(p.stem, []), *stems(), 44100))
    return mp3


@pytest.fixture
def mp3_without_bars(mp3, monkeypatch):
    song = small_song(mp3.stem, [])
    song.downbeats = []
    monkeypatch.setattr(cli, "analyse", lambda p: (song, *stems(), 44100))
    return mp3


@pytest.fixture
def no_models(monkeypatch):
    monkeypatch.setattr(models, "recognise_chords", lambda path: [])
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([], []))
    monkeypatch.setattr(models, "separate", lambda path: (*stems() * [[[0]], [[1]]], 44100))
    monkeypatch.setattr(models, "track_pitch", lambda audio, sr: pytest.fail("nobody sings"))
    monkeypatch.setattr(models, "split_notes", lambda *args: pytest.fail("nobody sings"))
    monkeypatch.setattr(models, "transcribe_piano", lambda audio, sr: [])


def page_data(mp3):
    page = (mp3.parent / "เพลง v1.2" / "player.html").read_text(encoding="utf-8")
    return json.loads(page.partition('id="data">')[2].partition("</script>")[0])


def wav(path, seconds=6.0, level=0.5):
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


def test_all_files_written(mp3):
    main([str(mp3)])
    assert {p.name for p in (mp3.parent / "เพลง v1.2").iterdir()} == {
        "chords.txt", "song.json", "melody.mid", "melody-detailed.mid",
        "sheet.ly", "sheet.pdf", "sheet-detailed.ly", "sheet-detailed.pdf",
        "vocals.wav", "instrumental.wav", "player.html"}


def test_opens_the_finished_player(mp3, monkeypatch):
    monkeypatch.chdir(mp3.parent)
    player = mp3.parent / "เพลง v1.2" / "player.html"
    urls = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: urls.append((url, player.is_file())) or True)
    assert main([mp3.name]) == 0
    assert urls == [(player.resolve().as_uri(), True)]


@pytest.mark.parametrize("error", [None, webbrowser.Error, OSError])
def test_browser_that_does_not_open_is_not_a_failure(mp3, monkeypatch, capsys, error):
    def fail(url):
        if error:
            raise error
        return False
    monkeypatch.setattr(cli.webbrowser, "open", fail)
    assert main([str(mp3)]) == 0
    assert str(mp3.parent / "เพลง v1.2" / "player.html") in capsys.readouterr().out


def test_player_has_both_versions_and_their_sheets(mp3_with_scoop, monkeypatch):
    def draw(ly, folder, name="sheet"):
        fake_engrave(ly, folder, name)
        return [f"<svg>{name}</svg>"]
    monkeypatch.setattr(cli, "engrave", draw)
    main([str(mp3_with_scoop)])
    data = page_data(mp3_with_scoop)
    assert [e["midi"] for e in data["simple"]["events"] if e["part"] == "melody"] == [60]
    assert [e["midi"] for e in data["detailed"]["events"] if e["part"] == "melody"] == [59, 60]
    folder = mp3_with_scoop.parent / "เพลง v1.2"
    for version, name in (("simple", "sheet"), ("detailed", "sheet-detailed")):
        assert base64.b64decode(data["sheets"][version]["svgs"][0]) == f"<svg>{name}</svg>".encode()
        assert base64.b64decode(data["sheets"][version]["pdf"]) == (folder / f"{name}.pdf").read_bytes()


def test_player_has_the_recording_in_time(mp3, monkeypatch):
    clicks = np.zeros((2, 2, 44100), "float32")
    clicks[0, :, 10000] = clicks[1, :, 30000] = .9
    song = small_song(mp3.stem, [Note(0.0, 0.5, 60)])
    monkeypatch.setattr(cli, "analyse", lambda p: (song, *clicks, 44100))
    main([str(mp3)])
    data = page_data(mp3)
    assert data["length"] == 1
    for name, click in (("vocals", 10000), ("instrumental", 30000)):
        audio, sr = soundfile.read(io.BytesIO(base64.b64decode(data["audio"][name])))
        assert sr == 44100 and audio.shape == (44100, 2)
        assert abs(int(np.abs(audio[:, 0]).argmax()) - click) < 44      # 1 ms


def test_simple_and_detailed_melody_in_their_files(mp3_with_scoop):
    main([str(mp3_with_scoop)])
    folder = mp3_with_scoop.parent / "เพลง v1.2"
    data = json.loads((folder / "song.json").read_text(encoding="utf-8"))
    assert [n["midi"] for n in data["notes"]] == [59, 60]
    assert data["simple_notes"] == [{"start": 0.0, "end": 0.5, "midi": 60, "heard": [0.01, 0.48]}]
    assert "simple" not in data
    voice = (folder / "chords.txt").read_text(encoding="utf-8").partition("Voice")[2]
    assert "C4" in voice and "B3" not in voice
    for name, pitches in (("melody", [60]), ("melody-detailed", [59, 60])):
        midi = pretty_midi.PrettyMIDI(str(folder / f"{name}.mid"))
        assert [n.pitch for n in midi.instruments[0].notes] == pitches
    assert "b16" not in (folder / "sheet.ly").read_text(encoding="utf-8")
    assert "b16" in (folder / "sheet-detailed.ly").read_text(encoding="utf-8")


def test_separated_audio_is_stereo_and_not_swapped(mp3):
    main([str(mp3)])
    for name, expected in zip(("vocals", "instrumental"), stems()):
        audio, sr = soundfile.read(mp3.parent / "เพลง v1.2" / f"{name}.wav")
        assert sr == 44100
        assert audio == pytest.approx(expected.T, abs=1e-4)


def test_no_singing_skips_midi_and_says_so(mp3_without_notes, capsys):
    main([str(mp3_without_notes)])
    assert {p.name for p in (mp3_without_notes.parent / "เพลง v1.2").iterdir()} == {
        "chords.txt", "song.json", "sheet.ly", "sheet.pdf", "vocals.wav", "instrumental.wav",
        "player.html"}
    data = page_data(mp3_without_notes)
    assert data["detailed"] is None
    assert list(data["audio"]) == ["instrumental"]
    assert "only chords" in capsys.readouterr().out


def test_relative_path(mp3, monkeypatch):
    monkeypatch.chdir(mp3.parent)
    assert main([mp3.name]) == 0
    assert (mp3.parent / "เพลง v1.2" / "chords.txt").is_file()


def test_existing_folder_is_untouched(mp3, capsys, opened):
    folder = mp3.parent / "เพลง v1.2"
    folder.mkdir()
    (folder / "chords.txt").write_text("my edits")
    assert main([str(mp3)]) == 1
    assert (folder / "chords.txt").read_text() == "my edits"
    assert not opened
    assert "already exists" in capsys.readouterr().err


def test_missing_file(tmp_path, capsys):
    assert main([str(tmp_path / "no.mp3")]) == 1
    assert "not found" in capsys.readouterr().err


def test_no_extension(tmp_path, capsys):
    path = tmp_path / "song"
    path.write_text("audio")
    assert main([str(path)]) == 1
    err = capsys.readouterr().err
    assert "extension" in err
    assert "already exists" not in err


@pytest.mark.parametrize("name", ["song.mp3", "song.wav", "song.flac", "song.ogg"])
def test_formats_in_the_help_can_be_read(tmp_path, no_models, capsys, name):
    audio, sr = soundfile.read(wav(tmp_path / "tone.wav"))
    soundfile.write(tmp_path / name, audio, sr)
    assert main([str(tmp_path / name)]) == 0
    with pytest.raises(SystemExit):
        main(["--help"])
    assert Path(name).suffix[1:].upper() in capsys.readouterr().out


@pytest.mark.skipif(not shutil.which("afconvert"), reason="afconvert is not installed")
def test_m4a_must_be_converted_first(tmp_path, no_models, capsys):
    song = tmp_path / "song.m4a"
    subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", wav(tmp_path / "tone.wav"), song], check=True)
    assert main([str(song)]) == 1
    err = capsys.readouterr().err
    assert "MP3, WAV, FLAC or OGG" in err and "M4A" in err and "convert" in err
    assert len(err.splitlines()) == 1


def test_not_audio(tmp_path, capfd):           # uses the real analyse; capfd sees the C decoders
    bad = tmp_path / "bad.mp3"
    bad.write_text("hello")
    assert main([str(bad)]) == 1
    err = capfd.readouterr().err
    assert "can't read" in err
    assert len(err.splitlines()) == 1
    assert list(tmp_path.iterdir()) == [bad]


@pytest.mark.parametrize("seconds, level", [(6.0, 0.0), (6.0, 1e-4), (0.0, 0.0)])
def test_silent_audio_is_refused_quietly(tmp_path, capsys, recwarn, seconds, level):
    quiet = wav(tmp_path / "quiet.wav", seconds, level)
    assert main([str(quiet)]) == 1
    err = capsys.readouterr().err
    assert "silent" in err
    assert len(err.splitlines()) == 1
    assert not recwarn.list
    assert list(tmp_path.iterdir()) == [quiet]


@pytest.mark.parametrize("seconds", [.001, .9])
def test_a_scrap_of_audio_is_refused(tmp_path, capsys, seconds):     # some models fail on it
    scrap = wav(tmp_path / "scrap.wav", seconds)
    assert main([str(scrap)]) == 1
    err = capsys.readouterr().err
    assert "shorter than a second" in err and len(err.splitlines()) == 1
    assert list(tmp_path.iterdir()) == [scrap]


@pytest.mark.parametrize("over", [0, 1])
def test_long_recordings_are_refused_before_any_slow_step(tmp_path, no_models, monkeypatch, capsys, over):
    song = tmp_path / "concert.wav"
    soundfile.write(song, np.full((cli.LONGEST + over) * 100, .5), 100)
    if over:
        monkeypatch.setattr(models, "separate", lambda path: pytest.fail("should not run"))
    assert main([str(song)]) == over
    err = capsys.readouterr().err
    if over:
        assert f"longer than {cli.LONGEST // 60} minutes" in err and "cut it" in err
        assert len(err.splitlines()) == 1
        assert list(tmp_path.iterdir()) == [song]


def test_models_finding_nothing_still_writes(tmp_path, no_models):
    tone = wav(tmp_path / "tone.wav")
    assert main([str(tone)]) == 0
    assert "No bars found" in (tmp_path / "tone" / "chords.txt").read_text(encoding="utf-8")
    song = json.loads((tmp_path / "tone" / "song.json").read_text(encoding="utf-8"))
    assert song["tempo"] is None
    assert song["chords"] == song["beats"] == song["notes"] == song["simple_notes"] == []


def test_analyse_gives_models_mono_audio_and_takes_tempo_from_beats(tmp_path, no_models, monkeypatch):
    tone, sr = soundfile.read(wav(tmp_path / "tone.wav"))
    stereo = tmp_path / "stereo.wav"
    soundfile.write(stereo, np.stack([tone, tone], axis=1), sr)

    def beats(audio, sr):
        assert audio.shape == tone.shape and sr == 22050
        return [0.0, 0.5, 1.0, 1.6], [0.0]

    monkeypatch.setattr(models, "find_beats", beats)
    assert cli.analyse(stereo)[0].tempo == pytest.approx(120)


def unsure(frames):     # a pitch track that hears no pitch, so notes keep the model's own
    return PitchResult(np.arange(frames) * .016, np.full(frames, 100), np.zeros(frames), np.zeros(frames))


def test_analyse_transcribes_the_voice(tmp_path, no_models, monkeypatch):
    voice, band = stems()
    monkeypatch.setattr(models, "separate", lambda path: (voice, band, 44100))

    def track(audio, sr):
        assert audio == pytest.approx(voice.mean(axis=0)) and sr == 44100
        return unsure(60)

    def split(audio, sr, phrases):
        assert audio == pytest.approx(voice.mean(axis=0)) and sr == 44100
        assert phrases == [(0, len(audio))]
        return [[(0.0, .4, 69.0), (.4, .5, 71.0), (.5, .9, 69.0)]], [[(0.0, .9, 69.0)]]

    monkeypatch.setattr(models, "track_pitch", track)
    monkeypatch.setattr(models, "split_notes", split)
    song, vocals, instrumental, sr = cli.analyse(wav(tmp_path / "tone.wav"))
    assert [n.midi for n in song.notes] == [69, 71, 69]
    assert [n.midi for n in song.simple] == [69]
    assert vocals is voice and instrumental is band and sr == 44100


def test_analyse_fits_the_melody_to_key_and_chords(tmp_path, no_models, monkeypatch):
    monkeypatch.setattr(models, "separate", lambda path: (*stems(), 44100))
    monkeypatch.setattr(models, "recognise_chords", lambda path: [
        Chord(0, 1, "G:maj"), Chord(1, 2, "B:maj"), Chord(2, 3, "C:maj"), Chord(3, 4, "D:7"), Chord(4, 6, "G:maj")])
    monkeypatch.setattr(models, "track_pitch", lambda audio, sr: unsure(60))
    row = [(i / 2, i / 2 + .4, float(m)) for i, m in enumerate([67, 71, 74.6, 71, 72, 76, 74, 72, 74.6, 71])]
    monkeypatch.setattr(models, "split_notes", lambda *args: [[row], [row]])
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert song.key == "G"
    assert [n.midi for n in song.notes] == [n.midi for n in song.simple] == [67, 71, 75, 71, 72, 76, 74, 72, 74, 71]


def test_analyse_lets_repeats_agree(tmp_path, no_models, monkeypatch):
    monkeypatch.setattr(models, "separate", lambda path: (np.tile(stems()[0], 24), stems()[1], 44100))
    monkeypatch.setattr(models, "track_pitch", lambda audio, sr: unsure(60))
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([i / 2 for i in range(49)], [2.0 * i for i in range(13)]))
    verse = [60, 64, 65, 67, 64, 62, 60, 64, 65, 69, 67, 65, 64, 62, 64, 60]
    row = [(i / 2, i / 2 + .4, float(m)) for i, m in enumerate(verse * 3)]
    row[18] = (*row[18][:2], 64.4)
    monkeypatch.setattr(models, "split_notes", lambda *args: [[row], [row]])
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert [n.midi for n in song.notes] == [n.midi for n in song.simple] == verse * 3


def test_analyse_skips_the_melody_of_faint_leakage(tmp_path, no_models, monkeypatch):
    tone = np.tile(.5 * np.sin(2 * np.pi * 440 * np.arange(44100) / 44100), (2, 1))
    monkeypatch.setattr(models, "separate", lambda path: (tone * .003, tone, 44100))
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert song.notes == song.simple == []


def test_voice_too_weak_for_the_simple_melody_is_no_singing(tmp_path, no_models, monkeypatch, capsys):
    monkeypatch.setattr(models, "separate", lambda path: (*stems(), 44100))
    monkeypatch.setattr(models, "track_pitch", lambda audio, sr: unsure(60))
    monkeypatch.setattr(models, "split_notes", lambda *args: ([[(0.0, .1, 57.0)]], [[]]))
    assert main([str(wav(tmp_path / "tone.wav"))]) == 0
    assert "No singing found" in capsys.readouterr().out
    assert not list((tmp_path / "tone").glob("*.mid"))


def test_failed_model_download_is_one_clear_line(tmp_path, no_models, monkeypatch, capsys):
    monkeypatch.setattr(models, "separate", lambda path: (*stems(), 44100))
    monkeypatch.setattr(models, "track_pitch", lambda audio, sr: unsure(60))

    def offline(*args):
        raise models.ModelError("can't download the note model")

    monkeypatch.setattr(models, "split_notes", offline)
    assert main([str(wav(tmp_path / "tone.wav"))]) == 1
    assert capsys.readouterr().err == "chordout: can't download the note model\n"
    assert not (tmp_path / "tone").exists()


@pytest.mark.parametrize("error", [None, RuntimeError])
def test_chords_come_from_the_instrumental_in_a_temporary_file(tmp_path, no_models, monkeypatch, error):
    vocals, instrumental = stems() * [[[0]], [[20]]]    # peaks well above full scale
    monkeypatch.setattr(models, "separate", lambda path: (vocals, instrumental, 44100))
    heard = []

    def recognise(path):
        heard.append((path, *soundfile.read(path)))
        if error:
            raise error
        return []

    monkeypatch.setattr(models, "recognise_chords", recognise)
    tone = wav(tmp_path / "tone.wav")
    if error:
        with pytest.raises(error):
            cli.analyse(tone)
    else:
        cli.analyse(tone)
    (path, audio, sr), = heard
    assert path != tone and sr == 44100
    assert np.abs(instrumental).max() > 1
    assert audio == pytest.approx(instrumental.T, abs=1e-6)
    assert not Path(path).exists()


def test_analyse_takes_the_key_from_the_chord_tones(tmp_path, no_models, monkeypatch):
    labels = ["G:maj", "E:min7", "A:min7", "D:7", "G:maj", "B:7", "E:min7", "C:maj", "D:7", "G:maj"]
    monkeypatch.setattr(models, "recognise_chords",
                        lambda path: [Chord(i, i + 1, label) for i, label in enumerate(labels)])
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]    # the audio itself is an A
    assert (song.key, song.flats) == ("G", False)


def test_analyse_evens_the_beats_and_bars(tmp_path, no_models, monkeypatch):
    beats = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 6.5, 7.0, 7.5, 8.0]
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: (beats, [0.0, 2.0, 4.0, 6.0]))
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert song.beats == [i / 2 for i in range(17)]
    assert song.downbeats == [0.0, 2.0, 4.0, 6.0, 8.0]
    assert song.tempo == pytest.approx(120)


@pytest.fixture
def singer(no_models, monkeypatch):     # two notes; the second starts a little before the chord at 1 s
    monkeypatch.setattr(models, "separate", lambda path: (*stems(), 44100))
    monkeypatch.setattr(models, "track_pitch", lambda audio, sr: unsure(130))
    monkeypatch.setattr(models, "split_notes", lambda *args: ([[(.27, .92, 69.0), (.92, 1.98, 69.0)]],) * 2)
    monkeypatch.setattr(models, "recognise_chords",
                        lambda path: [Chord(0, 1.02, "C:maj"), Chord(1.02, 2, "G:7")])


def test_analyse_snaps_the_melody_to_beats_and_chords(tmp_path, singer, monkeypatch):
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([0.0, 0.5, 1.0, 1.5], [0.0, 1.0]))
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert song.meter == 4 and song.downbeats == [0.0]
    assert song.notes == song.simple == [Note(.25, 1.0, 69, (.27, .92)), Note(1.0, 2.0, 69, (.92, 1.98))]


@pytest.mark.parametrize("sung", [
    [(1.0, 1.9, 69.0), (1.95, 2.02, 69.0)],                         # in the last sixteenth
    [(1.0, 1.9, 69.0), (1.9, 1.95, 72.0), (1.95, 2.0, 69.0)],
    [(.05, .2, 69.0), (.2, .4, 69.0), (1.0, 1.5, 69.0)],            # before the first beat
    [(.33, .51, 69.0), (1.0, 1.5, 69.0)],                           # and only just over it
    [(1.0, 1.5, 69.0), (3.1, 3.4, 69.0)],                           # long after the last
])
def test_every_note_is_printed(tmp_path, singer, monkeypatch, sung):
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([.5, 1.0, 1.5], [.5]))
    monkeypatch.setattr(models, "split_notes", lambda *args: ([sung],) * 2)
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert len(song.notes) == len(steps(song.notes, song.beats)) == len(sung)
    assert song.beats[0] >= 0


@pytest.mark.parametrize("sung", [True, False])
def test_what_sounds_in_a_long_pause_stays_in_its_place(tmp_path, no_models, monkeypatch, sung):
    beats = [*(i / 2 for i in range(8)), *(14.75 + i / 2 for i in range(24))]      # 11.25 s, or 22.5 beats
    chords = [Chord(2.0 * i, 2.0 * i + 2, label) for i, label in enumerate(["C:maj", "F:maj", "G:7", "A:min"] * 3)]
    heard = [(i / 2, i / 2 + .4, 60.0 + i % 5) for i in range(45)]
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: (beats, [0.0, 2.0, *beats[8::4]]))
    monkeypatch.setattr(models, "recognise_chords", lambda path: chords)
    if sung:
        monkeypatch.setattr(models, "separate", lambda path: (np.tile(stems()[0], 24), stems()[1], 44100))
        monkeypatch.setattr(models, "track_pitch", lambda audio, sr: unsure(60))
        monkeypatch.setattr(models, "split_notes", lambda *args: ([heard],) * 2)
    else:
        monkeypatch.setattr(models, "transcribe_piano", lambda audio, sr: [Note(a, b, int(m)) for a, b, m in heard])
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    notes = [*song.notes, *song.right, *song.left]
    assert len(notes) == len(heard)
    assert max(abs(note.start - note.heard[0]) for note in notes) < .15
    changes = [song.beats[beat] for beat in snap_chords(song.chords, song.beats)]
    assert changes == pytest.approx([chord.start for chord in chords], abs=.26)
    assert {0.0, 2.0, *beats[8::4]} <= set(song.downbeats)


def test_one_beat_is_no_time_signature(tmp_path, no_models, monkeypatch):
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([1.0], [1.0]))
    sheet = render_sheet(cli.analyse(wav(tmp_path / "tone.wav"))[0])
    assert "No bars found" in sheet and "Time:" not in sheet


def test_melody_without_bars_is_not_snapped(tmp_path, singer):
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert song.meter is None
    assert song.notes == song.simple == [Note(.27, .92, 69), Note(.92, 1.98, 69)]


@pytest.mark.parametrize("error, message", [
    (KeyboardInterrupt(), "stopped"),
    (OSError(errno.ENOSPC, "No space left on device"), "No space left on device"),
    (soundfile.LibsndfileError(2), "disk may be full"),
])
def test_interrupted_save_leaves_nothing(mp3, monkeypatch, capsys, error, message):
    def fail(song):
        raise error
    monkeypatch.setattr(cli, "render_sheet", fail)
    assert main([str(mp3)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("chordout: ") and message in err and len(err.splitlines()) == 1
    assert list(mp3.parent.iterdir()) == [mp3]


@pytest.mark.parametrize("step", ["analyse", "render_sheet"])
def test_a_bug_still_shows_where_it_is(mp3, monkeypatch, step):
    def fail(argument):
        raise RuntimeError("bug")
    monkeypatch.setattr(cli, step, fail)
    with pytest.raises(RuntimeError, match="bug"):
        main([str(mp3)])
    assert list(mp3.parent.iterdir()) == [mp3]


@pytest.mark.parametrize("step", ["analyse", "write_library"])
def test_ctrl_c_is_one_line_at_any_time(mp3, monkeypatch, capsys, step):
    def stop(argument):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, step, stop)
    assert main([str(mp3)]) == 1
    assert capsys.readouterr().err == "chordout: stopped\n"


def test_unwritable_folder_stops_before_the_slow_steps(mp3, monkeypatch, capsys):
    monkeypatch.setattr(cli, "analyse", lambda path: pytest.fail("should not run"))
    mp3.parent.chmod(0o555)
    try:
        assert main([str(mp3)]) == 1
    finally:
        mp3.parent.chmod(0o755)
    err = capsys.readouterr().err
    assert "can't write" in err and "Permission denied" in err and len(err.splitlines()) == 1


def test_full_disk_before_the_chords_is_one_clear_line(tmp_path, no_models, monkeypatch, capsys):
    tone = wav(tmp_path / "tone.wav")

    def fail(*args, **options):
        raise soundfile.LibsndfileError(2)
    monkeypatch.setattr(cli.soundfile, "write", fail)
    assert main([str(tone)]) == 1
    err = capsys.readouterr().err
    assert "can't write" in err and len(err.splitlines()) == 1
    assert list(tmp_path.iterdir()) == [tone]


def test_missing_lilypond_stops_first(mp3, monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert main([str(mp3)]) == 1
    assert "brew install lilypond" in capsys.readouterr().err
    assert list(mp3.parent.iterdir()) == [mp3]


def test_other_problems_are_reported_before_missing_lilypond(mp3, monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert main([str(mp3.parent / "no.mp3")]) == 1
    assert "not found" in capsys.readouterr().err
    (mp3.parent / "เพลง v1.2").mkdir()
    assert main([str(mp3)]) == 1
    assert "already exists" in capsys.readouterr().err


def test_no_bars_skips_sheet_music(mp3_without_bars, monkeypatch, capsys):
    monkeypatch.setattr(cli, "engrave", lambda *args: pytest.fail("should not run"))
    assert main([str(mp3_without_bars)]) == 0
    assert "No bars found" in capsys.readouterr().out
    assert page_data(mp3_without_bars)["sheets"] == {}


@pytest.mark.parametrize("broken", ["sheet", "sheet-detailed"])
def test_lilypond_failure_on_one_version_keeps_the_rest(mp3, monkeypatch, capsys, broken):
    def draw(ly, folder, name="sheet"):
        if name != broken:
            return fake_engrave(ly, folder, name)
        (folder / f"{name}.ly").write_text(ly, encoding="utf-8")
        raise RuntimeError("bad")
    monkeypatch.setattr(cli, "engrave", draw)
    assert main([str(mp3)]) == 0
    names = {p.name for p in (mp3.parent / "เพลง v1.2").iterdir()}
    pdfs = {"sheet.pdf", "sheet-detailed.pdf"}
    assert {"chords.txt", "sheet.ly", "sheet-detailed.ly", "melody.mid"} <= names
    assert names & pdfs == pdfs - {f"{broken}.pdf"}
    assert list(page_data(mp3)["sheets"]) == [{"sheet": "detailed", "sheet-detailed": "simple"}[broken]]
    err = capsys.readouterr().err
    assert "sheet music" in err and f"{broken}.pdf" in err
    assert len(err.splitlines()) == 1


def test_full_disk_while_drawing_still_stops(mp3, monkeypatch, capsys):
    def fail(ly, folder, name="sheet"):
        raise OSError("disk full")
    monkeypatch.setattr(cli, "engrave", fail)
    assert main([str(mp3)]) == 1
    err = capsys.readouterr().err
    assert "disk full" in err and len(err.splitlines()) == 1
    assert list(mp3.parent.iterdir()) == [mp3]


@pytest.fixture
def pianist(no_models, monkeypatch):     # nobody sings; a tune over a bass, all a little early
    def transcribe(audio, sr):
        assert audio.shape == (22050 * 6,) and sr == 22050
        return [note for i in range(8) for note in (Note(i / 2 - .02, i / 2 + .3, 72 + i % 3), Note(i / 2 - .02, i / 2 + .3, 45))]
    monkeypatch.setattr(models, "transcribe_piano", transcribe)
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([i / 2 for i in range(7)], [0.0, 2.0]))
    monkeypatch.setattr(models, "recognise_chords", lambda path: [Chord(0, 6, "A:min")])


def test_a_piece_without_singing_is_written_for_two_hands(tmp_path, pianist, capsys):
    assert main([str(wav(tmp_path / "tone.wav"))]) == 0
    assert "right and left hand" in capsys.readouterr().out
    folder = tmp_path / "tone"
    assert {p.name for p in folder.iterdir()} == {
        "chords.txt", "song.json", "piano.mid", "sheet.ly", "sheet.pdf", "vocals.wav", "instrumental.wav", "player.html"}
    data = json.loads((folder / "song.json").read_text(encoding="utf-8"))
    assert data["beats"] == [i / 2 for i in range(8)]       # to the end of the last bar
    assert data["right"][1] == {"start": .5, "end": 1, "midi": 73, "heard": [.48, .8]}
    assert [n["midi"] for n in data["left"]] == [45] * 8
    midi = pretty_midi.PrettyMIDI(str(folder / "piano.mid"))
    assert [(track.name, len(track.notes)) for track in midi.instruments] == [("Right hand", 8), ("Left hand", 8)]
    assert "Left " in (folder / "chords.txt").read_text(encoding="utf-8")
    assert "PianoStaff" in (folder / "sheet.ly").read_text(encoding="utf-8")


def test_a_piece_without_bars_keeps_its_times(tmp_path, pianist, monkeypatch):
    monkeypatch.setattr(models, "find_beats", lambda audio, sr: ([], []))
    song = cli.analyse(wav(tmp_path / "tone.wav"))[0]
    assert (len(song.right), len(song.left)) == (8, 8)
    assert song.right[1] == Note(.48, .8, 73)


def test_a_sung_song_has_no_hands(mp3):
    main([str(mp3)])
    data = json.loads((mp3.parent / "เพลง v1.2" / "song.json").read_text(encoding="utf-8"))
    assert "right" not in data and "left" not in data


def test_the_library_lists_the_new_song(mp3, capsys, opened):
    assert main([str(mp3)]) == 0
    library = mp3.parent / "library.html"
    assert "<h2>เพลง v1.2</h2>" in library.read_text(encoding="utf-8")
    assert f"All songs: {library}" in capsys.readouterr().out
    assert opened == [(mp3.parent / "เพลง v1.2" / "player.html").resolve().as_uri()]


@pytest.mark.parametrize("foreign", [True, False])
def test_library_failure_keeps_the_finished_song(mp3, monkeypatch, capsys, opened, foreign):
    if foreign:
        (mp3.parent / "library.html").write_text("my books")
    else:
        monkeypatch.setattr(cli, "write_library", lambda folder: (_ for _ in ()).throw(OSError("disk full")))
    assert main([str(mp3)]) == 0
    assert (mp3.parent / "เพลง v1.2" / "song.json").is_file() and len(opened) == 1
    out, err = capsys.readouterr()
    assert "library" in err and len(err.splitlines()) == 1 and "All songs" not in out
    if foreign:
        assert (mp3.parent / "library.html").read_text() == "my books"


def test_rebuilding_the_library_converts_and_opens_nothing(mp3, monkeypatch, capsys, opened):
    main([str(mp3)])
    opened.clear()
    (mp3.parent / "เพลง v1.2").rename(mp3.parent / "moved #1")
    (mp3.parent / "broken").mkdir()
    for name in ("song.json", "player.html"):
        (mp3.parent / "broken" / name).write_text("{")
    monkeypatch.setattr(cli, "analyse", lambda path: pytest.fail("should not run"))
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    capsys.readouterr()
    assert main(["--library", str(mp3.parent)]) == 0
    assert 'href="moved%20%231/player.html#library"' in (mp3.parent / "library.html").read_text(encoding="utf-8")
    out, err = capsys.readouterr()
    assert str(mp3.parent / "library.html") in out
    assert "broken" in err and len(err.splitlines()) == 1
    assert not opened


def test_library_that_can_not_be_written_is_one_clear_line(tmp_path, capsys):
    assert main(["--library", str(tmp_path / "no")]) == 1
    (tmp_path / "library.html").write_text("my books")
    assert main(["--library", str(tmp_path)]) == 1
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 2 and "not a folder" in err[0] and "not made by chordout" in err[1]


@pytest.mark.parametrize("arguments", [[], ["song.mp3", "--library", "."]])
def test_either_a_song_or_a_library(arguments):
    with pytest.raises(SystemExit):
        main(arguments)
