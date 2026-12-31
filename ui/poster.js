/* A photo as a wallpaper: with a calendar of the month, with the days together, or alone.
   What is seen is what is saved: it is drawn in its real size and then shown smaller. */

const POSTER = {
  desktop: { width: 1920, height: 1080 }, /* where the real size of the screen is not known */
  phone: { width: 1290, height: 2796 },
  widest: 3840, quality: .93, photos: 60, nextMonthFrom: 25, zoom: 3
};
const MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"];
const poster = { member: null, image: null, kind: "month", size: "desktop", tone: "light", month: "", x: .5, y: .3, zoom: 1, plans: [], asked: 0, name: "", sheet: document.createElement("canvas") };

const originalOf = (message) => (message.article
  ? siteUrl("picture", { id: message.article, n: message.number, original: 1 })
  : message.original_url ? `${message.original_url}?original=1` : message.file_url);

function posterSize() {
  if (poster.size === "phone") return POSTER.phone;
  const [width, height] = app.wallpaper.screen || [POSTER.desktop.width, POSTER.desktop.height];
  const scale = Math.min(1, POSTER.widest / width);
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

function shownMonth() {
  const day = today();
  const [year, month] = day.split("-").map(Number);
  return monthBeside(`${year}-${pad(month)}`, Number(day.slice(8)) >= POSTER.nextMonthFrom ? 1 : 0);
}

function monthBeside(month, step) {
  const [year, number] = month.split("-").map(Number);
  const date = new Date(Date.UTC(year, number - 1 + step, 1));
  return date.toISOString().slice(0, 7);
}

/* ---------- opening ---------- */

async function openPoster({ message = null, member = null }) {
  const who = member || memberName(message) || memberCalled(message?.author || "") || null;
  Object.assign(poster, { member: who, image: null, month: shownMonth(), plans: [], name: who?.name || message?.author || "photo" });
  if (poster.kind === "days" && !who?.together) poster.kind = "month";
  $("poster").dataset.world = who?.service_id || app.world;
  $("posterKind").querySelector('[data-kind="days"]').hidden = !who?.together;
  $("posterChoices").replaceChildren();
  $("posterCanvas").width = 0;
  drawPosterChoices();
  $("poster").showModal();
  $("poster").focus();
  const asked = ++poster.asked;
  const mine = () => asked === poster.asked && $("poster").open;
  if (message) await usePhoto(originalOf(message), mine, previewOf(message));
  if (who) await Promise.allSettled([offerPhotos(who, message, mine), findPlans(who, mine)]);
}

async function usePhoto(url, mine = () => true, smaller = "") {
  const wanted = poster.wanted = {}; /* a large photo may arrive after another one was chosen */
  try {
    const image = await loadImage(url).catch(() => (smaller ? loadImage(smaller) : Promise.reject()));
    if (!mine() || wanted !== poster.wanted) return;
    Object.assign(poster, { image, x: .5, y: image.naturalHeight > image.naturalWidth ? .25 : .4, zoom: 1 });
    await drawPoster();
  } catch {
    if (mine() && wanted === poster.wanted) toast("这张照片现在取不到，请换一张", "error");
  }
}

/* The favourites of the member first, then the newest ones. */
async function offerPhotos(member, chosen, mine) {
  const query = { service: member.service_id, group: member.group_id };
  const [loved, sent] = await Promise.all([
    localApi(`/api/library/favorites?${new URLSearchParams(query)}`).catch(() => ({ messages: [] })),
    localApi(`/api/library/messages?${new URLSearchParams({ ...query, kind: "photo", limit: POSTER.photos })}`)
  ]);
  if (!mine()) return;
  const photos = [...new Map([chosen, ...loved.messages.filter(({ type, group_id: group }) => type === "photo" && group === member.group_id), ...sent.messages.reverse()]
    .filter((message) => message && previewOf(message)).map((message) => [message.article ? "article" : message.id, message])).values()];
  const press = (button) => $("posterChoices").querySelectorAll("button").forEach((other) => other.setAttribute("aria-pressed", String(other === button)));
  const own = h("button", { type: "button", class: "photo-own", onclick: async () => {
    const [file] = await chooseFiles();
    if (!file) return;
    try {
      Object.assign(poster, { image: await readPicture(file), wanted: null, x: .5, y: .3, zoom: 1 });
      press(own);
      await drawPoster();
    } catch (error) {
      toast(error.message, "error");
    }
  } }, icon("photo"), "电脑里的");
  $("posterChoices").replaceChildren(own, ...photos.map((message) => {
    const button = h("button", { type: "button", "aria-pressed": String(Boolean(chosen) && String(message.id) === String(chosen.id) && !chosen.article === !message.article), "aria-label": dayLabel(message.published_at), title: dayLabel(message.published_at),
      onclick: () => { press(button); void usePhoto(originalOf(message), mine, previewOf(message)); }
    }, h("img", { src: previewOf(message), alt: "", loading: "lazy" }));
    return button;
  }));
  if (!chosen) $("posterChoices").querySelector("button:nth-child(2)")?.click();
}

/* Concerts and the like of the member belong into the calendar. */
async function findPlans(member, mine) {
  const { official } = await localApi(siteUrl("schedule", { service: member.service_id }));
  if (!mine()) return;
  poster.plans = official.filter((item) => ["live", "event", "stage"].includes(item.kind) && item.members.some((name) => plainName(name) === plainName(member.name)));
  if (poster.kind === "month" && poster.image) await drawPoster();
}

function drawPosterChoices() {
  press($("posterKind"), "kind", poster.kind);
  press($("posterSize"), "size", poster.size);
  press($("posterTone"), "tone", poster.tone);
  const [year, month] = poster.month.split("-").map(Number);
  $("posterMonthName").textContent = `${year}年${month}月`;
  $("posterMonthRow").hidden = poster.kind !== "month";
  $("posterToneRow").hidden = poster.kind === "plain";
  const { width, height } = posterSize();
  $("posterMeasure").textContent = `${width} × ${height}`;
  const direct = app.wallpaper.supported && poster.size === "desktop";
  $("posterUse").hidden = !direct;
  $("posterSave").classList.toggle("secondary", direct);
}

/* ---------- the notes of a month ---------- */

function monthNotes(world) {
  const { month } = poster;
  const members = membersOf(world);
  const notes = [
    ...(app.birthdays?.[world] || []).filter((item) => item.group_id && item.day.slice(5, 7) === month.slice(5))
      .map((item) => ({ day: `${month}-${item.day.slice(8)}`, name: members.find((member) => member.group_id === item.group_id)?.name || item.name, words: " 生日" })),
    ...members.filter(({ together: whole }) => whole?.next.day.startsWith(month)).map((member) => ({ day: member.together.next.day, before: "和 ", name: member.name, words: ` 的${member.together.next.words}` })),
    ...(world === app.world ? comingMeets() : []).filter((meet) => meet.day.startsWith(month)).map((meet) => ({ day: meet.day, before: "和 ", name: meet.member, words: " 见面" })),
    ...poster.plans.filter((item) => item.day.startsWith(month)).map((item) => ({ day: item.day, name: item.title, words: "" }))
  ];
  return notes.filter((note, index) => notes.findIndex((other) => other.day === note.day && other.name === note.name && other.words === note.words) === index)
    .sort((one, other) => one.day.localeCompare(other.day));
}

/* ---------- drawing ---------- */

const shape = (context, points) => {
  context.beginPath();
  points.forEach(([x, y]) => context.lineTo(x, y));
  context.closePath();
};

function placePhoto(context, box) {
  const { image } = poster;
  const scale = Math.max(box.width / image.naturalWidth, box.height / image.naturalHeight) * poster.zoom;
  const [width, height] = [image.naturalWidth * scale, image.naturalHeight * scale];
  poster.room = { x: width - box.width, y: height - box.height };
  context.drawImage(image, box.x - poster.room.x * poster.x, box.y - poster.room.y * poster.y, width, height);
}

/* An upright photo would lose its head and feet on a wide screen: it is shown whole on a soft enlargement. */
function plainPhoto(context, width, height) {
  const { image } = poster;
  const [wide, high] = [image.naturalWidth, image.naturalHeight];
  const scale = Math.max(width / wide, height / high);
  const shown = (width * height) / (wide * scale * high * scale);
  if (shown >= .7 || poster.zoom > 1.01) {
    placePhoto(context, { x: 0, y: 0, width, height });
    return;
  }
  const blur = Math.round(width / 40);
  context.filter = `blur(${blur}px) brightness(.72)`;
  context.drawImage(image, (width - wide * scale) / 2 - blur, (height - high * scale) * .35 - blur, wide * scale + blur * 2, high * scale + blur * 2);
  context.filter = "none";
  const whole = Math.min(width / wide, height / high);
  context.shadowColor = "rgb(0 0 0 / .45)";
  context.shadowBlur = width / 40;
  context.drawImage(image, (width - wide * whole) / 2, (height - high * whole) / 2, wide * whole, high * whole);
  context.shadowBlur = 0;
  poster.room = { x: 0, y: 0 };
}

async function drawPoster() {
  if (!poster.image) return;
  await drawPosterSheet();
  /* The browser itself would only take every third dot of it. */
  const { sheet, size } = poster;
  const stage = $("posterStage");
  const { paddingLeft, paddingTop } = getComputedStyle(stage);
  const scale = Math.min(1, (stage.clientWidth - parseFloat(paddingLeft) * 2) / sheet.width, (stage.clientHeight - parseFloat(paddingTop) * 2) / sheet.height);
  const canvas = $("posterCanvas");
  Object.assign(canvas, { width: Math.round(sheet.width * scale * devicePixelRatio), height: Math.round(sheet.height * scale * devicePixelRatio) });
  Object.assign(canvas.style, { width: `${sheet.width * scale}px`, height: `${sheet.height * scale}px` });
  stage.dataset.size = size;
  const context = canvas.getContext("2d");
  context.imageSmoothingQuality = "high";
  context.drawImage(sheet, 0, 0, canvas.width, canvas.height);
}

async function drawPosterSheet() {
  const { kind, size } = poster;
  await Promise.all(["250", "400", "600"].flatMap((weight) => ["Bundled Noto Sans SC", "Nogizaka Message Noto Sans JP"].map((family) => document.fonts.load(`${weight} 40px "${family}"`))));
  if (!poster.image) return; /* closed in the meantime */
  const canvas = poster.sheet;
  const { width, height } = posterSize();
  if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, { width, height });
  const context = canvas.getContext("2d");
  context.imageSmoothingQuality = "high";
  if (kind === "plain") {
    plainPhoto(context, width, height);
    return;
  }
  const world = $("poster").dataset.world;
  const colours = coloursOf(world);
  const deep = poster.tone === "deep";
  const phone = size === "phone";
  const unit = phone ? width / 1290 : Math.min(width / 1920, height / 1080);
  const ink = deep ? "#fff" : colours["shell-top"];
  const soft = deep ? "rgb(255 255 255 / .66)" : colours.muted;
  const accent = deep ? colours.glow : colours.accent;

  const ground = phone ? context.createLinearGradient(0, height * .5, 0, height) : context.createLinearGradient(width * .5, 0, width, height);
  if (deep) [[0, "shell-top"], [.6, "shell"], [1, "shell-low"]].forEach(([at, name]) => ground.addColorStop(at, colours[name]));
  else [[0, "#fff"], [1, colours.tint]].forEach(([at, colour]) => ground.addColorStop(at, colour));
  context.fillStyle = ground;
  context.fillRect(0, 0, width, height);

  /* The photo leans the way the slope goes. */
  const edge = phone ? [[width, height * .555], [0, height * .625]] : [[width * .6, 0], [width * .475, height]];
  context.save();
  shape(context, phone ? [[0, 0], [width, 0], ...edge] : [[0, 0], ...edge, [0, height]]);
  context.clip();
  placePhoto(context, phone ? { x: 0, y: 0, width, height: height * .625 } : { x: 0, y: 0, width: width * .6, height });
  context.restore();

  const slope = (points, from, to, alpha) => {
    const [[x1], [x2]] = [points[0], points[1]];
    const fill = context.createLinearGradient(x1, 0, x2, 0);
    fill.addColorStop(0, colours[from]);
    fill.addColorStop(1, colours[to]);
    context.globalAlpha = alpha;
    context.fillStyle = fill;
    shape(context, points);
    context.fill();
    context.globalAlpha = 1;
  };
  if (phone) {
    slope([[0, height * .625], [width, height * .555], [width, height * .5], [0, height * .608]], "shell", "slope-near", .72);
    slope([[0, height * .625], [width, height * .555], [width, height * .533], [0, height * .625]], "shell-top", "shell", .8);
  } else {
    slope([[0, height * .985], [width, height * .8], [width, height], [0, height]], "slope-far", "slope-near", deep ? .3 : .34);
    slope([[0, height], [width, height * .885], [width, height], [0, height]], "shell", "slope-far", deep ? .55 : .8);
  }

  const font = (points, weight = 400, japanese = false) => { context.font = `${weight} ${points * unit}px ${colours[japanese ? "font-ja" : "font-ui"]}`; };
  const write = (text, x, y, colour = ink, align = "left", spacing = 0) => {
    context.fillStyle = colour;
    context.textAlign = align;
    context.letterSpacing = `${spacing * unit}px`;
    context.fillText(text, x, y);
    context.letterSpacing = "0px";
  };
  const place = phone
    ? { left: 110 * unit, right: width - 110 * unit, top: height * .665, bottom: height * .915 }
    : { left: width * .655, right: width * .945, top: height * .17, bottom: height * .8 };
  const tools = { context, unit, font, write, place, phone, ink, soft, accent, colours, deep };
  if (kind === "month") drawPosterMonth(tools, monthNotes(world));
  else drawPosterDays(tools);
}

