# chordout

Turns a song into a bar-by-bar chord sheet with detailed chords such as Cmaj7 and Am9.

It runs on Apple Silicon Macs. Your audio stays on the Mac. The first run downloads a model.

## Install

You need [uv](https://docs.astral.sh/uv/).

    uv sync

## Use

    uv run chordout "My Song.mp3"

This creates a folder `My Song/` beside the MP3:

| File | Contents |
|---|---|
| `chords.txt` | the chord sheet: four bars per row, a dot for each beat on which the chord continues |
| `song.json` | the same results as data, with times in seconds |

If the folder already exists, chordout stops and leaves it alone.

## Known limits

- Chords, bars and key are estimates. Check them by ear.
- Bars can come out uneven, and the tempo wrong, when the beat is hard to hear.
- There are no 6th or m11 chords.
- The key is one key for the whole song.
- Silent files are refused.
