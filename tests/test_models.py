import errno
import hashlib
import io
import random
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile

from chordout import models
from chordout.song import Note


def archive(extra=()):
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as files:
        for part in models.GAME_PARTS:
            files.writestr(f"{models.GAME}/{part}.onnx", part)
        for name in extra:
            files.writestr(name, "bad")
    return file.getvalue()


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache" / "chordout"


def serve(monkeypatch, data, expected=None):   # instead of the network; returns the asked addresses
    asked = []
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: asked.append(url) or io.BytesIO(data))
    monkeypatch.setattr(models, "GAME_SHA256", hashlib.sha256(expected or data).hexdigest())
    return asked


def test_note_model_is_downloaded_once_and_said_so(cache, monkeypatch, capsys):
    asked = serve(monkeypatch, archive())
    folder = models._game_folder()
    assert models._game_folder() == folder == cache / models.GAME
    assert asked == [models.GAME_URL] and asked[0].startswith("https://github.com/")
    assert capsys.readouterr().out.count("Downloading the note model") == 1
    assert {f.name: f.read_text() for f in folder.iterdir()} == {f"{p}.onnx": p for p in models.GAME_PARTS}
    assert list(cache.iterdir()) == [folder]


def test_note_model_with_a_wrong_checksum_is_not_kept(cache, monkeypatch):
    serve(monkeypatch, archive()[:-1], expected=archive())
    with pytest.raises(models.ModelError, match="damaged"):
        models._game_folder()
    assert not list(cache.glob("*"))


def test_only_the_model_files_are_unpacked(cache, monkeypatch, tmp_path):
    serve(monkeypatch, archive(["../../escaped", f"{models.GAME}/other.py"]))
    assert len(list(models._game_folder().iterdir())) == len(models.GAME_PARTS)
    assert not list(tmp_path.rglob("escaped")) and not list(tmp_path.rglob("other.py"))


def test_offline_says_what_to_do(cache, monkeypatch):
    def offline(url, timeout):
        raise OSError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(models.ModelError, match="no route to host.*connect to the internet"):
        models._game_folder()
    assert not list(cache.glob("*"))


def test_interrupted_download_leaves_nothing(cache, monkeypatch):
    def interrupt(source, target):
        raise KeyboardInterrupt

    serve(monkeypatch, archive())
    monkeypatch.setattr(models.shutil, "copyfileobj", interrupt)
    with pytest.raises(KeyboardInterrupt):
        models._game_folder()
    assert list(cache.iterdir()) == []


def test_connection_lost_midway_is_a_network_problem(cache, monkeypatch):
    class Broken(io.BytesIO):
        def read(self, *args):
            raise ConnectionResetError("connection reset")

    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: Broken())
    with pytest.raises(models.ModelError, match="connection reset.*connect to the internet"):
        models._game_folder()


def test_full_disk_is_not_called_offline(cache, monkeypatch):
    def full(source, target):
        raise OSError(errno.ENOSPC, "No space left on device")

    serve(monkeypatch, archive())
    monkeypatch.setattr(models.shutil, "copyfileobj", full)
    with pytest.raises(models.ModelError, match="can't save.*No space left") as error:
        models._game_folder()
    assert "internet" not in str(error.value) and str(cache) in str(error.value)
    assert list(cache.iterdir()) == []


def test_unwritable_cache_is_not_called_offline(cache, monkeypatch):
    cache.parent.write_text("a file where the folder should be")
    serve(monkeypatch, archive())
    with pytest.raises(models.ModelError, match="can't save") as error:
        models._game_folder()
    assert "internet" not in str(error.value)


@pytest.mark.parametrize("content", [None, b"broken"])
def test_missing_or_damaged_model_file_says_what_to_do(cache, content):
    folder = cache / models.GAME
    folder.mkdir(parents=True)
    if content:
        for part in models.GAME_PARTS:
            (folder / f"{part}.onnx").write_bytes(content)
    with pytest.raises(models.ModelError, match="delete it and run chordout again") as error:
        models.split_notes(np.zeros(44100), 44100, [(0, 44100)])
    assert str(folder) in str(error.value) and "\n" not in str(error.value)


