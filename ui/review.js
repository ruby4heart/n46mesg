/* The year with one member as a few pages, like a small story.  Every page is a
   picture, so that each can be kept just as it is seen.  Uses the helpers of
   app.js and memories.js. */

const SHEET = { width: 1080, height: 1440, margin: 84 };
const STORY_SECONDS = 7;
const story = { open: false, pages: [], index: 0, member: null, year: "", paused: false, timer: 0, asked: 0 };

/* ---------- paper to draw on ---------- */

/* Always in the bright colours of the group, whether the program is light or dark. */
function sheetColours() {
  const root = document.documentElement;
  const { look } = root.dataset;
  root.dataset.look = "light";
  const style = getComputedStyle(document.body);
  const names = ["--font-ja", "--font-ui", "--shell-top", "--shell", "--shell-low", "--slope-far", "--slope-near", "--accent", "--tint", "--tint-line", "--paper", "--ink", "--muted", "--glow"];
  const colours = Object.fromEntries(names.map((name) => [name.slice(2), style.getPropertyValue(name).trim()]));
  root.dataset.look = look;
  return colours;
}

/* With a height of its own, or as a light page below a coloured top. */
async function newSheet(light = false, height = SHEET.height, banner = 0) {
  await Promise.all(["400", "600", "700"].flatMap((weight) =>
    ["Bundled Noto Sans SC", "Nogizaka Message Noto Sans JP"].map((family) => document.fonts.load(`${weight} 40px "${family}"`))));
  const { width } = SHEET;
  const canvas = h("canvas", { width, height });
  const context = canvas.getContext("2d");
  const colours = sheetColours();
  const deep = banner || height;
  const slope = (name, alpha, points) => {
    context.fillStyle = colours[name];
    context.globalAlpha = alpha;
    context.beginPath();
    points.forEach(([x, y]) => context.lineTo(x * width, y * deep));
    context.fill();
    context.globalAlpha = 1;
  };
  if (light) {
    context.fillStyle = colours.paper;
    context.fillRect(0, 0, width, height);
  }
  if (light && !banner) {
    slope("tint", 0.8, [[0, 0.93], [0.36, 0.93], [0.6, 0.84], [0.8, 0.84], [1, 0.74], [1, 1], [0, 1]]);
  } else {
    const sky = context.createLinearGradient(0, 0, width * 0.4, deep);
    sky.addColorStop(0, colours["shell-top"]);
    sky.addColorStop(0.5, colours.shell);
    sky.addColorStop(1, colours["shell-low"]);
    context.fillStyle = sky;
    context.fillRect(0, 0, width, deep);
    slope("slope-far", 0.32, [[0, 0.86], [0.3, 0.86], [0.52, 0.72], [0.72, 0.72], [1, 0.52], [1, 1], [0, 1]]);
    slope("slope-near", 0.26, [[0, 0.95], [0.36, 0.95], [0.6, 0.83], [0.8, 0.83], [1, 0.7], [1, 1], [0, 1]]);
  }
  context.fillStyle = light ? colours.ink : "#fff";
  const font = (size, weight = 400, japanese = false) => {
    context.font = `${weight} ${size}px ${colours[japanese ? "font-ja" : "font-ui"]}`;
  };
  const write = (text, x, y, alpha = 1, align = "left") => {
    context.globalAlpha = alpha;
    context.textAlign = align;
    context.fillText(text, x, y);
    context.globalAlpha = 1;
  };
  /* Smaller until it has room; the font stays set. */
  const fit = (text, room, size, weight, japanese) => {
    do font(size, weight, japanese); while (context.measureText(text).width > room && (size -= 2) > 28);
  };
  /* Lines of a longer text; no line begins with a comma or a full stop. */
  const lines = (text, room, most, language = "ja") => {
    const words = [];
    for (const { segment } of new Intl.Segmenter(language, { granularity: "word" }).segment(text)) {
      if (words.length && /^[、。，．！？!?」』）)〜～ー…]+$/.test(segment) && words.at(-1) !== "\n") words[words.length - 1] += segment;
      else words.push(...(context.measureText(segment).width > room ? segment : [segment]));
    }
    const found = [""];
    for (const word of words) {
      if (word.includes("\n")) { if (found.at(-1)) found.push(""); continue; }
      if (context.measureText(found.at(-1) + word).width > room && found.at(-1)) found.push(word.trimStart());
      else found[found.length - 1] += word;
    }
    const filled = found.filter(Boolean);
    return filled.length > most ? [...filled.slice(0, most - 1), `${filled[most - 1].slice(0, -1)}…`] : filled;
  };
  const picture = (image, x, y, wide, high) => {
    const scale = Math.max(wide / image.naturalWidth, high / image.naturalHeight);
    context.save();
    context.clip();
    /* A little above the middle: that is where faces are. */
    context.drawImage(image, x + (wide - image.naturalWidth * scale) / 2, y + (high - image.naturalHeight * scale) * 0.35, image.naturalWidth * scale, image.naturalHeight * scale);
    context.restore();
  };
  const face = async (member, x, y, size) => {
    const image = await loadImage(member.avatar_url).catch(() => loadImage(monogram(member.name)));
    context.beginPath();
    context.arc(x + size / 2, y + size / 2, size / 2, 0, Math.PI * 2);
    picture(image, x, y, size, size);
  };
  return { ...SHEET, height, canvas, context, colours, light, font, write, fit, lines, picture, face };
}

