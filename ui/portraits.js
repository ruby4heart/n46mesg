/* The official photos a member has had over the years: one large, all of them beside it.
   Uses the helpers of app.js, card.js and review.js. */

const looks = { name: "", found: null, at: 0, asked: 0, people: [], timer: 0 };

const lookUrl = (photo) => `/api/blog/portrait?${new URLSearchParams({ service: looks.found.service, id: photo.id })}`;
const looksOpen = (asked) => asked === looks.asked && $("looks").open;
const lookMonth = (day) => day.slice(0, 7).replace("-", ".");

/* "id" is the photo to begin with, otherwise the one of today. */
async function openLooks(name, id = "") {
  const asked = ++looks.asked;
  window.clearTimeout(looks.timer);
  Object.assign(looks, { name, found: null, at: 0 });
  $("looksName").textContent = name;
  $("looksKana").textContent = $("looksGroup").textContent = $("looksWhen").textContent = $("looksCount").textContent = "";
  $("looksStage").replaceChildren();
  $("looksStrip").replaceChildren();
  $("looksMore").replaceChildren();
  $("looksPeople").hidden = true;
  $("looksPhotos").hidden = false;
  $("looks").dataset.world = app.world;
  showLookButtons();
  if (!$("looks").open) $("looks").showModal();
  $("looks").focus();
  try {
    await readLooks(asked, id);
  } catch (error) {
    if (looksOpen(asked)) toast(error.message, "error");
  }
}

/* Whoever was read last, or else the first of the members. */
function openLooksOfSomebody() {
  const member = app.chat?.member.service_id === app.world ? app.chat.member : worldMembers()[0];
  if (member) return openLooks(member.name);
  return openLooks({ nogizaka: "遠藤 さくら", hinatazaka: "小坂 菜緒" }[app.world]);
}

async function readLooks(asked, id = "") {
  const { found } = await localApi(`/api/blog/portraits?${new URLSearchParams({ member: looks.name })}`);
  if (!looksOpen(asked)) return;
  if (!found) {
    $("looksWhen").textContent = "还没有这位成员的公式照";
    return;
  }
  const before = looks.found?.photos[looks.at]?.id || id;
  looks.found = found;
  const kept = found.photos.findIndex((photo) => photo.id === before);
  looks.at = kept < 0 ? found.photos.length - 1 : kept;
  $("looks").dataset.world = found.service;
  $("looksName").textContent = found.name;
  $("looksKana").textContent = found.kana;
  $("looksGroup").textContent = [WORLDS[found.service].name, found.generation].filter(Boolean).join(" · ");
  drawLookStrip();
  drawLookMore(asked);
  if (!$("looksStage").childElementCount || kept < 0) showLook(looks.at);
  else tellLook();
}

/* ---------- one of them ---------- */

function showLook(at) {
  const { found } = looks;
  if (!found?.photos[at]) return;
  const step = Math.sign(at - looks.at);
  looks.at = at;
  const image = h("img", { src: lookUrl(found.photos[at]), alt: `${found.name}，${lookMonth(found.photos[at].since)} 起的公式照`, class: step ? `look ${step > 0 ? "later" : "earlier"}` : "look" });
  image.addEventListener("error", () => image.replaceWith(h("p", { class: "look-gone" }, "这张现在取不到，请检查网络")), { once: true });
  $("looksStage").replaceChildren(image);
  tellLook();
}

function tellLook() {
  const { photos } = looks.found;
  const [photo, next] = [photos[looks.at], photos[looks.at + 1]];
  $("looksWhen").textContent = next ? `${lookMonth(photo.since)} – ${lookMonth(next.since)}` : `${lookMonth(photo.since)} 至今`;
  $("looksCount").textContent = photos.length > 1 ? `第 ${looks.at + 1} 张，共 ${photos.length} 张` : "只有这一张";
  $("looksStrip").querySelectorAll("button").forEach((button) => {
    const chosen = button.dataset.look === photo.id;
    button.setAttribute("aria-pressed", String(chosen));
    if (chosen) button.scrollIntoView({ block: "nearest" });
  });
  showLookButtons();
}

function showLookButtons() {
  const count = looks.found?.photos.length || 0;
  $("looksEarlier").hidden = !count || looks.at === 0;
  $("looksLater").hidden = looks.at >= count - 1;
  $("looksSave").disabled = !count;
  $("looksSheet").hidden = count < 2;
}

/* The latest first. */
function drawLookStrip() {
  $("looksStrip").replaceChildren(...looks.found.photos.map((photo, at) => h("button", {
    type: "button", "aria-pressed": "false", "data-look": photo.id, onclick: () => showLook(at)
  }, h("img", { src: lookUrl(photo), alt: "", loading: "lazy" }), h("span", {}, lookMonth(photo.since)))).reverse());
}

/* ---------- what the web archive still has ---------- */

function drawLookMore(asked) {
  const { found } = looks;
  const box = $("looksMore");
  window.clearTimeout(looks.timer);
  if (!found.traceable) {
    box.replaceChildren();
    return;
  }
  const { trace } = found;
  const search = (words) => h("button", { type: "button", class: "btn secondary", onclick: () => void traceLooks(asked) }, icon("history"), words);
  if (trace?.state === "running") {
    box.replaceChildren(h("p", { role: "status" }, trace.total ? `正在找更早的：${trace.done} / ${trace.total}` : "正在问网页存档…"),
      h("div", { class: "thin-bar" }, h("i", { style: `width:${trace.total ? (trace.done / trace.total) * 100 : 4}%` })));
    looks.timer = window.setTimeout(() => void readLooks(asked).catch(() => {}), 1500);
  } else if (trace?.state === "failed") {
    box.replaceChildren(h("p", {}, trace.trouble), search("再试一次"));
  } else if (found.traced) {
    box.replaceChildren(h("p", {}, trace?.found ? `又找到 ${trace.found} 张。` : "网页存档里有的都在这里了。",
      h("button", { type: "button", class: "link", onclick: () => void traceLooks(asked) }, "再找一次")));
  } else {
    box.replaceChildren(h("p", {}, "官网换照片时不留旧的，更早的要到网页存档里找，大约一分钟。"), search("找更早的公式照"));
  }
}

