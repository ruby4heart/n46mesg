/* The program on a rented server: the window for signing in is shown here as a
   picture that takes clicks and keys, and the page has a password.  On a computer
   only the way to such a server is told.  See hosted.py.  Uses the helpers of app.js. */

const hosted = document.documentElement.hasAttribute("data-hosted");
const HOME_OF_HOSTING = "https://github.com/ruby4heart/n46mesg/tree/claude/standalone-desktop-app/hosting";
const INSTALL_LINE = "curl -fsSL https://raw.githubusercontent.com/ruby4heart/n46mesg/claude/standalone-desktop-app/hosting/install.sh | sudo bash";
const PASSED_KEYS = new Set(["Enter", "Backspace", "Tab", "Escape", "Delete", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);
const MOVES_APART = 70; // milliseconds
const screen46 = { open: false, seen: "", queue: [], sending: false, moved: 0, wheel: 0, address: "" };

/* What there is only on a computer, or only on a server. */
document.querySelectorAll(`[data-only="${hosted ? "computer" : "hosted"}"]`).forEach((part) => { part.hidden = true; });

/* ---------- the window ---------- */

/* How large the window may be, so that nothing of it has to be made smaller here. */
function screenRoom() {
  const narrow = window.innerWidth < 700;
  return { width: Math.min(window.innerWidth - (narrow ? 0 : 72), 1080), height: Math.min(window.innerHeight - (narrow ? 53 : 150), 800) };
}

const screenPlace = () => (hosted ? { screen: screenRoom() } : {});

async function sendToScreen() {
  if (screen46.sending) return;
  screen46.sending = true;
  try {
    while (screen46.open && screen46.queue.length) {
      const events = screen46.queue.splice(0, 100);
      await post("/api/screen", { events });
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    screen46.sending = false;
  }
}

function onScreen(event) {
  /* Letters that follow each other are one word, and of many movements only the last one counts. */
  const last = screen46.queue.at(-1);
  if (event.type === "text" && last?.type === "text") last.text += event.text;
  else if (event.type === "move" && last?.type === "move") Object.assign(last, event);
  else screen46.queue.push(event);
  void sendToScreen();
}

function placeOnScreen(event) {
  const box = $("screenPicture").getBoundingClientRect();
  const { naturalWidth: width, naturalHeight: height } = $("screenPicture");
  return { x: (event.clientX - box.left) / box.width * width, y: (event.clientY - box.top) / box.height * height };
}

function drawScreenFrame(title) {
  const act = (label, run, kind = "secondary") => h("button", { type: "button", class: `btn ${kind}`.trim(), onclick: run }, label);
  $("screenWindow").replaceChildren(
    h("header", {},
      h("div", {}, h("h2", {}, title), h("p", {}, "这是服务器上的浏览器。直接在画面里点，点中输入框就能打字、粘贴。")),
      h("div", { class: "actions" }, act("后退", () => onScreen({ type: "key", key: "Back" })), act("登录好了", () => void leaveScreen(), ""))),
    h("div", { class: "screen-stage" },
      h("p", { id: "screenWait", role: "status" }, h("i", { class: "spinner" }), "正在服务器上打开窗口…"),
      h("img", { id: "screenPicture", alt: "服务器上的登录窗口", draggable: false, hidden: true }),
      h("textarea", { id: "screenKeys", "aria-label": "在窗口里打字", autocapitalize: "off", autocomplete: "off", spellcheck: false })));
  const picture = $("screenPicture"), keys = $("screenKeys");
  const turnWheel = (event, distance) => {
    screen46.wheel += distance;
    if (Math.abs(screen46.wheel) < 50) return;
    onScreen({ type: "wheel", up: screen46.wheel < 0, ...placeOnScreen(event) });
    screen46.wheel = 0;
  };
  let finger = null; /* on a telephone: a touch is a click, unless the finger moves on */
  picture.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    picture.setPointerCapture(event.pointerId);
    finger = event.pointerType === "touch" ? { from: event.clientY, y: event.clientY, scrolls: false } : null;
    if (!finger) onScreen({ type: "down", button: event.button, ...placeOnScreen(event) });
  });
  picture.addEventListener("pointermove", (event) => {
    if (finger) {
      finger.scrolls ||= Math.abs(event.clientY - finger.from) > 10;
      if (finger.scrolls) turnWheel(event, finger.y - event.clientY);
      finger.y = event.clientY;
    } else if (event.timeStamp - screen46.moved >= MOVES_APART) {
      screen46.moved = event.timeStamp;
      onScreen({ type: "move", ...placeOnScreen(event) });
    }
  });
  picture.addEventListener("pointerup", (event) => {
    if (finger?.scrolls) return;
    const place = placeOnScreen(event);
    if (finger) onScreen({ type: "down", button: 0, ...place });
    onScreen({ type: "up", button: event.button, ...place });
    /* Where the finger was, so that a telephone does not lay its keyboard over it. */
    keys.style.top = `${event.clientY - picture.parentElement.getBoundingClientRect().top}px`;
  });
  picture.addEventListener("click", () => { if (!finger?.scrolls) keys.focus({ preventScroll: true }); });
  picture.addEventListener("contextmenu", (event) => event.preventDefault());
  picture.addEventListener("wheel", (event) => {
    event.preventDefault();
    turnWheel(event, event.deltaY);
  }, { passive: false });
  const written = () => {
    if (keys.value) onScreen({ type: "text", text: keys.value });
    keys.value = "";
  };
  keys.addEventListener("input", (event) => { if (!event.isComposing) written(); });
  keys.addEventListener("compositionend", written);
  keys.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    const control = (event.ctrlKey || event.metaKey) && /^[acxz]$/i.test(event.key);
    if (!control && !PASSED_KEYS.has(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    onScreen({ type: "key", key: control ? event.key.toLowerCase() : event.key, control });
  });
}

