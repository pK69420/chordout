import errno
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from chordout import app as app_module
from chordout import cli
from chordout.app import App, Refused, Server
from chordout.library import library_html

# Stands in for the command: the added file says what it should do.
COMMAND = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path

path = Path(sys.argv[1])
what = path.read_text()
log = Path(__file__).with_name("log")
def note(text):
    with log.open("a") as file:
        file.write(text + "\n")
note(f"start {path.name}")
print("Reading audio...", flush=True)
if what == "fail":
    print(f"chordout: can't write {path.with_suffix('')}; the disk may be full", file=sys.stderr)
    sys.exit(1)
if what == "crash":
    print("chordout: only a warning", file=sys.stderr, flush=True)
    raise ValueError("out of luck")
if what == "no sheet music":       # as cli.py says it
    for name in ("sheet", "sheet-detailed"):
        print(f"chordout: no sheet music {name}.pdf, LilyPond failed: sheet.ly:3: error\n  a second line", file=sys.stderr)
if what in ("orphan", "holder"):
    output = subprocess.DEVNULL if what == "orphan" else None
    print("Holding", flush=True)
    child = subprocess.Popen(["sleep", "6"], stdout=output, stderr=output)
    note(f"pids {child.pid}")
    os.kill(os.getpid(), signal.SIGKILL)
if what in ("hang", "stubborn"):
    if what == "stubborn":
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    child = subprocess.Popen(["sleep", "60"])
    Path(os.environ["TMPDIR"], "chords.wav").touch()
    note(f"pids {os.getpid()} {child.pid}")
    print("Separating the voice...", flush=True)
    try:
        time.sleep(60)
    except KeyboardInterrupt:
        note("interrupted")
        print("chordout: stopped", file=sys.stderr)
        sys.exit(1)
