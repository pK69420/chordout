// Runs the player's own script against a pretend page and audio clock: node player_check.js player.html
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const html = fs.readFileSync(process.env.PLAYER, "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
const ids = [...html.matchAll(/ id="([\w-]+)"/g)].map(match => match[1]);
const valuesOf = name => [...html.matchAll(new RegExp(`name="${name}" value="([\\w-]+)"`, "g"))].map(match => match[1]);

const cells = [0, 1, 2, 3].map(i => ({ start: i * 2, end: i * 2 + 2, chords: "C . G .", notes: "" }));
const chordEvents = cells.map(c => ({ start: c.start, end: c.end, midi: 60, part: "chords" }));
const chords = cells.map(c => ({ start: c.start, end: c.end, name: "C" }));
const note = (start, end, midi) => ({ start, end, midi, name: "C5", part: "melody" });
const song = {
  unit: "bar", first: 1, beats: [0, 1, 2, 3, 4, 5, 6, 7], length: 10, sheets: {},
  audio: { vocals: btoa("vocals"), instrumental: btoa("instrumental") },
  simple: { title: "Song", cells, chords, events: [...chordEvents, note(0, .5, 72), note(3, 3.5, 74)] },
  detailed: { title: "Song", cells, chords, events: [...chordEvents, note(0, .5, 72), note(8.5, 9, 75)] },
};

/** The page after loading, with a clock that only `go` moves. */
function open(data = song, { latency = 0, calm = false, address = "/songs/Song/player.html", storage, decode = async name => ({ name, duration: data.length }) } = {}) {
  let time = 0, frame = null, timer = null;
  let halted = null, lost = 0, state = "running", changed = null;     // the audio clock, which can stop
  const started = [], decoded = [];
  const param = () => ({
    value: 0, setValueAtTime() {}, linearRampToValueAtTime() {}, cancelScheduledValues() {},
    setTargetAtTime(value) { this.value = value; },
  });
  const node = () => {
    const made = {
      gain: param(), frequency: param(), connect: to => (made.to = to), disconnect() { made.off = true; },
      start(at, offset) { started.push({ at, offset, name: made.buffer?.name, node: made }); }, stop(at) { made.stopped = at; },
    };
    return made;
  };
  class AudioContext {
    get currentTime() { return halted ?? time - lost; }
    get state() { return state; }
    addEventListener(type, run) { changed = run; }
    get outputLatency() { return latency; }
    destination = "speakers";
    createDynamicsCompressor() { return Object.assign(node(), { gain: undefined }); }
    createGain() { return node(); }
    createOscillator() { return node(); }
    createBufferSource() { return node(); }
    async decodeAudioData(buffer) {
      const name = Buffer.from(buffer).toString();
      decoded.push(name);
      return decode(name);
    }
    async resume() {
      if (halted !== null) [lost, halted, state] = [time - halted, null, "running"];
    }
  }
  const element = (values = {}) => {
    const classes = new Set(), listeners = {}, style = {};
    return {
      checked: false, disabled: false, hidden: false, textContent: "", children: [], dataset: {},
      clientWidth: 1000, clientHeight: 400, offsetHeight: 0, attributes: {},
      style: Object.assign(style, { setProperty(name, value) { style[name] = value; } }),
      classList: {
        add: (...names) => names.forEach(name => classes.add(name)), remove: name => classes.delete(name),
        contains: name => classes.has(name),
        toggle: (name, on = !classes.has(name)) => (on ? classes.add(name) : classes.delete(name)),
      },
      addEventListener(type, run) { listeners[type] = run; },
      fire(type, event = {}) { return listeners[type]?.({ preventDefault() {}, ...event }); },
      setAttribute(name, value) { this.attributes[name] = String(value); },
      removeAttribute(name) { delete this.attributes[name]; },
      appendChild(child) { this.children.push(child); return child; },
      append(...children) { this.children.push(...children); },
      closest() { return (this.around ??= element()); }, prepend() {}, remove() {}, focus() {}, setPointerCapture() {},
      replaceChildren(...children) { this.children = children; },
      querySelector: () => element(), querySelectorAll: () => [],
      getBoundingClientRect: () => ({ left: 0, top: 0, bottom: 10, height: 10 }),
      getContext: () => ({ measureText: text => ({ width: text.length * 10 }) }),
      ...values,
    };
  };
  const page = element();
  const byId = Object.fromEntries(ids.map(id => [id, element()]));
  byId.data.textContent = JSON.stringify(data);
  for (const part of ["melody", "chords", "right", "left"]) byId[part].checked = true;
  const radios = {
    version: valuesOf("version").map(value => element({ value })),
    sound: valuesOf("sound").map(value => element({ value })),
  };
  const [pathname, hash = ""] = address.split(/(?=#)/);
  const context = {
    location: { pathname, hash },
    document: Object.assign(page, {
      body: element(), getElementById: id => byId[id] ?? null, createElement: () => element(),
      createElementNS: () => element(), getElementsByName: name => radios[name],
    }),
    get localStorage() {
      if (!storage) throw new Error("not allowed");
      return { getItem: key => storage[key] ?? null, setItem(key, value) { storage[key] = String(value); } };
    },
    AudioContext, console, atob, innerHeight: 800, scrollBy() {},
    performance: { now: () => time * 1000 },
    matchMedia: query => element({ matches: calm && query.includes("reduced-motion") }), getComputedStyle: () => ({ fontFamily: "x" }),
    ResizeObserver: class { observe() {} },
    setInterval: run => (assert.equal(timer, null, "playing twice at once"), (timer = run), 1), clearInterval: () => (timer = null),
    requestAnimationFrame: run => ((frame = run), 1), cancelAnimationFrame: () => (frame = null),
  };
  vm.runInContext(script, vm.createContext(context));
  return {
    byId, started, decoded, page,
    get time() { return time; },
    get playing() { return timer !== null; },
    get lit() { return byId.bars.children.findIndex(bar => bar.classList.contains("now")); },
    /** Seconds of song at the "now" line. */
    get shown() { return vm.runInContext("position()", context); },
    /** Seconds of song that the strip has at the line. */
    get strip() {
      const x = Number(byId.strip.style.transform.match(/translate3d\((.*?)px/)[1]);
      return vm.runInContext(`(nowX - ${x}) / scale`, context);
    },
    notes: () => byId.strip.children.filter(item => item.className.startsWith("note")),
    /** Stop the audio clock, as the system does for a call; `told` is whether the page hears of it. */
    halt(told) {
      halted = time - lost;
      if (told) { state = "suspended"; changed?.(); }
    },
    press: () => page.fire("keydown", { code: "KeyP" }),
    /** Press a key on a control; returns whether the browser's own action was prevented. */
    key(code, target = "body", more = {}) {
      let prevented = false;
      const matches = list => list.split(", ").includes(target);
      page.fire("keydown", { code, key: code, target: { matches }, preventDefault() { prevented = true; }, ...more });
      return prevented;
    },
    /** Click the strip at `time`, as it is drawn now. */
    clickAt(time) {
      const x = vm.runInContext(`nowX + (${time} - origin) * scale`, context);
      byId.view.fire("pointerdown", { button: 0, clientX: x });
      byId.view.fire("pointerup", { clientX: x });
    },
    /** The sounds that can be chosen. */
    get offered() { return radios.sound.filter(radio => !radio.closest("label").hidden).map(radio => radio.value); },
    /** Move the volume slider, and let go of it unless it is still `held`. */
    turn(value, held = false) {
      byId.volume.value = String(value);
      byId.volume.fire("input");
      if (!held) byId.volume.fire("change");
    },
    pick: i => byId.bars.children[i].fire("click"),
    choose(name, value) {
      radios[name].forEach(radio => { radio.checked = radio.value === value; });
      return radios[name].find(radio => radio.value === value).fire("change");
    },
    loop(on) { byId.loop.checked = on; byId.loop.fire("change"); },
    /** Move the clock in 10 ms frames; the timer runs every 100 ms, but not on the last frame. */
    go(to, each = () => {}) {
      for (let step = Math.round(time * 100) + 1; step <= Math.round(to * 100); step++) {
        time = step / 100;
        if (step % 10 === 0) timer?.();
        const draw = frame;
        frame = null;
        draw?.(time * 1000);
        each();
      }
    },
  };
}
const near = (actual, expected, by = .03) => assert.ok(Math.abs(actual - expected) < by, `${actual}, not ${expected}`);
const recordings = player => player.started.filter(sound => sound.name && !sound.node.off);

test("the next bar never lights up at the end of a section", () => {
  const player = open();
  player.pick(0);
  player.press();
  const lit = new Set();
  player.go(2.4, () => lit.add(player.lit));
  assert.deepEqual([...lit].filter(bar => bar >= 0), [0]);
  assert.equal(player.playing, false);
});

test("P does nothing when there is nothing to play", () => {
  const player = open({ ...song, audio: {}, simple: { ...song.simple, events: [] }, detailed: null });
  assert.equal(player.byId.play.disabled, true);
  player.press();
  assert.equal(player.playing, false);
});

for (const [what, change] of [["version switch", p => p.choose("version", "detailed")], ["loop", p => p.loop(true)]]) {
  test(`a ${what} just after the end starts nothing`, () => {
    const player = open();
    player.pick(0);
    player.press();
    player.go(2.09);
    const before = player.started.length;
    change(player);
    player.go(3);
    assert.equal(player.started.length, before);
    assert.equal(player.playing, false);
  });
}

test("the whole song lasts as long as both versions and the recording", () => {
  for (const [length, end] of [[10, 10], [0, 9]]) {
    const player = open({ ...song, length });
    player.press();
    player.go(end);
    assert.equal(player.playing, true);
    player.go(end + .3);
    assert.equal(player.playing, false);
  }
});

test("pausing keeps the place, and the end goes back to the start", () => {
  const player = open();
  player.press();
  player.go(3.08);
  player.press();
  assert.ok(Math.abs(player.shown - 3) < .02, `${player.shown}`);
  player.go(5);
  player.press();
  player.go(6.08);
  assert.ok(Math.abs(player.shown - 4) < .04, `${player.shown}`);
  player.go(13);
  assert.equal(player.playing, false);
  assert.equal(player.shown, 0);
});

test("the place shown is what is heard, on late headphones too", () => {
  const player = open(song, { latency: .2 });
  player.press();
  player.go(4.28);
  assert.ok(Math.abs(player.shown - 4) < .02, `${player.shown}`);
});

test("a recording is decoded when first chosen, and only then", async () => {
  const player = open();
  player.press();
  player.go(1);
  player.press();
  assert.deepEqual(player.decoded, []);
  const loading = player.choose("sound", "backing");
  assert.equal(player.byId.play.disabled, true);
  player.press();
  assert.equal(player.playing, false);
  await loading;
  assert.equal(player.byId.play.disabled, false);
  await player.choose("sound", "original");
  await player.choose("sound", "backing");
  assert.deepEqual(player.decoded, ["instrumental", "vocals"]);
});

test("changing your mind while it loads decodes nothing twice", async () => {
  const player = open();
  await Promise.all(["original", "voice", "backing"].map(sound => player.choose("sound", sound)));
  assert.deepEqual(player.decoded.sort(), ["instrumental", "vocals"]);
  assert.equal(player.byId.play.disabled, false);
});

test("changing sound while playing joins the recording at the place shown", async () => {
  const player = open();
  player.press();
  player.go(3);
  await player.choose("sound", "original");
  const joined = recordings(player);
  assert.deepEqual(joined.map(sound => sound.name).sort(), ["instrumental", "vocals"]);
  for (const { at, offset } of joined) {
    assert.ok(at > 3);                                // in the future, so it starts exactly then
    assert.ok(Math.abs(at - .08 - offset) < 1e-9);    // play was pressed at 0 and starts at .08
  }
  await player.choose("sound", "voice");
  await player.choose("sound", "piano");
  assert.equal(recordings(player).length, 2);         // muted, never restarted
});

test("a looped recording repeats without a gap, and stops after the pass when loop goes off", async () => {
  const player = open();
  await player.choose("sound", "backing");
  player.pick(1);
  player.loop(true);
  player.press();
  player.go(5);
  const passes = recordings(player);
  assert.deepEqual(passes.map(sound => +sound.at.toFixed(6)), [.08, 2.08, 4.08, 6.08]);
  assert.deepEqual(passes.map(sound => sound.offset).map(offset => +offset.toFixed(6)), [2, 2, 2, 2]);
  player.loop(false);
  player.go(6.3);
  assert.equal(player.playing, false);
  assert.equal(player.shown, 2);
});

test("a recording that can't be decoded leaves the piano playing, and says so", async () => {
  const player = open(song, { decode: async () => { throw new Error("no"); } });
  await player.choose("sound", "voice");
  assert.match(player.byId.notice.textContent, /could not/);
  assert.equal(player.byId.play.disabled, false);
  player.press();
  assert.equal(player.playing, true);
});

test("a new place is taken while a recording loads, and the sound goes on", () => {
  const player = open(song, { decode: () => new Promise(() => {}) });
  player.press();
  player.go(1);
  player.choose("sound", "backing");
  for (const [move, place] of [
    [() => player.clickAt(5), 5],
    [() => player.byId.view.fire("keydown", { key: "ArrowLeft" }), 2],
    [() => player.byId.restart.fire("click"), 0],
  ]) {
    const before = player.started.length;
    move();
    assert.equal(player.playing, true);
    assert.ok(player.started.length > before);
    player.go(player.time + .1);
    near(player.shown, place);
    near(player.strip, place);
  }
  player.press();
  player.clickAt(6);                                  // Play has to wait now, but the place is taken
  assert.equal(player.playing, false);
  near(player.shown, 6);
  near(player.strip, 6);
});

test("with reduced motion the strip steps before the first bar and after the last", () => {
  const later = list => list.map(e => ({ ...e, start: e.start + 5, end: e.end + 5 }));
  const simple = { ...song.simple, cells: later(cells), chords: later(chords), events: later(song.simple.events) };
  const player = open({ ...song, simple, detailed: null, beats: song.beats.map(b => b + 5), length: 20 }, { calm: true });
  player.press();
  const places = new Set();
  player.go(20, () => places.add(player.strip.toFixed(3)));
  // Four beats at a time from 0 and from 13, where the bars end, and the four bars.
  assert.deepEqual([...places].map(Number), [0, 4, 5, 7, 9, 11, 13, 17]);
});

test("a click past the end stays at the end", () => {
  for (const time of [9.97, 10.5]) {
    for (const playing of [false, true]) {
      const player = open();
      if (playing) { player.press(); player.go(9); }
      player.clickAt(time);
      player.go(player.time + .2);
      assert.equal(player.playing, false);
      near(player.shown, 10);
      near(player.strip, 10);
    }
  }
});

test("the strip waits while the audio clock stands still", () => {
  const player = open();
  player.press();
  player.go(2);
  player.halt(false);
  const places = [];
  player.go(4, () => places.push(player.strip));
  assert.deepEqual(places, [...places].sort((a, b) => a - b));    // never back
  near(places.at(-1), places[0], .06);
});

test("when the system stops the audio, the player pauses, and Play goes on from there", () => {
  const player = open();
  player.press();
  player.go(2);
  player.halt(true);
  assert.equal(player.playing, false);
  assert.equal(player.byId["play-label"].textContent, "Play");
  player.go(4);
  near(player.strip, 1.92);
  player.press();
  player.go(5);
  assert.equal(player.playing, true);
  near(player.shown, 1.92 + .92, .05);
});

test("a note that is jumped over fades like the others", () => {
  const player = open();
  player.press();
  player.go(2.58);
  player.press();
  player.byId.view.fire("wheel", { deltaX: 1.2 * 92, deltaY: 0 });   // from 2.5 to 3.7, past the note at 3
  near(player.shown, 3.7);
  assert.deepEqual(player.notes().map(note => note.classList.contains("past")), [true, true]);
});

test("Space plays and pauses, and never scrolls", () => {
  const player = open();
  assert.equal(player.key("Space"), true);
  assert.equal(player.playing, true);
  assert.equal(player.key("Space", "body", { repeat: true }), true);   // held down
  assert.equal(player.playing, true);
  assert.equal(player.key("Space", "body", { metaKey: true }), false);
  assert.equal(player.playing, true);
  player.key("Space");
  assert.equal(player.playing, false);
});

test("Space on a control works the control only for someone who came by keyboard", () => {
  const player = open();
  const button = "button", checkbox = "input[type=checkbox]", radio = "input[type=radio]";
  for (const control of [button, checkbox, radio]) {
    player.page.fire("pointerdown");                  // it was clicked
    const before = player.playing;
    assert.equal(player.key("Space", control), true, control);
    assert.equal(player.playing, !before, control);
  }
  player.key("Tab");
  for (const control of [button, checkbox]) {
    const before = player.playing;
    assert.equal(player.key("Space", control), false, control);
    assert.equal(player.playing, before, control);
  }
  const before = player.playing;                      // the arrows choose a radio, so Space is free there
  assert.equal(player.key("Space", radio), true);
  assert.equal(player.playing, !before);
});

const played = (start, end, midi, part) => ({ start, end, midi, name: "C5", part });
const piece = { ...song, detailed: null, audio: { instrumental: btoa("instrumental") }, simple: { title: "Piece", cells, chords, events: [
  played(0, 1, 76, "right"), played(0, 4, 72, "right"), played(1, 2, 77, "right"), played(0, 1, 48, "left"),
] } };

test("a piece offers its hands, and lights every note that sounds", () => {
  const player = open(piece);
  const hidden = id => player.byId[id].closest("label").hidden;
  assert.deepEqual(["right", "left", "melody", "chords"].map(hidden), [false, false, true, true]);
  assert.equal(player.byId["piano-parts"].hidden, false);
  assert.equal(player.byId["piano-label"].textContent, "Piano");
  player.press();
  const lit = () => player.notes().map(note => note.classList.contains("now"));
  player.go(.5);
  assert.deepEqual(lit(), [true, true, false, true]);
  player.go(1.5);
  assert.deepEqual(lit(), [false, true, true, false]);
  assert.equal(player.started.length, 4 * 4);         // four notes of four harmonics, and no chords
});

test("a hand can be left out, also while it plays", () => {
  const player = open(piece);
  player.byId.left.checked = false;
  player.press();
  player.go(.5);
  const volumes = () => new Set(player.started.map(sound => sound.node.to.to.to.gain.value));
  assert.deepEqual([...volumes()].sort(), [0, 1]);
  player.byId.left.checked = true;
  player.byId.left.fire("change");
  assert.deepEqual([...volumes()], [1]);
});

test("a song with singing offers melody and chords, not hands", () => {
  const player = open();
  const hidden = id => player.byId[id].closest("label").hidden;
  assert.deepEqual(["right", "left", "melody", "chords"].map(hidden), [true, true, false, false]);
});

for (const [what, data, version] of [
  ["hand", { ...piece, simple: { ...piece.simple, events: [played(0, 4, 73, "right"), played(0, 1, 48, "left")] } }, "simple"],
  ["melody", { ...song, detailed: { ...song.detailed, events: [...chordEvents, note(0, 4, 73)] } }, "detailed"],
]) {
  test(`a ${what} note held into a section sounds at its start, on every pass`, () => {
    const player = open(data);
    player.byId.chords.checked = false;
    player.choose("version", version);
    player.pick(1);                                   // from 2 to 4
    player.loop(true);
    player.press();
    player.go(4.5);
    const held = player.started.filter(sound => Math.abs(sound.node.frequency.value - 440 * 2 ** (4 / 12)) < .01);
    assert.deepEqual(held.map(sound => +sound.at.toFixed(2)), [.08, 2.08, 4.08]);
    near(held[0].node.stopped, 2.08 + .07, .001);     // and not past the end of the section
  });
}

test("All songs is there beside the library, not once the page is moved out of its folder", () => {
  const shown = (address, title = "Song") => !open({ ...song, simple: { ...song.simple, title } }, { address }).byId["all-songs"].hidden;
  assert.equal(shown("/songs/Song/player.html"), true);
  assert.equal(shown("/Desktop/player.html"), false);
  assert.equal(shown("/songs/Renamed/player.html#library"), true);
  assert.equal(shown("/songs/50%25%20%231/player.html", "50% #1"), true);
  assert.equal(shown(`/songs/${encodeURIComponent("Café".normalize("NFD"))}/player.html`, "Café"), true);
});

/** How loud each part comes out of the speakers, by the pitch of its notes or the name of its recording. */
function heard(player) {
  const parts = {}, struck = new Set();
  for (const { name, node } of player.started) {
    const note = name ? node : node.to.to;
    if (struck.has(note)) continue;                   // a harmonic
    struck.add(note);
    const pitch = 69 + 12 * Math.log2(node.frequency.value / 440);
    const part = name ?? { 60: "chords", 72: "melody", 74: "melody", 75: "melody" }[Math.round(pitch)];
    let level = 1;
    for (let at = name ? node.to.to : note.to; at !== "speakers"; at = at.to) level *= at.gain?.value ?? 1;
    parts[part] = level;
  }
  return parts;
}
const audible = player => Object.entries(heard(player)).filter(([, level]) => level > 0).map(([part]) => part).sort();

test("the volume works on every sound, also while it plays, and full is as loud as before", async () => {
  const player = open();
  player.press();
  player.go(.5);
  assert.deepEqual(heard(player), { chords: 1, melody: 1 });
  await player.choose("sound", "original");
  assert.deepEqual(heard(player), { chords: 0, melody: 0, vocals: 1, instrumental: 1 });
  player.turn(50, true);
  const { vocals, instrumental } = heard(player);
  assert.ok(vocals > 0 && vocals < 1);
  assert.equal(vocals, instrumental);
  await player.choose("sound", "piano");
  player.clickAt(3);
  player.press();
  player.press();
  player.go(1);
  assert.equal(heard(player).melody, vocals);
  player.turn(0);
  assert.deepEqual(audible(player), []);
});

test("a volume set before the first Play counts", () => {
  const player = open();
  player.turn(0);
  player.press();
  assert.deepEqual(audible(player), []);
});

test("the speaker button and M mute, and bring back the level from before", () => {
  const player = open();
  const { mute, volume } = player.byId;
  const icon = () => player.byId["volume-icon"].attributes.d;
  const high = icon();
  player.turn(30);
  const low = icon();
  assert.equal(volume.attributes["aria-valuetext"], "30%");
  assert.equal(mute.attributes["aria-label"], "Mute");
  mute.fire("click");
  const muted = icon();
  assert.equal(new Set([high, low, muted]).size, 3);
  assert.equal(Number(volume.value), 0);
  assert.equal(mute.attributes["aria-label"], "Unmute");
  player.key("KeyM");
  assert.equal(Number(volume.value), 30);
  assert.equal(icon(), low);
  player.key("KeyM", "body", { repeat: true });       // held down
  player.key("KeyM", "body", { metaKey: true });      // minimises the window
  player.key("KeyM", "input[type=text]");             // typing
  assert.equal(Number(volume.value), 30);
  for (const value of [20, 5, 0]) player.turn(value, true);
  volume.fire("change");                              // dragged down to nothing
  player.key("KeyM");
  assert.equal(Number(volume.value), 30);
});

test("the volume is remembered, but no page opens silent", () => {
  const storage = {};
  const level = () => Number(open(song, { storage }).byId.volume.value);
  assert.equal(level(), 100);
  const player = open(song, { storage });
  player.turn(40);
  assert.equal(level(), 40);
  player.key("KeyM");
  assert.equal(level(), 40);
  for (const key of Object.keys(storage)) storage[key] = "nonsense";
  assert.equal(level(), 100);
});

test("a volume turned down to nothing step by step comes back at a level that can be heard", () => {
  const storage = {};
  const player = open(song, { storage });
  for (let value = 60; value >= 0; value -= 5) player.turn(value);    // as the arrow keys do
  player.key("KeyM");
  assert.equal(Number(player.byId.volume.value), 20);
  assert.equal(Number(open(song, { storage }).byId.volume.value), 20);
});

test("a quiet volume comes back as quiet after muting", () => {
  const player = open();
  player.turn(10);
  player.key("KeyM");
  player.key("KeyM");
  assert.equal(Number(player.byId.volume.value), 10);
});

test("a stored volume out of range is ignored", () => {
  const storage = {};
  open(song, { storage }).turn(40);
  const [key] = Object.keys(storage);
  for (const [stored, level] of [["-20", 100], ["0", 100], ["2", 100], ["1e9", 100], ["Infinity", 100], ["5", 5], ["100", 100]]) {
    storage[key] = stored;
    assert.equal(Number(open(song, { storage }).byId.volume.value), level, stored);
  }
});

test("Space plays and pauses right after the volume was used", () => {
  const player = open();
  player.page.fire("pointerdown");
  assert.equal(player.key("Space", "button"), true);
  assert.equal(player.playing, true);
  player.key("Tab");                                  // the arrows move the slider, so Space is free there
  assert.equal(player.key("Space", "input[type=range]"), true);
  assert.equal(player.playing, false);
});

for (const [sound, parts] of [["backing-melody", ["instrumental", "melody"]], ["voice-chords", ["chords", "vocals"]]]) {
  test(`${sound} layers the ${parts.join(" and the ")}, whatever the boxes of Piano melody say`, async () => {
    const player = open();
    player.byId.melody.checked = player.byId.chords.checked = false;
    player.press();
    player.go(1);
    assert.deepEqual(audible(player), []);
    await player.choose("sound", sound);
    assert.equal(player.byId["piano-parts"].disabled, true);
    assert.equal(player.byId["piano-parts"].hidden, false);   // the strip would move
    assert.deepEqual(audible(player), parts);
    near(player.shown, .92);
    near(recordings(player)[0].at - .08, recordings(player)[0].offset, 1e-9);
    await player.choose("sound", "piano");
    assert.equal(player.byId["piano-parts"].disabled, false);
    assert.deepEqual(audible(player), []);
  });
}

test("the layered melody follows Simple and Detailed", async () => {
  const player = open();
  await player.choose("sound", "backing-melody");
  player.clickAt(8);
  player.go(.3);
  const pitches = () => player.started.map(sound => Math.round(sound.node.frequency.value));
  const only = Math.round(440 * 2 ** (6 / 12));       // sung at 8.5 in the detailed version alone
  assert.equal(pitches().includes(only), false);
  player.choose("version", "detailed");
  assert.equal(pitches().includes(only), true);
  assert.deepEqual(audible(player), ["instrumental", "melody"]);
});

test("only sounds that the song has are offered", () => {
  const chordsOnly = { ...song, detailed: null, simple: { ...song.simple, events: chordEvents } };
  const { instrumental } = song.audio;
  assert.deepEqual(open().offered, ["backing", "original", "piano", "backing-melody", "voice-chords", "voice", "none"]);
  assert.deepEqual(open(piece).offered, ["backing", "piano", "none"]);
  assert.deepEqual(open({ ...chordsOnly, audio: { instrumental } }).offered, ["backing", "piano", "none"]);
  for (const data of [song, piece, chordsOnly]) {
    const player = open({ ...data, audio: {} });
    assert.deepEqual(player.offered, ["piano", "none"]);
    player.press();
    assert.equal(player.playing, true);
  }
});