/* The bright colours of a group, also of the one that is not shown right now. */
function coloursOf(world) {
  const { world: before } = document.body.dataset;
  document.body.dataset.world = world;
  const colours = sheetColours();
  document.body.dataset.world = before;
  return colours;
}

function drawPosterMonth({ context, unit, font, write, place, phone, ink, soft, accent, colours, deep }, notes) {
  const { left, right, top } = place;
  const [year, month] = poster.month.split("-").map(Number);
  /* The large number, and the year beside it. */
  const big = phone ? 150 : 168;
  font(big, 250);
  const numberTop = top + big * unit * .74;
  write(String(month), left - 6 * unit, numberTop);
  const beside = left + context.measureText(String(month)).width + (phone ? 26 : 24) * unit;
  font(phone ? 34 : 21, 600);
  write(MONTHS[month - 1], beside, numberTop - (phone ? 46 : 31) * unit, accent, "left", phone ? 6 : 4);
  font(phone ? 34 : 21);
  write(String(year), beside, numberTop, soft, "left", phone ? 5 : 3);

  const column = (right - left) / 7;
  const middle = (index) => left + column * (index + .5);
  const lead = (new Date(Date.UTC(year, month - 1, 1)).getUTCDay() + 6) % 7;
  const length = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const rows = Math.ceil((lead + length) / 7);
  const names = numberTop + (phone ? 96 : 70) * unit;
  font(phone ? 28 : 17);
  [..."一二三四五六日"].forEach((name, index) => write(name, middle(index), names, index === 6 ? accent : soft, "center"));
  const shownNotes = notes.slice(0, phone ? 2 : 4);
  const noteHigh = (phone ? 46 : 34) * unit;
  const first = names + (phone ? 74 : 56) * unit;
  const room = place.bottom - first - (shownNotes.length ? shownNotes.length * noteHigh + 16 * unit : 0);
  const row = Math.min((phone ? 78 : 58) * unit, room / Math.max(1, rows - 1 + .2));
  const marked = new Set(shownNotes.map((note) => Number(note.day.slice(8))));
  for (let day = 1; day <= length; day += 1) {
    const index = lead + day - 1;
    const [x, y] = [middle(index % 7), first + Math.floor(index / 7) * row];
    const special = marked.has(day);
    if (special) {
      context.fillStyle = deep ? "rgb(255 255 255 / .2)" : colours["tint-line"];
      context.beginPath();
      context.arc(x, y - (phone ? 12.5 : 8.2) * unit, Math.min((phone ? 34 : 22) * unit, row * .47), 0, Math.PI * 2);
      context.fill();
    }
    font(phone ? 36 : 23, special ? 600 : 400);
    write(String(day), x, y, index % 7 === 6 || special ? accent : ink, "center");
  }
  let y = first + (rows - 1) * row + (phone ? 82 : 62) * unit;
  for (const note of shownNotes) {
    font(phone ? 30 : 19, 600);
    write(`${month}.${Number(note.day.slice(8))}`, left + 4 * unit, y, accent);
    const start = left + (phone ? 116 : 72) * unit;
    writeMixed({ context, font, write }, note, start, y, right - start, phone ? 30 : 19, ink);
    y += noteHigh;
  }
}

