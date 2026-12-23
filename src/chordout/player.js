"use strict";
const $ = id => document.getElementById(id);
const DATA = JSON.parse($("data").textContent);
$("data").remove();    // the recording is in there; one copy is enough
const CELLS = DATA.simple.cells;
const CHORDS = DATA.simple.chords;
const SHORTEST = .05;  // seconds; with less than this left, Play starts over
const AHEAD = 1.5;     // seconds of sound queued, so a slowed-down background tab stays in time
const HANDS = ["right", "left"];
const PIECE = DATA.simple.events.some(e => HANDS.includes(e.part));   // nobody sings, and a piano plays it
const PIANO = PIECE ? HANDS : ["melody", "chords"];
const PARTS = [...PIANO, "vocals", "instrumental"];
// How loud each part of a sound is. The layered ones are turned down so that their sum doesn't clip.
const MIXES = {
  backing: { instrumental: 1 }, original: { instrumental: 1, vocals: 1 },
  piano: Object.fromEntries(PIANO.map(part => [part, 1])),
  "backing-melody": { instrumental: .6, melody: .5 }, "voice-chords": { vocals: .7, chords: .6 },
  voice: { vocals: 1 }, none: {},
};
// Strength of each harmonic of the piano-like tone, how loud each part is, and how long it fades out.
const HARMONICS = [1, .4, .18, .07];
const LEVEL = { melody: .3, chords: .1, right: .2, left: .16, vocals: .9, instrumental: .9 };
const RELEASE = { melody: .06, chords: .06, right: .06, left: .06, vocals: .005, instrumental: .005 };

const notesOf = name => DATA[name]?.events.filter(e => e.part !== "chords") ?? [];
const NOTES = { simple: notesOf("simple"), detailed: notesOf("detailed") };
const WRITTEN = [...NOTES.simple, ...NOTES.detailed];
const SINGS = WRITTEN.length > 0 && !PIECE;
const EVERYTHING = [...CELLS, ...DATA.simple.events, ...(DATA.detailed?.events ?? [])];
const END = EVERYTHING.reduce((time, e) => Math.max(time, e.end), DATA.length);
const PLAYABLE = "instrumental" in DATA.audio || EVERYTHING.length > CELLS.length;

let version = "simple";
let first = null, last = null;   // the picked cells, in click order; none means the whole song
let cursor = 0;                  // the place in the song while nothing plays
let audio = null;                // the AudioContext, the volume and each part's level
let run = null;                  // what is playing
let mixed = "piano";             // the sound that is heard, a key of MIXES
let loading = false;
const buffers = {};              // the decoded recordings
const loads = {};                // the recordings being decoded, as promises

/* The bars */

const nameOf = i => i + DATA.first ? `${i + DATA.first}` : "Pickup";
const unitName = i => i + DATA.first ? `${DATA.unit} ${i + DATA.first}` : "pickup";
const capital = text => text[0].toUpperCase() + text.slice(1);

function add(parent, tag, className, text) {
  const element = parent.appendChild(document.createElement(tag));
  element.className = className;
  element.textContent = text;
  return element;
}

const bars = CELLS.map((cell, i) => {
  const bar = add($("bars"), "button", "bar", "");
  bar.type = "button";
  const number = add(bar, "span", "number", nameOf(i));
  if (i + DATA.first) number.prepend(add(number, "span", "unseen", capital(DATA.unit) + " "));
  const beats = add(bar, "span", "beats", "");
  for (const token of cell.chords.split(" ")) {
    if (token === ".") add(beats, "span", "dot", "·").setAttribute("aria-hidden", "true");
    else add(beats, "span", "", token + " ");
  }
  bar.addEventListener("click", () => pick(i));
  return bar;
});

function pick(i) {
  stop();
  if (i === null) first = last = null;
  else if (first !== null && last === null) last = i;
  else [first, last] = [i, null];
  if (i !== null) cursor = range()[0];
  showSection();
}