def test_notes_of_each_phrase_and_version(monkeypatch, tmp_path):
    calls = []

    class Session:   # GAME, but every phrase has a sung, an unsung and a sung second
        outputs = {"encoder": ["x_seg", "x_est", "maskT"], "dur2bd": ["boundaries"], "segmenter": ["boundaries"],
                   "bd2dur": ["durations", "maskN"], "estimator": ["presence", "scores"]}
        inputs = {"encoder": ["waveform", "duration"], "dur2bd": ["durations", "maskT"],
                  "segmenter": ["x_seg", "language", "known_boundaries", "prev_boundaries", "t", "maskT",
                                "threshold", "radius"],
                  "bd2dur": ["boundaries", "maskT"], "estimator": ["x_est", "boundaries", "maskT", "maskN", "threshold"]}

        def __init__(self, path, *args, **kwargs):
            self.name = path.stem

        def get_inputs(self):
            return [SimpleNamespace(name=n) for n in self.inputs[self.name]]

        def get_outputs(self):
            return [SimpleNamespace(name=n) for n in self.outputs[self.name]]

        def run(self, _, values):
            calls.append((self.name, values))
            if self.name == "bd2dur":
                return [np.float32([[1, 1, 1]]), np.ones((1, 3), bool)]
            if self.name == "estimator":
                return [np.array([[True, False, True]]), np.float32([[60, 0, 62]])]
            return [np.zeros((1, 4))] * len(self.outputs[self.name])

    monkeypatch.setattr("onnxruntime.InferenceSession", Session)
    monkeypatch.setattr(models, "_game_folder", lambda: tmp_path)
    voice = np.arange(100.0)
    found = models.split_notes(voice, 10, [(0, 30), (50, 80)])
    phrases = [[(0, 1, 60), (2, 3, 62)], [(5, 6, 60), (7, 8, 62)]]
    assert found == [phrases, phrases]
    assert {type(v) for note in found[0][1] for v in note} == {float}

    names = [name for name, _ in calls]
    assert names.count("encoder") == 2     # once per phrase, shared by both versions
    assert [v["waveform"][0, 0] for name, v in calls if name == "encoder"] == [0, 50]
    steps = [v for name, v in calls if name == "segmenter"][:16]
    assert [float(v["threshold"]) for v in steps] == pytest.approx([.05] * 8 + [.2] * 8)
    assert [float(v["t"][0]) for v in steps] == [i / 8 for i in range(8)] * 2
    assert [float(v["threshold"]) for name, v in calls if name == "estimator"] == pytest.approx([.2] * 4)


def test_separation_shift_is_the_same_every_time(tmp_path, monkeypatch):
    shifts = []

    class Separator:
        samplerate, audio_channels = 44100, 2

        def __init__(self, *args, **kwargs):
            pass

        def separate_tensor(self, wav):
            shifts.append(random.random())      # as demucs does
            return wav, {"vocals": wav, "other": wav}

    monkeypatch.setattr("demucs.api.Separator", Separator)
    soundfile.write(tmp_path / "a.wav", np.zeros((100, 2)), 44100)
    random.seed(5)
    expected = random.random()
    random.seed(5)
    models.separate(tmp_path / "a.wav")
    assert random.random() == expected          # nobody else's random numbers change
    models.separate(tmp_path / "a.wav")
    assert shifts[0] == shifts[1]


def test_piano_notes_are_heard_at_the_models_rate_without_the_pedal(monkeypatch):
    heard = []

    class TransKun:
        fs = 44100

        def __init__(self, conf):
            pass

        def load_state_dict(self, state, strict=True):
            assert state == "weights" and strict

        def eval(self):
            return self

        def transcribe(self, audio):
            heard.append(audio)
            return [SimpleNamespace(start=np.float64(.5), end=np.float64(1), pitch=60),
                    SimpleNamespace(start=0, end=2, pitch=-64)]     # the sustain pedal

    monkeypatch.setattr("transkun.ModelTransformer.TransKun", TransKun)
    monkeypatch.setattr("torch.load", lambda path, **options: {"state_dict": "weights"} if path.is_file() else None)
    assert models.transcribe_piano(np.zeros(22050, "float32"), 22050) == [Note(.5, 1, 60)]
    assert heard[0].shape == (44100, 1)


@pytest.mark.parametrize("problem", [FileNotFoundError("no weights"), RuntimeError("Missing key(s)"), KeyError("state_dict")])
def test_missing_or_damaged_piano_model_says_what_to_do(monkeypatch, problem):
    def fail(*args, **options):
        raise problem

    monkeypatch.setattr("torch.load", fail)
    with pytest.raises(models.ModelError, match="uv sync --reinstall-package transkun"):
        models.transcribe_piano(np.zeros(4410, "float32"), 44100)