time.sleep(.05)
folder = path.with_suffix("")
folder.mkdir()
(folder / "song.json").write_text(json.dumps({"title": folder.name, "key": "G"}))
(folder / "player.html").write_text(f"player, BROWSER={os.environ['BROWSER']}")
(folder.parent / "library.html").write_text("only this song")
note(f"end {path.name}")
print(f"Done: {folder}")
'''


def wait_for(condition):
    end = time.monotonic() + 10
    while not (result := condition()):
        assert time.monotonic() < end, "waited too long"
        time.sleep(.01)
    return result


class Client:
    def __init__(self, server, log):
        self.app, self.port, self.secret, self.log_file = server.app, server.server_port, server.secret, log
        self.folder = server.app.folder

    def ask(self, method, path, body=None, headers=None, secret=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path, body, ({"X-Chordout": self.secret} if secret else {}) | (headers or {}))
        answer = connection.getresponse()
        self.headers = answer.headers
        content = answer.read()
        connection.close()
        return answer.status, json.loads(content) if answer.headers["Content-Type"] == "application/json" else content

    def add(self, name, what="ok"):
        return self.ask("PUT", f"/songs?name={quote(name, safe='')}", what.encode())

    def raw(self, text, body=b"", hang_up=True):
        """Send exactly this, and return the whole answer."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as connection:
            connection.sendall(text.replace("\n", "\r\n").encode() + body)
            if hang_up:
                connection.shutdown(socket.SHUT_WR)
            return b"".join(iter(lambda: connection.recv(1 << 16), b""))

    def put_head(self, length_line):
        return (f"PUT /songs?name=a.mp3 HTTP/1.1\nHost: 127.0.0.1:{self.port}\nX-Chordout: {self.secret}\n"
                f"{length_line}\n")

    @property
    def jobs(self):
        return self.ask("GET", "/state")[1]["jobs"]

    @property
    def songs(self):
        return [song["folder"] for song in self.ask("GET", "/state")[1]["songs"]]

    @property
    def log(self):
        return self.log_file.read_text().splitlines() if self.log_file.exists() else []

    def files(self):
        return sorted(path.name for path in self.folder.iterdir())

    def hang(self, name="long.mp3", what="hang"):
        """A conversion that is in the middle, and its processes."""
        job = self.add(name, what)[1]
        wait_for(lambda: self.jobs[0]["step"] == "Separating the voice...")
        return job, [int(pid) for pid in self.log[-1].split()[1:]]


@pytest.fixture
def start(tmp_path, monkeypatch):
    command = tmp_path / "command.py"
    command.write_text(COMMAND)
    monkeypatch.setattr(app_module, "COMMAND", [sys.executable, "-S", str(command)])

    def check(path):
        if path.read_bytes() == b"noise":
            raise cli.InputError(f"can't read {path} as audio")
    monkeypatch.setattr(cli, "_load", check)
    monkeypatch.setattr(app_module, "PORT", 0, raising=False)
    # A shell that starts the tests in the background lets them, and so the stand-in, ignore Ctrl-C.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    monkeypatch.setenv("TMPDIR", str(temporary))
    running = []

    def start(folder=tmp_path / "songs"):
        folder.mkdir(exist_ok=True)
        app = App(folder)
        server = Server(app)
        threading.Thread(target=server.serve_forever, args=(.01,), daemon=True).start()
        running.append((app, server))
        return Client(server, tmp_path / "log")

    yield start
    for app, server in running:
        server.shutdown()
        server.server_close()
        app.close()
    assert not list(temporary.iterdir())


@pytest.fixture
def client(start):
    return start()


def alive(pid):
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def add_song(folder, name, title="Song"):
    (folder / name).mkdir()
    (folder / name / "song.json").write_text(json.dumps({"title": title}))
    (folder / name / "player.html").write_text(f"player of {name}")


# Converting

def test_an_added_song_joins_the_list(client):
    status, job = client.add("น้ำ v1.2 #1?.mp3")
    assert status == 201
    assert {**job, "state": "", "step": "", "seconds": 0} == {
        "id": job["id"], "name": "น้ำ v1.2 #1?.mp3", "state": "", "step": "", "seconds": 0, "error": ""}
    wait_for(lambda: not client.jobs)
    assert client.files() == ["library.html", "น้ำ v1.2 #1?", "น้ำ v1.2 #1?.mp3"]
    assert (client.folder / "น้ำ v1.2 #1?.mp3").read_text() == "ok"
    assert client.ask("GET", "/state")[1] == {
        "jobs": [], "songs": [{"folder": "น้ำ v1.2 #1?", "title": "น้ำ v1.2 #1?", "facts": ["Key: G"]}]}
    wait_for(lambda: "Key: G" in (client.folder / "library.html").read_text())
    assert client.ask("GET", f"/{quote('น้ำ v1.2 #1?')}/player.html") == (200, b"player, BROWSER=true")


def test_one_at_a_time_in_order(client):
    names = ["b.mp3", "a.mp3", "c.mp3"]
    for name in names:
        client.add(name)
    assert [job["name"] for job in client.jobs if job["state"] == "running"] == ["b.mp3"]
    assert client.jobs[-1]["state"] == "waiting"
    wait_for(lambda: not client.jobs)
    assert client.log == [f"{what} {name}" for name in names for what in ("start", "end")]
    assert client.songs == ["c", "a", "b"]


def test_the_commands_own_error_is_shown(client):
    client.add("a.mp3", "fail")
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert job["error"] == "can't write a; the disk may be full"
    assert client.files() == ["library.html"]
    assert client.add("a.mp3")[0] == 201        # a second try
    wait_for(lambda: client.jobs == [job])
    assert client.songs == ["a"]
    assert client.ask("DELETE", f"/jobs/{job['id']}")[0] == 204
    assert client.jobs == []


def test_a_finished_song_says_that_its_sheet_music_is_missing(client, capfd):
    client.add("a.mp3", "no sheet music")
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert job["error"] == ("The song is finished, but LilyPond could not make its sheet.pdf and sheet-detailed.pdf "
                            "(more in Terminal).")
    assert "a second line" in capfd.readouterr().err
    assert client.songs == ["a"] and client.files() == ["a", "a.mp3", "library.html"]
    assert client.ask("DELETE", f"/jobs/{job['id']}")[0] == 204
    assert client.jobs == [] and client.songs == ["a"]


def test_a_crash_shows_its_last_line_and_the_details_in_terminal(client, capfd):
    client.add("a.mp3", "crash")
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert job["error"].startswith("Something went wrong") and "ValueError: out of luck" in job["error"]
    assert "Traceback" in capfd.readouterr().err
    assert client.files() == ["library.html"]


def test_a_killed_command_leaves_no_children(client):
    client.add("a.mp3", "orphan")
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert job["error"].startswith("Something went wrong")
    pid = int(client.log[-1].split()[1])
    wait_for(lambda: not alive(pid))


def test_a_child_that_keeps_the_output_open_does_not_delay_the_end(client):
    client.add("a.mp3", "holder")
    wait_for(lambda: client.log and "pids" in client.log[-1])
    before = time.monotonic()
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert time.monotonic() - before < 2
    assert "Holding" in job["error"]
    pid = int(client.log[-1].split()[1])
    wait_for(lambda: not alive(pid))


def test_what_terminal_shows_survives_a_check_of_another_file(client, monkeypatch, capfd):
    hidden, free = threading.Event(), threading.Event()

    def check(path):
        with cli._quiet_decoders():
            hidden.set()
            free.wait(10)
    monkeypatch.setattr(sys, "stderr", open(2, "w", closefd=False))
    monkeypatch.setattr(cli, "_load", check)
    adding = threading.Thread(target=client.add, args=("b.mp3",))
    adding.start()
    hidden.wait(10)
    logging = threading.Thread(target=app_module._log, args=("the details",))
    logging.start()
    time.sleep(.05)
    free.set()
    adding.join()
    logging.join()
    assert "the details" in capfd.readouterr().err


def test_a_command_that_cannot_start_is_a_failed_job(client, monkeypatch):
    monkeypatch.setattr(app_module, "COMMAND", ["/nowhere/chordout"])
    client.add("a.mp3")
    wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])
    assert client.files() == ["library.html"]


def test_a_folder_that_appeared_meanwhile_stays(client, monkeypatch):
    publish = App._publish

    def late(self, job):
        (client.folder / "long").mkdir()
        publish(self, job)
    monkeypatch.setattr(App, "_publish", late)
    client.add("long.mp3")
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert "long already exists" in job["error"]
    assert client.files() == ["library.html", "long"] and not list((client.folder / "long").iterdir())


@pytest.fixture
def no_links(monkeypatch):      # as on an exFAT disk
    def link(*args):
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))
    monkeypatch.setattr(os, "link", link)


def write_when(monkeypatch, client, owner, name):
    """Another program puts its long.mp3 in the songs folder just before each call of this function."""
    real, turns = getattr(owner, name), []

    def late(*args, **kwargs):
        if any(Path(arg).name == "long.mp3" for arg in args if isinstance(arg, (str, Path))):
            (client.folder / "long.mp3").write_text("mine")
            turns.append(name)
        return real(*args, **kwargs)
    monkeypatch.setattr(owner, name, late)
    return turns


def test_an_audio_file_that_appeared_meanwhile_stays_and_so_does_the_song(client, monkeypatch, capfd):
    write_when(monkeypatch, client, os, "link")
    client.add("long.mp3")
    job = wait_for(lambda: [job for job in client.jobs if job["state"] == "failed"])[0]
    assert job["error"] == ("The song is finished, but its audio file could not be put in the songs folder "
                            "(File exists).")
    assert client.songs == ["long"] and client.files() == ["library.html", "long", "long.mp3"]
    assert (client.folder / "long.mp3").read_text() == "mine"
    assert "long.mp3" in capfd.readouterr().err


def test_no_rename_can_replace_the_audio_file(client, monkeypatch):
    turns = write_when(monkeypatch, client, Path, "rename")
    client.add("long.mp3")
    wait_for(lambda: not client.jobs)
    assert not turns and (client.folder / "long.mp3").read_text() == "ok"


def test_a_disk_without_hard_links(client, no_links):
    client.add("a.mp3")
    wait_for(lambda: not client.jobs)
    assert client.files() == ["a", "a.mp3", "library.html"] and (client.folder / "a.mp3").read_text() == "ok"


def test_a_disk_without_hard_links_keeps_what_is_there(tmp_path, no_links):
    (tmp_path / "from").write_text("ok")
    (tmp_path / "to").write_text("mine")
    with pytest.raises(FileExistsError):
        app_module._put_beside(tmp_path / "from", tmp_path / "to")
    assert (tmp_path / "to").read_text() == "mine"


@pytest.mark.parametrize("replaced", [False, True])
def test_a_failed_copy_removes_only_itself(tmp_path, no_links, monkeypatch, replaced):
    target = tmp_path / "to"

    def full(source, new):
        if replaced:
            (tmp_path / "other").write_text("mine")
            (tmp_path / "other").rename(target)
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    monkeypatch.setattr(app_module.shutil, "copyfileobj", full)
    (tmp_path / "from").write_text("ok")
    with pytest.raises(OSError, match="No space left"):
        app_module._put_beside(tmp_path / "from", target)
    assert target.read_text() == "mine" if replaced else not target.exists()


def test_a_song_without_its_audio_file_is_whole(client):
    add_song(client.folder, "a")        # as after a crash between the two moves
    assert client.songs == ["a"]
    status, answer = client.add("a.mp3")
    assert status == 409 and "a song with that name is already in the songs folder" in answer["error"]


def test_a_library_that_cannot_be_written_keeps_the_song(client, capfd):
    (client.folder / "library.html").write_text("my own page")
    client.add("a.mp3")
    wait_for(lambda: not client.jobs)
    assert client.songs == ["a"]
    assert "library page is not updated" in capfd.readouterr().err


# Cancelling and stopping

def test_cancel_stops_the_conversion_and_its_children(client):
    job, pids = client.hang()
    client.add("next.mp3")
    assert all(map(alive, pids))
    assert client.ask("DELETE", f"/jobs/{job['id']}")[0] == 204
    assert not any(map(alive, pids))
    assert "interrupted" in client.log
    wait_for(lambda: not client.jobs)
    assert client.files() == ["library.html", "next", "next.mp3"]


def test_cancel_a_waiting_song(client):
    first, _ = client.hang()
    waiting = client.add("next.mp3")[1]
    assert client.ask("DELETE", f"/jobs/{waiting['id']}")[0] == 204
    assert [job["name"] for job in client.jobs] == ["long.mp3"]
    client.ask("DELETE", f"/jobs/{first['id']}")
    assert client.files() == ["library.html"]
    assert "start next.mp3" not in client.log


def test_a_conversion_that_will_not_stop_is_killed(client, monkeypatch):
    monkeypatch.setattr(app_module, "PATIENCE", .2)
    job, pids = client.hang(what="stubborn")
    assert client.ask("DELETE", f"/jobs/{job['id']}")[0] == 204
    assert not any(map(alive, pids))
    assert client.files() == ["library.html"]


def test_cancel_an_unknown_job(client):
    assert client.ask("DELETE", "/jobs/77")[0] == 404
    assert client.ask("DELETE", "/songs")[0] == 404


@pytest.mark.parametrize("stops", [[signal.SIGINT], [signal.SIGHUP], [signal.SIGHUP] * 2, [signal.SIGINT, signal.SIGTERM]])
def test_stopping_the_app_leaves_nothing(tmp_path, start, stops):
    folder = tmp_path / "songs"
    script = f"""
import sys
from chordout import app, cli
app.COMMAND, app.PORT = {app_module.COMMAND!r}, 0
cli._load = lambda path: None
cli.shutil.which = lambda name: name
sys.exit(cli.main(["--app", {str(folder)!r}]))
"""
    process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, env=os.environ | {"BROWSER": "true"}, process_group=0)
    try:
        port = int(re.search(r"http://127\.0\.0\.1:(\d+)", next(line for line in process.stdout if "http:" in line))[1])

        def ask(method, path, body=None, secret=""):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            connection.request(method, path, body, {"X-Chordout": secret} if secret else {})
            return connection.getresponse().read().decode()
        secret = re.search(r'name="secret" content="([^"]+)"', ask("GET", "/"))[1]
        ask("PUT", "/songs?name=a.mp3", b"hang", secret)
        ask("PUT", "/songs?name=b.mp3", b"hang", secret)
        log = tmp_path / "log"
        wait_for(lambda: log.exists() and "pids" in log.read_text())
        pids = [int(pid) for pid in log.read_text().split("pids ")[1].split()]
        # A second app for the same folder is told so.
        with pytest.raises(cli.InputError, match="already running"):
            App(folder)
        for stop in stops:
            process.send_signal(stop)
            time.sleep(.0002)       # the second one arrives while the first is being handled
        output = process.communicate(timeout=10)[0]
    finally:
        process.kill()
    assert process.returncode == 0 and "Traceback" not in output
    assert not any(map(alive, pids))
    assert "interrupted" in log.read_text() and "start b.mp3" not in log.read_text()
    assert [path.name for path in folder.iterdir()] == ["library.html"]
    start(folder)       # and the folder is free again


def test_closing_while_a_file_is_added_leaves_nothing(client):
    def pieces():
        yield b"o"
        client.app.close()
        yield b"k"
    with pytest.raises(Refused):
        client.app.add("a.mp3", pieces())
    assert client.files() == ["library.html"]
    client.app.close = lambda: None


# Starting

def test_leftovers_of_a_crash_are_cleaned_and_nothing_else(tmp_path, start):
    folder = tmp_path / "songs"
    for name in (".chordout-app-abc_1234", ".chordout-app-of mine", ".chordout-abcd1234", ".hidden"):
        (folder / name / "song").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "precious").touch()
    (folder / ".chordout-app-link1234").symlink_to(tmp_path / "elsewhere")
    assert start(folder).files() == [
        ".chordout-abcd1234", ".chordout-app-link1234", ".chordout-app-of mine", ".hidden", "library.html"]
    assert (tmp_path / "elsewhere" / "precious").exists()


def test_a_second_app_leaves_the_work_of_the_first(client):
    client.hang()
    before = client.files()
    with pytest.raises(cli.InputError, match="already running"):
        App(client.folder)
    assert client.files() == before and len(before) == 2


def test_a_conversion_that_outlives_a_crashed_app_keeps_the_folder(client):
    _, pids = client.hang()
    client.app.lock, lock = os.open(client.folder, os.O_RDONLY), client.app.lock
    os.close(lock)      # as when the app is killed
    with pytest.raises(cli.InputError, match="already running"):
        App(client.folder)


def test_without_lilypond_nothing_starts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert cli.main(["--app", str(tmp_path / "songs")]) == 1
    assert "brew install lilypond" in capsys.readouterr().err
    assert not (tmp_path / "songs").exists()


def test_a_folder_in_use_is_one_line_and_exit_1(client, monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda name: name)
    # `main` takes over the signals of this process.
    monkeypatch.setattr(app_module.signal, "signal", lambda *args: None)
    assert cli.main(["--app", str(client.folder)]) == 1
    assert re.fullmatch(r"chordout: .*already running.*\n", capsys.readouterr().err)


def test_the_default_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: name)
    monkeypatch.setenv("HOME", str(tmp_path))
    folders = []
    monkeypatch.setattr(app_module, "run", lambda folder: folders.append(folder) or 0)
    assert cli.main(["--app"]) == 0
    assert folders == [tmp_path / "Music" / "chordout"]


# Who may ask

def test_the_same_port_every_time_unless_it_is_taken(start, monkeypatch):
    app = start().app
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        port = other.getsockname()[1]
        monkeypatch.setattr(app_module, "PORT", port)
        other.listen()
        with Server(app) as server:
            assert server.server_port not in (0, port)
    for _ in range(2):
        with Server(app) as server:
            assert server.server_port == port


def test_a_page_of_an_earlier_start_is_told_to_reload(client):
    old = {"X-Chordout": "of the earlier start"}
    for ask in (("GET", "/state"), ("DELETE", "/jobs/1"), ("PUT", "/songs?name=a.mp3", b"x" * 20_000_000)):
        status, answer = client.ask(*ask, headers=old)
        assert status == 403 and "reload" in answer["error"]


def test_listens_on_this_mac_only(start):
    server = Server(start().app)
    assert server.server_address[0] == "127.0.0.1"
    server.server_close()


@pytest.mark.parametrize("headers", [
    {"Host": "evil.example"}, {"Host": "evil.example:{port}"}, {"Host": "127.0.0.1"}, {"Host": "localhost:{port}"},
    {"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:1"},
    {"Origin": "https://127.0.0.1:{port}"}])
def test_other_websites_are_refused(client, headers):
    headers = {name: value.format(port=client.port) for name, value in headers.items()}
    add_song(client.folder, "a")
    for path in ("/", "/state", "/a/player.html"):
        status, answer = client.ask("GET", path, headers=headers)
        assert status == 403 and list(answer) == ["error"]
    assert client.ask("PUT", "/songs?name=b.mp3", b"ok", headers)[0] == 403
    assert client.ask("DELETE", "/jobs/1", headers=headers)[0] == 403
    assert client.jobs == [] and client.songs == ["a"]


def test_no_host_is_refused(client):
    assert b" 403 " in client.raw("GET /state HTTP/1.0\n\n").splitlines()[0]


def test_changes_need_the_secret(client):
    job, pids = client.hang()
    for headers in ({}, {"X-Chordout": ""}, {"X-Chordout": "wrong"}, {"X-Chordout": "\xe9"}):
        assert client.ask("PUT", "/songs?name=b.mp3", b"ok", headers, secret=False)[0] == 403
        assert client.ask("DELETE", f"/jobs/{job['id']}", headers=headers, secret=False)[0] == 403
    assert len(client.jobs) == 1 and all(map(alive, pids))


def test_the_page_holds_the_secret_and_no_other_answer_does(client):
    own = {"Origin": f"http://127.0.0.1:{client.port}"}
    for path in ("/", "/library.html"):
        status, page = client.ask("GET", path, headers=own, secret=False)
        assert status == 200 and client.secret.encode() in page
        assert client.headers["Content-Security-Policy"] == "frame-ancestors 'none'"
        # Or a song page could open this one and read the secret from its window.
        assert client.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert client.headers["Cache-Control"] == "no-store"
        assert b"connect-src 'self'" in page
        # The page keeps this where a song page can read it.
        assert len(run := re.search(rb'name="run" content="(\w+)"', page)[1]) >= 16 and run not in client.secret.encode()
    assert client.secret not in json.dumps(client.ask("GET", "/state", secret=False)[1])
    assert "Access-Control-Allow-Origin" not in client.headers


# Names

@pytest.mark.parametrize("name", [
    "", ".", "..", "../..", "a/", ".mp3", ".hidden.mp3", "a/.b.mp3", "no extension", "a\nb.mp3", "a\0.mp3",
    "a\x7f.mp3", "x" * 300 + ".mp3", "library.html", "Library.html.mp3"])
def test_names_that_cannot_be(client, name):
    status, answer = client.add(name)
    assert status in (400, 409) and "\n" not in answer["error"] and answer["error"]
    assert client.files() == ["library.html"] and client.jobs == []


@pytest.mark.parametrize("query", ["", "?name=%ff.mp3", "?title=a.mp3"])
def test_queries_without_a_name(client, query):
    assert client.ask("PUT", "/songs" + query, b"ok")[0] == 400


@pytest.mark.parametrize("name", ["../../a.mp3", "/etc/a.mp3", "x/a.mp3"])
def test_only_the_last_part_of_a_name_counts(client, name):
    assert client.add(name)[1]["name"] == "a.mp3"
    wait_for(lambda: client.songs == ["a"])
    assert sorted(path.name for path in client.folder.parent.iterdir()) == ["command.py", "log", "songs", "tmp"]


@pytest.mark.parametrize("there, added", [
    ("Song", "Song.mp3"), ("Song.mp3", "Song.mp3"), ("SONG", "song.mp3"), ("Cafe\u0301", "Caf\u00e9.mp3"),
    ("Caf\u00e9.mp3", "cafe\u0301.MP3"), ("Song.mp3", "Song.mp3.wav")])
def test_a_taken_name_is_refused(client, there, added):
    (client.folder / there).mkdir()
    status, answer = client.add(added)
    assert status == 409 and "already" in answer["error"]
    assert client.files() == sorted(["library.html", there])


def test_a_name_in_line_is_taken_too(client):
    client.hang("Caf\u00e9.mp3")
    assert client.add("cafe\u0301.wav")[0] == 409
    assert client.add("other.wav")[0] == 201


def test_a_refused_file_is_still_read_so_the_browser_gets_the_answer(client):
    (client.folder / "a").mkdir()
    status, answer = client.ask("PUT", "/songs?name=a.mp3", b"x" * 20_000_000)
    assert status == 409 and "already" in answer["error"]


# Bodies

def test_a_body_that_is_too_large(client, monkeypatch):
    assert client.raw(client.put_head(f"Content-Length: {(1 << 30) + 1}\n")).startswith(b"HTTP/1.0 413 ")
    monkeypatch.setattr(app_module, "LARGEST", 2)
    assert client.add("a.mp3", "ok")[0] == 201


@pytest.mark.parametrize("line, status", [
    ("", 411), ("Transfer-Encoding: chunked\n", 411), ("Content-Length: 2\nTransfer-Encoding: chunked\n", 411),
    ("Content-Length: -1\n", 400), ("Content-Length: two\n", 400), (f"Content-Length: {'9' * 5000}\n", 400)])
def test_a_body_without_a_usable_length(client, line, status):
    answer = client.raw(client.put_head(line), b"ok")
    assert int(answer.split()[1]) == status and b'"error"' in answer
    assert client.files() == ["library.html"]


def test_a_body_that_is_too_short(client):
    answer = client.raw(client.put_head("Content-Length: 9\n"), b"ok")
    assert int(answer.split()[1]) == 400 and b"stopped" in answer
    assert client.files() == ["library.html"] and client.jobs == []


def test_an_upload_that_stalls(client, monkeypatch):
    monkeypatch.setattr(app_module.Handler, "timeout", .1)
    answer = client.raw(client.put_head("Content-Length: 9\n"), b"ok", hang_up=False)
    assert int(answer.split()[1]) == 400
    assert client.files() == ["library.html"] and client.jobs == []


def test_a_broken_upload_frees_its_name(client, capfd):
    connection = socket.create_connection(("127.0.0.1", client.port))
    connection.sendall(client.put_head("Content-Length: 9000000\n").replace("\n", "\r\n").encode() + b"ok")
    wait_for(lambda: len(client.files()) == 2)
    assert client.jobs == []                    # not in line before it is complete
    assert client.add("a.mp3")[0] == 409
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")     # hang up with a reset
    connection.close()
    wait_for(lambda: client.files() == ["library.html"])
    assert client.add("a.mp3")[0] == 201
    assert "Traceback" not in capfd.readouterr().err


def test_a_full_disk(client, monkeypatch):
    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    monkeypatch.setattr(app_module.Path, "open", full)
    status, answer = client.add("a.mp3")
    assert status == 507 and "No space left" in answer["error"]
    assert client.files() == ["library.html"]


def test_not_audio_is_refused_at_once(client):
    client.hang()
    assert client.add("a.mp3", "noise") == (422, {"error": "can't read a.mp3 as audio"})
    assert len(client.jobs) == 1 and len(client.files()) == 2


# Reading files

def test_song_files_may_not_use_the_app(client):
    add_song(client.folder, "a")
    client.ask("GET", "/a/player.html")
    policy = dict(rule.strip().split(" ", 1) for rule in client.headers["Content-Security-Policy"].split(";"))
    assert policy == {"default-src": "'none'", "img-src": "data:", "style-src": "'unsafe-inline'",
                      "script-src": "'unsafe-inline'", "frame-ancestors": "'none'", "base-uri": "'none'",
                      "form-action": "'none'"}


def test_no_answer_is_without_a_policy(client):
    # A song page could open one that is, and use the app from that window.
    for request in ("GET /" + "a" * 70_000, "POST /"):
        head = client.raw(f"{request} HTTP/1.1\nHost: 127.0.0.1:{client.port}\n\n").partition(b"\r\n\r\n")[0]
        assert head.split()[1] in (b"414", b"501") and b"\r\nContent-Security-Policy: default-src 'none'" in head


def test_a_songs_folder_that_is_gone(client, capfd):
    client.folder.rename(client.folder.with_name("moved"))
    status, answer = client.ask("GET", "/state")
    assert status == 500 and "songs folder" in answer["error"] and "\n" not in answer["error"]
    assert client.add("a.mp3")[0] == 507
    assert client.ask("GET", "/a/player.html")[0] == 404
    assert capfd.readouterr().err == ""
    client.folder.with_name("moved").rename(client.folder)
    assert client.songs == []


def test_files_of_finished_songs(client):
    add_song(client.folder, "a")
    (client.folder / "a" / "chords.txt").write_text("เพลง", encoding="utf-8")
    (client.folder / "half").mkdir()
    (client.folder / "half" / "song.json").touch()
    (client.folder / "loose.txt").touch()
    assert client.ask("GET", "/a/player.html") == (200, b"player of a")
    assert client.headers["Content-Type"] == "text/html; charset=utf-8"
    assert client.headers["X-Content-Type-Options"] == "nosniff"
    assert client.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert client.ask("GET", "/a/chords.txt")[1].decode() == "เพลง"
    for path in ("/half/song.json", "/loose.txt", "/a", "/a/", "/a/none", "/songs", "/jobs/1", "/a/x/y"):
        assert client.ask("GET", path)[0] == 404, path


def test_nothing_outside_song_folders_can_be_read(client):
    outside = client.folder.parent
    add_song(client.folder, "a")
    add_song(outside, "other")
    (client.folder / "linked").symlink_to(outside / "other")
    (client.folder / "a" / "link.html").symlink_to(outside / "other" / "player.html")
    (client.folder / "a" / "loop").symlink_to("loop")
    (client.folder / ".private").mkdir()
    (client.folder / ".private" / "notes").touch()
    (client.folder / "a" / "notes").symlink_to(client.folder / ".private" / "notes")
    (client.folder / "a" / ".secret").touch()
    add_song(client.folder, ".chordout-app-x")
    for path in ("/../other/player.html", "/a/../../other/player.html", "/%2e%2e/other/player.html",
                 "/..%2fother/player.html", "/a/..%2f..%2fother%2fplayer.html", "/linked/player.html", "/a/link.html",
                 "/a/loop", "/a/notes", "/a/.secret", "/.chordout-app-x/player.html", "/./a/player.html", "/a/%00",
                 "/a/" + "x" * 300, f"/{quote(str(outside / 'other'), safe='')}/player.html"):
        assert client.ask("GET", path)[0] == 404, path
    assert client.songs == ["a"]


# The page

def embedded(page):
    return json.loads(re.search(r'id="state">(.*?)</script>', page.decode(), re.S)[1])


def test_the_page_opens_with_the_songs_and_jobs(client):
    add_song(client.folder, "a", "</script><b>{{secret}} & เพลง")
    client.hang("</script><b>.mp3".replace("/", ":"))
    page = client.ask("GET", "/")[1]
    assert embedded(page)["songs"] == [{"folder": "a", "title": "</script><b>{{secret}} & เพลง", "facts": []}]
    assert embedded(page)["jobs"][0]["name"] == "<:script><b>.mp3"
    assert b"<b>" not in page


def test_the_page_opens_without_its_songs_folder(client):
    client.folder.rename(client.folder.with_name("moved"))
    status, page = client.ask("GET", "/")
    assert status == 200 and embedded(page) is None
    client.folder.with_name("moved").rename(client.folder)


def test_the_page_has_the_rows_and_search_of_the_library(client):
    page = client.ask("GET", "/")[1].decode()
    library = library_html([("", "", [])])
    row = re.search(r"<li>.*</li>", library)[0]
    search = library.split("<script>")[1].split("</script>")[0]
    header = library.split("<header>")[1].split("</header>")[0]
    assert all(part in page for part in (row, search.strip(), header))


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_page_in_use(client, tmp_path):
    page = tmp_path / "page.html"
    page.write_text(client.ask("GET", "/")[1].decode().replace(client.secret, "the-secret"), encoding="utf-8")
    check = subprocess.run(["node", Path(__file__).with_name("app_check.js")],
                           env=os.environ | {"PAGE": str(page)}, capture_output=True, text=True, timeout=60)
    assert check.returncode == 0, check.stdout + check.stderr