function section() {
  if (first === null) return null;
  return last === null ? [first, first] : [Math.min(first, last), Math.max(first, last)];
}

/** What Play covers, in seconds. */
function range() {
  const picked = section();
  return picked ? [CELLS[picked[0]].start, CELLS[picked[1]].end] : [0, END];
}

function showSection() {
  const picked = section();
  bars.forEach((bar, i) => {
    bar.setAttribute("aria-pressed", picked !== null && i >= picked[0] && i <= picked[1]);
    bar.classList.toggle("from", picked !== null && i === picked[0]);
    bar.classList.toggle("to", picked !== null && i === picked[1]);
  });
  $("whole").hidden = picked === null;
  let text = "Whole song";
  if (picked) {
    const [from, to] = picked;
    if (from === to) text = capital(unitName(from));
    else if (from + DATA.first === 0) text = `Pickup to ${unitName(to)}`;
    else text = `${capital(DATA.unit)}s ${nameOf(from)}–${nameOf(to)}`;
    if (last === null) text += `. Now click the last ${DATA.unit}.`;
  }
  $("picked").textContent = text;
  layOut();
}

/* The strip. Items are made as they come near the screen and dropped when they leave. */

const calm = matchMedia("(prefers-reduced-motion: reduce)");
const EDGE = 400;                // pixels drawn beyond each side of the screen
const pencil = document.createElement("canvas").getContext("2d");
const gaps = DATA.beats.slice(1).map((beat, i) => beat - DATA.beats[i]).sort((a, b) => a - b);
const BEAT = gaps[gaps.length >> 1] || .5;
let width, nowX, scale;          // the screen's width, the line's place in it, and pixels per second
let items = [], filled;          // everything on the strip, and where it was last filled in
let near = [];                   // the chords and notes that are on the strip now
let litBar;
let origin = 0, markAt = 0;      // the time at the line's usual place, and how far the line is from it

const widthOf = (text, size, weight = 600) => {
  pencil.font = `${weight} ${size}px ${getComputedStyle($("view")).fontFamily}`;
  return pencil.measureText(text).width;
};