/* Chinese words around a Japanese name; cut where there is no more room. */
function writeMixed({ context, font, write }, { before = "", name, words }, x, y, room, size, colour) {
  const parts = [[before, false], [name, true], [words, false]].filter(([text]) => text);
  const wide = (text, japanese) => { font(size, 400, japanese); return context.measureText(text).width; };
  const rest = parts.filter(([, japanese]) => !japanese).reduce((sum, [text]) => sum + wide(text, false), 0);
  for (const [text, japanese] of parts) {
    let shown = text;
    if (japanese) while (shown.length > 1 && wide(shown === text ? text : `${shown}…`, true) > room - rest) shown = shown.slice(0, -1);
    if (shown !== text) shown += "…";
    const width = wide(shown, japanese);
    write(shown, x, y, colour);
    x += width;
  }
}

function drawPosterDays({ context, unit, font, write, place, phone, ink, soft, accent, deep, colours }) {
  const { member } = poster;
  const { since, days, next } = member.together;
  const { left, right } = place;
  let y = place.top + (phone ? 54 : 120) * unit;
  let name = phone ? 76 : 52;
  do font(name, 600, true); while (context.measureText(member.name).width > right - left && (name -= 2) > 20);
  write(member.name, left, y);
  y += (phone ? 76 : 58) * unit;
  font(phone ? 34 : 22);
  write("一起走过的第", left + 2 * unit, y, soft);
  y += (phone ? 206 : 172) * unit;
  font(phone ? 210 : 176, 250);
  const count = number(days);
  write(count, left - 6 * unit, y, deep ? ink : accent);
  const wide = context.measureText(count).width;
  font(phone ? 44 : 30);
  write("天", left + wide + 14 * unit, y, soft);
  y += (phone ? 60 : 48) * unit;
  const high = (phone ? 7 : 4) * unit;
  context.fillStyle = deep ? "rgb(255 255 255 / .22)" : colours["tint-line"];
  roundRect(context, left, y, right - left, high, high / 2);
  context.fill();
  context.fillStyle = accent;
  roundRect(context, left, y, Math.max(high, (right - left) * next.share), high, high / 2);
  context.fill();
  y += (phone ? 62 : 44) * unit;
  font(phone ? 30 : 19);
  write(since.replaceAll("-", "."), left, y, soft);
  write(next.in_days ? `${next.words}  ${next.day.replaceAll("-", ".")}` : `今天是${next.words}`, right, y, soft, "right");
}

