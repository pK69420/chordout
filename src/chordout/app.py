"""The app: a local web server that converts added songs one at a time and lists them with their players."""

import errno
import fcntl
import itertools
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import webbrowser
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import SimpleQueue
from urllib.parse import parse_qs, unquote

from chordout import cli
from chordout.library import app_html, is_song, list_songs

COMMAND = [sys.executable, str(Path(sys.executable).with_name("chordout"))]
WORK = ".chordout-app-"     # the start of a working folder's name; tempfile adds 8 characters
PORT = 24673                # CHORD on a phone; the browser keeps the player's volume for each port
LARGEST = 1 << 30           # bytes in an added file
PIECE = 1 << 20
PATIENCE = 10               # seconds a conversion gets to stop by itself


# What the player needs and no more, so that a file in a song folder can't use the app.
POLICY = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
          "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


class Refused(Exception):
    """A request that can't be met: the HTTP status, and one line for the user."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(eq=False)
class Job:
    id: str
    name: str
    work: Path                  # its hidden folder
    state: str = "adding"       # then "waiting", "running" and perhaps "failed", also if only a part of the song did
    step: str = ""
    error: str = ""
    started: float | None = None
    ended: float | None = None
    process: subprocess.Popen | None = None
    cancelled: bool = False
    over: threading.Event = field(default_factory=threading.Event)

    @property
    def audio(self) -> Path:
        return self.work / "song" / self.name

    def public(self) -> dict:
        seconds = 0 if self.started is None else int((self.ended or time.monotonic()) - self.started)
        return {"id": self.id, "name": self.name, "state": self.state, "step": self.step,
                "seconds": seconds, "error": self.error}


_decoding = threading.Lock()    # decoding a file takes memory, and hides what this process writes to stderr


def _log(text: str) -> None:
    with _decoding, suppress(OSError):     # the Terminal window may be gone
        print(text, file=sys.stderr, flush=True)


def _key(name: str) -> str:
    """Equal for names that a Mac disk takes for the same one."""
    return unicodedata.normalize("NFD", name).casefold()


def _file_name(query: str) -> str:
    """The last part of the name in the query, if a song can have it."""
    try:
        sent = parse_qs(query, errors="strict").get("name", [""])[0]
    except ValueError:
        raise Refused(400, "the file name can't be read") from None
    name = unicodedata.normalize("NFC", sent.rpartition("/")[2])
    if not name:
        raise Refused(400, "the file has no name")
    if name.startswith("."):
        raise Refused(400, "the file name can't start with a dot")
    if any(unicodedata.category(character) == "Cc" for character in name):
        raise Refused(400, "the file name has characters that can't be used, such as a line break")
    if not Path(name).suffix:
        raise Refused(400, f"{name} has no extension; add one, such as .mp3")
    return name


def _put_beside(source: Path, target: Path) -> None:
    """Give a file a second name, or a copy where the disk can't do that. Fails if the target exists."""
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:
        # shortcut: a power loss during the copy leaves a cut-off file with the real name; the song itself is whole.
        with source.open("rb") as old, target.open("xb") as new:
            try:
                shutil.copyfileobj(old, new)
            except OSError:
                with suppress(OSError):
                    if os.path.samestat(os.fstat(new.fileno()), target.stat()):
                        target.unlink()
                raise


