# chordout

Turns a song into a bar-by-bar chord sheet with detailed chords such as Cmaj7 and Am9.
It also writes down the sung melody, prints both as sheet music, and separates the voice from
the instruments.

It runs on Apple Silicon Macs. Your audio stays on the Mac. The first run downloads two models.
After that it works offline. When online, it checks huggingface.co for a newer voice model.

## Install

You need [uv](https://docs.astral.sh/uv/) and [Homebrew](https://brew.sh/).

    brew install lilypond
    uv sync

## Use

    uv run chordout "My Song.mp3"

This creates a folder `My Song/` beside the MP3:

| File | Contents |
|---|---|
| `chords.txt` | the chord sheet: four bars per row, a dot for each beat on which the chord continues, with the sung notes (simple melody) below |
| `sheet.pdf` | sheet music: the simple melody on a staff, with chord names above. A bar without singing has one slash per beat |
| `sheet-detailed.pdf` | the same with the detailed melody |
| `sheet.ly`, `sheet-detailed.ly` | the LilyPond scripts behind them. Correct one by hand, then run `lilypond` on it |
| `song.json` | the same results as data, with times in seconds: `notes` is the detailed melody, `simple_notes` the simple one |
| `melody.mid` | the simple melody as piano notes |
| `melody-detailed.mid` | the detailed melody as piano notes |
| `vocals.wav` | the voice alone |
| `instrumental.wav` | everything except the voice |

The **detailed** melody is every note chordout heard. The **simple** one is easier to follow. In
the sound (`melody.mid`), the Voice line and the sheet, it leaves out short stray leaps, folds a
quick slide or ornament into a held note beside it, and joins a note that this split in two.
Repeated notes and fast runs stay as sung. On the page only, `sheet.pdf` also rounds notes to
eighth notes, while `sheet-detailed.pdf` keeps sixteenths. `melody.mid`, the Voice line and
`simple_notes` keep the real timing.

If nobody sings, there is no Voice line, no MIDI file and only one sheet. The staff then has slashes only.
If no bars are found, there is no sheet music.
If LilyPond fails, you get a warning naming the missing PDF, and every other file.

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
- The melody is an estimate too. Slides and ornaments can add short extra notes to the detailed
  version. The simple version can lose a quick note that was really meant.
- Repeated notes on one pitch with no gap between them become one long note.
- The melody is one line. Harmonies and backing vocals can confuse it.
- Notes follow the singer's own tuning, so a singer far off pitch can come out a semitone too high or low.
- The detailed sheet rounds notes to the nearest sixteenth, and closes gaps of one sixteenth between
  notes. The simple sheet rounds to the nearest eighth and keeps every eighth rest. Triplets and swing come out as sixteenths or eighths, and 6/8 songs may get another time signature. If two
  notes round to the same start, only the longer is printed, so the simple sheet can leave out
  quick notes that `melody.mid` plays.
- Very long titles are shrunk to fit on one line of the sheet music.
- Sung notes start and stop loosely, so the staff has many short notes and rests. It is a draft to
  tidy, not a finished score.
- Sharps or flats are chosen once for the whole song, so some notes have an unusual spelling, such as A# for Bb.
- Notes before the first beat or after the last are not in the sheet music.
- The file name needs an extension, such as `.mp3`.
