/* Small parts that a browser would otherwise supply in its own look: menus,
   hints, the date picker and file buttons.  Also used by blog-studio/. */

function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name === "class") element.className = value;
    else if (name in element && name !== "list") element[name] = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

/* The mark of one of the two groups. */
function worldMark(world) {
  const svg = icon("");
  svg.setAttribute("class", `mark mark-${world}`);
  svg.firstChild.setAttribute("href", `#mark-${world}`);
  return svg;
}

/* ---------- menus ---------- */

let menu = null;

function closeMenu() {
  menu?.box.remove();
  menu = null;
}

const DOUBLE_CLICK = 400;

/* Items: { label, run, key, checked, disabled, danger }, "-" for a line, or
   { label, more } for the part of a long menu that takes its place on request.
   The menu never takes the focus, so that a text field keeps its selection.
   Where there is no room below and to the right, it ends at `up` and `back`. */
function openMenu(items, x, y, { owner = null, up = y, back = x, onward = false } = {}) {
  closeMenu();
  const wanted = items.filter(Boolean)
    .filter((item, index, all) => item !== "-" || (index && all[index - 1] !== "-" && index < all.length - 1));
  if (!wanted.length) return;
  const box = h("div", { class: "menu", role: "menu" }, wanted.map((item) => item === "-"
    ? h("hr")
    : h("button", {
      type: "button", role: "menuitem", tabIndex: -1, disabled: item.disabled,
      class: `${item.danger ? "danger" : ""} ${item.checked ? "checked" : ""}`,
      onclick: (event) => {
        if (event.detail > 1) return; /* the second half of a double click was not meant for the new menu */
        if (item.more) openMenu(item.more, x, y, { owner, up, back, onward: true });
        else { closeMenu(); item.run(); }
      }
    }, h("span", {}, item.label), item.more ? h("kbd", { class: "onward" }) : item.key ? h("kbd", {}, item.key) : null)));
  box.addEventListener("mousedown", (event) => event.preventDefault());
  box.addEventListener("mousemove", (event) => {
    const button = event.target.closest("button:enabled");
    if (button) markMenuItem(button);
  });
  (owner?.closest("dialog[open]") || document.body).append(box);
  box.style.left = `${fitBeside(x, back, box.offsetWidth, innerWidth)}px`;
  box.style.top = `${fitBeside(y, up, box.offsetHeight, innerHeight)}px`;
  menu = { box, owner, active: null, seen: owner?.getBoundingClientRect(), since: onward ? performance.now() : -Infinity };
}

/* After the pointer, else before it, else as far as the window reaches: what was clicked stays in sight. */
function fitBeside(after, before, size, room, rim = 6) {
  if (after + size <= room - rim) return Math.max(rim, after);
  return before - size >= rim ? before - size : Math.max(rim, room - rim - size);
}

const menuBelow = (button, items) => {
  const { left, right, top, bottom } = button.getBoundingClientRect();
  openMenu(items, left, bottom + 4, { owner: button, up: top - 4, back: right });
};

/* Pictures that arrive move the page a little under an open menu; it only goes when its owner has moved away. */
function followOwner(event) {
  if (!menu || menu.box.contains(event.target) || !menu.owner?.isConnected) return;
  const { left, top } = menu.owner.getBoundingClientRect();
  if (Math.abs(left - menu.seen.left) + Math.abs(top - menu.seen.top) > 4) closeMenu();
}

function markMenuItem(button) {
  menu.active?.classList.remove("active");
  menu.active = button;
  button?.classList.add("active");
}

function menuKey(event) {
  const buttons = [...menu.box.querySelectorAll("button:enabled")];
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (step) {
    const position = buttons.indexOf(menu.active);
    markMenuItem(buttons[(position + step + buttons.length + (position < 0 && step < 0 ? 1 : 0)) % buttons.length]);
  } else if (["Enter", " "].includes(event.key) || (event.key === "ArrowRight" && menu.active?.querySelector(".onward"))) menu.active?.click();
  else if (["Control", "Shift", "Alt", "Meta"].includes(event.key)) return;
  else {
    closeMenu();
    if (event.ctrlKey || event.key.length === 1) return; /* the keys that the menu shows do what they say */
  }
  event.preventDefault();
  event.stopPropagation();
}