function signSheet({ context, colours, font, write, light, width, height, margin }) {
  context.fillStyle = light ? colours.muted : "#fff";
  font(24, 600);
  write("sakamichimsg", width - margin, height - 54, light ? 0.8 : 0.65, "right");
}

const sheetBlob = (canvas) => new Promise((resolve, reject) => {
  canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("图片没有生成成功"))), "image/png");
});

/* ---------- the pages ---------- */

const plainDay = (day) => { const [, month, date] = day.split("-").map(Number); return `${month}月${date}日`; };

async function storyCover({ year, photos, days }, member) {
  const pictures = (await Promise.all(photos.filter((message) => message.cached || message.thumbnail_url)
    .map((message) => loadImage(previewOf(message)).catch(() => null)))).filter(Boolean);
  const sheet = await newSheet();
  const { context, font, write, fit, picture, face, width, margin } = sheet;
  const shown = pictures.length >= 3 ? [pictures[0], pictures[Math.floor(pictures.length / 2)], pictures.at(-1)] : pictures.slice(0, 1);
  const high = 830;
  const lean = 150;
  const wide = (width + lean + 10) / Math.max(shown.length, 1);
  shown.forEach((image, index) => {
    const left = index * wide - lean;
    context.beginPath();
    [[left + lean, 0], [left + lean + wide - 10, 0], [left + wide - 10, high], [left, high]].forEach(([x, y]) => context.lineTo(x, y));
    context.closePath();
    picture(image, left, 0, wide + lean, high);
  });
  if (!shown.length) await face(member, (width - 420) / 2, 210, 420);
  context.fillStyle = "#fff";
  font(210, 700);
  write(year, margin - 8, high + 230);
  fit(`和 ${member.name}`, width - margin * 2, 64, 600, true);
  write(`和 ${member.name}`, margin, high + 338);
  font(34);
  write(`一起走过的 ${number(Object.keys(days).length)} 天`, margin, high + 402, 0.85);
  return sheet;
}

