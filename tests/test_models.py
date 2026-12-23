import hashlib
import io
import zipfile

import pytest

from chordout import models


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
    with pytest.raises(models.DownloadError, match="damaged"):
        models._game_folder()
    assert list(cache.iterdir()) == []


def test_only_the_model_files_are_unpacked(cache, monkeypatch, tmp_path):
    serve(monkeypatch, archive(["../../escaped", f"{models.GAME}/other.py"]))
    assert len(list(models._game_folder().iterdir())) == len(models.GAME_PARTS)
    assert not list(tmp_path.rglob("escaped")) and not list(tmp_path.rglob("other.py"))


def test_offline_says_what_to_do(cache, monkeypatch):
    def offline(url, timeout):
        raise OSError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(models.DownloadError, match="no route to host.*connect to the internet"):
        models._game_folder()
    assert list(cache.iterdir()) == []


def test_interrupted_download_leaves_nothing(cache, monkeypatch):
    def interrupt(source, target):
        raise KeyboardInterrupt

    serve(monkeypatch, archive())
    monkeypatch.setattr(models.shutil, "copyfileobj", interrupt)
    with pytest.raises(KeyboardInterrupt):
        models._game_folder()
    assert list(cache.iterdir()) == []