/** A chord's name with a large root, shrunk to fit `room` pixels. */
function writeChord(label, name, room) {
  const root = name.match(/^[A-G][#b]?(?!\.)/)?.[0] ?? "";
  const wide = widthOf(root, 1.35 * 24) + widthOf(name.slice(root.length), 24);
  label.style.fontSize = `${Math.max(9, Math.min(width < 640 ? 20 : 24, 24 * room / wide))}px`;
  add(label, "b", "", root);
  label.append(name.slice(root.length));
}

function chordItem(chord) {
  return { ...chord, className: `chord${chord.name === "N.C." ? " rest" : ""}`, gap: 3, dress(element, wide) {
    // A chord held over a bar line is named again there, or its name would leave the screen.
    const again = CELLS.filter(cell => cell.start > chord.start + 1e-6 && cell.start < chord.end - 1e-6);
    const room = (again[0] ? (again[0].start - chord.start) * scale : wide) - 18;
    writeChord(add(element, "span", "", ""), chord.name, room);
    for (const cell of again) {
      const label = add(element, "span", "held", "");
      label.style.left = `${(cell.start - chord.start) * scale}px`;
      writeChord(label, chord.name, (Math.min(cell.end, chord.end) - cell.start) * scale - 18);
    }
  } };
}

const [LOW, HIGH] = WRITTEN.reduce(([low, high], { midi }) => [Math.min(low, midi), Math.max(high, midi)], [127, 0]);
// A narrow melody sits in the middle instead of filling the height.
const REACH = Math.max(12, HIGH - LOW), TOP = (HIGH + LOW + REACH) / 2;
const pitchAt = midi => (TOP - midi) / REACH;

function layOut() {
  width = $("view").clientWidth;
  scale = (width < 640 ? 62 : 92) / BEAT;
  nowX = Math.round(width * (width < 640 ? .2 : .27));
  $("view").style.setProperty("--now-x", `${nowX}px`);
  const picked = section();
  const end = CELLS.at(-1)?.end;
  items = [
    ...(picked ? [{ start: range()[0], end: range()[1], className: "stretch", gap: 0 }] : []),
    ...CELLS.map((cell, i) => ({ start: cell.start, end: cell.end, className: "line", text: nameOf(i), gap: 0 })),
    ...(CELLS.length ? [{ start: end, end, className: "line" }] : []),
    ...DATA.beats.map(beat => ({ start: beat, end: beat, className: "beat" })),
    ...CHORDS.map(chordItem),
    ...NOTES[version].map(note => ({ ...note, className: `note ${note.part}`, gap: PIECE ? 2 : 1, dress(element, wide) {
      element.style.setProperty("--pitch", pitchAt(note.midi));
      // The full name, or else without its octave, or else none.
      const names = [note.name, note.name.replace(/\d+$/, "")];
      element.textContent = names.find(name => widthOf(name, PIECE ? 11.8 : 13.2, 500) + (PIECE ? 3 : 6) < wide) ?? "";
    } })),
  ];
  filled = Infinity;
  $("strip").replaceChildren();
  draw(position());
}

function fill(time) {
  filled = time * scale;
  const from = time - (nowX + EDGE) / scale, to = time + (width - nowX + EDGE) / scale;
  for (const item of items) {
    const inside = item.end > from && item.start < to;
    if (inside === Boolean(item.element)) continue;
    if (!inside) { item.element.remove(); item.element = item.state = null; continue; }
    const element = item.element = add($("strip"), "div", item.className, item.text ?? "");
    const wide = Math.max(3, (item.end - item.start) * scale - item.gap);
    element.style.left = `${item.start * scale}px`;
    if (item.gap !== undefined) element.style.width = `${wide}px`;
    item.dress?.(element, wide);
  }
  near = items.filter(item => item.element && item.dress);
}

/** Everything that follows the place in the song. While playing, this runs on every frame. */
function draw(time) {
  const current = item => item.start <= time + 1e-6 && time + 1e-6 < item.end;
  const cell = CELLS.findIndex(current);
  let left = time, mark = 0;
  if (run && calm.matches) {
    // Without scrolling: the strip steps by bar, and the line by beat.
    if (cell >= 0) {
      left = CELLS[cell].start;
      mark = Math.max(0, (DATA.beats.findLast(beat => beat <= time + 1e-6) ?? 0) - left) * scale;
    } else {
      // Outside the bars, as if four typical beats made one.
      const from = CELLS.findLast(c => c.end <= time + 1e-6)?.end ?? 0;
      const beats = Math.floor((time - from) / BEAT + 1e-6);
      left = from + (beats - beats % 4) * BEAT;
      mark = beats % 4 * BEAT * scale;
    }
  }
  origin = left;
  if (Math.abs(left * scale - filled) > EDGE / 2) fill(left);
  $("strip").style.transform = `translate3d(${nowX - left * scale}px, 0, 0)`;
  if (mark !== markAt) $("mark").style.transform = `translate3d(${markAt = mark}px, 0, 0)`;
  for (const item of near) {
    const state = current(item) ? "now" : item.end <= time + 1e-6 ? "past" : "ahead";
    if (state === item.state) continue;
    item.state = state;
    item.element.classList.toggle("now", state === "now");
    item.element.classList.toggle("past", state === "past");
  }
  const bar = run ? bars[cell] : undefined;
  if (bar !== litBar) {
    litBar?.removeAttribute("aria-current");
    litBar?.classList.remove("now");
    bar?.setAttribute("aria-current", "true");
    bar?.classList.add("now");
    litBar = bar;
  }
  if (!run) {
    $("view").setAttribute("aria-valuemax", CELLS.length);
    $("view").setAttribute("aria-valuemin", 0);
    $("view").setAttribute("aria-valuenow", cell + 1);
    $("view").setAttribute("aria-valuetext", cell < 0 ? `${Math.round(time)} seconds`
      : `${capital(unitName(cell))}, ${CELLS[cell].chords.replaceAll(" .", "")}`);
  }
}

/** Go to a place. While playing, the sound goes there too. */
function seek(time) {
  const playing = run !== null;
  stop();
  cursor = Math.min(Math.max(time, 0), END);
  if (playing) start();
  else draw(cursor);
}

/** Play from a place, even one outside the picked section. */
function playFrom(time) {
  if (time > END - SHORTEST) {   // nothing is left to play there
    stop();
    seek(END);
    return;
  }
  const playing = run !== null;
  const [from, to] = range();
  if (time < from || time >= to) pick(null);
  stop();
  seek(time);
  if (playing) start();
  else play();
}

let drag = null;
$("view").addEventListener("pointerdown", event => {
  if (event.button !== 0) return;
  drag = { x: event.clientX, from: null };
  $("view").setPointerCapture(event.pointerId);
});
$("view").addEventListener("pointermove", event => {
  if (!drag) return;
  if (drag.from === null) {
    if (Math.abs(event.clientX - drag.x) < 5) return;
    stop();
    drag.from = cursor;
    $("view").classList.add("dragging");
  }
  seek(drag.from + (drag.x - event.clientX) / scale);
});
$("view").addEventListener("pointerup", event => {
  if (drag && drag.from === null) {
    const x = event.clientX - $("view").getBoundingClientRect().left;
    playFrom(origin + (x - nowX) / scale);
  }
  endDrag();
});
const endDrag = () => { drag = null; $("view").classList.remove("dragging"); };
$("view").addEventListener("pointercancel", endDrag);
$("view").addEventListener("wheel", event => {
  // Up and down still scrolls the page.
  if (Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
  event.preventDefault();
  if (!run) seek(cursor + event.deltaX / scale);
}, { passive: false });
$("view").addEventListener("keydown", event => {
  if (event.metaKey || event.ctrlKey || event.altKey || !CELLS.length) return;
  const time = position();
  const cell = CELLS.findLastIndex(c => c.start <= time + 1e-6);
  const to = { ArrowLeft: cell - 1, ArrowDown: cell - 1, ArrowRight: cell + 1, ArrowUp: cell + 1,
               PageDown: cell - 4, PageUp: cell + 4, Home: 0, End: CELLS.length - 1 }[event.key];
  if (to === undefined) return;
  event.preventDefault();
  seek(CELLS[Math.min(Math.max(to, 0), CELLS.length - 1)].start);
});

/* Sound */

function openAudio() {
  if (audio) return;
  // The recording's own rate. Otherwise a headset in call mode when the page opens would dull it for good.
  const context = new AudioContext({ sampleRate: 44100 });
  const volume = context.createGain();
  volume.gain.value = loudness();
  volume.connect(context.destination);
  const piano = context.createDynamicsCompressor();
  piano.connect(volume);
  // Stopped by the system, for a call for example: pause, so that Play starts it again.
  context.addEventListener("statechange", () => { if (context.state !== "running") stop(); });
  audio = { context, volume };
  for (const part of PARTS) {
    audio[part] = context.createGain();
    audio[part].connect(PIANO.includes(part) ? piano : volume);
    audio[part].gain.value = levelOf(part);
  }
}

// The boxes belong to the piano sound alone.
const levelOf = part => mixed === "piano" && $(part)?.checked === false ? 0 : MIXES[mixed][part] ?? 0;

function mix() {
  for (const part of audio ? PARTS : []) {
    audio[part].gain.setTargetAtTime(levelOf(part), audio.context.currentTime, .01);
  }
}

const VOLUME = "chordout-volume";   // its name in the browser's storage
let level = 100;                 // the volume to come back to after silence
try {
  const kept = Number(localStorage.getItem(VOLUME));
  if (kept >= 5 && kept <= 100) level = kept;
} catch { /* storage is off */ }

// Squared, because on a straight scale most of the change would be heard near the bottom of the slider.
const loudness = () => ($("volume").value / 100) ** 2;

function setVolume(value) {
  $("volume").value = value;
  audio?.volume.gain.setTargetAtTime(loudness(), audio.context.currentTime, .01);
  $("volume").setAttribute("aria-valuetext", `${value}%`);
  $("volume-icon").setAttribute("d", value === 0 ? "M10.5 6l4 4M14.5 6l-4 4"
    : `M10 5.7a3.2 3.2 0 0 1 0 4.6${value > 50 ? "M12.2 3.5a6.4 6.4 0 0 1 0 9" : ""}`);
  $("mute").setAttribute("aria-label", value ? "Mute" : "Unmute");
  $("mute").title = value ? "Mute (M)" : "Unmute (M)";
}

/** The slider was let go. The arrow keys do that at every step down to silence, so the faintest levels aren't kept. */
function keepVolume() {
  if ($("volume").value < 20) return;
  level = Number($("volume").value);
  try { localStorage.setItem(VOLUME, level); } catch { /* storage is off */ }
}

function mute() {
  const value = Number($("volume").value);
  level = value || level;
  setVolume(value ? 0 : level);
}

/** From base64. `fetch` can't read it for us: the page may not use the network. */
function bytes(text) {
  const binary = atob(text);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < out.length; i++) out[i] = binary.charCodeAt(i);
  return out;
}

async function load(part) {
  buffers[part] = await audio.context.decodeAudioData(bytes(DATA.audio[part]).buffer);
  delete DATA.audio[part];
  if (run) requeue(part);
}

let asked = "piano";             // the sound that was chosen last, perhaps still loading
async function choose(sound) {
  asked = sound;
  $("piano-parts").disabled = sound !== "piano";   // hiding them would move the strip
  const missing = Object.keys(MIXES[sound]).filter(part => part in DATA.audio);
  loading = missing.length > 0;
  $("notice").textContent = loading ? "Loading the recording…" : "";
  showPlaying();
  try {
    if (loading) openAudio();
    // One after the other, so that both are never held twice at once.
    for (const part of missing) await (loads[part] ??= load(part));
  } catch {
    for (const part of missing) if (!buffers[part]) delete loads[part];
    if (asked !== sound) return;
    for (const radio of document.getElementsByName("sound")) radio.checked = radio.value === mixed;
    choose(mixed);
    $("notice").textContent = "This browser could not open the recording.";
    return;
  }
  if (asked !== sound) return;
  loading = false;
  mixed = sound;
  mix();
  $("notice").textContent = "";
  showPlaying();
}

/** One note or stretch of recording. `shift` takes its times from the song to the audio clock. */
function sound(part, { midi, start, end }, shift) {
  const { context } = audio;
  // A little ahead, so that a recording joined midway starts exactly where it should.
  const begin = Math.max(start + shift, context.currentTime + .03, run.start);
  const finish = end + shift;
  if (finish - begin < .03) return;     // nothing worth hearing is left of it
  const gain = context.createGain();
  gain.connect(audio[part]);
  gain.gain.setValueAtTime(0, begin);
  gain.gain.linearRampToValueAtTime(LEVEL[part], begin + .005);
  gain.gain.setValueAtTime(LEVEL[part], finish);
  gain.gain.linearRampToValueAtTime(0, finish + RELEASE[part]);
  const tones = buffers[part] ? [context.createBufferSource()] : HARMONICS.map((strength, i) => {
    const tone = context.createOscillator();
    const fade = context.createGain();
    tone.frequency.value = 440 * 2 ** ((midi - 69) / 12) * (i + 1);
    // Low notes ring longer, and high harmonics fade first.
    const ring = 1.4 * 2 ** ((60 - midi) / 24) / (1 + .7 * i);
    fade.gain.setValueAtTime(strength, begin);
    fade.gain.setTargetAtTime(0, begin, ring);
    tone.connect(fade).connect(gain);
    return tone;
  });
  if (buffers[part]) {
    tones[0].buffer = buffers[part];
    tones[0].connect(gain);
  }
  for (const tone of tones) {
    if (buffers[part]) tone.start(begin, begin - shift);
    else tone.start(begin);
    tone.stop(finish + RELEASE[part] + .01);
  }
  const { voices } = run;
  const voice = { part, begin, gain, tones };
  voices.add(voice);
  tones[0].onended = () => { voices.delete(voice); gain.disconnect(); };
}

/** Silence the voices that `which` accepts: sounding ones fade in 15 ms, queued ones never start. */
function silence(which) {
  const now = audio.context.currentTime;
  for (const voice of run.voices) {
    if (!which(voice)) continue;
    run.voices.delete(voice);
    if (voice.begin > now) { voice.gain.disconnect(); for (const tone of voice.tones) tone.stop(now); continue; }
    const level = voice.gain.gain.value;
    voice.gain.gain.cancelScheduledValues(now);
    voice.gain.gain.setValueAtTime(level, now);
    voice.gain.gain.linearRampToValueAtTime(0, now + .015);
    for (const tone of voice.tones) tone.stop(now + .02);
  }
}

/* Playing. A "pass" is one time through the section. */

// `run.at` is where the first pass begins on the audio clock, even if it is joined midway.
const passStart = pass => run.at + pass * (run.to - run.from);
const passAt = time => Math.max(0, Math.floor((time - run.at) / (run.to - run.from)));
const isOver = () => audio.context.currentTime >= passStart(run.lastPass + 1);

function eventsOf(part) {
  const { from, to } = run;
  if (buffers[part]) return [{ start: from, end: Math.min(to, buffers[part].duration) }];
  return DATA[version].events
    .filter(e => e.part === part && e.start < to && e.end > from)
    .map(e => ({ midi: e.midi, start: Math.max(e.start, from), end: Math.min(e.end, to) }));
}

function play() {
  if (!$("play").disabled) start();
}

/** Play from the cursor. Also used to carry on from a new place while a recording loads. */
function start() {
  const [from, to] = range();
  openAudio();
  audio.context.resume().catch(stop);
  if (cursor < from || cursor > to - SHORTEST) cursor = from;
  const begin = audio.context.currentTime + .08;
  run = { from, to, start: begin, at: begin - (cursor - from), lastPass: 0, voices: new Set(), queues: {}, clock: null };
  for (const part of PARTS) run.queues[part] = { events: eventsOf(part), pass: 0, next: 0 };
  run.timer = setInterval(queue, 100);
  queue();
  showPlaying();
  run.frame = requestAnimationFrame(follow);
}

function follow(now) {
  run.frame = requestAnimationFrame(follow);
  draw(position(now));
}

/** Stop here; Play carries on from the same place. */
function stop() {
  if (!run) return;
  cursor = position();
  silence(() => true);
  clearInterval(run.timer);
  cancelAnimationFrame(run.frame);
  run = null;
  showPlaying();
  draw(cursor);
}

function finish() {
  stop();
  seek(range()[0]);
}

function showPlaying() {
  $("play").disabled = !PLAYABLE || (loading && !run);
  $("play-label").textContent = run ? "Pause" : "Play";
  $("play-icon").setAttribute("d", run ? "M3 2h3.5v12H3zM9.5 2H13v12H9.5z" : "M3.5 1.5v13L14 8z");
}

/** Seconds on the audio clock that are heard at `now`, a time in ms from the page's clock. */
function heard(now) {
  // What is heard left the audio clock a little earlier, above all on wireless headphones.
  const time = audio.context.currentTime - (audio.context.outputLatency || 0);
  if (time < run.start) return run.start;
  // The audio clock moves in steps of several ms. Run on the page's clock, and lean towards the audio's.
  const guess = run.clock ? run.clock.time + (now - run.clock.now) / 1000 : time;
  const error = time - guess;
  // It never runs far ahead, so it waits if the audio clock stands still.
  run.clock = { now, time: error > .1 ? time : Math.min(guess + error * .05, time + .05) };
  return Math.max(run.start, run.clock.time);
}

/** The place in the song, in seconds; never past the end of the section. */
function position(now = performance.now()) {
  if (!run) return cursor;
  const time = heard(now);
  const pass = Math.min(passAt(time), run.lastPass);
  return Math.min(time - passStart(pass) + run.from, run.to - .001);
}

function queue() {
  const until = audio.context.currentTime + AHEAD;
  for (const part of PARTS) {
    const q = run.queues[part];
    for (;;) {
      const shift = passStart(q.pass) - run.from;
      while (q.next < q.events.length && q.events[q.next].start + shift < until) sound(part, q.events[q.next++], shift);
      if (q.next < q.events.length || !$("loop").checked || passStart(q.pass + 1) >= until) break;
      q.pass++;
      q.next = 0;
      run.lastPass = Math.max(run.lastPass, q.pass);
    }
  }
  if (audio.context.currentTime >= passStart(run.lastPass + 1) + .07 + (audio.context.outputLatency || 0)) finish();
}

/** Loop was switched off: finish this pass, and drop what is queued of the next. */
function endLoop() {
  const pass = passAt(audio.context.currentTime);
  silence(voice => voice.begin >= passStart(pass + 1) - 1e-6);
  for (const q of Object.values(run.queues)) {
    if (q.pass > pass) [q.pass, q.next] = [pass, q.events.length];
  }
  run.lastPass = pass;
}

/** A part has changed: carry on from here with what it is now. A note under way is struck again. */
function requeue(part) {
  if (isOver()) return finish();
  silence(voice => voice.part === part);
  run.queues[part] = { events: eventsOf(part), pass: passAt(audio.context.currentTime), next: 0 };
  queue();
}

/* Sheet music */

const sheet = $("sheet");
const covers = matchMedia("(max-width: 56rem)");
let drawn = null;                // the version whose pages are in the panel

function showSheet() {
  const versions = Object.keys(DATA.sheets);
  const name = versions.includes(version) ? version : versions[0];
  if (!sheet.open || drawn === name) return;
  drawn = name;
  const { svgs, pdf } = DATA.sheets[name];
  $("sheet-title").textContent = DATA.detailed ? `${capital(name)} sheet music` : "Sheet music";
  $("sheet-note").hidden = !DATA.detailed || versions.length > 1;
  $("sheet-note").textContent = `Only the ${name} sheet music could be drawn, so it is shown for both versions.`;
  $("pages").replaceChildren(...svgs.map((svg, i) => {
    const image = document.createElement("img");
    image.src = `data:image/svg+xml;base64,${svg}`;
    image.alt = `Sheet music, page ${i + 1} of ${svgs.length}`;
    return image;
  }));
  URL.revokeObjectURL($("download").href);
  $("download").href = URL.createObjectURL(new Blob([bytes(pdf)], { type: "application/pdf" }));
  $("download").download = `${DATA.simple.title}${DATA.detailed ? ` (${name})` : ""}.pdf`;
}

/** Beside the strip where there is room, and over the page where there isn't. */
function openSheet() {
  if (covers.matches) sheet.showModal();
  else sheet.show();
  document.body.classList.add("beside");
  $("open-sheet").setAttribute("aria-expanded", "true");
  showSheet();
}

$("open-sheet").hidden = !Object.keys(DATA.sheets).length;
$("open-sheet").addEventListener("click", () => sheet.open ? sheet.close() : openSheet());
$("close-sheet").addEventListener("click", () => sheet.close());
sheet.addEventListener("close", () => {
  if (sheet.open) return;        // it was only moved, see below
  document.body.classList.remove("beside");
  $("open-sheet").setAttribute("aria-expanded", "false");
  $("open-sheet").focus();
});
covers.addEventListener("change", () => { if (sheet.open) { sheet.close(); openSheet(); } });

/* Controls */

const toggle = () => run ? stop() : play();
$("play").addEventListener("click", toggle);
$("restart").addEventListener("click", () => seek(range()[0]));
$("whole").addEventListener("click", () => { pick(null); $("play").focus(); });
$("loop").addEventListener("change", () => {
  if (!run) return;
  if (isOver()) finish();
  else if ($("loop").checked) queue();
  else endLoop();
});
$("mute").addEventListener("click", mute);
$("volume").addEventListener("input", () => setVolume(Number($("volume").value)));
$("volume").addEventListener("change", keepVolume);
setVolume(level);
for (const part of ["melody", "chords", ...HANDS]) {
  $(part).closest("label").hidden = !PIANO.includes(part);
  $(part).addEventListener("change", mix);
}
for (const radio of document.getElementsByName("sound")) {
  radio.addEventListener("change", () => choose(radio.value));
}
for (const radio of document.getElementsByName("version")) {
  radio.addEventListener("change", () => {
    version = radio.value;
    if (run) requeue("melody");
    layOut();
    showSheet();
  });
}

// Space belongs to a button or checkbox only if the keyboard was used to get there. After a click it
// plays and pauses. Radios don't need it: the arrow keys choose them.
let byKeyboard = false, spaceTaken = false;
document.addEventListener("pointerdown", () => { byKeyboard = false; }, true);
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && sheet.open) sheet.close();
  if (event.key === "Tab") byKeyboard = true;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (event.code === "KeyM" && !event.repeat && !event.target.matches("input[type=text], input[type=search], textarea")) mute();
  spaceTaken = event.code === "Space" && !(byKeyboard && event.target.matches("button, input[type=checkbox]"));
  // By place on the keyboard, so it also works with a Thai layout.
  if (event.code !== "KeyP" && !spaceTaken) return;
  event.preventDefault();        // Space would scroll the page
  if (!event.repeat) toggle();
});
// Some browsers press a button when Space is let go.
document.addEventListener("keyup", event => { if (event.code === "Space" && spaceTaken) event.preventDefault(); });

