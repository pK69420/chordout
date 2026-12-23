// Runs the script of the app's page against a pretend browser and app: PAGE=page.html node app_check.js
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const html = fs.readFileSync(process.env.PAGE, "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
const ROW = 80, ABOVE = 200;        // pixels: every row, and what is above the first one

class Element {
  constructor(page, tag, attributes = {}) {
    Object.assign(this, { page, tag, attributes, children: [], parent: null, listeners: {}, dataset: {}, text: "", files: [], value: "" });
    this.hidden = "hidden" in attributes;
  }
  get id() { return this.attributes.id; }
  get className() { return this.attributes.class ?? ""; }
  set className(value) { this.attributes.class = value; }
  get href() { return this.attributes.href; }
  set href(value) { this.attributes.href = value; }
  get content() { return this.tag === "template" ? this : this.attributes.content; }
  get firstElementChild() { return this.children[0] ?? null; }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  set textContent(text) { this.page.writes.push([this.id, text]); this.replaceChildren(); this.text = text; }
  get isConnected() { return this === this.page.body || !!this.parent?.isConnected; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  cloneNode() {
    const copy = new Element(this.page, this.tag, { ...this.attributes });
    copy.text = this.text;
    copy.append(...this.children.map(child => child.cloneNode()));
    return copy;
  }
  remove() {
    if (this.contains(this.page.document.activeElement)) this.page.document.activeElement = this.page.body;
    if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this);
    this.parent = null;
  }
  insertBefore(child, next) {
    child.remove();     // as in a browser, moving a row takes the focus out of it
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, child);
    child.parent = this;
  }
  append(...children) { for (const child of children) this.insertBefore(child, null); }
  replaceChildren(...children) { for (const child of [...this.children]) child.remove(); this.append(...children); }
  contains(other) { return !!other && (other === this || this.contains(other.parent)); }
  closest(tag) { return this.tag === tag ? this : this.parent?.closest(tag) ?? null; }
  matches(selector) {
    const [, tag, name, of, kind, hover] = selector.match(/^([a-z][a-z0-9]*)?(?:#([\w-]+))?(?:\[name=(\w+)\])?(?:\.([\w-]+))?(:hover)?$/);
    return (!tag || tag === this.tag) && (!name || name === this.id) && (!of || of === this.attributes.name)
      && (!kind || this.className.split(" ").includes(kind)) && (!hover || this.contains(this.page.pointed));
  }
  querySelectorAll(selector) {
    const [last, parent] = selector.split(" > ").reverse();
    const all = this.children.flatMap(child => child.tag === "template" ? [child] : [child, ...child.querySelectorAll("*")]);
    if (selector === "*") return all;
    return all.filter(element => element.matches(last) && (!parent || element.parent.matches(parent)));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  addEventListener(type, run) { (this.listeners[type] ??= []).push(run); }
  fire(type, values = {}) {
    const event = { target: this, prevented: false, preventDefault() { this.prevented = true; }, ...values };
    for (const run of [this[`on${type}`], ...this.listeners[type] ?? []]) run?.(event);
    return event;
  }
  click() { this.clicked = true; return this.fire("click"); }
  focus() {
    const able = ["a", "button", "input"].includes(this.tag) || "tabIndex" in this;
    if (able && !this.hidden && this.isConnected) this.page.document.activeElement = this;
  }
  getBoundingClientRect() {
    const row = this.page.body.querySelectorAll("li").filter(li => !li.hidden).indexOf(this.closest("li"));
    const top = ABOVE + row * ROW - this.page.window.scrollY;
    return { top, bottom: top + ROW };
  }
}

function parse(page, text) {
  const root = new Element(page, "root"), open = [root];
  for (const [, comment, end, tag, attributes, words] of text.matchAll(/(<!--.*?-->|<!DOCTYPE[^>]*>)|<\/(\w+)>|<(\w+)((?:"[^"]*"|[^>"])*)>|([^<]+)/gs)) {
    if (comment) continue;
    if (end) open.pop();
    else if (words !== undefined) { if (words.trim()) open.at(-1).text += words; }
    else {
      const values = Object.fromEntries([...attributes.matchAll(/([\w-]+)(?:="([^"]*)")?/g)].map(([, name, value]) => [name, value ?? ""]));
      const element = new Element(page, tag, values);
      open.at(-1).append(element);
      if (!["meta", "link", "input", "br"].includes(tag)) open.push(element);
    }
  }
  return root;
}

const settle = async () => { for (let i = 0; i < 30; i++) await null; };
const job = (id, name, state = "running", more = {}) => ({ id, name, state, step: state === "running" ? "Separating the voice..." : "", seconds: 0, error: "", ...more });
const song = (folder, facts = ["Key: G", "3:16"]) => ({ folder, title: folder, facts });

const file = (name, more = {}) => ({ name, size: 5, slice: () => ({ arrayBuffer: async () => new ArrayBuffer(1) }), ...more });
const gone = () => { throw new TypeError("Failed to fetch"); };        // the answer of an app that was stopped
const old = () => [403, { error: "this page is from an earlier start of the app; reload it" }];

/** The page after loading, and the app behind it. */
async function open({ jobs = [], songs = [], stored = {}, run = "1st", answer = null, first = { jobs, songs } } = {}) {
  const page = { document: {}, writes: [], pointed: null, timers: new Map(), asked: [], reloads: 0, jobs, songs, answer };
  const text = html.replace(/<style>.*?<\/style>/s, "").replace(/<script>.*?<\/script>/s, "")
    .replace(/(name="run" content=)"[^"]*"/, `$1"${run}"`).replace(/(id="state">).*?(<\/script>)/s, "$1$2");
  const window = page.window = new Element(page, "window");
  page.body = parse(page, text);
  const document = page.document = page.body;
  document.activeElement = page.body;
  document.getElementById = id => page.body.querySelectorAll("*").find(element => element.id === id) ?? null;
  document.createElement = tag => new Element(page, tag);
  page.$ = document.getElementById;
  page.$("state").text = JSON.stringify(first);
  page.writes.length = 0;
  let last = 0;
  const reply = (status, body) => ({ ok: status < 300, status, json: async () => structuredClone(body) });
  Object.defineProperties(window, Object.getOwnPropertyDescriptors({
    document, window, scrollY: 0, console, Map, Set, JSON, Promise, encodeURIComponent, decodeURIComponent,
    addEventListener: window.addEventListener.bind(window),
    scrollBy(x, y) { window.scrollY += y; }, scrollTo(x, y) { window.scrollY = y; },
    location: { reload() { page.reloads++; } },
    get sessionStorage() {
      if (!stored) throw new Error("storage is blocked");
      return { getItem: key => stored[key] ?? null, setItem(key, value) { stored[key] = value; } };
    },
    setTimeout(run, delay) { page.timers.set(++last, { run, delay }); return last; },
    clearTimeout(id) { page.timers.delete(id); },
    async fetch(address, { method = "GET", headers = {}, body } = {}) {
      page.asked.push({ method, address, secret: headers["X-Chordout"], body });
      const own = page.answer?.(method, address, body);
      if (own) return reply(...await own);
      return method === "PUT" ? reply(201, page.accept(decodeURIComponent(address.split("name=")[1])))
        : method === "DELETE" ? reply(204) : reply(200, { jobs: page.jobs, songs: page.songs });
    },
  }));
  page.accept = name => { const added = job(String(100 + page.asked.length), name, "waiting"); page.jobs = [...page.jobs, added]; return added; };
  page.poll = async (values = {}) => {        // the app has moved on, and the page asks
    Object.assign(page, values);
    const [id, { run }] = [...page.timers][0];
    page.timers.delete(id);
    run();
    await settle();
  };
  page.rows = list => page.$(list).children;
  page.names = list => page.rows(list).filter(row => !row.hidden).map(row => row.querySelector("h2").textContent);
  page.reasons = () => page.rows("jobs").map(row => row.querySelector(".facts").children[0].textContent);
  page.press = async (name, label) => {
    const button = page.rows("jobs").find(row => row.querySelector("h2").textContent === name).querySelector("button");
    assert.deepEqual([button.textContent, button.hidden], [label, false]);
    button.click();
    await settle();
  };
  page.said = () => page.writes.filter(([id, text]) => ["told", "message"].includes(id) && text).map(([, text]) => text);
  page.choose = async (...files) => { Object.assign(page.$("files"), { files, value: "C:\\fakepath" }); page.$("files").fire("change"); await settle(); };
  page.drop = async (...items) => {
    const event = window.fire("drop", { dataTransfer: { types: [], items: items.map(item => ({
      kind: typeof item === "string" ? "string" : "file", getAsFile: () => item,
      webkitGetAsEntry: () => typeof item === "string" ? null : { isDirectory: !!item.folder },
    })) } });
    await settle();
    return event;
  };
  vm.runInNewContext(script, window);
  await settle();
  return page;
}

test("each job has its name, step, time and a named button; the next to finish is nearest the songs", async () => {
  const page = await open({ jobs: [job("1", "bad.mp3", "failed", { error: "bad.mp3 is silent", seconds: 9 }),
    job("2", "a.mp3", "running", { seconds: 84 }), job("3", "b.mp3", "waiting"), job("4", "c.mp3", "waiting")] });
  assert.deepEqual(page.names("jobs"), ["c.mp3", "b.mp3", "a.mp3", "bad.mp3"]);
  const facts = page.rows("jobs").map(row => row.querySelector(".facts").children.filter(part => !part.hidden).map(part => part.textContent));
  assert.deepEqual(facts, [["Waiting, number 2 in line"], ["Waiting, next in line"], ["Separating the voice...", "1:24"], ["bad.mp3 is silent"]]);
  const buttons = page.rows("jobs").map(row => row.querySelector("button"));
  assert.deepEqual(buttons.map(button => button.textContent), ["Cancel", "Cancel", "Cancel", "Dismiss"]);
  assert.equal(buttons[3].attributes["aria-label"], "Dismiss bad.mp3");
});

test("a finished song takes the place of its job and nothing else is touched", async () => {
  const page = await open({ jobs: [job("1", "New v1.mp3"), job("2", "b.mp3", "waiting")], songs: [song("Old"), song("Older")] });
  const [old, older] = page.rows("songs"), waiting = page.rows("jobs")[0];
  const link = old.querySelector("a"), top = old.getBoundingClientRect().top;
  link.focus();
  await page.poll({ songs: [song("New v1"), song("Old"), song("Older")] });    // for a moment it is in both
  assert.deepEqual([page.names("jobs"), page.names("songs")], [["b.mp3", "New v1.mp3"], ["Old", "Older"]]);
  await page.poll({ jobs: [job("2", "b.mp3")] });
  assert.deepEqual([page.names("jobs"), page.names("songs")], [["b.mp3"], ["New v1", "Old", "Older"]]);
  assert.ok(page.rows("songs")[1] === old && page.rows("songs")[2] === older && page.rows("jobs")[0] === waiting);
  assert.equal(page.document.activeElement, link);
  assert.deepEqual([old.getBoundingClientRect().top, page.window.scrollY], [top, 0]);
  assert.equal(page.$("message").textContent, "New v1 is ready.");
  assert.equal(page.$("count").textContent, "3 songs");
});

test("songs lead to their players and show their facts", async () => {
  const page = await open({ songs: [song("50% #1?", ["Piano, two hands", "Key: D"]), song("เพลง")] });
  const [row] = page.rows("songs");
  assert.equal(row.querySelector("a").href, "/50%25%20%231%3F/player.html#library");
  assert.deepEqual(row.querySelector(".facts").children.map(fact => fact.textContent), ["Piano, two hands", "Key: D"]);
  await page.poll({ songs: [song("50% #1?", ["Key: E"]), song("เพลง")] });
  assert.equal(page.rows("songs")[0], row);
  assert.deepEqual(row.querySelector(".facts").children.map(fact => fact.textContent), ["Key: E"]);
});

test("a search stays, also for a song that joins, and after coming back", async () => {
  const stored = {}, songs = [song("Blue Kettle"), song("Green Hat")];
  const page = await open({ songs, stored, jobs: [job("1", "Red Door.mp3")] });
  page.$("search").value = "blue";
  page.$("search").fire("input");
  await page.poll({ jobs: [], songs: [song("Red Door"), ...songs] });
  assert.deepEqual(page.names("songs"), ["Blue Kettle"]);
  assert.equal(page.$("count").textContent, "1 of 3 songs");
  assert.equal(page.$("message").textContent, "Red Door is ready.");
  const back = await open({ songs, stored });
  assert.equal(back.$("search").value, "blue");
  assert.deepEqual(back.names("songs"), ["Blue Kettle"]);
});

test("a finished song that lacks something is in the list, and says so until it is dismissed", async () => {
  const stored = {}, songs = [song("New")];
  const lacking = [job("1", "New.mp3", "failed", { error: "The song is finished, but LilyPond could not make its sheet.pdf." })];
  const page = await open({ stored, jobs: [job("1", "New.mp3")] });
  await page.poll({ jobs: lacking, songs });
  await page.poll();
  assert.deepEqual([page.names("songs"), page.names("jobs")], [["New"], ["New.mp3"]]);
  assert.equal(page.$("message").textContent, "New is ready.");
  const later = await open({ stored, songs, run: "2nd" });      // the app was started again
  assert.deepEqual([later.names("songs"), later.reasons()], [["New"], [lacking[0].error]]);
  await later.press("New.mp3", "Dismiss");
  assert.deepEqual([later.names("songs"), later.names("jobs")], [["New"], []]);
});

test("an empty library says what to do, and has nothing to search", async () => {
  const page = await open();
  assert.ok(!page.$("empty").hidden);
  assert.ok(page.$("search").hidden && page.$("count").hidden);
  await page.poll({ jobs: [job("1", "a.mp3")] });
  assert.ok(page.$("empty").hidden && page.$("search").hidden);
  await page.poll({ jobs: [], songs: [song("a")] });
  assert.ok(page.$("empty").hidden && !page.$("search").hidden && !page.$("count").hidden);
});

test("the focus goes to the next row when its own disappears, and to the button when none is left", async () => {
  const page = await open({ jobs: [job("1", "a.mp3"), job("2", "b.mp3", "waiting")], songs: [song("Old")] });
  page.rows("jobs")[0].querySelector("button").focus();
  await page.poll({ jobs: [job("1", "a.mp3")] });
  assert.equal(page.document.activeElement, page.rows("jobs")[0]);
  await page.poll({ jobs: [], songs: [song("a"), song("Old")] });
  assert.equal(page.document.activeElement, page.rows("songs")[0]);
  await page.poll({ songs: [] });
  assert.equal(page.document.activeElement, page.$("choose"));
});

test("rows under the pointer stay where they are when something above them goes", async () => {
  const page = await open({ jobs: [job("1", "a.mp3"), job("2", "b.mp3", "waiting")], songs: [song("Old"), song("Older")] });
  page.window.scrollY = 300;
  const row = page.pointed = page.rows("songs")[1], top = row.getBoundingClientRect().top;
  await page.poll({ jobs: [job("1", "a.mp3")] });
  assert.equal(row.getBoundingClientRect().top, top);
  await page.poll({ jobs: [job("1", "a.mp3"), job("3", "c.mp3", "waiting"), job("4", "d.mp3", "waiting")] });
  page.rows("jobs")[0].querySelector("button").focus();        // above what goes, so not what holds the page
  const now = row.getBoundingClientRect().top;
  await page.poll({ jobs: [job("1", "a.mp3"), job("4", "d.mp3", "waiting")] });
  assert.equal(row.getBoundingClientRect().top, now);
});

test("asks every second while there are jobs, rarely otherwise, and never while hidden", async () => {
  const page = await open({ jobs: [job("1", "a.mp3")] });
  const delays = () => [...page.timers.values()].map(timer => timer.delay);
  assert.deepEqual(delays(), [1000]);
  await page.poll({ jobs: [job("1", "a.mp3", "failed", { error: "no" })] });
  assert.deepEqual(delays(), [10000]);
  page.document.hidden = true;
  page.document.fire("visibilitychange");
  assert.deepEqual(delays(), []);
  await page.choose({ name: "b.mp3", size: 5 });      // one that was still on its way
  assert.deepEqual(delays(), []);
  page.jobs = [];
  const asked = page.asked.length;
  page.document.hidden = false;
  page.document.fire("visibilitychange");
  await settle();
  assert.equal(page.asked.length, asked + 1);
  assert.deepEqual(delays(), [10000]);
  assert.ok(page.asked.every(({ secret }) => secret === "the-secret"));
});

test("steps are told once, not every second", async () => {
  const page = await open({ jobs: [job("1", "a.mp3"), job("2", "b.mp3", "waiting")] });
  assert.deepEqual(page.said(), []);
  for (const seconds of [1, 2]) await page.poll({ jobs: [job("1", "a.mp3", "running", { seconds }), job("2", "b.mp3", "waiting")] });
  assert.deepEqual(page.said(), []);
  for (const seconds of [3, 4]) await page.poll({ jobs: [job("1", "a.mp3", "running", { seconds, step: "Finding beats..." })] });
  assert.deepEqual(page.said(), ["a.mp3: Finding beats"]);
  for (const _ of [1, 2]) await page.poll({ jobs: [job("1", "a.mp3", "failed", { error: "the disk may be full" })] });
  assert.deepEqual(page.said().slice(1), ["a.mp3: the disk may be full"]);
});

test("a stopped app is said, and a new start loads the page again", async () => {
  const page = await open({ jobs: [job("1", "a.mp3")], songs: [song("Old")] });
  page.answer = gone;
  await page.poll();
  await page.poll();
  assert.match(page.$("message").textContent, /app was stopped.*uv run chordout --app/s);
  assert.equal(page.said().filter(text => /app was stopped/.test(text)).length, 1);
  assert.deepEqual([page.names("jobs"), page.names("songs")], [["a.mp3"], ["Old"]]);
  assert.match(page.reasons()[0], /Probably not finished/);
  await page.drop("some text");
  assert.match(page.$("message").textContent, /app was stopped.*not a file/s);
  page.writes.length = 0;
  await page.choose(file("b.mp3"));
  assert.ok(page.writes.every(([id, text]) => id !== "message" || /app was stopped/.test(text)));
  assert.equal([...page.timers.values()][0].delay, 1000);
  page.answer = old;
  await page.poll();
  assert.equal(page.reloads, 1);
});

test("the app's own trouble is shown until it is over", async () => {
  const page = await open({ songs: [song("Old")] });
  page.answer = () => [500, { error: "can't read the songs folder" }];
  await page.poll();
  assert.equal(page.$("message").textContent, "can't read the songs folder");
  assert.deepEqual(page.names("songs"), ["Old"]);
  page.answer = null;
  await page.poll();
  assert.equal(page.$("message").textContent, "");
});

test("after a new start, what was not finished or added is still there with the reason, until it is dismissed", async () => {
  const stored = {};
  const page = await open({ stored, jobs: [job("1", "done v1.mp3"), job("2", "half.mp3", "waiting"), job("3", "bad.mp3", "failed", { error: "bad.mp3 is silent" })] });
  await page.drop({ name: "Album", folder: true });
  page.answer = gone;
  await page.choose(file("unsent.mp3"));
  await page.poll();
  const songs = [song("done v1")];
  const next = await open({ stored, run: "2nd", songs });
  assert.deepEqual(next.names("jobs"), ["unsent.mp3", "Album", "bad.mp3", "half.mp3"]);
  const [unsent, album, bad, half] = next.reasons();
  assert.match(unsent, /before this song was added. Add it again/);
  assert.match(album, /folder/);
  assert.equal(bad, "bad.mp3 is silent");
  assert.match(half, /stopped before this song was finished. Add it again/);
  assert.ok(!JSON.stringify(stored).includes("the-secret"));       // the page of a song can read it
  for (const name of ["Album", "bad.mp3"]) await next.press(name, "Dismiss");
  await next.choose(file("half.mp3"));       // added again, so the old row is no longer needed
  assert.deepEqual(next.names("jobs"), ["unsent.mp3", "half.mp3"]);
  assert.deepEqual((await open({ stored, run: "2nd", songs, jobs: next.jobs })).names("jobs"), ["unsent.mp3", "half.mp3"]);
});

test("a quick new start that the page didn't notice loses no names either", async () => {
  const stored = {}, page = await open({ stored, jobs: [job("1", "a.mp3")] });
  page.answer = method => method === "PUT" ? old() : null;
  await page.choose(file("b.mp3"), file("c.mp3"));
  page.answer = old;
  await page.poll();
  assert.equal(page.reloads, 1);
  const next = await open({ stored, run: "2nd" });
  assert.deepEqual(next.names("jobs"), ["c.mp3", "b.mp3", "a.mp3"]);
  assert.match(next.reasons()[1], /before this song was added/);
});

test("a new start doesn't load the page again while files are still being sent", async () => {
  const page = await open({ jobs: [job("1", "a.mp3")] });
  let free;
  page.answer = method => method === "PUT" ? new Promise(done => { free = () => done(old()); }) : old();
  await page.choose(file("b.mp3"));
  await page.poll();
  assert.equal(page.reloads, 0);
  free();
  await settle();
  assert.equal(page.reloads, 1);
});

test("an app that only didn't answer once gets its jobs back", async () => {
  const page = await open({ jobs: [job("1", "a.mp3")] });
  page.answer = gone;
  await page.poll();
  page.answer = null;
  await page.poll();
  assert.deepEqual(page.reasons(), ["Separating the voice..."]);
});

test("refused files are still there after opening a song and coming back", async () => {
  const stored = {}, songs = [song("Old")];
  const page = await open({ stored, songs, jobs: [job("1", "a.mp3"), job("2", "bad.mp3", "failed", { error: "no" })] });
  page.answer = method => method === "PUT" ? [422, { error: "can't read notes.txt as audio" }] : null;
  await page.choose(file("notes.txt"));
  const back = await open({ stored, songs: [song("a"), ...songs] });    // a is finished, and bad.mp3 dismissed elsewhere
  assert.deepEqual([back.names("jobs"), back.reasons()], [["notes.txt"], ["can't read notes.txt as audio"]]);
  await back.press("notes.txt", "Dismiss");
  assert.deepEqual((await open({ stored, songs })).names("jobs"), []);
});

test("files on their way when the page was left are found again or said to be missing", async () => {
  const stored = {}, page = await open({ stored, songs: [song("there")] });
  page.answer = method => method === "PUT" ? new Promise(() => {}) : null;
  await page.choose(...["not now.mp3", "cafe\u0301.mp3", "done.mp3", "there.mp3", "c.mp3"].map(name => file(name)));
  page.rows("jobs").at(-1).querySelector("button").click();     // the one being sent
  await settle();
  const back = await open({ stored, songs: [song("done"), song("there")], jobs: [job("1", "caf\u00e9.mp3", "waiting")] });
  assert.deepEqual(back.names("jobs"), ["c.mp3", "there.mp3", "caf\u00e9.mp3"]);
  assert.match(back.reasons()[0], /before this song was added/);
});

test("blocked or damaged storage doesn't break the page", async () => {
  const saved = {}, page = await open({ stored: saved });
  await page.drop({ name: "Album", folder: true });
  const [key] = Object.keys(saved).filter(key => saved[key].includes("Album"));
  for (const stored of [null, ...["{", "null", "7", "{}", '[null, 1, {"name": 5}, {}]'].map(text => ({ [key]: text }))]) {
    const page = await open({ stored, songs: [song("Old")] });
    assert.deepEqual([page.names("jobs"), page.names("songs")], [[], ["Old"]]);
    await page.drop({ name: "Album", folder: true });
    assert.deepEqual(page.names("jobs"), ["Album"]);
  }
});

test("an unreadable songs folder is not called empty", async () => {
  let told;
  const page = await open({ first: null, answer: () => new Promise(done => { told = done; }) });
  const claims = () => ["empty", "count", "search"].filter(id => !page.$(id).hidden);
  assert.deepEqual(claims(), []);
  page.answer = () => [500, { error: "can't read the songs folder" }];
  told(page.answer());
  await settle();
  assert.deepEqual([page.$("message").textContent, claims()], ["can't read the songs folder", []]);
  await page.drop({ name: "Album", folder: true });
  await page.press("Album", "Dismiss");
  assert.deepEqual(claims(), []);
  page.answer = null;
  await page.poll();
  assert.deepEqual(claims(), ["empty"]);
  page.answer = () => [500, { error: "can't read the songs folder" }];
  await page.poll();
  assert.deepEqual(claims(), []);
});

test("many files are told in a few words", async () => {
  const page = await open();
  page.answer = method => method === "PUT" ? new Promise(() => {}) : null;
  await page.choose(...Array.from({ length: 11 }, (_, i) => file(`${i}.mp3`)));
  assert.deepEqual(page.said(), ["Adding 11 files"]);
  await page.drop(...Array.from({ length: 5 }, (_, i) => ({ name: `Album ${i}`, folder: true })));
  assert.deepEqual(page.said().slice(1), ["5 files were not added"]);
});

test("a page that could not list the songs doesn't call the library empty", async () => {
  const page = await open({ first: null, songs: [song("Old")] });
  assert.deepEqual(page.names("songs"), ["Old"]);
  assert.deepEqual(page.said(), []);      // it was there before
});

test("chosen files are added one after the other, and can be chosen again", async () => {
  const page = await open();
  let free;
  page.answer = method => method === "PUT" && !free ? new Promise(done => { free = () => done([201, page.accept("a #1.mp3")]); }) : null;
  const files = [{ name: "a #1.mp3", size: 5 }, { name: "b.mp3", size: 5 }];
  page.window.scrollY = 500;
  await page.choose(...files);
  assert.equal(page.window.scrollY, 0);
  const puts = () => page.asked.filter(({ method }) => method === "PUT");
  assert.deepEqual(page.names("jobs"), ["b.mp3", "a #1.mp3"]);
  assert.equal(page.rows("jobs")[1].querySelector(".facts").children[0].textContent, "Adding...");
  assert.equal(page.window.fire("beforeunload").prevented, true);
  assert.equal(puts().length, 1);
  free();
  await settle();
  assert.deepEqual(puts().map(({ address, body, secret }) => [address, body, secret]),
    [["/songs?name=a%20%231.mp3", files[0], "the-secret"], ["/songs?name=b.mp3", files[1], "the-secret"]]);
  assert.deepEqual(page.names("jobs"), ["b.mp3", "a #1.mp3"]);
  assert.equal(page.$("files").value, "");
  assert.equal(page.window.fire("beforeunload").prevented, false);
});

test("a refused file says why beside its name until it is dismissed, and the others go on", async () => {
  const page = await open();
  page.answer = (method, address) => address.includes("notes") ? [422, { error: "can't read notes.txt as audio" }] : null;
  await page.choose({ name: "notes.txt", size: 5 }, { name: "huge.wav", size: 2 ** 30 + 1 }, { name: "b.mp3", size: 5 });
  assert.deepEqual(page.names("jobs"), ["huge.wav", "notes.txt", "b.mp3"]);      // what will finish is next to the songs
  const [huge, notes] = page.rows("jobs");
  assert.match(huge.textContent, /larger than 1 GB/);
  assert.ok(!page.asked.some(({ address }) => address.includes("huge")));
  assert.match(notes.textContent, /can't read notes.txt as audio/);
  assert.ok(page.said().some(text => text.includes("can't read notes.txt as audio")));
  notes.querySelector("button").click();
  await settle();
  assert.deepEqual(page.names("jobs"), ["huge.wav", "b.mp3"]);
  assert.ok(!page.asked.some(({ method }) => method === "DELETE"));
});

test("a file that can't be sent says whether the file or the app is the reason", async () => {
  const page = await open();
  page.answer = method => method === "PUT" ? gone() : null;
  await page.choose(file("moved.mp3", { slice: () => ({ arrayBuffer: async () => { throw new Error("NotReadableError"); } }) }), file("b.mp3"));
  const [app, moved] = page.reasons();
  assert.match(moved, /can't be read.*still there/);
  assert.match(app, /closed before this song was added. Add it again/);
  page.answer = method => method === "PUT" ? [503, { error: "the app is stopping" }] : null;
  await page.choose(file("c.mp3"));
  assert.match(page.reasons()[0], /closed before this song was added. Add it again/);
});

test("an accepted file is in line at once, before the app is asked again", async () => {
  const page = await open();
  page.answer = method => method === "GET" ? new Promise(() => {}) : null;
  await page.choose(file("a.mp3"));
  assert.deepEqual(page.reasons(), ["Waiting, next in line"]);
});

test("files that are not in line yet can be cancelled", async () => {
  const page = await open();
  const free = [], deleted = () => page.asked.filter(({ method }) => method === "DELETE").map(({ address }) => address);
  page.answer = (method, address) => method === "PUT" ? new Promise(done => free.push(done)) : null;
  await page.choose(file("a.mp3"), file("b.mp3"), file("c.mp3"), file("d.mp3"));
  await page.press("b.mp3", "Cancel");         // not sent yet
  assert.deepEqual(page.names("jobs"), ["d.mp3", "c.mp3", "a.mp3"]);
  await page.press("a.mp3", "Cancel");         // the app may already have it, so its answer counts
  assert.equal(page.reasons()[2], "Cancelling...");
  assert.equal(page.window.fire("beforeunload").prevented, true);
  free[0]([201, job("7", "a.mp3", "waiting")]);
  await settle();
  assert.deepEqual([deleted(), page.names("jobs")], [["/jobs/7"], ["d.mp3", "c.mp3"]]);
  assert.deepEqual(page.asked.filter(({ method }) => method === "PUT").map(({ address }) => address), ["/songs?name=a.mp3", "/songs?name=c.mp3"]);
  await page.press("c.mp3", "Cancel");
  free[1]([422, { error: "can't read c.mp3 as audio" }]);
  await settle();
  assert.deepEqual([deleted().length, page.names("jobs")], [1, ["d.mp3"]]);
});

test("cancel asks the app and shows the result", async () => {
  const page = await open({ jobs: [job("7", "a.mp3")] });
  page.answer = method => { if (method === "DELETE") page.jobs = []; };
  page.rows("jobs")[0].querySelector("button").click();
  await settle();
  assert.deepEqual(page.asked.filter(({ method }) => method === "DELETE").map(({ address, secret }) => [address, secret]), [["/jobs/7", "the-secret"]]);
  assert.deepEqual(page.names("jobs"), []);
});

test("a late answer doesn't bring back what is gone", async () => {
  const page = await open({ jobs: [job("7", "a.mp3")] });
  let free;
  const old = { jobs: page.jobs, songs: [] };
  page.answer = method => method === "GET" && !free ? new Promise(done => { free = () => done([200, old]); }) : null;
  await page.poll();
  page.jobs = [];
  page.rows("jobs")[0].querySelector("button").click();
  await settle();
  free();
  await settle();
  assert.deepEqual(page.names("jobs"), []);
});

test("files dropped anywhere are added; folders and other things say so", async () => {
  const page = await open();
  const cover = page.$("dropping"), files = { dataTransfer: { types: ["Files"] } };
  assert.ok(cover.hidden);
  assert.ok(page.window.fire("dragenter", files).prevented);      // or the cover, once there, gets no drop
  assert.ok(page.window.fire("dragover", files).prevented && !cover.hidden);
  page.window.fire("dragleave", { target: page.body });       // the page is now under the cover
  assert.ok(!cover.hidden);
  page.window.fire("dragleave", { target: cover });
  assert.ok(cover.hidden);
  assert.ok(page.window.fire("dragover", { dataTransfer: { types: ["text/plain"] } }).prevented && cover.hidden);
  page.window.fire("dragover", files);
  page.window.fire("pointermove");
  assert.ok(cover.hidden);
  page.window.fire("dragover", files);
  const event = await page.drop({ name: "a.mp3", size: 5 }, { name: "Album", folder: true });
  assert.ok(event.prevented && cover.hidden);
  assert.deepEqual(page.names("jobs"), ["Album", "a.mp3"]);
  assert.match(page.rows("jobs").find(row => row.textContent.includes("Album")).textContent, /folder/);
  assert.ok((await page.drop("https://example.com")).prevented);
  assert.match(page.$("message").textContent, /not a file/);
  assert.equal(page.asked.filter(({ method }) => method === "PUT").length, 1);
});

test("the button opens the browser's own file window", async () => {
  const page = await open();
  page.$("choose").click();
  assert.ok(page.$("files").clicked);
});
