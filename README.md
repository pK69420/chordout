# chordout

Turns a song (MP3, WAV, FLAC or OGG) into a bar-by-bar chord sheet with detailed chords such as Cmaj7 and Am9.
It also writes down the sung melody, prints both as sheet music, separates the voice from the instruments, and makes
a page to play along with: the chords and sung notes scroll past in time with the recording or a simple piano sound.

A recording without singing becomes a piano piece instead, written for the right and left hand.

![The player: chords and notes of Pachelbel's Canon scrolling past the line that marks what is playing](docs/images/player.png)

Your audio stays on your Mac. See [Downloads](#downloads) for what comes from the internet. The chords and notes are
estimates: a good start for learning a song, not a finished score. See [Known limits](#known-limits).

## Install

You need a Mac with Apple Silicon (M1 or later), macOS 14 or later, [uv](https://docs.astral.sh/uv/) and
[Homebrew](https://brew.sh/). uv gets Python 3.12 itself if it is missing. A song can take 6 to 8 GB of memory.

Download this repository (**Code**, then **Download ZIP**, and unpack it) or clone it with git. Then, in Terminal:

    brew install lilypond
    cd path/to/chordout
    uv sync

`path/to/chordout` is the folder with this README. The commands on this page work only from there, so every new Terminal
window needs that `cd` first.

The easiest way to start is [the app](#the-app): run `uv run chordout --app` and drop your songs on the page.

### Downloads

Installing takes 1.3 GB for the Python packages in `.venv`, from pypi.org, and up to 0.7 GB for LilyPond with
everything it needs. The chord, pitch and piano models are in those packages. The others are downloaded once, when
first needed, and the step shown says so:

| Model | Size | From | Kept in |
|---|---|---|---|
| voice (Demucs) | 84 MB | huggingface.co, or dl.fbaipublicfiles.com if that fails | `~/.cache/huggingface`, or `~/.cache/torch` |
| beat (Beat This!) | 81 MB | cloud.cp.jku.at | `~/.cache/torch` |
| note (GAME), for the first song with singing | 180 MB, 187 MB unpacked | github.com | `~/.cache/chordout` |

After that it works offline. When online, every run asks huggingface.co whether there is a newer voice model.
Nothing else is needed: a first run in which every other address was blocked worked, and a later run
asked only huggingface.co. (huggingface.co and github.com send the files from their own download servers,
under hf.co and githubusercontent.com.)

## Use

    cd path/to/chordout
    uv run chordout "path/to/My Song.mp3"

A song of about 3 minutes takes about a minute and a half on an M4 Mac, and about 6 GB of memory. When the Mac is
busy it can take 4 minutes. A piano piece of 4 minutes takes about a minute.

This creates a folder `My Song/` beside the MP3 and opens its `player.html` in your browser.
It also lists the song in `library.html`, beside the MP3: see [All songs](#all-songs).

| File | Contents |
|---|---|
| `player.html` | the player: the scrolling chords and notes, the recording, a piano sound and the sheet music in one page of 4 to 10 MB. It works offline |
| `chords.txt` | the chord sheet: four bars per row, a dot for each beat on which the chord continues, with the sung notes (simple melody) below |
| `sheet.pdf` | sheet music: the simple melody on a staff, with chord names above. A bar without singing has one slash per beat |
| `sheet-detailed.pdf` | the same with the detailed melody |
| `sheet.ly`, `sheet-detailed.ly` | the LilyPond scripts behind them. Correct one by hand, then run `lilypond` on it |
| `song.json` | the same results as data, with times in seconds: `notes` is the detailed melody, `simple_notes` the simple one. `start` and `end` of a note are on the beat grid, `heard` has its times as sung |
| `melody.mid` | the simple melody as piano notes |
| `melody-detailed.mid` | the detailed melody as piano notes |
| `vocals.wav` | the voice alone |
| `instrumental.wav` | everything except the voice |

Both melodies follow the sung syllables, so a pitch repeated on a new syllable is a new note. The **detailed**
one also has quick slides and ornaments as notes of their own. The **simple** one is easier to follow: it
starts a new note only where the model is surer of one, and a note under 0.16 s that only slides into or out of a
neighbour within 2 semitones, without a new syllable, becomes part of it. Detailed does that only under 0.08 s.
Both leave out short, far leaps where the pitch was unsure.

A voice often slides up into a note, dips inside it or falls away at its end. So a note gets the pitch the voice
reaches: the middle pitch of the half of the note where it is highest, without the first and last fifth. A note that is
held for most of its time and only rises at its end keeps the held pitch, and one with normal vibrato gets the middle
of the vibrato. If that pitch is outside the chord, but the voice first rested on a note of the chord or slid down to
one, the note of the chord is written.

A pitch outside the key and the chord at that moment is written only if it is sung clearly: the middle pitch of the
whole note is within a quarter of a semitone of it, and about half of the note stays within half a semitone. A note
under about 0.1 s must stay there all the time, and one under 0.08 s is too short to tell. Otherwise the note becomes
the nearest one that belongs. If too much of the singing is clearly outside the
estimated key, each pitch simply goes to the nearest semitone.

Where a phrase of the melody repeats, the repeats vote on each note. If at least 60% of them, and at least two, have the
same pitch, the others are written that way too, however far off they are. A note where the voice only slides has no
vote while the others can decide. Like bars inside one phrase vote together. A note held clearly on its own pitch
stays, and so does one that the repeats of its own bar agree on, such as a different ending. A phrase that comes back a semitone
higher or lower, as in a last chorus in a new key, does not count as a repeat of the earlier ones.

The time signature is guessed for the whole song, 3/4 or 4/4, and shown as an estimate. Each note is moved to
the nearest sixteenth, or to a triplet where a stretch of the song is sung in triplets. If two notes land on the
same step, they share it as 32nds; none is dropped or merged. A note also stays with its chord: one that spills
a little into the next chord is cut there, and one that starts slightly early starts with the chord. A note that
really carries on through the change stays whole. The sheets, the MIDI files, the strip and the piano sound all
use these notes. If no bars are found, notes keep the times as sung.

### All songs

`library.html` lists every finished song in its folder, newest first, with its key, tempo and length, and whether it is
**Singing and chords**, **Piano, two hands** or **Chords only**. Keep your MP3s in one folder and bookmark this page:
it is the place to start from. Type in the search box to find a title, and click a song to open its player.
**All songs**, above the title in the player, leads back. It works offline.

After you move, rename or delete song folders, make the list again. This converts nothing:

    uv run chordout --library "path/to/folder"

- Every finished conversion updates the page. Reload it if it was open.
- The page shows the title from `song.json`, so a renamed folder keeps the song's title.
- A folder whose `song.json` can't be read is left out, with a message.
- If the folder has a `library.html` that chordout didn't make, it stays as it is, and you get a message.
- Players made before this feature work from the list but have no **All songs** link. Neither does a player moved out of
  its song folder. If you move a whole song folder away, its link leads nowhere until you list the songs in the new
  place. In a renamed folder, the link is there only if you come from the list.

### The app

    cd path/to/chordout
    uv run chordout --app

![The app's page: a box to drop songs on, above the list of finished songs](docs/images/app.png)

This opens a page in your browser. Drop songs anywhere on it, or choose them with the button; several at once is fine.
They are converted one at a time, and the page shows the step and the time so far. A finished song takes its place at the
top of the list, where you click it to open its player. **All songs** in the player leads back, and your search is kept.
Songs go to `~/Music/chordout`, which is made if it is missing. For another folder:

    uv run chordout --app "path/to/folder"

- The file you add is only copied. When a song is finished, its folder and the copy are both in the songs folder, just as
  if you had run the command there, and `library.html` lists it too.
- You can cancel a song at any point: while it is added, waiting or being converted. Once a song is in the
  line, closing or reloading the page changes nothing. While one still says "Adding...", the browser asks before it leaves the page.
- The next song to be finished is the lowest in the line, just above the finished ones.
- What can't be added, such as a folder or a file that isn't audio, says why beside its name until you dismiss it. It is
  still there when you come back from a song, as long as you use the same browser tab.
- If a song is finished but its sheet music could not be made, or its audio file could not be put beside it, a line above
  the finished songs says so until you dismiss it.
- To stop the app, press Ctrl-C in its Terminal window, or close that window. This stops the conversion too, usually at
  once and after 10 seconds at most. Nothing half-made is left. An open page keeps the names of the
  songs that were not finished, so you know what to add again.
- Nothing is ever overwritten. A file is refused if its name is taken in the songs folder, also if it differs only in
  capitals or in its extension.
- A file can be up to 1 GB. The limits on length and format are the same as for the command, and are checked when you add it.
- Only this Mac can reach the page, and other websites can't use it. Another account on the same Mac could open it while
  the app runs.
- Only put song folders in it that you made or trust. A song's player is a web page, so a folder from someone else can
  hold one that reads your other songs and sends them away.
- The address stays the same unless another program uses it. A page left open says when the app was stopped, and
  works again by itself once it is started at the same address.
- Only one app can run for each folder. Two apps for two folders can convert at the same time, which can take 16 GB of
  memory, so run one. If the app itself is killed, starting it again can fail for up to a few minutes, until its last
  conversion has ended.

### The player

- The song moves past a fixed line. What touches the line is what you hear: the chord and the sung note
  there light up. Chords are as wide as they last, and higher notes sit higher.
- **Sound**, one of seven. You can change it while it plays. The recording loads when you first choose it.
  - **Backing track** (no voice), **Original song**, **Voice only** or **No sound**.
  - **Piano melody**: the notes and chords on piano. **Melody** and **Chords** turn each part on or off. They are greyed out for the other sounds.
  - **Backing + melody**: the sung notes on piano over the original backing track.
  - **Voice + chords**: the original voice over the chords on piano.
- **Volume**: the slider sets it for every sound, and the speaker button or M mutes. The browser remembers the level for
  the next song, if it allows that. Muting and levels under 20% aren't remembered, so a song never opens silent.
- Drag or scroll the strip sideways to look ahead or back, and click a point to play from there.
  Pause keeps your place. The button beside Play goes back to the start.
- Under the strip is the whole song. Click a first and a last bar to pick a section, in either order.
  A third click starts over. With nothing picked, Play covers the whole song. Picking bars stops the sound.
  Clicking the strip outside the section goes back to the whole song.
- **Loop** repeats the section.
- **Simple / Detailed** changes the notes on the strip, the melody on piano and the sheet music, also while it plays.
- **Sheet music**, at the top right, opens the pages beside the strip, with **Download PDF**. Escape closes it.
- Space plays and pauses, and so does P. If you use Tab to get to a button or checkbox, Space works that
  instead, and P still plays and pauses. On the strip, the arrow keys go to the next or previous bar, and Home and End
  to the first and last. Everything else works from the keyboard too.
- If your Mac is set to reduce motion, the strip steps from bar to bar instead of scrolling.
- Bars have the same numbers as in the sheet music.

### Without singing: a piano piece

If nobody sings, the whole recording is written down as a piano piece with a right and a left hand:

- `chords.txt` has a Right and a Left line, two bars per row. Notes in brackets are played together: `(D4 F#4)`.
- `sheet.pdf` is a piano staff, treble and bass, with the chord names above. There is one version of it.
- `piano.mid` replaces the melody files. It has two tracks, Right hand and Left hand.
- `song.json` has the notes under `right` and `left`; `notes` and `simple_notes` are empty.
- The player shows both hands, the left one with outlined notes, and offers Original song, Piano and No sound.
  With the piano, **Right hand** and **Left hand** turn each hand on or off, to practise one while the other plays.

The hands are split at a pitch that moves with the music, so that neither hand has to reach too far. A note lasts
until the next one in its hand if that comes within four beats, as it would be written. The tune at the top of the
right hand and the bass at the bottom of the left stay held when they sound on over quicker notes. A note inside a hand
stays held only if it sounds on for a full beat, because fingers often just overlap there. A hand has at most two
lines at once; where the recording has more, the later ones are cut short.

This is made for piano recordings. Other instruments, such as a guitar or a band without a singer, give only
a rough piano version. If no notes are found, you get the chords only: slashes on the staff, and piano chords in the player.

If no bars are found, there is no sheet music, and you pick chords instead of bars in the player.
If LilyPond fails, you get a warning naming the missing PDF, and every other file.

If the folder already exists, chordout stops and leaves it alone.

## Known limits

- Chords, bars and key are estimates. Check them by ear.
- Chords are read from the audio without the voice, and the key is worked out from those chords.
- Uneven beats are evened out, but never split faster than 140 BPM. The tempo can still be wrong
  (for example half or double) when the beat is hard to hear.
- A gap of more than four beats in the beats found, such as a long pause, is filled with beats as long as those around
  it. A bar in it can be short, so that the bars after it start where they were heard.
  After a gap of just over four beats, up to four and a half, the bar lines can still be off; the notes stay in place.
- The time signature is 3/4 or 4/4 for the whole song, so 6/8 comes out as one of them. Beat 1 keeps its place
  unless about 10 more bars agree on another. After a 2/4 bar or a slipped beat, the bars are therefore wrong
  if fewer than that follow, or if fewer than about 20 follow before beat 1 returns to its old place.
- In some songs the beat model can't tell beat 1 from beat 3. The bars then start with the first chord, and are
  half a bar off if the song starts on beat 3 or has a 2/4 bar.
- There are no 6th or m11 chords.
- In a piano piece, about 1 note in 100 is extra, often an octave above a real one. Where the hands come close or cross,
  notes can go to the wrong hand: about 1 in 100 on an easy piece, 1 in 15 on average in classical scores.
  In very legato playing, where each note rings on into the next, some notes are written as held too long.
  Triplets in one hand against plain notes in the other come out wrong, and the pedal and loudness are not written.
  If the notes are heard more than a tenth of a beat late (over 58 ms at 104 BPM), that is corrected only where
  the beats clearly carry the most notes, and never beyond 100 ms or a quarter of a beat.
- The key is one key for the whole song.
- Silent files are refused, and so are recordings shorter than a second.
- Recordings longer than 7 minutes are refused, because reading the chords needs memory for the whole length at once.
  7 minutes took 8.2 GB and a little over 4 minutes; 10 minutes made a Mac with 16 GB swap. Cut a longer one into parts first.
- M4A and other formats can't be read. Convert them to MP3, WAV, FLAC or OGG first.
- The melody is an estimate too. Slides and ornaments can add short extra notes to the detailed
  version. The simple version can lose a quick note that was really meant, such as a very fast
  syllable sung without a break in the voice.
- A wrong high or low note can still slip in, and a real one that is short and unclear can be left out.
- Some syllables are missed, and some notes are cut in two where nothing new is sung.
- The melody is one line. Harmonies and backing vocals can confuse it.
- Notes follow the singer's own tuning, so a singer far off pitch can come out a semitone too high or low.
  Rap and speech have no tuning to follow, so their notes are only roughly right.
- Blue notes and other pitches meant to lie between two semitones are written as the one in the key or chord. A note
  outside both that is under 0.08 s, slid through, sung a little off or sung with vibrato wider than about 0.6
  semitone to each side is lost the same way.
- Vibrato wider than about 0.6 semitone to each side can put a note under 0.4 s in the key one step too high.
- A voice that starts above a note and falls into it can be written a note too high, most easily if it starts on a note
  of the chord.
- Small differences between verses can be evened out: where one repeat of a phrase has another note on purpose, it can
  be written like the other repeats unless it is held clearly. A mistake that most repeats share can spread to the others.
  Around a key change of a semitone, a few notes can still be pulled into the old key if the singing is unsteady.
- Notes are usually moved by less than 50 ms, so small pushes and delays in the singing are lost; `heard` in
  `song.json` and the recording have them. A gap of a sixteenth or less between notes is closed. Swing comes out
  as sixteenths or triplets, and triplet sixteenths as plain ones.
- Very long titles are shrunk to fit on one line of the sheet music.
- Sung notes start and stop loosely, so the staff has many short notes and rests. It is a draft to
  tidy, not a finished score.
- Sharps or flats are chosen once for the whole song, so some notes have an unusual spelling, such as A# for Bb.
- Where notes lie before the first beat found or after the last, beats of the usual length are added for them.
  Those can be off if the tempo is different there.
- The file name needs an extension, such as `.mp3`.

## Development

    uv run pytest

The tests never download or run a model. Those for the pages need [Node.js](https://nodejs.org/) and those that draw
sheet music need LilyPond; without them they are skipped. `uv build` makes the package.

The code is in `src/chordout/`. How it works and why is in the designs of
[the converter and player](docs/superpowers/specs/2026-12-23-chord-sheet-design.md) and
[the app](docs/superpowers/specs/2026-12-24-app-design.md). `CLAUDE.md` has the project's rules, for people and for
Claude Code, which wrote most of the code.

Keep songs you test with in `songs/`, which git ignores. Don't commit a song or its results: a `player.html` holds the
whole recording.

## Credits

| Part | Made with |
|---|---|
| Chords | [lv-chordia](https://github.com/music-x-lab/ISMIR2019-Large-Vocabulary-Chord-Recognition) by Music X Lab (MIT licence) |
| Beats and bars | [Beat This!](https://github.com/CPJKU/beat_this) by CPJKU (MIT licence) |
| Separating the voice | [Demucs](https://github.com/adefossez/demucs), model `htdemucs` (code: MIT licence; model: see below) |
| Sung notes | [GAME](https://github.com/openvpi/GAME) 1.0.3 medium by Team OpenVPI (MIT licence) |
| Sung pitches | [SwiftF0](https://github.com/lars76/swift-f0) (MIT licence) |
| Notes of piano pieces | [Transkun](https://github.com/Yujia-Yan/Transkun) 2.0.1 by Yujia Yan (MIT licence) |
| Sheet music | [LilyPond](https://lilypond.org/), installed separately |

## Licence

Copyright (C) 2026 Nattapat Chantarojsiri

chordout is free software under the [GNU General Public License, version 3](LICENSE). You may use, change and share it.
If you share it, changed or not, you must do so under the same licence and with its source code. It comes without any
warranty.

The models and packages above are not part of this repository and
keep their own terms. The authors of Demucs say the licence of its model is not clear, because some of the music it
learned from was for research only. Check that before any commercial use.

The songs you convert, and the sheets and recordings made from them, stay under the copyright of those songs.
