# chordout

Turns an MP3 into a bar-by-bar chord sheet with detailed chords (Cmaj7, Am9), with
the sung melody as a second line of notes. Also makes LilyPond sheet music, a browser
player that plays any section on a simple piano sound, a MIDI melody, and the isolated
voice and instrumental as audio.

- Design: `docs/superpowers/specs/2026-12-23-chord-sheet-design.md`
- Plan: `docs/superpowers/plans/2026-12-23-chord-sheet.md`

**Status:** design and plan approved, including sheet music and the player. Nothing built
yet. Build the plan with
superpowers:subagent-driven-development, only when the user says to start.
**Next feature:** play-along with the original recording. It needs its own design first.

## Tech stack

Python 3.12 and `uv`, on Apple Silicon. `lv-chordia` (chords), `beat-this` (beats and
bars), `demucs` (voice separation), `librosa` (pitch, key), `pretty_midi`, `pytest`.
LilyPond 2.26 from Homebrew (the PyPI package is old and Intel-only). The player is one
HTML file with plain JS and Web Audio.

## Commands (not yet verified: remove this note once they have been run)

- Install: `brew install lilypond`, then `uv sync`
- Run: `uv run chordout "song.mp3"`
- Test: `uv run pytest`
- Build: `uv build`

## Conventions

- Only `src/chordout/models.py` imports the three model packages, inside functions.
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
- Add JS libraries, a server or network requests to the player.
- Add live transcription, instrument sorting or play-along without a new design.
