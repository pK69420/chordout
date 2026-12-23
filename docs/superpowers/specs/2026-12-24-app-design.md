# chordout app: drop in a song, get its player

Status: written while the user slept, after "start working on the wrapper for putting in files and stuff (the library part)". Everything marked **(call)** is Claude's choice, for the user to check.

## Intent

Today each song needs a command in Terminal. The app is one page where the user drops in a song, watches it being converted, and opens it in the player. It wraps the command, the player and the library that exist; it changes none of their results.

## Goals, in order

1. Drop a file on the page, or choose one, and get a finished song in the list.
2. See what is happening: which step, what waits, and what went wrong, in plain words.
3. Open a song in the player and come back to the list.

## Non-goals for this version

- Editing notes or chords by hand. The user wants wrong notes fixed; this is the next thing to design.
- Renaming or deleting songs, playlists, links from YouTube or streaming services.
- A Mac app in the Dock, or use from another device.
- Better transcription, which the user wants later.

## Anti-goals

- Music leaving the Mac, or another website reaching the app.
- Overwriting or losing a song folder: it may hold hand corrections.
- Two conversions at once: one can take 8 GB of memory.
- Slowing down or changing `chordout song.mp3`, `library.html` or `player.html`.

## What the user sees

    $ uv run chordout --app                 songs go to ~/Music/chordout (call)
    $ uv run chordout --app FOLDER          or to a folder of their choice

The browser opens the app; Ctrl-C in Terminal stops it.

    All songs                                              [ Search titles ]
    3 songs
    +---------------------------------------------------------------+
    |  Drop songs here, or [Choose files]                           |
    |  MP3, WAV, FLAC or OGG, up to 7 minutes                       |
    +---------------------------------------------------------------+
    Bad File            can't read Bad File as audio...       [Dismiss]
    Another Song        Waiting, next in line                  [Cancel]
    New Song            Recognising chords...  0:24            [Cancel]
    -----------------------------------------------------------------
    blue-kettle         Singing and chords   Key: E minor   3:16
    green-hat           Piano, two hands     Key: D         ...

- Several files can be added at once; they wait in line and run one at a time.
- The running song is at the bottom of the line, next to the finished ones, so that it takes its place among them and nothing moves under the pointer.
- What was refused, failed or cut off by a stop stays on the page with its name and the reason until it is dismissed, also after a new start or a visit to the player. A finished song without its sheet music or audio file has such a line too.
- A finished song joins the top of the list without a reload. It doesn't open by itself **(call)**: the user may be playing another one.
- A song whose name is taken is refused with a clear line, never overwritten **(call)**.
- Reloading or closing the page changes nothing: the conversion runs in the command. Stopping the command stops the conversion and leaves no half-made song.
- The page works with the keyboard and a screen reader, in light and dark, in the player's style.

## Approaches considered

| | Trade-off |
|---|---|
| **1. A small local server in Python's standard library, and one page (chosen, call)** | Reuses the pages and the command, needs nothing new to install. Terminal must stay open |
| 2. A native Mac window (pywebview, Tauri) | Feels more like an app, but new dependencies and signing. Can wrap approach 1 later |
| 3. A folder that converts what is put in it | Least to build, but no place to show progress or errors |

## How it works

- `app.py` holds the server, the queue and the routes; `app.html` is its page. `library.html` stays an offline file without requests. Both use the same code for the rows.
- **Converting:** each song runs `chordout` in a process of its own, so its memory is given back and Cancel can stop it the way Ctrl-C does. The steps the command prints are the progress. It runs with `BROWSER=true`, so no player opens.
- **No half-made songs:** an added file goes to a hidden working folder inside the songs folder. Only when the conversion has succeeded are the song's folder and its audio file moved into place, and never over something that exists. Failed and cancelled ones are removed; the user's own file was only copied.
- **Addresses:** the page, its list as data, adding a file, cancelling a job, and the files inside song folders. "All songs" in the player leads back to the app's page.
- **Adding a file:** the browser sends the bytes as they are, with the name beside them, and the server writes them to disk in pieces. At most 1 GB **(call)**.

## Safety

- The server listens on 127.0.0.1 only, at a fixed port, or a free one if that is taken.
- Other websites can't use it: requests with another `Host` or `Origin` are refused, and changing requests need a secret that only the page has.
- File names are cut to their last part and checked; nothing outside the songs folder can be read or written, also not through links.
- The page may only talk to its own server (Content-Security-Policy).
- A page in a song folder can't use the app or read its secret, but it can open and read the other songs, so only trusted folders belong there.

## When things go wrong

- The command's own one-line errors are shown beside the song. A crash shows "Something went wrong" and the last line, and the details stay in Terminal.
- LilyPond is missing: said once at the start, before anything is added.
- The disk is full or the folder can't be written: the add fails with one line, and nothing is left.
- The app is already running for this folder: the second one says so.
- The page loses its server: it says that the app was stopped and how to start it again.

## Checking it

- Tests without models: a stand-in for the command that prints steps, succeeds, fails, crashes or hangs.
- Tests for refused hosts, origins, secrets, names and paths.
- One real song through the page, in a scratch folder, muted.
