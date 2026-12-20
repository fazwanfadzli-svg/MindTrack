/* Floating chat assistant (MindTrack Buddy). Talks to /api/chat; see chat.py for the safety design. */
(function () {
  const fab = document.getElementById("chatw-fab");
  if (!fab) return;
  const panel = document.getElementById("chatw-panel");
  const log = document.getElementById("chatw-log");
  const form = document.getElementById("chatw-form");
  const input = document.getElementById("chatw-input");
  const KEY = "mt-chat-open";
  let loaded = false, busy = false;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;  // textContent only: never inject HTML
    return e;
  }

  function scroll() { log.scrollTop = log.scrollHeight; }

  function add(role, text, crisis, helplines, link) {
    const b = el("div", "chatw-msg " + (role === "user" ? "me" : "bot") + (crisis && role !== "user" ? " crisis" : ""));
    b.appendChild(el("p", "", text));
    if (helplines && helplines.length) {
      const box = el("div", "chatw-lines");
      helplines.forEach(function (h) {
        const a = el("a", "chatw-line");
        a.href = "tel:" + h.number.replace(/[\s-]/g, "");
        a.appendChild(el("span", "", h.name));
        a.appendChild(el("strong", "", h.number));
        box.appendChild(a);
      });
      const more = el("a", "chatw-more", "More support options");
      more.href = "/resources";
      box.appendChild(more);
      b.appendChild(box);
    }
    if (link && link.url && link.url.charAt(0) === "/") {
      const a = el("a", "chatw-go", link.label + " \u2192");
      a.href = link.url;
      b.appendChild(a);
    }
    log.appendChild(b);
    scroll();
    return b;
  }

  function welcome() {
    add("assistant", "Hi! I'm MindTrack Buddy. How are you feeling today? You can talk to me about stress, studies, or anything on your mind.");
  }

  function load() {
    if (loaded) return;
    loaded = true;
    fetch("/api/chat", { headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        log.textContent = "";
        if (!d.messages || !d.messages.length) welcome();
        (d.messages || []).forEach(function (m) { add(m.role, m.content, m.crisis, null, m.link); });
      })
      .catch(welcome);
  }

  function setOpen(open) {
    panel.hidden = !open;
    fab.classList.toggle("open", open);
    fab.setAttribute("aria-expanded", open ? "true" : "false");
    fab.setAttribute("aria-label", open ? "Close chat" : "Open chat");
    try { sessionStorage.setItem(KEY, open ? "1" : "0"); } catch (e) {}
    if (open) { load(); setTimeout(function () { input.focus(); scroll(); }, 50); }
  }

  fab.addEventListener("click", function () { setOpen(panel.hidden); });
  document.getElementById("chatw-close").addEventListener("click", function () { setOpen(false); fab.focus(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) setOpen(false); });

  document.getElementById("chatw-reset").addEventListener("click", function () {
    fetch("/api/chat/reset", { method: "POST", headers: { "X-CSRF-Token": window.CSRF } })
      .finally(function () { log.textContent = ""; welcome(); input.focus(); });
  });

  input.addEventListener("input", function () {
    input.style.height = "42px";
    input.style.height = Math.min(input.scrollHeight, 110) + "px";
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || busy) return;
    busy = true;
    add("user", text);
    input.value = ""; input.style.height = "42px";
    const typing = el("div", "chatw-msg bot typing");
    typing.innerHTML = "<span></span><span></span><span></span>";
    typing.setAttribute("aria-label", "MindTrack Buddy is typing");
    log.appendChild(typing); scroll();
    fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": window.CSRF },
      body: JSON.stringify({ message: text })
    })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (x) {
        typing.remove();
        if (!x.ok) { add("assistant", x.d.error || "Sorry, something went wrong. Please try again."); return; }
        add("assistant", x.d.reply, x.d.crisis, x.d.helplines, x.d.link);
      })
      .catch(function () {
        typing.remove();
        add("assistant", "I couldn't connect just now. If you need someone to talk to, Befrienders KL is open 24 hours: 03-7627 2929.");
      })
      .finally(function () { busy = false; input.focus(); });
  });

  try { if (sessionStorage.getItem(KEY) === "1") setOpen(true); } catch (e) {}
})();
