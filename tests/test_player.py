import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from chordout.player import player_data, player_html
from chordout.song import Chord, Note, Song


def small(title="Song"):
    return Song(title, "C", False, 60.0, [0., 1., 2., 3.], [0., 2.],
                [Chord(0, 1.9, "C:maj"), Chord(1.9, 4, "G:7")], [Note(.5, 1, 64)])


def page_data(page):
    return json.loads(re.search(r'<script type="application/json"[^>]*>(.*?)</script>', page, re.S)[1])


def chord_times(song):
    return sorted({(e["start"], e["end"]) for e in player_data(song)["events"] if e["part"] == "chords"})


def test_events_use_beat_times():
    events = player_data(small())["events"]
    assert {(e["start"], e["end"]) for e in events if e["part"] == "chords"} == {(0., 2.), (2., 4.)}
    assert [e for e in events if e["part"] == "melody"] == [{"start": .5, "end": 1, "midi": 64, "name": "E4", "part": "melody"}]


def test_the_heard_times_stay_out_of_the_page():
    song = small()
    song.notes = [Note(.5, 1, 64, (.52, .97))]
    assert player_data(song)["events"][-1] == {"start": .5, "end": 1, "midi": 64, "name": "E4", "part": "melody"}


def test_time_signature_is_shown_as_an_estimate():
    song = small()
    assert "Time:" not in player_html(song)
    song.meter = 4
    assert "<span>Time: 4/4 (estimated)</span>" in player_html(song)


def test_no_chord_is_silent_and_a_held_chord_is_one_event():
    song = small()
    song.chords = [Chord(1, 2, "C:maj"), Chord(2, 3, "C:maj"), Chord(3, 4, "N")]
    assert chord_times(song) == [(1., 3.)]


def test_without_bars_chords_keep_their_own_times():     # as the cells do
    song = small()
    song.downbeats = []
    assert chord_times(song) == [(0, 1.9), (1.9, 4)]
    assert [(c["start"], c["end"]) for c in player_data(song)["cells"]] == [(0, 1.9), (1.9, 4)]
    assert page_data(player_html(song))["unit"] == "chord"


@pytest.mark.parametrize("downbeats, first", [([0., 2.], 1), ([1., 3.], 1), ([1.], 0)])
def test_bars_are_numbered_as_in_the_sheet_music(downbeats, first):   # a pickup is bar 0
    song = small()
    song.downbeats = downbeats
    if downbeats == [1., 3.]:
        song.beats = [1., 2., 3., 4.]
    assert page_data(player_html(song))["first"] == first


def test_page_is_safe_and_offline():
    page = player_html(small("</script><b>x"), sheets={"simple": sheet("<svg/>")})
    assert "</script><b>x" not in page
    assert not re.search(r"""(src|href)=["']https?:""", page)


def test_title_that_looks_like_a_placeholder_is_kept():
    page = player_html(small("{{data}} เพลง"))
    assert "<h1>{{data}} เพลง</h1>" in page
    assert page_data(page)["simple"]["title"] == "{{data}} เพลง"


def sheet(*svgs, pdf=b"%PDF"):
    return {"svgs": list(svgs), "pdf": pdf}


def decoded(text):
    return base64.b64decode(text)


def test_both_versions():
    detailed = small()
    detailed.notes = [Note(.4, .5, 63), Note(.5, 1, 64)]
    data = page_data(player_html(small(), detailed, {
        "simple": sheet("<svg>1</svg>", pdf=b"one"),
        "detailed": sheet("<svg>2</svg>", "<svg>3</svg>", pdf=b"two"),
    }))
    assert data["simple"] == player_data(small())
    assert data["detailed"] == player_data(detailed)
    assert {version: [decoded(svg) for svg in drawn["svgs"]] for version, drawn in data["sheets"].items()} == {
        "simple": [b"<svg>1</svg>"], "detailed": [b"<svg>2</svg>", b"<svg>3</svg>"]}
    assert [decoded(drawn["pdf"]) for drawn in data["sheets"].values()] == [b"one", b"two"]


def test_the_strip_has_named_chords_and_notes_and_beats():
    song = small()
    song.chords[1].label = "N"
    song.notes = [Note(.5, 1, 61)]
    song.flats = True
    data = page_data(player_html(song))
    assert data["simple"]["chords"] == [
        {"start": 0., "end": 2., "name": "C"}, {"start": 2., "end": 4., "name": "N.C."}]
    assert [e["name"] for e in data["simple"]["events"] if e["part"] == "melody"] == ["Db4"]
    assert data["beats"] == [0., 1., 2., 3.]


def test_recording_is_in_the_page():
    data = page_data(player_html(small(), audio={"vocals": b"v", "instrumental": b"i"}, length=4.5))
    assert {name: decoded(mp3) for name, mp3 in data["audio"].items()} == {"vocals": b"v", "instrumental": b"i"}
    assert data["length"] == 4.5


def test_the_volume_is_named_and_starts_full():
    page = player_html(small())
    slider = re.search(r'<input type="range" id="volume"[^>]*>', page)[0]
    assert 'aria-label="Volume"' in slider and 'max="100"' in slider and 'value="100"' in slider
    assert re.search(r'<button type="button" class="button" id="mute" aria-label="Mute"', page)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_playback(tmp_path):
    page = tmp_path / "player.html"
    page.write_text(player_html(small()), encoding="utf-8")
    check = subprocess.run(["node", Path(__file__).with_name("player_check.js")],
                           env=os.environ | {"PLAYER": str(page)}, capture_output=True, text=True, timeout=60)
    assert check.returncode == 0, check.stdout + check.stderr


def test_a_piece_plays_its_two_hands_instead_of_the_chords():
    song = small()
    song.notes, song.right, song.left = [], [Note(0, 1, 72, (.01, .9))], [Note(0, 2, 48)]
    data = player_data(song)
    assert data["events"] == [{"start": 0, "end": 1, "midi": 72, "name": "C5", "part": "right"},
                              {"start": 0, "end": 2, "midi": 48, "name": "C3", "part": "left"}]
    assert [chord["name"] for chord in data["chords"]] == ["C", "G7"]
