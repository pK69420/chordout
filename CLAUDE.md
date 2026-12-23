# chordout

Turns an MP3 into a bar-by-bar chord sheet with detailed chords (Cmaj7, Am9), with
the sung melody as a second line of notes. A recording without singing becomes a piano
piece for the right and left hand. Also makes LilyPond sheet music, a browser
player that scrolls the chords and notes in time with the recording or a simple piano sound,
a MIDI melody, and the isolated voice and instrumental as audio.

- Design: `docs/superpowers/specs/2026-12-23-chord-sheet-design.md`
- Plan: `docs/superpowers/plans/2026-12-23-chord-sheet.md`

**Status:** the first version is built: chord sheet, separated audio, melody, piano pieces, sheet music, player and song library.
The app that converts added songs works too, as in `docs/superpowers/specs/2026-12-24-app-design.md`.
**Next feature:** correcting notes by hand. It needs its own design first.

The melody has two versions: detailed (keeps quick slides and ornaments) and simple (easier to follow, the default).
`split_notes` in `models.py` finds the notes of both; they differ in how sure the model must be of a note edge.
`transcribe` in `melody.py` cuts them at new attacks, gives them their pitch and joins transitions inside a syllable.
Then `repeats.py` lets the repeats of a phrase agree on a note they differ on by a semitone.
For a piano piece, `piano.py` divides the notes over the hands and gives them their written lengths.

## Tech stack

Python 3.12 and `uv`, on Apple Silicon. `lv-chordia` (chords), `beat-this` (beats and
bars), `demucs` (voice separation), GAME (sung notes, an ONNX model downloaded
from GitHub and run with `onnxruntime`), `swift-f0` (sung pitch), `transkun` (piano notes), `librosa` (reading audio, attacks), `pretty_midi`, `pytest`.
LilyPond 2.26 from Homebrew (the PyPI package is old and Intel-only). The player is one
HTML file with plain JS and Web Audio; `player.py` joins it from `player.html`, `.css` and `.js`.
`library.py` makes `library.html`, the page that lists the songs of a folder, in the player's style.
The app's page has the same rows, `library.css` and `library.js`.
`app.py` is the app: a local server from the standard library, with `app.html` as its page. It runs the command for each song.

## Commands

- Install: `brew install lilypond`, then `uv sync`
- Run: `uv run chordout "song.mp3"` (opens the player; put `BROWSER=true` in front to prevent that)
- List a folder's songs again: `uv run chordout --library FOLDER` (writes its `library.html`)
- Start the app: `uv run chordout --app [FOLDER]` (songs go to `~/Music/chordout` by default; Ctrl-C stops it)
- Test: `uv run pytest`
- Build: `uv build`

## Conventions

- Only `src/chordout/models.py` imports the model packages or touches GAME, inside functions.
- Naming, layout, note-splitting and LilyPond script writing are pure functions. Write their tests first.
- All times are in seconds.
- Work on the `chord-sheet` branch, not `main`.
- Ponytail: use the `ponytail:ponytail` skill only when coding (writing, fixing,
  refactoring or reviewing code). Otherwise treat it as off, including for
  brainstorming, design, planning, docs and questions, even if a startup hook
  turned it on.

## Don't

- Upload the user's audio anywhere. Only models may be downloaded.
- Overwrite an existing output folder; it may hold hand corrections.
- Download or run models in automated tests.
- Simplify detailed chords to major/minor to look more accurate.
- Commit audio files.
- Add JS libraries to any page, or a server or network requests to the player or `library.html`. Only the app's page talks to its own local server.
- Add live transcription or instrument sorting without a new design, or go beyond the app's design.