/* A page that is not opened with https has no clipboard of its own; there the old way still works. */
async function writeClipboard(text) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  const before = document.activeElement;
  const field = h("textarea", { class: "off-screen", "aria-hidden": "true" });
  field.value = text;
  (before?.closest("dialog[open]") || document.body).append(field);
  field.select();
  const copied = document.execCommand("copy");
  field.remove();
  before?.focus({ preventScroll: true });
  if (!copied) throw new Error("没有复制成功，请再试一次");
}

function textMenu(field) {
  const selected = field.type !== "password" && field.selectionStart !== field.selectionEnd;
  const editable = !field.readOnly && !field.disabled;
  return [
    { label: "剪切", key: "Ctrl+X", disabled: !selected || !editable, run: () => document.execCommand("cut") },
    { label: "复制", key: "Ctrl+C", disabled: !selected, run: () => document.execCommand("copy") },
    {
      label: "粘贴", key: "Ctrl+V", disabled: !editable,
      run: async () => {
        try {
          const text = await navigator.clipboard.readText();
          if (text) document.execCommand("insertText", false, text);
        } catch {
          /* The clipboard holds no text, or the system refuses to share it. */
        }
      }
    },
    "-",
    { label: "全选", key: "Ctrl+A", disabled: !field.value, run: () => field.select() }
  ];
}

function selectionMenu() {
  const text = String(window.getSelection());
  return text.trim() ? [{ label: "复制", key: "Ctrl+C", run: () => document.execCommand("copy") }] : [];
}

const TEXT_FIELD = 'textarea, input:not([type="checkbox"], [type="range"], [type="file"])';

/* `describe` may add items for what was clicked. */
function connectMenus(describe = () => []) {
  document.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    const field = event.target.closest(TEXT_FIELD);
    if (field) field.focus();
    const items = field ? textMenu(field) : [...selectionMenu(), "-", ...describe(event.target)];
    openMenu(items, event.clientX, event.clientY, { owner: event.target });
  });
  /* A click beside the menu only puts it away: it neither opens the photo below nor moves the window. */
  let aside = false;
  document.addEventListener("pointerdown", (event) => {
    aside = Boolean(menu) && !menu.box.contains(event.target);
    if (!aside) return;
    if (performance.now() - menu.since > DOUBLE_CLICK) closeMenu();
    if (event.button === 0) event.stopPropagation();
  }, true);
  for (const name of ["mousedown", "click", "dblclick"]) {
    document.addEventListener(name, (event) => {
      if (!aside || event.button !== 0 || !event.detail) return;
      event.preventDefault();
      event.stopPropagation();
    }, true);
  }
  document.addEventListener("keydown", (event) => { if (menu) menuKey(event); }, true);
  document.addEventListener("scroll", followOwner, true);
  document.addEventListener("wheel", (event) => { if (menu && !menu.box.contains(event.target)) closeMenu(); }, { capture: true, passive: true });
  window.addEventListener("blur", closeMenu);
  window.addEventListener("resize", closeMenu);
}

/* ---------- hints ---------- */

/* Shows `title` in the program's own look instead of the browser's. */
function connectHints() {
  const hint = h("div", { class: "hint-bubble", hidden: true });
  document.body.append(hint);
  let owner = null;
  let timer = 0;
  const hide = () => {
    window.clearTimeout(timer);
    hint.hidden = true;
    owner = null;
  };
  document.addEventListener("mouseover", (event) => {
    const target = event.target.closest("[title], [data-hint]");
    if (target === owner) return;
    hide();
    if (!target) return;
    if (target.title) {
      target.dataset.hint = target.title;
      target.removeAttribute("title");
    }
    if (!target.dataset.hint) return;
    owner = target;
    timer = window.setTimeout(() => {
      if (!target.isConnected) return;
      (target.closest("dialog[open]") || document.body).append(hint); /* an open dialog is in front of everything else */
      hint.textContent = target.dataset.hint;
      hint.hidden = false;
      const box = target.getBoundingClientRect();
      const beside = Boolean(target.closest(".dock"));
      const below = box.bottom + hint.offsetHeight + 8 < innerHeight;
      const left = beside ? box.right + 8 : box.left + box.width / 2 - hint.offsetWidth / 2;
      hint.style.left = `${Math.max(6, Math.min(left, innerWidth - hint.offsetWidth - 6))}px`;
      hint.style.top = `${beside ? box.top + box.height / 2 - hint.offsetHeight / 2 : below ? box.bottom + 6 : box.top - hint.offsetHeight - 6}px`;
    }, 450);
  });
  document.addEventListener("mousedown", hide, true);
  document.addEventListener("scroll", hide, true);
}