/* ---------- moving the photo ---------- */

function connectStage() {
  const canvas = $("posterCanvas");
  let from = null;
  let drawing = false;
  const redraw = () => {
    if (drawing) return;
    drawing = true;
    requestAnimationFrame(() => { drawing = false; void drawPoster(); });
  };
  const move = (x, y) => {
    const { room } = poster;
    if (!room) return;
    const scale = poster.sheet.width / canvas.clientWidth;
    if (room.x > 0) poster.x = Math.min(1, Math.max(0, poster.x - (x * scale) / room.x));
    if (room.y > 0) poster.y = Math.min(1, Math.max(0, poster.y - (y * scale) / room.y));
    redraw();
  };
  canvas.addEventListener("pointerdown", (event) => { from = event; canvas.setPointerCapture(event.pointerId); });
  canvas.addEventListener("pointermove", (event) => {
    if (!from || !poster.image) return;
    move(event.clientX - from.clientX, event.clientY - from.clientY);
    from = event;
  });
  for (const name of ["pointerup", "pointercancel"]) canvas.addEventListener(name, () => { from = null; });
  const enlarge = (factor) => {
    poster.zoom = Math.min(POSTER.zoom, Math.max(1, poster.zoom * factor));
    redraw();
  };
  canvas.addEventListener("wheel", (event) => { event.preventDefault(); if (poster.image) enlarge(event.deltaY < 0 ? 1.08 : 1 / 1.08); }, { passive: false });
  canvas.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: [-12, 0], ArrowRight: [12, 0], ArrowUp: [0, -12], ArrowDown: [0, 12] }[event.key];
    if (step) move(...step);
    else if (event.key === "+" || event.key === "=") enlarge(1.08);
    else if (event.key === "-") enlarge(1 / 1.08);
    else return;
    event.preventDefault();
  });
}