async function storyNumbers(data, member) {
  const sheet = await newSheet(true);
  const { context, colours, font, write, fit, width, margin } = sheet;
  font(36, 600);
  write(`这一年，${member.name}发来了`, margin, 190);
  context.fillStyle = colours.accent;
  const total = number(data.total);
  fit(total, 640, 240, 700);
  write(total, margin - 8, 440);
  const after = context.measureText(total).width;
  font(44, 600);
  write("条消息", margin + after + 16, 440);
  const active = Object.keys(data.days).length;
  const rows = [
    ["照片", number(data.kinds.photo), "张"], ["语音", number(data.kinds.audio), "条"], ["视频", number(data.kinds.video), "个"],
    ["写下的字", number(data.letters), "个"], ["我收藏的", number(data.favorites), "条"], ["见面会", number(data.meets || 0), "次"]
  ].filter(([, value]) => value !== "0");
  rows.forEach(([label, value, unit], index) => {
    const y = 610 + index * 118;
    context.fillStyle = colours["tint-line"];
    context.fillRect(margin, y - 76, width - margin * 2, 2);
    context.fillStyle = colours.ink;
    font(36);
    write(label, margin, y);
    font(26);
    write(unit, width - margin, y, 0.6, "right");
    font(56, 700);
    write(value, width - margin - 44, y + 2, 1, "right");
  });
  context.fillStyle = colours.muted;
  font(30);
  write(`有消息的日子里，平均每天 ${(data.total / active).toFixed(1)} 条`, margin, 610 + rows.length * 118 + 10);
  return sheet;
}

async function storyDays(data) {
  const sheet = await newSheet();
  const { context, font, write, width, margin } = sheet;
  const active = Object.keys(data.days).length;
  font(36, 600);
  write("有消息的日子", margin, 150, 0.9);
  font(110, 700);
  write(String(active), margin - 4, 268);
  const after = context.measureText(String(active)).width;
  font(38, 600);
  write("天", margin + after + 10, 268, 0.9);
  font(28);
  write(`最长连续 ${data.streak.days} 天`, width - margin, 222, 0.85, "right");
  write(`最热闹的是 ${plainDay(data.busiest.day)}，${data.busiest.count} 条`, width - margin, 266, 0.85, "right");
  const limits = heatLimits(data.days);
  const step = 32;
  const apart = (width - margin * 2 - step * 7 + 4) / 2;
  for (const { day, month, date } of yearDays(Number(data.year))) {
    const left = margin + (month % 3) * apart;
    const top = 372 + Math.floor(month / 3) * 252;
    const offset = (new Date(Date.UTC(Number(data.year), month, 1)).getUTCDay() + 6) % 7;
    if (date === 1) {
      font(24, 600);
      write(`${month + 1}月`, left, top - 14, 0.8);
    }
    const place = date - 1 + offset;
    context.globalAlpha = [0.12, 0.36, 0.56, 0.78, 1][heatLevel(data.days[day], limits)];
    context.beginPath();
    context.roundRect(left + (place % 7) * step, top + Math.floor(place / 7) * step, step - 4, step - 4, 6);
    context.fill();
  }
  context.globalAlpha = 1;
  return sheet;
}

async function storyHours(data) {
  const sheet = await newSheet(true);
  const { context, colours, font, write, width, margin } = sheet;
  const peak = peakHour(data.hours);
  font(36, 600);
  write("最常在这个时候想起大家", margin, 190);
  const middle = { x: width / 2, y: 690 };
  const most = Math.max(...data.hours);
  data.hours.forEach((count, hour) => {
    const angle = ((hour + 0.5) / 24) * Math.PI * 2 - Math.PI / 2;
    context.save();
    context.translate(middle.x, middle.y);
    context.rotate(angle);
    context.fillStyle = hour === peak ? colours.accent : colours["tint-line"];
    context.beginPath();
    context.roundRect(190, -19, 14 + (count / most) * 176, 38, 12);
    context.fill();
    context.restore();
  });
  context.fillStyle = colours.muted;
  font(26, 600);
  for (const hour of [0, 6, 12, 18]) {
    const angle = (hour / 24) * Math.PI * 2 - Math.PI / 2;
    write(String(hour), middle.x + Math.cos(angle) * 158, middle.y + Math.sin(angle) * 158 + 9, 1, "center");
  }
  context.fillStyle = colours.accent;
  font(104, 700);
  write(String(peak), middle.x, middle.y + 26, 1, "center");
  font(28, 600);
  write("点", middle.x, middle.y + 68, 1, "center");
  const late = data.latest_at_night;
  if (late) {
    const when = tokyo(late.published_at);
    const hour = Number(when.time.slice(0, 2));
    context.fillStyle = colours.ink;
    font(30);
    write("这一年最晚的一条", margin, 1210, 0.7);
    font(46, 700);
    write(`${when.label}　${hour < 5 ? "凌晨 " : ""}${when.time}`, margin, 1274);
    font(24);
    write("都是日本时间", margin, 1318, 0.6);
  }
  return sheet;
}