async function traceLooks(asked) {
  try {
    await post("/api/blog/portraits/trace", { member: looks.name });
    await readLooks(asked);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- somebody else ---------- */

async function chooseLooks() {
  const open = $("looksPeople").hidden;
  $("looksPeople").hidden = !open;
  $("looksPhotos").hidden = open;
  if (!open) return;
  const asked = looks.asked;
  const field = $("looksFind");
  field.value = "";
  field.focus();
  try {
    if (looks.people.world !== app.world) {
      const { people } = await localApi(`/api/meets/people?${new URLSearchParams({ service: app.world })}`);
      looks.people = Object.assign(people, { world: app.world });
    }
    if (looksOpen(asked)) drawLookPeople();
  } catch (error) {
    toast(error.message, "error");
  }
}

function drawLookPeople() {
  const typed = $("looksFind").value;
  const needle = plainName(typed);
  const shown = looks.people.filter(({ name, kana }) => plainName(`${name} ${kana} ${memberCalled(name)?.roman || ""}`).includes(needle) || calledSo(name, typed));
  const part = (title, list) => (list.length ? [h("h3", {}, title), h("div", { class: "name-chips" }, list.map(({ name }) =>
    h("button", { type: "button", lang: "ja", onclick: () => void openLooks(name) }, name)))] : []);
  $("looksNames").replaceChildren(...part("在籍", shown.filter(({ active }) => active)), ...part("毕业", shown.filter(({ active }) => !active)));
  if (!shown.length) $("looksNames").append(h("p", { class: "hint" }, "没有这个名字"));
}

/* ---------- to keep ---------- */

const lookName = (photo) => `${looks.found.name.replace(/\s/g, "")}-公式照-${lookMonth(photo.since)}`;

const LOOKS_SHEET = { margin: 72, top: 300, gap: 28, words: 62, columns: 4 };

/* All of them in one picture, from the first to the one of today. */
async function looksSheet() {
  const { found } = looks;
  const images = await Promise.all(found.photos.map((photo) => loadImage(lookUrl(photo)).catch(() => null)));
  const photos = found.photos.map((photo, index) => ({ ...photo, image: images[index] })).filter(({ image }) => image);
  if (!photos.length) throw new Error("这些照片现在取不到，请检查网络");
  const { margin, top, gap, words } = LOOKS_SHEET;
  const columns = photos.length < 5 ? 2 : photos.length < 10 ? 3 : LOOKS_SHEET.columns;
  const wide = (SHEET.width - margin * 2 - gap * (columns - 1)) / columns;
  const high = wide * 1.25;
  const rows = Math.ceil(photos.length / columns);
  const sheet = await newSheet(true, Math.ceil(top + 56 + rows * (high + words) + 110), top);
  const { context, colours, font, write, fit, picture, width } = sheet;
  context.fillStyle = "#fff";
  font(28, 600);
  write([WORLDS[found.service].name, found.generation].filter(Boolean).join("  ·  "), margin, 104, 0.85);
  fit(found.name, width - margin * 2, 76, 700, true);
  write(found.name, margin, 194);
  font(30);
  write(`公式照  ${lookMonth(photos[0].since)} – ${lookMonth(photos.at(-1).since)}`, margin, 250, 0.9);
  photos.forEach(({ image, since }, index) => {
    const x = margin + (index % columns) * (wide + gap);
    const y = top + 56 + Math.floor(index / columns) * (high + words);
    context.beginPath();
    context.roundRect(x, y, wide, high, 16);
    picture(image, x, y, wide, high);
    context.fillStyle = index === photos.length - 1 ? colours.accent : colours.muted;
    font(25, index === photos.length - 1 ? 600 : 400);
    write(lookMonth(since), x + wide / 2, y + high + 38, 1, "center");
  });
  signSheet(sheet);
  return sheet.canvas;
}

async function shareLooks() {
  const button = $("looksSheet");
  const name = looks.found.name.replace(/\s/g, "");
  button.disabled = true;
  try {
    const canvas = await looksSheet();
    const url = URL.createObjectURL(await sheetBlob(canvas));
    saveFile(url, `${name}-历代公式照.png`);
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

function connectLooks() {
  $("looksEarlier").addEventListener("click", () => showLook(looks.at - 1));
  $("looksLater").addEventListener("click", () => showLook(looks.at + 1));
  $("looksWho").addEventListener("click", () => void chooseLooks());
  $("looksFind").addEventListener("input", drawLookPeople);
  $("looksFind").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); $("looksNames").querySelector("button")?.click(); }
  });
  $("looksSave").addEventListener("click", () => { const photo = looks.found.photos[looks.at]; saveFile(lookUrl(photo), `${lookName(photo)}.jpg`); });
  $("looksSheet").addEventListener("click", () => void shareLooks());
  $("looksClose").addEventListener("click", () => $("looks").close());
  $("looks").addEventListener("click", (event) => { if (event.target === $("looks")) $("looks").close(); });
  $("looks").addEventListener("close", () => { looks.asked += 1; window.clearTimeout(looks.timer); });
  /* On the whole page: the button that had the focus may be gone by now. */
  document.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step || !$("looks").open || event.target.matches("input")) return;
    event.preventDefault();
    showLook(looks.at + step);
  });
}
