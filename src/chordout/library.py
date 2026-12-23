"""The library: one web page that lists the finished songs in a folder and links to their players."""

import json
import tempfile
from functools import lru_cache
from hashlib import sha256
from html import escape
from pathlib import Path
from urllib.parse import quote

from chordout.player import fill_page
from chordout.sheet import clock

MARKER = '<meta name="generator" content="chordout library">'

EMPTY = """<header><h1>All songs</h1></header>
<main>
  <p>No songs yet. To add one, put its MP3 in the same folder as this page, then run this in Terminal,
  in the chordout project folder:</p>
  <p><code>uv run chordout "path/to/My Song.mp3"</code></p>
  <p>When it is done, reload this page.</p>
</main>"""

HEADER = """<header>
  <div>
    <h1>All songs</h1>
    <p id="count" role="status"></p>
  </div>
  <input type="search" id="search" placeholder="Search titles" aria-label="Search titles">
</header>"""

LIST = """%s
<main>
  <ul id="songs">
%s
  </ul>
</main>
<script>
%s</script>"""


def describe(data: dict) -> tuple[str, list[str]]:
    """Title and facts from a song.json. Older ones lack some fields."""
    facts = []
    if data.get("right") or data.get("left"):
        facts.append("Piano, two hands")
    elif "notes" in data:
        facts.append("Singing and chords" if data["notes"] else "Chords only")
    if data.get("key"):
        facts.append(f"Key: {data['key']}")
    if data.get("tempo"):
        facts.append(f"Tempo: {round(data['tempo'])}")
    if data.get("chords"):      # they run to the end of the song
        facts.append(clock(data["chords"][-1]["end"]))
    "".join([data["title"], *facts]).encode()       # half a character can't be written to the page
    return data["title"], facts


def row_html(name: str, title: str, facts: list[str]) -> str:
    # The player shows its link back when it sees #library.
    return (f'<li><a href="{quote(name, safe="")}/player.html#library"><h2>{escape(title)}</h2>'
            f'<p class="facts">{"".join(f"<span>{escape(fact)}</span>" for fact in facts)}</p></a></li>')


def app_html(secret: str, largest: int, state: dict | None) -> str:
    """The app's page, with the header, rows and search of the library."""
    return fill_page("app.html", {
        "secret": secret, "run": sha256(secret.encode()).hexdigest()[:16], "largest": str(largest),
        "header": HEADER, "row": row_html("", "", []),
        "list_style": _part("library.css"), "list_script": _part("library.js"),
        "state": json.dumps(state).replace("<", r"\u003c"),
    })


def _part(name: str) -> str:
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


def library_html(songs: list[tuple[str, str, list[str]]]) -> str:
    """The whole page, from the folder name, title and facts of each song."""
    rows = "\n".join(f"    {row_html(*song)}" for song in songs)
    return fill_page("library.html", {
        "body": LIST % (HEADER, rows, _part("library.js")) if songs else EMPTY, "list_style": _part("library.css")})


def is_song(folder: Path) -> bool:
    """Whether it holds a finished song."""
    try:
        return (folder / "song.json").is_file() and (folder / "player.html").is_file()
    except OSError:         # a folder we may not open
        return False


@lru_cache(maxsize=None)
def _read(data: Path, changed: int) -> tuple[str, list[str]]:
    """Kept until the file changes, because the app asks every second."""
    return describe(json.loads(data.read_text(encoding="utf-8")))


def list_songs(folder: Path) -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    """The folder name, title and facts of each song, newest first, and the folders that can't be read."""
    songs, skipped = [], []
    for song in filter(is_song, sorted(folder.iterdir())):
        data = song / "song.json"
        try:
            facts = _read(data, data.stat().st_mtime_ns)
            songs.append(((song / "player.html").stat().st_mtime, song.name, *facts))
        except Exception:       # the file can hold anything, and one bad song must not hide the others
            skipped.append(song.name)
    songs.sort(key=lambda song: song[0], reverse=True)
    return [song[1:] for song in songs], skipped


def write_library(folder: Path) -> list[str]:
    """Write library.html for the songs in `folder`. Returns the folders it couldn't read."""
    page = folder / "library.html"
    if page.exists() and MARKER.encode() not in page.read_bytes():
        raise FileExistsError(f"{page} was not made by chordout; move or rename it first")
    songs, skipped = list_songs(folder)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".chordout-") as temporary:
        new = Path(temporary) / "library.html"
        new.write_text(library_html(songs), encoding="utf-8")
        new.replace(page)
    return skipped