/* Pictures of it, one after the other, for as long as it is open. */
async function watchScreen() {
  const until = Date.now() + 40000;
  while (screen46.open && !(await localApi("/api/screen")).open) {
    if (Date.now() > until) throw new Error("服务器没能打开窗口，请再试一次");
    await new Promise((done) => { window.setTimeout(done, 500); });
  }
  while (screen46.open) {
    const answer = await fetch(`/api/screen/picture?seen=${screen46.seen}`);
    if (answer.status === 410) return;
    if (answer.status === 200) {
      const address = URL.createObjectURL(await answer.blob());
      const picture = $("screenPicture");
      picture.src = address;
      await picture.decode().catch(() => {});
      URL.revokeObjectURL(screen46.address);
      Object.assign(screen46, { address, seen: answer.headers.get("X-Picture") || "" });
      picture.hidden = false;
      $("screenWait").hidden = true;
    } else if (answer.status !== 204) {
      throw new Error("和服务器的连接断了");
    }
  }
}

async function showScreen(title) {
  if (!hosted || screen46.open) return;
  Object.assign(screen46, { open: true, seen: "", queue: [], wheel: 0 });
  drawScreenFrame(title);
  $("screenWindow").showModal();
  try {
    await watchScreen();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    screen46.open = false;
    $("screenWindow").close();
  }
}

/* The browser there ends by itself and keeps the sign-in. */
async function leaveScreen() {
  screen46.open = false;
  $("screenWindow").close();
  await post("/api/screen", { leave: true }).catch((error) => toast(error.message, "error"));
}

/* ---------- the password ---------- */

async function changeDoor() {
  const old = h("input", { type: "password", autocomplete: "current-password" });
  const fresh = h("input", { type: "password", autocomplete: "new-password", minlength: 8 });
  const sure = await askDialog({
    title: "修改网页密码", ok: "修改",
    body: h("div", { class: "form" }, h("div", { class: "field" }, h("label", {}, "现在的密码"), old), h("div", { class: "field" }, h("label", {}, "新密码，至少 8 位"), fresh))
  });
  if (!sure) return;
  try {
    await post("/api/door/password", { old: old.value, password: fresh.value });
    toast("密码改好了，其他设备要用新密码重新进入");
  } catch (error) {
    toast(error.message, "error");
  }
}

