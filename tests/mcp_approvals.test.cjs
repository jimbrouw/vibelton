// An assistant's request may reach Live only after the button has been held for the full time.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "web", "mcp_approvals.js"), "utf8");
const createApprovals = new Function("document", `${source.slice(0, source.indexOf("if (typeof document"))}; return createApprovals;`)(undefined);

function element(tag) {
  const classes = new Set();
  return {
    tag, children: [], handlers: {}, textContent: "", disabled: false, hidden: false, style: { setProperty() {} },
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    setAttribute() {},
    addEventListener(name, handler) { this.handlers[name] = handler; },
  };
}
const all = (node) => [node, ...node.children.flatMap(all)];
const settle = () => new Promise((resolve) => setImmediate(resolve));
const REQUEST = { id: "r1", digest: "d1", state: "waiting_for_approval", can_approve: true, set_name: "x vibelton-working-copy.als",
  changes: ["Pan track 1 “<b>Bass</b>” from centre to 25% left"], reason: null, message: null, expires_in_seconds: 299 };

async function screen(requests, answers = {}) {
  const page = { requests, posts: [], timers: [], root: element("section") };
  const send = async (url, options) => {
    if (!options) return { ok: true, json: async () => ({ requests: page.requests }) };
    const action = url.split("/").pop();
    page.posts.push([action, JSON.parse(options.body)]);
    const answer = answers[action] || (() => ({ ok: true, json: async () => ({ hold_id: "h1", hold_seconds: 1.5 }) }));
    return answer();
  };
  page.approvals = createApprovals({ root: page.root, doc: { createElement: element }, send,
    after: (run, ms) => { const timer = { run, ms }; page.timers.push(timer); return timer; },
    cancel: (timer) => { page.timers = page.timers.filter((t) => t !== timer); } });
  await page.approvals.refresh();
  page.find = (test) => all(page.root).find(test);
  page.hold = () => page.find((n) => /mcp-hold/.test(n.className || ""));
  page.status = () => page.find((n) => n.className === "mcp-status").textContent;
  page.fire = async (name, event = {}) => { page.hold().handlers[name]({ preventDefault() {}, ...event }); await settle(); };
  return page;
}

test("a full hold approves exactly the request that was shown", async () => {
  const page = await screen([REQUEST]);
  await page.fire("pointerdown");
  assert.deepEqual(page.posts, [["hold", { request_id: "r1", digest: "d1" }]]);
  assert.ok(page.timers[0].ms >= 1500);
  await page.timers[0].run();
  assert.deepEqual(page.posts[1], ["approve", { request_id: "r1", digest: "d1", hold_id: "h1" }]);
  assert.match(page.status(), /Waiting for Live/);
  assert.equal(page.hold().disabled, true);
});

test("letting go, leaving, or switching away cancels", async () => {
  for (const name of ["pointerup", "pointerleave", "pointercancel", "blur", "keyup", "window"]) {
    const page = await screen([REQUEST]);
    await page.fire("pointerdown");
    if (name === "window") page.approvals.release(); else await page.fire(name);
    assert.deepEqual(page.timers, [], name);
    assert.equal(page.posts.length, 1, name);
    assert.match(page.status(), /Nothing was sent/);
    assert.equal(page.hold().disabled, false);
  }
});

test("letting go before Vibelton answers also cancels", async () => {
  let answer;
  const page = await screen([REQUEST], { hold: () => new Promise((resolve) => { answer = resolve; }) });
  await page.fire("pointerdown");
  await page.fire("pointerup");
  answer({ ok: true, json: async () => ({ hold_id: "h1", hold_seconds: 1.5 }) });
  await settle();
  assert.deepEqual(page.timers, []);
});

