// Changes an assistant (Codex, Claude Code) asked for. Nothing reaches Live until the button has been held.
function createApprovals({ root, doc = document, send = fetch, after = setTimeout, cancel = clearTimeout }) {
  const post = async (action, body) => {
    const response = await send(`/api/mcp/${action}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Request failed");
    return data;
  };
  const node = (tag, text, className) => {
    const made = doc.createElement(tag);
    if (text) made.textContent = text;
    if (className) made.className = className;
    return made;
  };

  let shown = "";
  let busy = false;      // a hold or an answer in progress: leave the cards alone
  let stopHold = () => {};

  // Hold to approve. Letting go, leaving the button or switching away cancels.
  function holdButton(request, status) {
    const button = node("button", "Hold to apply to this working copy", "primary-button mcp-hold");
    button.type = "button";
    button.disabled = !request.can_approve;
    let turn = 0;
    let timer = null;

    const stop = (message) => {
      if (!timer && !button.classList.contains("holding")) return;
      turn += 1;
      cancel(timer);
      timer = null;
      busy = false;
      button.classList.remove("holding");
      status.textContent = message || "Let go too early. Nothing was sent.";
    };

    const start = async () => {
      if (busy || button.disabled) return;
      busy = true;
      const mine = turn += 1;
      const target = { request_id: request.id, digest: request.digest };
      button.classList.add("holding");
      stopHold = stop;
      status.textContent = "Keep holding…";
      let held;
      try {
        held = await post("hold", target);
      } catch (error) {
        if (mine === turn) stop(`Not sent. ${error.message}`);
        return;
      }
      if (mine !== turn) return;      // released while Vibelton was answering
      button.style.setProperty("--hold", `${held.hold_seconds}s`);
      button.classList.add("filling");
      timer = after(async () => {
        timer = null;
        button.classList.remove("holding");
        button.disabled = true;
        status.textContent = "Sending…";
        try {
          await post("approve", { ...target, hold_id: held.hold_id });
          status.textContent = "Approved. Waiting for Live to confirm.";
        } catch (error) {
          status.textContent = error instanceof TypeError
            ? "Vibelton did not answer, so the result is unknown. Check Live." : error.message;
          after(() => { shown = ""; }, 8000);     // then show where the request stands now
        }
        busy = false;
      }, held.hold_seconds * 1000 + 50);
    };

    const release = () => { button.classList.remove("filling"); stop(); };
    button.addEventListener("pointerdown", (event) => { if (!event.button) start(); });
    for (const name of ["pointerup", "pointerleave", "pointercancel", "blur"]) button.addEventListener(name, release);
    button.addEventListener("contextmenu", (event) => event.preventDefault());
    button.addEventListener("keydown", (event) => {
      if (event.key !== " " && event.key !== "Enter") return;
      event.preventDefault();
      if (!event.repeat) start();
    });
    button.addEventListener("keyup", release);
    return button;
  }

  function card(request) {
    const waiting = request.state === "waiting_for_approval";
    const box = node("article", "", "mcp-card");
    box.append(node("h2", waiting ? "Your assistant wants to change Live" : "Assistant request"));
    if (request.set_name) box.append(node("p", `Set: ${request.set_name}`, "mcp-set"));
    const list = node("ul");
    for (const change of request.changes) list.append(node("li", change));
    box.append(list);
    const status = node("p", request.message || request.reason || "Nothing has been sent to Live.", "mcp-status");
    status.setAttribute("role", "status");
    if (waiting) {
      const reject = node("button", "Reject", "ghost-button");
      reject.type = "button";
      reject.addEventListener("click", async () => {
        reject.disabled = true;
        try {
          await post("reject", { request_id: request.id });
          status.textContent = "Rejected. Nothing was sent to Live.";
        } catch (error) {
          status.textContent = error.message;
          after(() => { shown = ""; }, 8000);
        }
      });
      const actions = node("div", "", "mcp-actions");
      actions.append(holdButton(request, status), reject);
      box.append(actions);
    }
    box.append(status);
    return box;
  }

  function render(requests) {
    // The countdown alone is no reason to rebuild a button someone may be about to press.
    const key = JSON.stringify(requests.map(({ expires_in_seconds, ...rest }) => rest));
    if (busy || key === shown) return;
    shown = key;
    root.replaceChildren(...requests.map(card));
    root.hidden = requests.length === 0;
  }

  async function refresh() {
    try {
      const response = await send("/api/mcp/requests");
      if (response.ok) render((await response.json()).requests);
    } catch (error) {
      // Vibelton is not answering. The connection light already says so.
    }
  }

  return { refresh, release: () => stopHold() };
}

if (typeof document !== "undefined" && document.querySelector("#mcpApprovals")) {
  const approvals = createApprovals({ root: document.querySelector("#mcpApprovals"), send: (...args) => window.fetch(...args),
    after: (...args) => window.setTimeout(...args), cancel: (id) => window.clearTimeout(id) });
  window.addEventListener("blur", approvals.release);
  document.addEventListener("visibilitychange", approvals.release);
  approvals.refresh();
  window.setInterval(approvals.refresh, 2000);
}
