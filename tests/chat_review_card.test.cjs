// The chat review card must not contact Live until the box is ticked and Apply is pressed.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "web", "app.js"), "utf8");
const start = source.indexOf("function textElement(");
const end = source.indexOf("async function sendFeedback(");
assert.ok(start > 0 && end > start, "review card functions not found in web/app.js");

function element(tag) {
  return {
    tag, children: [], handlers: {}, textContent: "", disabled: false, checked: false,
    append(...nodes) { this.children.push(...nodes); },
    appendChild(node) { this.children.push(node); return node; },
    setAttribute() {},
    addEventListener(name, handler) { this.handlers[name] = handler; },
  };
}
const all = (node) => [node, ...node.children.flatMap(all)];

function card(draft, respond) {
  const calls = [];
  const fakeFetch = async (url, options) => { calls.push([url, JSON.parse(options.body)]); return respond(); };
  const build = new Function("document", "fetch", "refreshStatus", `${source.slice(start, end)}; return buildReviewCard;`)(
    { createElement: element }, fakeFetch, () => {});
  const nodes = all(build(draft));
  return {
    calls, nodes,
    box: nodes.find((n) => n.type === "checkbox"),
    apply: nodes.find((n) => n.tag === "button"),
    status: nodes.find((n) => n.className === "chat-review-status"),
  };
}
const DRAFT = { id: "d1", actions: [{ type: "set_tempo", bpm: 124 }], summaries: ["Set the tempo to 124 BPM"],
  set_name: "x vibelton-working-copy.als", can_apply: true, reason: null };
const answer = (ok, body) => () => ({ ok, json: async () => body });

test("Apply stays off until the working copy box is ticked", () => {
  const c = card(DRAFT, answer(true, { action_count: 1 }));
  assert.equal(c.apply.disabled, true);
  c.box.checked = true; c.box.handlers.change();
  assert.equal(c.apply.disabled, false);
  assert.deepEqual(c.calls, []);
});

test("Apply sends only the draft ID and confirmation, then stays locked", async () => {
  const c = card(DRAFT, answer(true, { action_count: 1 }));
  c.box.checked = true; c.box.handlers.change();
  await c.apply.handlers.click();
  assert.deepEqual(c.calls, [["/api/chat/apply", { draft_id: "d1", working_copy_confirmed: true }]]);
  assert.equal(c.apply.disabled, true);
  assert.equal(c.box.disabled, true);
  assert.match(c.status.textContent, /Queued 1 action\. Check Live/);
});

test("An uncertain result or a lost answer never unlocks Apply", async () => {
  for (const respond of [answer(false, { error: "The result is uncertain: check Live" }), () => { throw new Error("gone"); }]) {
    const c = card(DRAFT, respond);
    c.box.checked = true; c.box.handlers.change();
    await c.apply.handlers.click();
    assert.equal(c.apply.disabled, true);
    assert.equal(c.box.disabled, true);
    assert.match(c.status.textContent, /uncertain|unknown/);
  }
});

test("A clear refusal needs the box ticked again", async () => {
  const c = card(DRAFT, answer(false, { error: "Live project state changed; send the message again" }));
  c.box.checked = true; c.box.handlers.change();
  await c.apply.handlers.click();
  assert.match(c.status.textContent, /^Not sent\./);
  assert.equal(c.box.checked, false);
  assert.equal(c.box.disabled, false);
  assert.equal(c.apply.disabled, true);
});

test("A proposal that cannot apply has a reason and no Apply button", () => {
  const c = card({ ...DRAFT, can_apply: false, reason: "This Live Set is unsaved." }, answer(true, {}));
  assert.equal(c.apply, undefined);
  assert.equal(c.box, undefined);
  assert.ok(c.nodes.some((n) => n.textContent === "Cannot apply: This Live Set is unsaved."));
});