/* ---------- date and time ---------- */

const pad = (number) => String(number).padStart(2, "0");
const localMoment = (date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;

/* Replaces a hidden field holding "2026-05-26T18:03" by a button with a
   calendar.  Reading and setting the field's value keeps working. */
function momentField(input) {
  const optional = input.hasAttribute("data-optional");
  const onlyDay = input.hasAttribute("data-day"); /* holds "2026-05-26" */
  const native = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
  const words = h("span");
  const button = h("button", { type: "button", class: "moment", "aria-haspopup": "dialog" }, words);
  const label = document.querySelector(`label[for="${input.id}"]`);
  if (label) {
    label.id ||= `${input.id}Label`;
    label.removeAttribute("for");
    words.id = `${input.id}Text`;
    button.setAttribute("aria-labelledby", `${label.id} ${words.id}`);
  }
  const draw = () => {
    const date = input.value ? new Date(onlyDay ? `${input.value}T00:00` : input.value) : null;
    words.textContent = date && onlyDay
      ? `${date.getFullYear() === new Date().getFullYear() ? "" : `${date.getFullYear()}年`}${date.getMonth() + 1}月${date.getDate()}日 周${"日一二三四五六"[date.getDay()]}`
      : date
      ? `${date.getFullYear() === new Date().getFullYear() ? "" : `${date.getFullYear()}年`}${date.getMonth() + 1}月${date.getDate()}日 ${pad(date.getHours())}:${pad(date.getMinutes())}`
      : input.dataset.empty || (optional ? "不限" : "选择时间");
  };
  Object.defineProperty(input, "value", {
    configurable: true,
    get() { return native.get.call(this); },
    set(value) { native.set.call(this, value); draw(); }
  });
  button.addEventListener("click", () => openCalendar(input, button, optional, onlyDay));
  input.after(button);
  draw();
}

function openCalendar(input, button, optional, onlyDay = false) {
  if (button.nextElementSibling?.classList.contains("calendar")) { button.nextElementSibling.putAway(); return; }
  let chosen = input.value ? new Date(onlyDay ? `${input.value}T00:00` : input.value) : new Date();
  let month = new Date(chosen.getFullYear(), chosen.getMonth(), 1);
  const before = input.value;
  const { usual } = input.dataset; /* the time such a thing usually has */
  if (!before && usual) {
    chosen = new Date(`${today()}T${usual}`);
    if (japanNow() > localMoment(chosen).slice(0, 16)) chosen.setDate(chosen.getDate() + 1);
    month = new Date(chosen.getFullYear(), chosen.getMonth(), 1);
  }
  const box = h("div", { class: "calendar", role: "dialog", "aria-label": "选择日期和时间", popover: "manual" });
  const set = (date) => {
    chosen = date;
    input.value = localMoment(date).slice(0, onlyDay ? 10 : 16);
  };
  const step = (label, months, text) => h("button", {
    type: "button", "aria-label": label,
    onclick: () => { month = new Date(month.getFullYear(), month.getMonth() + months, 1); draw(); }
  }, text);
  const time = (label, part, limit) => h("input", {
    value: pad(chosen[`get${part}`]()), maxLength: 2, inputMode: "numeric", "aria-label": label,
    onfocus: (event) => event.target.select(),
    onchange: (event) => {
      const number = Number(event.target.value);
      const date = new Date(chosen);
      if (Number.isInteger(number) && number >= 0 && number <= limit) date[`set${part}`](number);
      /* Redrawing here would take away the button that is just being clicked. */
      set(date);
      event.target.value = pad(date[`get${part}`]());
    }
  });
  function draw() {
    const start = new Date(month);
    start.setDate(1 - ((month.getDay() + 6) % 7));
    const days = Array.from({ length: 42 }, (_, index) => {
      const day = new Date(start.getFullYear(), start.getMonth(), start.getDate() + index);
      return h("button", {
        type: "button",
        class: `${day.getMonth() === month.getMonth() ? "" : "outside"} ${day.toDateString() === chosen.toDateString() ? "chosen" : ""} ${day.toDateString() === new Date().toDateString() ? "today" : ""}`,
        "aria-label": `${day.getMonth() + 1}月${day.getDate()}日`,
        onclick: () => {
          month = new Date(day.getFullYear(), day.getMonth(), 1);
          day.setHours(chosen.getHours(), chosen.getMinutes());
          set(day);
          if (onlyDay) { close(); input.dispatchEvent(new Event("change")); }
          else draw();
        }
      }, String(day.getDate()));
    });
    box.replaceChildren(
      h("header", {}, step("上一年", -12, "«"), step("上个月", -1, "‹"), h("b", {}, `${month.getFullYear()}年${month.getMonth() + 1}月`), step("下个月", 1, "›"), step("下一年", 12, "»")),
      h("div", { class: "days" }, [..."一二三四五六日"].map((name) => h("i", {}, name)), days),
      onlyDay ? "" : h("footer", {},
        time("小时", "Hours", 23), ":", time("分钟", "Minutes", 59),
        optional ? h("button", { type: "button", class: "btn secondary", onclick: () => { input.value = ""; close(); } }, input.dataset.empty ? "清除" : "不限") : null,
        h("button", { type: "button", class: "btn", onclick: () => { if (!input.value) set(chosen); close(); } }, "确定")));
  }
  const outside = (event) => { if (!box.contains(event.target) && !button.contains(event.target)) close(); };
  const escape = (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault(); /* only the calendar, not the window it belongs to */
    event.stopPropagation();
    close();
    button.focus();
  };
  /* Where there is room for all of it, whatever it was opened in. */
  const place = () => {
    const { left, top, bottom } = button.getBoundingClientRect();
    box.style.left = `${Math.max(6, Math.min(left, innerWidth - box.offsetWidth - 6))}px`;
    box.style.top = `${fitBeside(bottom + 4, top - 4, box.offsetHeight, innerHeight)}px`;
  };
  const moved = (event) => { if (!box.contains(event.target)) place(); };
  function close() {
    box.remove();
    document.removeEventListener("mousedown", outside, true);
    document.removeEventListener("keydown", escape, true);
    document.removeEventListener("scroll", moved, true);
    window.removeEventListener("resize", place);
    if (!onlyDay && input.value !== before) input.dispatchEvent(new Event("change"));
  }
  draw();
  box.putAway = close;
  button.after(box);
  box.showPopover();
  place();
  document.addEventListener("mousedown", outside, true);
  document.addEventListener("keydown", escape, true);
  document.addEventListener("scroll", moved, true);
  window.addEventListener("resize", place);
}

/* ---------- files ---------- */

function fileField(input) {
  const name = h("span", {}, "还没有选择");
  const box = h("div", { class: "file-pick" });
  input.replaceWith(box);
  box.append(input, h("button", { type: "button", class: "btn secondary", onclick: () => input.click() }, "选择文件"), name);
  const draw = () => { name.textContent = input.files?.[0]?.name || "还没有选择"; };
  input.addEventListener("change", draw);
  /* The studio clears the field from code, which fires no event. */
  document.addEventListener("click", () => window.setTimeout(draw), { passive: true });
}

/* Whether Windows is set to show less movement. */
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function saveFile(url, name) {
  const link = h("a", { href: url, download: name, hidden: true });
  document.body.append(link);
  link.click();
  link.remove();
}

/* ---------- habits of a browser that do not belong in a program ---------- */

function leaveBrowserBehind() {
  document.addEventListener("wheel", (event) => { if (event.ctrlKey) event.preventDefault(); }, { passive: false });
  document.addEventListener("dragstart", (event) => event.preventDefault());
  /* A dropped file would replace the whole page. */
  for (const name of ["dragover", "drop"]) document.addEventListener(name, (event) => event.preventDefault());
  /* The side buttons of a mouse would walk through a history nobody sees. */
  for (const name of ["mousedown", "mouseup"]) {
    document.addEventListener(name, (event) => { if (event.button > 2) event.preventDefault(); });
  }
  connectHints();
}