/* A message is always there as a whole: smaller letters first, then more pages. */
const WORD_SIZES = [58, 50, 44, 38, 34];
const WORDS_ROOM = 1030;
const WORDS_TOP = 300;

/* One text as rows of a size; an empty line in it stays as a little room. */
function wordRows({ font, lines, width, margin }, text, size, japanese) {
  font(size, japanese ? 600 : 400, japanese);
  const high = size * (japanese ? 1.6 : 1.65);
  return text.split(/\n\s*\n/).flatMap((part, index) =>
    lines(part, width - margin * 2, Infinity, japanese ? "ja" : "zh").map((line, row) => ({ line, size, japanese, high, above: index && !row ? high * 0.5 : 0 })));
}

const rowsHeight = (rows) => rows.reduce((sum, { high, above }) => sum + high + above, 0);

function wordPages(sheet, original, translation) {
  for (const size of WORD_SIZES) {
    const rows = wordRows(sheet, original, size, true);
    const meant = translation ? wordRows(sheet, translation, Math.max(27, Math.round(size * 0.72)), false) : [];
    if (meant.length) meant[0].above = 34;
    if (rowsHeight([...rows, ...meant]) <= WORDS_ROOM && (size < WORD_SIZES[0] || original.length < 60)) return [[...rows, ...meant]];
  }
  /* The words as they were written first, then what they mean. */
  return [[original, true], [translation, false]].filter(([text]) => text).flatMap(([text, japanese]) => {
    const sizes = japanese ? [44, 40, 36] : [40, 36, 32];
    const rows = sizes.map((size) => wordRows(sheet, text, size, japanese)).find((found) => rowsHeight(found) <= WORDS_ROOM)
      || wordRows(sheet, text, sizes[1], japanese);
    const share = rowsHeight(rows) / Math.ceil(rowsHeight(rows) / WORDS_ROOM);
    const pages = [[]];
    for (const row of rows) {
      const full = rowsHeight([...pages.at(-1), row]);
      if (pages.at(-1).length && (full > WORDS_ROOM || full > share + row.high)) pages.push([]);
      pages.at(-1).push(pages.at(-1).length ? row : { ...row, above: 0 });
    }
    return pages;
  });
}

async function storyWords(title, message, light) {
  const original = personalText(message.text).trim();
  const translation = app.textMode === "original" ? "" : personalText(message.translation_zh).trim();
  const pages = wordPages(await newSheet(light), original, translation);
  return pages.map((rows, index) => {
    const draw = () => drawWords(`${title}${pages.length > 1 ? `　${index + 1} / ${pages.length}` : ""}`, message, light, rows);
    const letters = (japanese) => rows.reduce((sum, row) => sum + (row.japanese === japanese ? row.line.length : 0), 0);
    draw.seconds = Math.max(STORY_SECONDS, Math.round(3 + Math.max(letters(true), letters(false)) / 9));
    return draw;
  });
}

async function drawWords(title, message, light, rows) {
  const sheet = await newSheet(light);
  const { context, colours, font, write, width, margin } = sheet;
  const when = tokyo(message.published_at);
  font(36, 600);
  write(title, margin, 150);
  font(28);
  write(`${when.label} ${when.time}`, width - margin, 148, 0.7, "right");
  /* In the middle of the page, a little higher. */
  let y = Math.max(WORDS_TOP, 700 - rowsHeight(rows) / 2);
  context.fillStyle = light ? colours.accent : colours.glow;
  font(280, 700, true);
  write("“", margin - 16, y + 90, light ? 0.16 : 0.3);
  context.fillStyle = light ? colours.ink : "#fff";
  for (const { line, size, japanese, high, above } of rows) {
    font(size, japanese ? 600 : 400, japanese);
    y += above + high;
    write(line, margin, y, japanese || !rows[0].japanese ? 1 : 0.78);
  }
  return sheet;
}