for (const radio of document.getElementsByName("sound")) {
  // Nobody sings: the backing track is the song.
  radio.closest("label").hidden = !SINGS && !["backing", "piano", "none"].includes(radio.value)
    || Object.keys(MIXES[radio.value]).some(part => !PIANO.includes(part) && !(part in DATA.audio));
}
if (!SINGS) {
  $("backing-label").textContent = "Original song";
  $("piano-label").textContent = PIECE ? "Piano" : "Piano chords";
}
$("versions").hidden = !DATA.detailed;
$("piano-parts").hidden = !WRITTEN.length;
$("piano-parts").setAttribute("aria-label", PIECE ? "Hands to play" : "Parts to play");
$("view").classList.toggle("unsung", !WRITTEN.length);
$("view").classList.toggle("piece", PIECE);
for (let midi = 0; WRITTEN.length && midi < 128; midi += 12) {
  if (midi < TOP - REACH || midi > TOP) continue;
  const line = add($("octaves"), "div", "octave", "");
  line.style.setProperty("--pitch", pitchAt(midi));
  add(line, "span", "", `C${midi / 12 - 1}`);
}
$("help").textContent = CELLS.length
  ? `Click a first and a last ${DATA.unit} to pick a section. Press Space to play or pause.`
  : "No chords were found in this song.";
showPlaying();
showSection();
new ResizeObserver(() => { if ($("view").clientWidth !== width) layOut(); }).observe($("view"));

// The library is beside the song's folder, which has the song's name unless it was renamed. The library's own
// links say #library. A page moved out of its folder has no library to go back to.
const folder = decodeURIComponent(location.pathname).split("/").at(-2);
$("all-songs").hidden = location.hash !== "#library" && folder?.normalize() !== DATA.simple.title.normalize();
