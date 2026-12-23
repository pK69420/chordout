import base64
import json
import re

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
    assert [e for e in events if e["part"] == "melody"] == [{"start": .5, "end": 1, "midi": 64, "part": "melody"}]


def test_no_chord_is_silent_and_a_held_chord_is_one_event():
    song = small()
    song.chords = [Chord(1, 2, "C:maj"), Chord(2, 3, "C:maj"), Chord(3, 4, "N")]
    assert chord_times(song) == [(1., 3.)]


def test_without_bars_chords_keep_their_own_times():     # as the cells do
    song = small()
    song.downbeats = []
    assert chord_times(song) == [(0, 1.9), (1.9, 4)]
    assert [(c["start"], c["end"]) for c in player_data(song)["cells"]] == [(0, 1.9), (1.9, 4)]
    assert page_data(player_html(song, []))["unit"] == "chord"


@pytest.mark.parametrize("downbeats, first", [([0., 2.], 1), ([1., 3.], 1), ([1.], 0)])
def test_bars_are_numbered_as_in_the_sheet_music(downbeats, first):   # a pickup is bar 0
    song = small()
    song.downbeats = downbeats
    if downbeats == [1., 3.]:
        song.beats = [1., 2., 3., 4.]
    assert page_data(player_html(song, []))["first"] == first


def test_page_is_safe_and_offline():
    page = player_html(small("</script><b>x"), ["<svg/>"])
    assert "</script><b>x" not in page
    assert not re.search(r"""(src|href)=["']https?:""", page)


def test_title_that_looks_like_a_placeholder_is_kept():
    page = player_html(small("{{data}} เพลง"), [])
    assert "<h1>{{data}} เพลง</h1>" in page
    assert page_data(page)["simple"]["title"] == "{{data}} เพลง"


def test_both_versions():
    detailed = small()
    detailed.notes = [Note(.4, .5, 63), Note(.5, 1, 64)]
    page = player_html(small(), ["<svg>1</svg>"], detailed, ["<svg>2</svg>", "<svg>3</svg>"])
    data = page_data(page)
    assert data["simple"] == player_data(small())
    assert data["detailed"] == player_data(detailed)
    images = re.findall(r'src="data:image/svg\+xml;base64,([^"]*)" alt="[^"]+"', page)
    assert [base64.b64decode(i).decode() for i in images] == ["<svg>1</svg>", "<svg>2</svg>", "<svg>3</svg>"]
    assert "could be drawn" not in page


@pytest.mark.parametrize("simple, detailed, shown", [(["<svg/>"], [], "simple"), ([], ["<svg/>"], "detailed")])
def test_one_missing_sheet_is_explained(simple, detailed, shown):
    page = player_html(small(), simple, small(), detailed)
    assert f"Only the {shown} sheet music could be drawn" in page
    assert page.count("<img") == 1


def test_no_sheet_music_leaves_the_area_out():
    page = player_html(small(), [])
    assert "Sheet music" not in page and "<img" not in page
