// Runs the player's own script against a pretend page and audio clock: node player_check.js player.html
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const html = fs.readFileSync(process.env.PLAYER, "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
const ids = [...html.matchAll(/ id="([\w-]+)"/g)].map(match => match[1]);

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
function open(data = song, { latency = 0, decode = async name => ({ name, duration: data.length }) } = {}) {
  let time = 0, frame = null, timer = null;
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
    get currentTime() { return time; }
    get outputLatency() { return latency; }
    createDynamicsCompressor() { return node(); }
    createGain() { return node(); }
    createOscillator() { return node(); }
    createBufferSource() { return node(); }
    async decodeAudioData(buffer) {
      const name = Buffer.from(buffer).toString();
      decoded.push(name);
      return decode(name);
    }
    resume() {}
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
      closest: () => element(), prepend() {}, remove() {}, focus() {}, setPointerCapture() {},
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
  byId.melody.checked = byId.chords.checked = true;
  const radios = {
    version: ["simple", "detailed"].map(value => element({ value })),
    sound: ["backing", "original", "piano", "voice", "none"].map(value => element({ value })),
  };
  const context = {
    document: Object.assign(page, {
      body: element(), getElementById: id => byId[id] ?? null, createElement: () => element(),
      createElementNS: () => element(), getElementsByName: name => radios[name],
    }),
    AudioContext, console, atob, innerHeight: 800, scrollBy() {},
    performance: { now: () => time * 1000 },
    matchMedia: () => element({ matches: false }), getComputedStyle: () => ({ fontFamily: "x" }),
    ResizeObserver: class { observe() {} },
    setInterval: run => ((timer = run), 1), clearInterval: () => (timer = null),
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
    press: () => page.fire("keydown", { code: "KeyP" }),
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