async function leaveDoor() {
  await post("/api/door/leave", { leave: true }).catch(() => {});
  location.reload();
}

/* ---------- on a computer: how to get such a server ---------- */

async function tellHosting() {
  const line = h("code", { class: "selectable" }, INSTALL_LINE);
  const copy = h("button", { type: "button", class: "btn secondary", onclick: () => void navigator.clipboard.writeText(INSTALL_LINE).then(() => toast("复制好了")) }, "复制");
  const open = await askDialog({
    title: "放到自己的服务器上，24 小时运行", ok: "看完整说明", cancel: "关闭",
    body: h("div", { class: "hosting" },
      h("p", {}, "电脑关着也想马上收到消息，可以在一台 VPS 上再装一份：它自己登录 Message、自动接收，转发到同一台服务器上的 AstrBot，或者直接发到 Telegram。"),
      h("ol", {},
        h("li", {}, "用 SSH 登录服务器（Linux，装有 Docker，内存 1 GB 以上），运行：", h("div", { class: "code-line" }, line, copy)),
        h("li", {}, "照它最后显示的地址和密码，在电脑上打开网页"),
        h("li", {}, "在“设置 → 账号”里登录 Message，再到“设置 → 转发”连接 Telegram 或 QQ")),
      h("p", { class: "hint" }, "两边都开着转发的话，同一条消息会收到两次。服务器上设好以后，把这台电脑上的转发关掉。"))
  });
  if (open) window.open(HOME_OF_HOSTING);
}

/* ---------- on a telephone ---------- */

/* There is room for the list or for what was chosen in it, one after the other; see hosted.css. */
function connectTurns() {
  let fromDock = 0;
  const go = (deep) => {
    if (deep === document.body.classList.contains("deep")) return;
    document.body.classList.toggle("deep", deep);
    if (deep) history.pushState({ deep }, "");
  };
  document.querySelectorAll(".split > :not(.side)").forEach((part) => {
    part.append(h("button", { type: "button", class: "icon-button deep-back", "aria-label": "返回", onclick: () => history.back() }, icon("back")));
  });
  window.addEventListener("popstate", () => document.body.classList.remove("deep"));
  document.addEventListener("click", ({ target }) => {
    if (target.closest(".dock")) {
      fromDock = Date.now();
      go(false);
    } else if (target.closest("#finder") || (target.closest(".side-list button, .side-list [role=option]") && !target.closest(".empty-note, .month-head, .plan-kinds"))) go(true);
  }, true);
  /* An iPhone does not tell of a finger that stays where it is. */
  let held = 0;
  document.addEventListener("touchstart", (event) => {
    const { target, touches: [touch] } = event;
    window.clearTimeout(held);
    if (/iPhone|iPad/.test(navigator.userAgent)) held = window.setTimeout(() => target.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: touch.clientX, clientY: touch.clientY })), 550);
  }, { passive: true });
  for (const end of ["touchmove", "touchend", "touchcancel"]) document.addEventListener(end, () => window.clearTimeout(held), { passive: true });
  const pages = new MutationObserver(() => go(Date.now() - fromDock > 600));
  document.querySelectorAll(".page.split").forEach((page) => pages.observe(page, { attributeFilter: ["hidden"] }));
}

function connectHosted() {
  $("tellHosting").addEventListener("click", () => void tellHosting());
  $("doorChange").addEventListener("click", () => void changeDoor());
  $("doorLeave").addEventListener("click", () => void leaveDoor());
  $("screenWindow").addEventListener("cancel", (event) => event.preventDefault());
  if (!hosted) return;
  connectTurns();
  /* Somebody may have loaded the page again while the window was open. */
  void localApi("/api/screen").then(({ open, service }) => { if (open) void showScreen(`${WORLDS[service]?.name || ""} Message`); }).catch(() => {});
}
