import json
import os
import re
import shutil
import subprocess
from html import unescape
from pathlib import Path
from urllib.parse import unquote

import pytest

from chordout.library import describe, library_html, write_library

NOTE = {"start": 0, "end": 1, "midi": 60}
SUNG = {"title": "Song", "key": "G", "tempo": 111.1, "chords": [{"start": 0, "end": 197.3, "label": "C:maj"}],
        "notes": [NOTE], "simple_notes": [NOTE]}


def add_song(folder, name, data=SUNG, made=1000):
    song = folder / name
    song.mkdir()
    (song / "song.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    (song / "player.html").write_text("player")
    os.utime(song / "player.html", (made, made))
    return song


def page(folder):
    return (folder / "library.html").read_text(encoding="utf-8")


def titles(html):
    return [unescape(title) for title in re.findall(r"<h2>(.*?)</h2>", html)]


def links(html):
    return re.findall(r'<a href="(.*?)"', html)


def test_a_sung_song():
    assert describe(SUNG) == ("Song", ["Singing and chords", "Key: G", "Tempo: 111", "3:17"])


def test_a_piano_piece():
    assert describe(SUNG | {"notes": [], "right": [NOTE], "left": []})[1][0] == "Piano, two hands"


def test_neither_singing_nor_hands():
    assert describe(SUNG | {"notes": []})[1][0] == "Chords only"


def test_an_old_song_lists_what_is_known():
    assert describe({"title": "Old"}) == ("Old", [])
    assert describe({"title": "Old", "tempo": None, "chords": [], "key": "Am"}) == ("Old", ["Key: Am"])


def test_newest_first_and_only_finished_songs(tmp_path):
    for name, made in (("a", 1000), ("b", 3000), ("c", 2000)):
        add_song(tmp_path, name, SUNG | {"title": name.upper()}, made)
    (add_song(tmp_path, "no player") / "player.html").unlink()
    (add_song(tmp_path, "no data") / "song.json").unlink()
    (tmp_path / "file.mp3").touch()
    assert write_library(tmp_path) == []
    assert titles(page(tmp_path)) == ["B", "C", "A"]


@pytest.mark.parametrize("name", ["a b", "50% #1?", "เพลง น้ำ", "a:b", "it's \"&amp;\" <b>", "%23"])
def test_links_lead_to_oddly_named_folders(tmp_path, name):
    add_song(tmp_path, name)
    write_library(tmp_path)
    link, = links(page(tmp_path))
    path, _, end = link.partition("#")
    assert end == "library" and not re.search(r"""[\s?:"'<>&]""", path)
    assert (tmp_path / unquote(path)).samefile(tmp_path / name / "player.html")


def test_titles_are_text():
    html = library_html([("x", "</script><b>{{style}} & เพลง", [])])
    assert "<b>" not in html
    assert titles(html) == ["</script><b>{{style}} & เพลง"]


def test_page_is_offline():
    assert not re.search(r"""(src|href)=["']https?:|@import|url\(""", library_html([("x", "X", [])]))


@pytest.mark.parametrize("broken", [
    "", "{", "[]", "3", "{}", '{"title": 5}', '{"title": "x", "tempo": "fast"}', '{"title": "x", "tempo": NaN}',
    '{"title": "x", "chords": [{"end": Infinity}]}', '{"title": "x", "chords": [1]}', r'{"title": "\ud800"}', "[" * 100_000])
def test_a_broken_song_is_left_out(tmp_path, broken):
    add_song(tmp_path, "good")
    add_song(tmp_path, "bad", broken)
    assert write_library(tmp_path) == ["bad"]
    assert titles(page(tmp_path)) == ["Song"]


def test_a_folder_we_may_not_open_is_no_song(tmp_path):
    add_song(tmp_path, "good")
    (tmp_path / "private").mkdir(mode=0)
    assert write_library(tmp_path) == []
    assert titles(page(tmp_path)) == ["Song"]


def test_a_song_we_may_not_read_is_reported(tmp_path):
    (add_song(tmp_path, "locked") / "song.json").chmod(0)
    assert write_library(tmp_path) == ["locked"]


def test_empty_library_says_how_to_add_a_song(tmp_path):
    write_library(tmp_path)
    assert "No songs yet" in page(tmp_path) and "uv run chordout" in page(tmp_path)
    assert 'type="search"' not in page(tmp_path)
    add_song(tmp_path, "a")
    write_library(tmp_path)
    assert "No songs yet" not in page(tmp_path) and 'type="search"' in page(tmp_path)


def test_a_page_of_someone_else_stays(tmp_path):
    (tmp_path / "library.html").write_text("<!DOCTYPE html>\nmy books, not chordout")
    with pytest.raises(OSError, match="not made by chordout"):
        write_library(tmp_path)
    assert page(tmp_path) == "<!DOCTYPE html>\nmy books, not chordout"


def test_failed_write_keeps_the_old_page(tmp_path, monkeypatch):
    write_library(tmp_path)
    before = page(tmp_path)
    add_song(tmp_path, "a")

    def fail(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        write_library(tmp_path)
    assert page(tmp_path) == before
    assert {p.name for p in tmp_path.iterdir()} == {"a", "library.html"}


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_search():
    script = library_html([("x", "X", [])]).split("<script>")[1].split("</script>")[0]
    check = """
    const assert = require("node:assert/strict");
    const rows = ["Tattoo Color - Cinderella", "น้ำตา", "Café"].map(title => ({ querySelector: () => ({ textContent: title }) }));
    const search = { value: "", addEventListener(type, run) { this.run = run; } }, count = {};
    const document = { getElementById: id => ({ search, count })[id], querySelectorAll: () => rows };
    const addEventListener = () => {};
    {""" + script + """}
    const found = text => (search.value = text, search.run(), rows.map(row => row.hidden ? 0 : 1).join(""));
    assert.equal(found(""), "111"); assert.equal(count.textContent, "3 songs");
    assert.equal(found(" CINDER "), "100"); assert.equal(count.textContent, "1 of 3 songs");
    assert.equal(found("น้ำ"), "010");
    assert.equal(found("cafe\\u0301"), "001");
    assert.equal(found("zzz"), "000"); assert.equal(count.textContent, "No song has that in its title");
    """
    done = subprocess.run(["node", "-e", check], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