class App:
    """The songs folder, the jobs in line and the one thread that converts them."""

    def __init__(self, folder: Path):
        self.folder = folder.resolve()
        # On the folder itself, so no lock file can be left behind.
        self.lock = os.open(self.folder, os.O_RDONLY)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.lock)
            raise cli.InputError(f"the app is already running for {folder}, or still stopping; "
                                 "use its page, or stop it with Ctrl-C in its Terminal window") from None
        for left in self.folder.iterdir():
            # With the lock held, nobody uses these any more.
            if re.fullmatch(re.escape(WORK) + "[a-z0-9_]{8}", left.name):
                shutil.rmtree(left, ignore_errors=True)     # it doesn't follow links
        self.jobs: list[Job] = []
        self.ids = itertools.count(1)
        self.closed = False
        self.changed = threading.Condition()    # also guards the jobs and their processes
        self.update_library()
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    # For the requests

    def state(self) -> dict:
        with self.changed:      # before the songs, so that a song is never in neither
            jobs = [job.public() for job in self.jobs if job.state != "adding"]
        try:
            songs = [{"folder": folder, "title": title, "facts": facts}
                     for folder, title, facts in list_songs(self.folder)[0] if self.file(folder, "player.html")]
        except OSError as error:
            raise Refused(500, f"can't read the songs folder {self.folder}: {error.strerror}") from error
        return {"jobs": jobs, "songs": songs}

    def file(self, song: str, name: str) -> Path | None:
        """A file in a finished song folder, but no links."""
        if any(not part or part.startswith(".") or "/" in part or "\0" in part for part in (song, name)):
            return None
        path = self.folder / song / name
        return path if os.path.realpath(path) == str(path) and os.path.isfile(path) and is_song(path.parent) else None

    def add(self, name: str, pieces: Iterable[bytes]) -> dict:
        """Save a file and put it in line."""
        job = None
        try:
            job = self._reserve(name)
            with job.audio.open("wb") as file:
                for piece in pieces:
                    file.write(piece)
            with _decoding:
                cli._load(job.audio)
            with self.changed:
                if self.closed:
                    raise Refused(503, "the app is stopping")
                job.state = "waiting"
                self.changed.notify()
                return job.public()
        except cli.InputError as error:
            raise Refused(422, self._short(job, str(error))) from error
        except OSError as error:
            if error.errno == errno.ENAMETOOLONG:
                raise Refused(400, "the file name is too long") from error
            raise Refused(507, f"can't save {name}: {error.strerror or error}") from error
        finally:
            if job and job.state == "adding":
                self._remove(job)

    def cancel(self, id: str) -> bool:
        """Stop, take out of line or dismiss. False if there is no such job."""
        with self.changed:
            job = next((job for job in self.jobs if job.id == id and job.state != "adding"), None)
            if not job:
                return False
            if running := job.state == "running":
                if not job.cancelled:       # a second Ctrl-C would interrupt its cleaning up
                    job.cancelled, job.step = True, "Stopping..."
                    self._signal(job, signal.SIGINT)
            else:
                self.jobs.remove(job)
        if not running:
            self._remove(job)
        elif not job.over.wait(PATIENCE):
            with self.changed:
                self._signal(job, signal.SIGKILL)
            job.over.wait()
        return True

    def close(self) -> None:
        """Stop the conversion and leave only finished songs."""
        with self.changed:
            self.closed = True
            running = [job.id for job in self.jobs if job.state == "running"]
            self.changed.notify()
        for id in running:
            self.cancel(id)
        self.worker.join()
        for job in list(self.jobs):
            self._remove(job)
        os.close(self.lock)

    def _reserve(self, name: str) -> Job:
        names = {_key(name), _key(Path(name).stem)}
        with self.changed:
            if self.closed:
                raise Refused(503, "the app is stopping")
            taken = {_key("library.html"), *(_key(path.name) for path in self.folder.iterdir())}
            if names & taken:
                raise Refused(409, f"{name} or a song with that name is already in the songs folder; "
                                   "rename the file, or move the other one first")
            if any(names & {_key(job.name), _key(Path(job.name).stem)} for job in self.jobs if job.state != "failed"):
                raise Refused(409, f"{name} or a song with that name is already being added")
            job = Job(str(next(self.ids)), name, Path(tempfile.mkdtemp(dir=self.folder, prefix=WORK)))
            job.audio.parent.mkdir()
            (job.work / "tmp").mkdir()
            self.jobs.append(job)
            return job

    def _remove(self, job: Job) -> None:
        with self.changed:
            if job in self.jobs:
                self.jobs.remove(job)
        shutil.rmtree(job.work, ignore_errors=True)

    def _short(self, job: Job, text: str) -> str:
        """Without the hidden folder, which means nothing to the user."""
        return text.replace(f"{job.audio.parent}/", "")

    # For the worker

    def _signal(self, job: Job, number: int) -> None:
        """To the conversion and its children. Call it with the lock, so that its number is still its own."""
        if job.process and job.process.returncode is None:
            with suppress(ProcessLookupError, PermissionError):     # only just ended
                os.killpg(job.process.pid, number)

    def _work(self) -> None:
        while job := self._next():
            error = ""
            try:
                error = self._convert(job)
            except FileExistsError as problem:
                error = f"{Path(problem.filename).name} already exists in the songs folder; move or rename it first"
            except Exception as problem:
                _log(traceback.format_exc())
                error = f"Something went wrong: {problem}"
            finally:
                shutil.rmtree(job.work, ignore_errors=True)
                with self.changed:
                    if error and not job.cancelled:
                        job.state, job.step, job.error, job.ended = "failed", "", error, time.monotonic()
                    else:
                        self.jobs.remove(job)
                job.over.set()

    def _next(self) -> Job | None:
        def waiting():
            return next((job for job in self.jobs if job.state == "waiting"), None)
        with self.changed:
            self.changed.wait_for(lambda: self.closed or waiting())
            if self.closed:
                return None
            job = waiting()
            job.state, job.step, job.started = "running", "Starting...", time.monotonic()
            return job

    def _convert(self, job: Job) -> str:
        """Run the command and move its results into place. Returns what went wrong or is missing."""
        # Its temporary files go in the working folder too, so none are left if it has to be killed.
        environment = os.environ | {"BROWSER": "true", "TMPDIR": str(job.work / "tmp")}
        with self.changed:
            if job.cancelled:
                return ""
            # A group of its own, to stop it with its children. It holds the lock too, in case it outlives the app.
            job.process = process = subprocess.Popen(
                [*COMMAND, str(job.audio)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", env=environment, process_group=0, pass_fds=(self.lock,))
        lines = []
        reader = threading.Thread(target=self._read, args=(job, lines), daemon=True)
        reader.start()
        while not self._ended(process):     # not the end of the output, which a child can keep open
            time.sleep(.05)
        reader.join(1)
        if job.cancelled:
            return ""
        told = [line for line in lines if line.startswith("chordout: ")]
        if process.returncode == 0:
            if told:
                _log(self._short(job, "\n".join(lines)))
            missing = []
            if sheets := re.findall(r"^chordout: no sheet music (\S+), LilyPond failed", "\n".join(told), re.MULTILINE):
                missing.append(f"LilyPond could not make its {' and '.join(sheets)} (more in Terminal).")
            if problem := self._publish(job):
                missing.append(f"its audio file could not be put in the songs folder ({problem}).")
            return f"The song is finished, but {' Also, '.join(missing)}" if missing else ""
        _log("\n".join(lines))
        if process.returncode == 1 and told and not any(line.startswith("Traceback ") for line in lines):
            return self._short(job, told[-1].removeprefix("chordout: "))
        last = lines[-1] if lines else f"it stopped with code {process.returncode}"
        return f"Something went wrong: {last} (more in Terminal)"

    def _read(self, job: Job, lines: list[str]) -> None:
        with job.process.stdout as output:
            for line in map(str.strip, output):
                if line:
                    lines.append(line)
                if line.endswith("...") and not job.cancelled:
                    job.step = line

    def _ended(self, process: subprocess.Popen) -> bool:
        with self.changed:
            if process.poll() is None:
                return False
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)      # children it left behind
            return True

    def _publish(self, job: Job) -> str:
        """Returns why the audio file is not beside the song."""
        result = job.audio.with_suffix("")
        with self.changed:
            if job.cancelled:
                return ""
            target = self.folder / result.name
            target.mkdir()              # fails if it exists
            try:
                result.rename(target)   # replaces only an empty folder
            except OSError:
                with suppress(OSError):
                    target.rmdir()
                raise
        problem = ""
        try:        # second, because the song is whole without it
            _put_beside(job.audio, self.folder / job.name)
        except OSError as error:
            problem = error.strerror or str(error)
            _log(f"chordout: {job.name} is not in the songs folder with its song: {problem}")
        self.update_library()
        return problem

    def update_library(self) -> None:
        try:
            cli._update_library(self.folder)
        except OSError as error:        # the songs themselves are safe
            _log(f"chordout: the library page is not updated: {error}")


class Server(ThreadingHTTPServer):
    def __init__(self, app: App):
        try:
            super().__init__(("127.0.0.1", PORT), Handler)
        except OSError:     # taken
            super().__init__(("127.0.0.1", 0), Handler)
        self.app = app
        self.secret = secrets.token_urlsafe()
        self.host = f"127.0.0.1:{self.server_port}"

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exception(), (ConnectionError, TimeoutError)):    # the browser may leave any time
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 30        # seconds without any data
    left = 0            # bytes of the body still to read

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_PUT(self) -> None:
        self._answer(self._put, changes=True)

    def do_DELETE(self) -> None:
        self._answer(self._delete, changes=True)

    def log_message(self, *args) -> None:
        pass

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """For what http.server refuses itself. Its own page has no policy, so a song page could use the app from there."""
        self._send_json(code, {"error": message or HTTPStatus(code).phrase})

    def _answer(self, answer: Callable[[], None], changes: bool = False) -> None:
        with suppress(Refused):
            self.left = self._length()
        try:
            # Another website can point its own name at this address, so the name counts too.
            if self.headers.get_all("Host") != [self.server.host]:
                raise Refused(403, "wrong address")
            own = f"http://{self.server.host}"
            if self.headers.get("Origin", own) != own:
                raise Refused(403, "other websites can't use the app")
            # Reading needs no secret, but a page that sends an old one has to hear it.
            secret = self.headers.get("X-Chordout", "" if changes else self.server.secret)
            if not secrets.compare_digest(secret.encode(), self.server.secret.encode()):
                raise Refused(403, "this page is from an earlier start of the app; reload it")
            answer()
        except Refused as refusal:
            # A browser shows the answer only after it has sent everything.
            with suppress(Refused):
                for _ in self._pieces():
                    pass
            self._send_json(refusal.status, {"error": str(refusal)})

    def _get(self) -> None:
        path = self.path.partition("?")[0]
        if path in ("/", "/library.html"):      # players link to ../library.html
            state = None
            with suppress(Refused):     # the page asks again, and shows why
                state = self.server.app.state()
            page = app_html(self.server.secret, LARGEST, state)
            self._head(200, "text/html", len(page := page.encode()), app=True)
            self.wfile.write(page)
        elif path == "/state":
            self._send_json(200, self.server.app.state())
        else:
            parts = [unquote(part) for part in path.split("/")]
            found = self.server.app.file(*parts[1:]) if len(parts) == 3 and not parts[0] else None
            try:
                file = found and found.open("rb")
            except OSError:
                file = None
            if not file:
                raise Refused(404, "not found")
            with file:
                self._head(200, mimetypes.guess_type(found)[0] or "application/octet-stream",
                           os.fstat(file.fileno()).st_size)
                shutil.copyfileobj(file, self.wfile)

    def _put(self) -> None:
        path, _, query = self.path.partition("?")
        if path != "/songs":
            raise Refused(404, "not found")
        self._length()
        self._send_json(201, self.server.app.add(_file_name(query), self._pieces()))

    def _length(self) -> int:
        length = self.headers.get("Content-Length")
        if length is None or "Transfer-Encoding" in self.headers:
            raise Refused(411, "the size of the file is missing")
        if not re.fullmatch("[0-9]{1,18}", length):
            raise Refused(400, "the size of the file is not a number")
        if int(length) > LARGEST:
            raise Refused(413, "the file is larger than 1 GB")
        return int(length)

    def _pieces(self) -> Iterator[bytes]:
        """The rest of the body."""
        while self.left:
            try:
                piece = self.rfile.read(min(PIECE, self.left))
            except OSError:     # too slow, or gone
                piece = b""
            if not piece:
                self.left = 0
                raise Refused(400, "the upload stopped before the end of the file")
            self.left -= len(piece)
            yield piece

    def _delete(self) -> None:
        start, _, id = self.path.rpartition("/")
        if start != "/jobs" or not self.server.app.cancel(id):
            raise Refused(404, "not found")
        self._head(204)

    def _send_json(self, status: int, content: dict) -> None:
        body = json.dumps(content).encode()
        self._head(status, "application/json", len(body))
        self.wfile.write(body)

    def _head(self, status: int, kind: str | None = None, length: int = 0, app: bool = False) -> None:
        self.send_response(status)
        if kind:
            self.send_header("Content-Type", f"{kind}; charset=utf-8" if kind.startswith("text/") else kind)
            self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        # Other websites can't put the pages in a frame, load the files or have their kind guessed.
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'" if app else POLICY)
        if app:     # or a song page could open this one and read the secret from its window
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()


STOPS = signal.SIGINT, signal.SIGTERM, signal.SIGHUP       # Ctrl-C, `kill`, and closing the Terminal window


def run(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    # Only noted: raising an exception could interrupt the stopping when a second signal comes.
    stops = SimpleQueue()
    for stop in STOPS:
        signal.signal(stop, lambda number, frame: stops.put(number))
    app = App(folder)
    server = Server(app)
    address = f"http://{server.host}/"
    cli._say(f"The app is at {address}. Songs go to {app.folder}. Press Ctrl-C to stop it.")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with suppress(webbrowser.Error, OSError):
        webbrowser.open(address)
    stops.get()
    with suppress(OSError):     # the Terminal window may be gone
        cli._say("Stopping...")
    app.close()
    return 0
