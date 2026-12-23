# chordout

Turns a song into a bar-by-bar chord sheet with detailed chords such as Cmaj7 and Am9.
It also writes down the sung melody and separates the voice from the instruments.

It runs on Apple Silicon Macs. Your audio stays on the Mac. The first run downloads two models.
After that it works offline. When online, it checks huggingface.co for a newer voice model.

## Install

You need [uv](https://docs.astral.sh/uv/).

    uv sync

## Use

    uv run chordout "My Song.mp3"

This creates a folder `My Song/` beside the MP3:

| File | Contents |
|---|---|
| `chords.txt` | the chord sheet: four bars per row, a dot for each beat on which the chord continues, with the sung notes below |
| `song.json` | the same results as data, with times in seconds |
| `melody.mid` | the sung melody as piano notes |
| `vocals.wav` | the voice alone |
| `instrumental.wav` | everything except the voice |

If nobody sings, there is no Voice line and no `melody.mid`.

If the folder already exists, chordout stops and leaves it alone.

## Known limits

- Chords, bars and key are estimates. Check them by ear.
- Chords are read from the audio without the voice, and the key is worked out from those chords.
- Uneven beats and half bars are evened out, but beats are never split faster than 140 BPM. Bars
  can still come out uneven, and the tempo wrong (for example half or double), when the beat is
  hard to hear.
- There are no 6th or m11 chords.
- The key is one key for the whole song.
- Silent files are refused.
- The melody is an estimate too. Slides and ornaments can add short extra notes.
- Repeated notes on one pitch with no gap between them become one long note.
- The melody is one line. Harmonies and backing vocals can confuse it.
- Notes follow the singer's own tuning, so a singer far off pitch can come out a semitone too high or low.
- The file name needs an extension, such as `.mp3`.
