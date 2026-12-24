# chordout

Turns a song into a chord sheet, sheet music and a page to play along with. Everything runs on your Mac, and your
audio never leaves it.

![The player: chords and notes of Pachelbel's Canon scrolling past the line that marks what is playing](docs/images/player.png)

- **Chords** bar by bar, with detail such as Cmaj7 and Am9
- **The sung melody** as notes, in a simple and a detailed version
- **Piano pieces**: a recording without singing is written for the right and left hand
- **Sheet music** as PDF, and MIDI files
- **The voice and the backing track** as separate audio files
- **A player** that scrolls the chords and notes in time with the recording or a piano sound

The results are estimates: good for learning a song, but not a finished score.

## Install

You need a Mac with Apple Silicon, macOS 14 or later, 2 GB of free disk space for the packages and LilyPond,
[uv](https://docs.astral.sh/uv/) and [Homebrew](https://brew.sh/).

Download or clone this repository, then run in Terminal:

    brew install lilypond
    cd path/to/chordout
    uv sync

The first songs also download about 350 MB of models, once. After that it works offline.

## Use

Run commands in the project folder. Every new Terminal window needs the `cd` first.

    cd path/to/chordout
    uv run chordout --app

![The app's page: a box to drop songs on, above the list of finished songs](docs/images/app.png)

Drop songs on the page that opens, and click one when it is finished. A 3-minute song takes about a minute and a half
on an M4 Mac. Songs are saved in `~/Music/chordout`. Press Ctrl-C in Terminal to stop the app.

| Command | What it does |
|---|---|
| `uv run chordout --app "folder"` | starts the app with another songs folder |
| `uv run chordout "song.mp3"` | converts one song, without the app |
| `uv run chordout --library "folder"` | updates the song list after you move, rename or delete songs |

Songs can be MP3, WAV, FLAC or OGG, up to 7 minutes long. Existing songs are never overwritten.

Only add song folders you made or trust. A player is a web page, so one from someone else could read your other songs
and send them away.

### The player

- **Sound**: the original song, backing track, voice, piano, or a mix of them.
- **Simple / Detailed** switches between the two versions of the melody.
- **Practise a part**: click a first and a last bar, and turn on **Loop**.
- **Sheet music** opens beside the notes, with a PDF to download.
- **Keys**: Space plays and pauses, M mutes, and the arrow keys move by bar when the strip is selected.

### Files

Each song gets its own folder:

| File | Contents |
|---|---|
| `player.html` | the player, which also works without the app |
| `chords.txt` | the chord sheet as text |
| `sheet.pdf`, `sheet.ly` | the sheet music, and its LilyPond script to correct by hand |
| `melody.mid` | the melody |
| `vocals.wav`, `instrumental.wav` | the voice, and everything else |
| `song.json` | all results as data |

The detailed melody has its own `sheet-detailed` and `melody-detailed` files. A piano piece has `piano.mid` instead of
the melody files. `library.html`, beside the song folders, lists all songs and works without the app.

## Known limits

- Chords, notes, key and tempo can be wrong. Check them by ear.
- Backing vocals, rap and heavy vibrato confuse the melody.
- The whole song gets one key and one time signature, 3/4 or 4/4. 6/8 comes out as one of those.
- Bar lines can be off after a 2/4 bar or a short pause.
- Piano pieces work best with piano recordings. Other instruments give a rough version.
- A song can take 6 to 8 GB of memory.

The [design](docs/superpowers/specs/2026-12-23-chord-sheet-design.md) explains how it works, and the
[app has its own](docs/superpowers/specs/2026-12-24-app-design.md).

## Development

    uv run pytest

Some tests need [Node.js](https://nodejs.org/) or LilyPond and are skipped without them. Keep test songs in `songs/`,
which git ignores. Never commit a `player.html` made from a song: it holds the whole recording.

## Credits

| Part | Made with |
|---|---|
| Chords | [lv-chordia](https://github.com/music-x-lab/ISMIR2019-Large-Vocabulary-Chord-Recognition) |
| Beats | [Beat This!](https://github.com/CPJKU/beat_this) |
| Voice separation | [Demucs](https://github.com/adefossez/demucs) |
| Sung notes and pitch | [GAME](https://github.com/openvpi/GAME) and [SwiftF0](https://github.com/lars76/swift-f0) |
| Piano notes | [Transkun](https://github.com/Yujia-Yan/Transkun) |
| Sheet music | [LilyPond](https://lilypond.org/) |

## Licence

[GPLv3](LICENSE). The models and packages above keep their own terms. Demucs's authors say the licence of its model is
unclear, so check that before any commercial use.