/* ---------- keeping it ---------- */

const posterBlob = () => new Promise((resolve, reject) => {
  poster.sheet.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("图片没有生成成功"))), "image/jpeg", POSTER.quality);
});

async function savePoster() {
  if (!poster.image) return;
  const what = { month: poster.month, days: poster.member?.together ? `第${poster.member.together.days}天` : "", plain: "" }[poster.kind];
  const url = URL.createObjectURL(await posterBlob());
  saveFile(url, `${[poster.name.replace(/\s/g, ""), what, poster.size === "phone" ? "手机壁纸" : "电脑壁纸"].filter(Boolean).join("_")}.jpg`);
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function usePoster() {
  if (!poster.image) return;
  const data = poster.sheet.toDataURL("image/jpeg", POSTER.quality);
  $("poster").close();
  await setWallpaper({ picture: data });
}

function connectPoster() {
  const choose = (id, name) => $(id).addEventListener("click", (event) => {
    if (!event.target.dataset[name]) return;
    Object.assign(poster, { [name]: event.target.dataset[name], ...(name === "tone" ? {} : { zoom: 1 }) });
    drawPosterChoices();
    void drawPoster();
  });
  choose("posterKind", "kind");
  choose("posterSize", "size");
  choose("posterTone", "tone");
  for (const [id, step] of [["posterPrevious", -1], ["posterFollowing", 1]]) {
    $(id).addEventListener("click", () => { poster.month = monthBeside(poster.month, step); drawPosterChoices(); void drawPoster(); });
  }
  $("posterClose").addEventListener("click", () => $("poster").close());
  $("poster").addEventListener("close", () => { poster.asked += 1; poster.image = null; });
  $("posterSave").addEventListener("click", () => void savePoster().catch((error) => toast(error.message, "error")));
  $("posterUse").addEventListener("click", () => void usePoster());
  window.addEventListener("resize", () => { if ($("poster").open) void drawPoster(); });
  connectStage();
}