test("a click, a right-click or a repeating key does nothing", async () => {
  const page = await screen([REQUEST]);
  assert.equal(page.hold().handlers.click, undefined);
  await page.fire("pointerdown", { button: 2 });
  await page.fire("keydown", { key: "Enter", repeat: true });
  await page.fire("keydown", { key: "a" });
  assert.deepEqual(page.posts, []);
  await page.fire("keydown", { key: " " });
  assert.equal(page.posts.length, 1);
});

test("a request that cannot be applied has a locked button and says why", async () => {
  const page = await screen([{ ...REQUEST, can_approve: false, digest: null, reason: "Live changed" }]);
  await page.fire("pointerdown");
  assert.deepEqual([page.hold().disabled, page.posts.length, page.status()], [true, 0, "Live changed"]);
});

test("a refresh never replaces a button being held", async () => {
  const page = await screen([REQUEST]);
  const button = page.hold();
  await page.fire("pointerdown");
  page.requests = [{ ...REQUEST, digest: "d2", changes: ["Something else"] }];
  await page.approvals.refresh();
  assert.equal(page.hold(), button);
  await page.fire("pointerup");
  await page.approvals.refresh();
  assert.notEqual(page.hold(), button);
});

test("the countdown alone does not rebuild the card", async () => {
  const page = await screen([REQUEST]);
  const button = page.hold();
  page.requests = [{ ...REQUEST, expires_in_seconds: 297 }];
  await page.approvals.refresh();
  assert.equal(page.hold(), button);
});

test("a refusal and a lost answer are both reported", async () => {
  for (const [approve, words] of [[() => ({ ok: false, json: async () => ({ error: "Live project state changed" }) }), /state changed/],
    [() => { throw new TypeError("gone"); }, /result is unknown/]]) {
    const page = await screen([REQUEST], { approve });
    await page.fire("pointerdown");
    await page.timers[0].run();
    assert.match(page.status(), words);
    assert.equal(page.hold().disabled, true);
  }
});

test("names are shown as text, and nothing shows when nothing waits", async () => {
  const page = await screen([REQUEST]);
  assert.equal(page.find((n) => n.tag === "li").textContent, REQUEST.changes[0]);
  assert.doesNotMatch(source, /innerHTML/);
  page.requests = [];
  await page.approvals.refresh();
  assert.equal(page.root.hidden, true);
});

test("only one button can be held at a time", async () => {
  const page = await screen([REQUEST, { ...REQUEST, id: "r2", digest: "d2" }]);
  const second = all(page.root).filter((n) => /mcp-hold/.test(n.className || ""))[1];
  await page.fire("pointerdown");
  second.handlers.pointerdown({ button: 0 });
  await settle();
  assert.equal(page.posts.length, 1);
});

test("the page cancels a hold when its window loses focus or is hidden", async () => {
  const root = element("section");
  const heard = { window: {}, document: {} };
  const timers = new Set();
  const doc = { createElement: element, querySelector: () => root, addEventListener: (name, run) => { heard.document[name] = run; } };
  const win = {
    addEventListener: (name, run) => { heard.window[name] = run; }, setInterval() {},
    setTimeout: (run) => { timers.add(run); return run; }, clearTimeout: (run) => timers.delete(run),
    fetch: async (url, options) => ({ ok: true, json: async () => (options ? { hold_id: "h1", hold_seconds: 1.5 } : { requests: [REQUEST] }) }),
  };
  new Function("document", "window", source)(doc, win);
  await settle();
  const button = all(root).find((n) => /mcp-hold/.test(n.className || ""));
  for (const cancel of [() => heard.window.blur(), () => heard.document.visibilitychange()]) {
    button.handlers.pointerdown({ button: 0 });
    await settle();
    assert.equal(timers.size, 1);
    cancel();
    assert.equal(timers.size, 0);
  }
});

test("reject sends only the request", async () => {
  const page = await screen([REQUEST]);
  await page.find((n) => n.textContent === "Reject").handlers.click();
  assert.deepEqual(page.posts, [["reject", { request_id: "r1" }]]);
  assert.match(page.status(), /Rejected/);
});