async function storyMoods(data) {
  const sheet = await newSheet(true);
  const { context, colours, font, write, width, margin } = sheet;
  const [first, ...rest] = data.emoji;
  font(36, 600);
  write("这一年最常用的表情", margin, 190);
  font(330);
  write(first.text, width / 2, 620, 1, "center");
  context.fillStyle = colours.accent;
  font(64, 700);
  write(`${number(first.count)} 次`, width / 2, 740, 1, "center");
  rest.slice(0, 6).forEach(({ text, count }, index) => {
    const x = margin + ((width - margin * 2) / 3) * (index % 3 + 0.5);
    const y = 930 + Math.floor(index / 3) * 210;
    context.fillStyle = colours.ink;
    font(92);
    write(text, x, y, 1, "center");
    font(28);
    write(`${number(count)} 次`, x, y + 56, 0.65, "center");
  });
  return sheet;
}

const storyPhotos = (messages, columns) => async () => {
  const sheet = await newSheet();
  const { context, font, write, picture, width, margin } = sheet;
  font(36, 600);
  write("这一年的样子", margin, 160);
  const size = (width - margin * 2 + 14) / columns;
  const high = columns === 3 ? size * 1.12 : size * 1.2;
  await Promise.all(messages.map(async (message, index) => {
    const image = await loadImage(previewOf(message)).catch(() => null);
    if (!image) return;
    const x = margin + (index % columns) * size;
    const y = 230 + Math.floor(index / columns) * high;
    context.beginPath();
    context.roundRect(x, y, size - 14, high - 14, 18);
    picture(image, x, y, size - 14, high - 14);
    const [, month, date] = tokyo(message.published_at).day.split("-").map(Number);
    context.save();
    context.shadowColor = "rgb(0 0 0 / .6)";
    context.shadowBlur = 10;
    context.fillStyle = "#fff";
    font(24, 600);
    write(`${month}/${date}`, x + 18, y + high - 34);
    context.restore();
  }));
  return sheet;
};

async function storyPages(data) {
  const { first_message: first, longest_message: longest, photos } = data;
  const said = (message) => message && message.text.trim().length > 3;
  const seen = photos.filter(previewOf);
  return [
    (member) => storyCover(data, member),
    (member) => storyNumbers(data, member),
    () => storyDays(data),
    () => storyHours(data),
    ...(said(first) ? await storyWords("这一年的第一条", first, false) : []),
    ...(data.emoji.length > 2 ? [() => storyMoods(data)] : []),
    ...(seen.length >= 4 ? [storyPhotos(seen.length >= 9 ? seen : seen.slice(0, 4), seen.length >= 9 ? 3 : 2)] : []),
    ...(said(longest) && longest.id !== first?.id ? await storyWords("最长的一条", longest, true) : []),
    (member) => footprintSheet(data, member, data.year)
  ];
}

/* ---------- turning the pages ---------- */

/* In January the year that has just ended is the one to look back on. */
function yearToReview() {
  const [year, month] = today().split("-").map(Number);
  return String(month === 1 ? year - 1 : year);
}

async function openStory(member, year = yearToReview()) {
  const asked = ++story.asked;
  try {
    const data = await localApi(`/api/library/review?${new URLSearchParams({ service: member.service_id, group: member.group_id, year })}`);
    await meetsLoaded();
    data.meets = meetsWith(member.name, year).length;
    if (asked !== story.asked) return;
    if (!data.total) {
      toast(`${year} 年没有收着${member.name}的消息`);
      return;
    }
    stopMedia();
    const draw = await storyPages(data);
    if (asked !== story.asked) return;
    Object.assign(story, { open: true, member, year, index: 0, paused: calm(), pages: draw.map((page) => ({ draw: page, sheet: null })), focus: document.activeElement });
    $("storyBars").replaceChildren(...draw.map((_, index) =>
      h("button", { type: "button", "aria-label": `第 ${index + 1} 页`, onclick: () => showStoryPage(index) }, h("i"))));
    $("storyStage").replaceChildren();
    $("story").hidden = false;
    $("story").focus();
    shadeButtons();
    await showStoryPage(0);
  } catch (error) {
    toast(error.message, "error");
  }
}

