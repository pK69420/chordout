"""The player: one web page with the song, its sheet music and a simple piano."""

import base64
import json
import re
from dataclasses import asdict
from html import escape
from pathlib import Path

from chordout.lily import has_pickup
from chordout.names import chord_pitches
from chordout.sheet import cells, grid_end, has_bars, snap_chords
from chordout.song import Chord, Song


def _held_chords(song: Song) -> list[Chord]:
    """Each chord until the next change, on the same times as the cells."""
    if not has_bars(song):
        return song.chords
    changes = snap_chords(song.chords, song.beats)
    starts = [song.beats[beat] for beat in changes]
    ends = [*starts[1:], grid_end(song.beats)]
    return [Chord(*held) for held in zip(starts, ends, changes.values())]


def player_data(song: Song) -> dict:
    events = [
        {"start": chord.start, "end": chord.end, "midi": midi, "part": "chords"}
        for chord in _held_chords(song) for midi in chord_pitches(chord.label)
    ]
    events += [asdict(note) | {"part": "melody"} for note in song.notes]
    return {"title": song.title, "key": song.key, "tempo": song.tempo,
            "cells": [asdict(cell) for cell in cells(song)], "events": events}


def _sheets(pages: dict[str, list[str]], both: bool) -> str:
    drawn = {version: svgs for version, svgs in pages.items() if svgs}
    if not drawn:
        return ""
    parts = ["<h2>Sheet music</h2>"]
    if both and len(drawn) == 1:
        parts.append(f"<p>Only the {next(iter(drawn))} sheet music could be drawn, "
                     "so it is shown for both versions.</p>")
    for version, svgs in drawn.items():
        images = [
            f'<img src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"'
            f' alt="Sheet music, page {number} of {len(svgs)}">'
            for number, svg in enumerate(svgs, 1)
        ]
        parts += [f'<div class="pages" data-version="{version}">', *images, "</div>"]
    return "\n".join(parts)


def player_html(
    song: Song, svgs: list[str], detailed: Song | None = None, detailed_svgs: list[str] | None = None
) -> str:
    """The whole page. With `detailed`, it can switch between `song` and that version."""
    bars = has_bars(song)
    data = json.dumps({
        "unit": "bar" if bars else "chord",
        # As LilyPond numbers them: a pickup comes before bar 1.
        "first": 0 if bars and has_pickup(song) else 1,
        "simple": player_data(song),
        "detailed": player_data(detailed) if detailed else None,
    }, allow_nan=False)
    values = {
        "title": escape(song.title),
        "key": escape(song.key),
        "tempo": "" if song.tempo is None else f"<span>Tempo: {song.tempo:.0f}</span>",
        "data": data.replace("<", r"\u003c"),
        "sheets": _sheets({"simple": svgs, "detailed": detailed_svgs or []}, bool(detailed)),
    }
    template = Path(__file__).with_name("player.html").read_text(encoding="utf-8")
    # In one pass, so a title that looks like a placeholder stays as it is.
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1]], template)