const storySheet = (page) => (page.sheet ||= page.draw(story.member).then((sheet) => {
  if (page !== story.pages.at(-1)) signSheet(sheet);
  return sheet.canvas;
}).catch((error) => {
  page.sheet = null; /* the next time it is tried again */
  throw error;
}));

async function showStoryPage(index) {
  const page = story.pages[index];
  if (!page) return;
  const back = index < story.index;
  story.index = index;
  window.clearTimeout(story.timer);
  const canvas = await storySheet(page).catch((error) => { toast(error.message, "error"); return null; });
  if (!canvas || story.pages[story.index] !== page || !story.open) return;
  canvas.className = back ? "from-left" : "from-right";
  $("storyStage").replaceChildren(canvas);
  drawStoryBars();
  if (story.pages[index + 1]) void storySheet(story.pages[index + 1]).catch(() => {});
  timeStory();
}

/* Long words stay for as long as it takes to read them. */
const storySeconds = () => story.pages[story.index].draw.seconds || STORY_SECONDS;

function drawStoryBars() {
  $("story").classList.toggle("paused", story.paused);
  $("storyPause").replaceChildren(icon(story.paused ? "play" : "pause"));
  $("storyPause").setAttribute("aria-label", story.paused ? "继续" : "暂停");
  [...$("storyBars").children].forEach((bar, index) => {
    bar.className = index < story.index ? "done" : index === story.index ? "now" : "";
    if (index === story.index) bar.replaceChildren(h("i", { style: `animation-duration:${storySeconds()}s` }));
  });
  $("storyPrev").hidden = !story.index;
  $("storyNext").hidden = story.index === story.pages.length - 1;
}

function timeStory() {
  window.clearTimeout(story.timer);
  if (!story.paused && story.pages[story.index + 1]) {
    story.timer = window.setTimeout(() => void showStoryPage(story.index + 1), storySeconds() * 1000);
  }
}

function pauseStory() {
  story.paused = !story.paused;
  drawStoryBars();
  timeStory();
}

async function saveStoryPage() {
  const url = URL.createObjectURL(await sheetBlob(await storySheet(story.pages[story.index])));
  saveFile(url, `${story.member.name.replace(/\s/g, "")}_${story.year}_${story.index + 1}.png`);
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function closeStory() {
  window.clearTimeout(story.timer);
  Object.assign(story, { open: false, pages: [] });
  $("story").hidden = true;
  $("storyStage").replaceChildren();
  story.focus?.focus?.();
  shadeButtons();
}

function storyKey(event) {
  if (event.key === "Escape") closeStory();
  else if (event.key === "ArrowLeft") void showStoryPage(story.index - 1);
  else if (event.key === "ArrowRight") void showStoryPage(story.index + 1);
  else if (event.key === " " && !event.target.closest?.("button")) pauseStory();
  else return;
  event.preventDefault();
}

/* Only around the turn of the year: the home page offers the past one. */
function reviewBlock(members) {
  const [, month, date] = today().split("-").map(Number);
  const wanted = members.filter((member) => member.count >= 20).slice(0, 6);
  if (!(month === 1 || month === 12 && date >= 10) || !wanted.length) return null;
  return h("section", { class: "year-card" }, slopeArt(),
    h("div", {}, h("h2", {}, `${yearToReview()} 年度回顾`), h("p", {}, "点一位成员，看看这一年")),
    h("div", { class: "year-faces" }, wanted.map((member) => h("button", {
      type: "button", "data-hint": member.name, "aria-label": member.name, onclick: () => void openStory(member)
    }, avatar(member.avatar_url, member.name)))));
}

function connectStory() {
  $("storyPrev").addEventListener("click", () => void showStoryPage(story.index - 1));
  $("storyNext").addEventListener("click", () => void showStoryPage(story.index + 1));
  $("storyPause").addEventListener("click", pauseStory);
  $("storySave").addEventListener("click", () => void saveStoryPage().catch((error) => toast(error.message, "error")));
  $("storyClose").addEventListener("click", closeStory);
}
