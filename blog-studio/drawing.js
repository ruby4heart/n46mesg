/* Draws a post as one or several pictures.  Nothing is left out: what does not fit into a
   picture goes on in the next one.  Uses looks.js and portrait.js. */

const LONGEST_PICTURE = 15000; /* some programs do not show longer ones */
const SHAPES = {
  official: { long: [1440, 0], portrait: [1440, 1800], square: [1080, 1080] },
  plain: { long: [1080, 0], portrait: [1080, 1350], square: [1080, 1080] }
};
const HIGHEST_PHOTO = { long: 1200, portrait: 1000, square: 640 };
const NEXT_HEAD = 122; /* above the text from the second picture on */
const FOOT = 132;

/* What is drawn on which picture.  Gives back { count, draw(number) }. */
function layOutPost(post, { theme, shape, typography, photos, portrait }) {
  const official = theme.layout === "official";
  const [width, fixed] = SHAPES[official ? "official" : "plain"][shape];
  const square = shape === "square";
  const paddingX = official ? (square ? 86 : 150) : 92;
  const side = official && !square ? 406 : 0; /* the card of the member and the space beside it */
  const textWidth = width - paddingX * 2 - side;
  const measure = document.createElement("canvas").getContext("2d");
  const head = official ? measureOfficialHead(measure, post, square, textWidth, portrait) : measurePlainHead(measure, post, textWidth);
  const groups = groupsOf(measure, post, photos, textWidth, HIGHEST_PHOTO[shape], typography);
  const room = (number) => (fixed || LONGEST_PICTURE) - (number ? NEXT_HEAD : head.height) - FOOT;
  const pages = fixed ? fillPages(groups, room, Infinity, true) : fillEvenly(groups, room);
  const count = pages.length;

  const draw = (number) => {
    const page = pages[number];
    const top = number ? NEXT_HEAD : head.height;
    const used = page.reduce((most, { y, group }) => Math.max(most, y + group.height), 0);
    const height = fixed || Math.max(Math.ceil(top + used + FOOT), number ? 500 : official ? 1200 : 1000);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d", { willReadFrequently: true }); /* a long one does not fit on a graphics card */
    const place = { ctx, post, theme, width, height, paddingX, textWidth, head, portrait, square };
    if (official) drawOfficialPage(place, number);
    else drawPlainPage(place, number);
    for (const { y, group } of page) drawGroup(ctx, group, paddingX, top + y, textWidth, theme, typography);
    if (count > 1) {
      ctx.fillStyle = theme.muted;
      ctx.font = font(20, 700);
      ctx.textAlign = "center";
      ctx.fillText(`${number + 1} / ${count}`, width / 2, height - 54);
      ctx.textAlign = "left";
    }
    return canvas;
  };
  return { count, draw };
}

/* ---------- what belongs together ---------- */

/* A line with its translation, or a photo, with the space above it. */
function groupsOf(ctx, post, photos, width, highest, type) {
  const size = type.canvasFontSize;
  const small = Math.round(size * 0.8);
  const text = (value, { minor = false } = {}) => {
    const fontSize = minor ? small : size;
    ctx.font = font(fontSize, 500);
    return wrapLines(ctx, value, width).map((line) => ({
      text: line, size: fontSize, minor, height: minor ? Math.round(small * 1.62) : type.canvasLineHeight
    }));
  };
  const groups = [];
  let gap = 0;
  let before = "";
  for (const row of post.lines) {
    gap = Math.max(gap, row.gap);
    const wide = gap > 1 ? 1.45 : gap ? 1 : 0;
    if (row.photo) {
      const element = photos.get(row.photo);
      if (!element) continue;
      const drawn = photoSize(element, width, highest);
      groups.push({ photo: element, ...drawn, gap: before ? Math.max(before === "photo" ? 24 : 40, Math.round(type.canvasParagraphGap * wide)) : 0 });
      before = "photo";
    } else {
      const both = Boolean(row.ja && row.zh);
      const lines = both ? [...text(row.ja, { minor: true }), ...text(row.zh)] : text(row.ja || row.zh);
      if (!lines.length) continue;
      const between = (post.both ? Math.round(size * 0.55) : 0) + Math.round(type.canvasParagraphGap * wide);
      groups.push({ lines, both, height: heightOf(lines), gap: before === "photo" ? Math.max(40, between) : before ? between : 0 });
      before = "text";
    }
    gap = 0;
  }
  return groups;
}

const heightOf = (lines) => lines.reduce((sum, line) => sum + line.height, 0);

/* As wide as the text; a high one gets narrower, and a very small one is not blown up. */
function photoSize(element, width, highest) {
  const [across, down] = [element.naturalWidth || width, element.naturalHeight || width];
  const scale = Math.min(width / across, highest / down, 2.2);
  return { width: Math.round(across * scale), height: Math.round(down * scale) };
}

/* ---------- which picture it comes on ---------- */

function fillPages(groups, room, limit = Infinity, shrink = false) {
  const pages = [];
  let page = [];
  let used = 0;
  const waiting = [...groups];
  const turn = () => {
    pages.push(page);
    page = [];
    used = 0;
  };
  while (waiting.length) {
    const group = waiting.shift();
    const most = Math.min(room(pages.length), limit);
    const y = page.length ? used + group.gap : 0;
    const left = most - y;
    if (group.height <= left) {
      page.push({ y, group });
      used = y + group.height;
      continue;
    }
    if (group.photo && ((shrink && left >= group.height * 0.6) || group.height > room(1))) {
      /* A little smaller instead of an empty space above it. */
      const scale = Math.min(left, group.height) / group.height;
      if (scale > 0.3) {
        const smaller = { ...group, width: Math.round(group.width * scale), height: Math.floor(group.height * scale) };
        page.push({ y, group: smaller });
        used = y + smaller.height;
        continue;
      }
    }
    const parts = group.lines && splitLines(group, left, most, !page.length && !pages.length);
    if (parts) {
      page.push({ y, group: parts[0] });
      waiting.unshift(parts[1]);
    } else {
      waiting.unshift(group);
      if (!page.length && pages.length) { /* does not fit anywhere */
        page.push({ y: 0, group: waiting.shift() });
      }
    }
    turn();
  }
  if (page.length || !pages.length) turn();
  return pages;
}

/* A long paragraph goes on in the next picture; a line and its translation stay together if they can. */
function splitLines(group, left, most, must) {
  if (group.both && group.height < most * 0.5) return null;
  let count = 0;
  for (let height = 0; count < group.lines.length && height + group.lines[count].height <= left; count += 1) height += group.lines[count].height;
  if (group.lines.length - count === 1) count -= 1; /* nor is one line left alone */
  if (count < (must ? 1 : 2)) return null;
  const part = (lines, gap) => ({ ...group, lines, height: heightOf(lines), gap });
  return [part(group.lines.slice(0, count), group.gap), part(group.lines.slice(count), 0)];
}

/* As few long pictures as possible, all about as long as each other. */
function fillEvenly(groups, room) {
  const fewest = fillPages(groups, room);
  if (fewest.length < 2) return fewest;
  const total = fewest.flat().reduce((sum, { group }) => sum + group.height + group.gap, 0);
  for (let limit = Math.ceil(total / fewest.length); limit < LONGEST_PICTURE; limit += 250) {
    const pages = fillPages(groups, room, limit);
    if (pages.length === fewest.length) return pages;
  }
  return fewest;
}

/* ---------- drawing ---------- */

function drawGroup(ctx, group, x, y, width, theme, type) {
  if (group.photo) {
    ctx.save();
    ctx.imageSmoothingQuality = "high";
    const left = x + Math.round((width - group.width) / 2);
    roundRect(ctx, left, y, group.width, group.height, 10);
    ctx.clip();
    ctx.drawImage(group.photo, left, y, group.width, group.height);
    ctx.restore();
    return;
  }
  const ink = theme.layout === "official" ? "#202638" : theme.ink;
  for (const line of group.lines) {
    const baseline = Math.round(y + line.height / 2 + line.size * 0.36);
    ctx.fillStyle = line.minor ? theme.muted : ink;
    ctx.font = font(line.size, 500);
    ctx.fillText(line.text, x, baseline);
    if (type.rubyEnabled && !line.minor && !group.both) drawReading(ctx, line, x, baseline, ink, type);
    y += line.height;
  }
}

/* In small letters above a word. */
function drawReading(ctx, line, x, baseline, ink, type) {
  ctx.save();
  ctx.fillStyle = ink;
  for (const { word, ruby, index } of rubyMatches(line.text)) {
    ctx.font = font(line.size, 500);
    const start = x + ctx.measureText(line.text.slice(0, index)).width;
    const across = ctx.measureText(word).width;
    ctx.font = font(type.canvasRubySize, 800);
    ctx.globalAlpha = type.rubyOpacity;
    ctx.fillText(ruby, start + (across - ctx.measureText(ruby).width) / 2, baseline - type.canvasRubyOffset);
  }
  ctx.restore();
}

/* A title over as many lines as it needs, and the original one below its translation. */
function titlesOf(ctx, post, width, size, serif) {
  ctx.font = font(size, serif ? 500 : 900, serif);
  const lines = titleLinesOf(ctx, post.title, width);
  ctx.font = font(Math.round(size * 0.56), 500);
  return { lines, below: post.titleBelow ? titleLinesOf(ctx, post.titleBelow, width) : [] };
}

function drawTitles(ctx, titles, x, y, size, line, color, muted, serif) {
  ctx.fillStyle = color;
  ctx.font = font(size, serif ? 500 : 900, serif);
  for (const text of titles.lines) {
    ctx.fillText(text, x, y);
    y += line;
  }
  if (!titles.below.length) return y;
  const small = Math.round(size * 0.56);
  ctx.fillStyle = muted;
  ctx.font = font(small, 500);
  y -= Math.round(line - small * 1.9);
  for (const text of titles.below) {
    ctx.fillText(text, x, y);
    y += Math.round(small * 1.5);
  }
  return y + Math.round(line - small * 1.5);
}

const titlesHeight = (titles, size, line) => titles.lines.length * line
  + (titles.below.length ? Math.round(size * 0.56 * 1.9) + (titles.below.length - 1) * Math.round(Math.round(size * 0.56) * 1.5) : 0);

function measureOfficialHead(ctx, post, square, textWidth, portrait) {
  const above = square ? 210 : 285;
  const titles = titlesOf(ctx, post, Math.max(360, textWidth - (square ? (portrait.element ? 190 : 120) : 100)), 42, true);
  const band = Math.max(square ? 210 : 245, 78 + titlesHeight(titles, 42, 54) + 58);
  return { above, band, titles, height: above + band + 40 };
}

function drawOfficialPage({ ctx, post, theme, width, height, paddingX, textWidth, head, portrait, square }, number) {
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  if (number) {
    drawReadableSupportColorBody(ctx, 0, 0, width, height, theme);
    drawNextHead(ctx, post, theme, width, paddingX);
  } else {
    drawSupportColorBackground(ctx, width, height, theme);
    drawOfficialHeader(ctx, post, theme, width, head.above);
    drawOfficialTitle({ ctx, post, theme, width, height, paddingX, textWidth, head, portrait, square });
  }
  ctx.fillStyle = theme.accent;
  ctx.fillRect(0, 0, width, 7);
  drawOfficialFooter(ctx, post, theme, width, height, paddingX);
}

function drawOfficialTitle({ ctx, post, theme, width, height, paddingX, textWidth, head, portrait, square }) {
  const top = head.above;
  const band = ctx.createLinearGradient(0, top, width, top + head.band);
  band.addColorStop(0, hexToRgba(theme.memberA || theme.accent, 0.018));
  band.addColorStop(0.5, "#f7f7f8");
  band.addColorStop(1, hexToRgba(theme.memberB || theme.accent2, 0.018));
  ctx.fillStyle = band;
  ctx.fillRect(0, top, width, head.band);
  drawReadableSupportColorBody(ctx, 0, top + head.band, width, height - top - head.band, theme);
  const y = drawTitles(ctx, head.titles, paddingX, top + 78, 42, 54, theme.accent, theme.muted, true);
  ctx.fillStyle = theme.muted;
  ctx.font = font(21, 700);
  ctx.fillText(formatDateTime(post.published), paddingX, y + 14);
  if (square && portrait.element) {
    const round = post.group === "hinatazaka";
    const across = round ? 156 : 132;
    drawPortrait(ctx, portrait.element, width - paddingX - across, top + 26, across, round ? 156 : 160, round ? 78 : 5);
  } else drawShareMark(ctx, paddingX + textWidth - 30, top + 108);
  if (square) return;
  const sideX = width - paddingX - 320;
  if (post.group === "hinatazaka") drawHinatazakaProfile(ctx, portrait, sideX, top + 58, 320);
  else drawOfficialProfileCard(ctx, post, theme, portrait, sideX, top + 58, 320, 355);
}

/* The button to share beside a title on the official site. */
function drawShareMark(ctx, x, y) {
  ctx.save();
  ctx.strokeStyle = "#d9dce4";
  ctx.lineWidth = 2;
  ctx.fillStyle = "rgba(255, 255, 255, 0.72)";
  ctx.beginPath();
  ctx.arc(x, y, 26, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = ctx.strokeStyle = "#4c5260";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(x + 8, y - 8);
  ctx.lineTo(x - 7, y);
  ctx.lineTo(x + 8, y + 8);
  ctx.stroke();
  for (const [dotX, dotY] of [[x - 10, y], [x + 11, y - 10], [x + 11, y + 10]]) {
    ctx.beginPath();
    ctx.arc(dotX, dotY, 4, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

/* From the second picture on: whose post it is. */
function drawNextHead(ctx, post, theme, width, paddingX) {
  ctx.fillStyle = theme.accent;
  ctx.font = font(24, 700);
  ctx.fillText(post.member, paddingX, 66);
  const start = paddingX + ctx.measureText(post.member).width + 22;
  ctx.fillStyle = theme.muted;
  ctx.font = font(21, 500);
  const [line = "", more] = wrapLines(ctx, post.title.replace(/\s+/g, " "), width - paddingX - start - 30);
  ctx.fillText(more ? `${line}…` : line, start, 65);
  ctx.fillStyle = "#e6e4ea";
  ctx.fillRect(paddingX, 90, width - paddingX * 2, 1.5);
}

function drawOfficialFooter(ctx, post, theme, width, height, paddingX) {
  ctx.save();
  ctx.fillStyle = theme.accent;
  ctx.font = "500 28px Georgia, 'Times New Roman', serif";
  ctx.fillText(`${post.group.toUpperCase()}46`, paddingX, height - 54);
  ctx.fillStyle = theme.muted;
  ctx.font = font(18, 700);
  ctx.textAlign = "right";
  ctx.fillText(shortLink(post.link), width - paddingX, height - 54, (width - paddingX * 2) / 2 - 70);
  ctx.restore();
}

const shortLink = (link) => link.replace(/^https?:\/\/(www\.)?|\?.*$/g, "");

function measurePlainHead(ctx, post, textWidth) {
  const titles = titlesOf(ctx, post, textWidth, 50, false);
  return { titles, height: 170 + titlesHeight(titles, 50, 64) + 38 };
}

function drawPlainPage({ ctx, post, theme, width, height, paddingX, head }, number) {
  ctx.fillStyle = theme.bg;
  ctx.fillRect(0, 0, width, height);
  drawTexture(ctx, width, height, theme);
  ctx.fillStyle = theme.accent;
  ctx.fillRect(0, 0, 18, height);
  ctx.fillStyle = theme.soft;
  ctx.fillRect(18, 0, 18, height);
  if (number) drawNextHead(ctx, post, theme, width, paddingX);
  else {
    ctx.fillStyle = theme.accent;
    ctx.font = font(24, 800);
    ctx.fillText(post.member.toUpperCase(), paddingX, 92);
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "right";
    ctx.fillText(formatDate(post.published), width - paddingX, 92);
    ctx.textAlign = "left";
    const y = drawTitles(ctx, head.titles, paddingX, 170, 50, 64, theme.ink, theme.muted, false);
    ctx.fillStyle = theme.muted;
    ctx.font = font(25, 700);
    ctx.fillText(post.feedTitle, paddingX, y + 4);
  }
  ctx.fillStyle = theme.muted;
  ctx.font = font(20, 700);
  ctx.textAlign = "right";
  ctx.fillText(shortLink(post.link), width - paddingX, height - 54, (width - paddingX * 2) / 2 - 70);
  ctx.textAlign = "left";
}

function drawOfficialHeader(ctx, post, theme, width, height) {
  ctx.save();
  ctx.translate(width / 2, 0);
  ctx.scale(Math.min(1, height / 250), Math.min(1, height / 250)); // the square one has less room
  const centerX = 0;
  ctx.fillStyle = theme.accent2;
  ctx.beginPath();
  ctx.moveTo(centerX + 10, 36);
  ctx.lineTo(centerX + 10, 88);
  ctx.lineTo(centerX - 28, 88);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = "#ffffff";
  ctx.font = font(13, 800);
  ctx.fillText("46", centerX - 8, 78);

  ctx.textAlign = "center";
  ctx.fillStyle = theme.accent;
  ctx.font = "500 72px Georgia, 'Times New Roman', serif";
  ctx.fillText("BLOG", centerX, 166);
  ctx.fillStyle = theme.muted;
  ctx.globalAlpha = 0.66;
  ctx.font = font(16, 800);
  ctx.fillText(post.roman, centerX, 205);
  ctx.globalAlpha = 1;
  ctx.font = font(25, 500);
  ctx.fillText(`${post.member} / 官方博客`, centerX, 234);
  ctx.restore();
}

function drawSupportColorBackground(ctx, width, height, theme) {
  const colorA = theme.memberA || theme.accent;
  const colorB = theme.memberB || theme.accent2;

  ctx.save();
  const vertical = ctx.createLinearGradient(0, 0, 0, height);
  vertical.addColorStop(0, "#ffffff");
  vertical.addColorStop(0.18, hexToRgba(colorA, 0.014));
  vertical.addColorStop(0.5, "#ffffff");
  vertical.addColorStop(0.82, hexToRgba(colorB, 0.014));
  vertical.addColorStop(1, "#ffffff");
  ctx.fillStyle = vertical;
  ctx.fillRect(0, 0, width, height);

  const diagonal = ctx.createLinearGradient(0, 0, width, height);
  diagonal.addColorStop(0, hexToRgba(colorA, 0.018));
  diagonal.addColorStop(0.48, "rgba(255, 255, 255, 0)");
  diagonal.addColorStop(1, hexToRgba(colorB, 0.018));
  ctx.fillStyle = diagonal;
  ctx.fillRect(0, 0, width, height);
  ctx.restore();
}

function drawReadableSupportColorBody(ctx, x, y, width, height, theme) {
  const colorA = theme.memberA || theme.accent;
  const colorB = theme.memberB || theme.accent2;

  ctx.save();
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(x, y, width, height);

  const sideGlow = ctx.createLinearGradient(x, y, x + width, y);
  sideGlow.addColorStop(0, hexToRgba(colorA, 0.11));
  sideGlow.addColorStop(0.16, hexToRgba(colorA, 0.065));
  sideGlow.addColorStop(0.38, "rgba(255, 255, 255, 0)");
  sideGlow.addColorStop(0.62, "rgba(255, 255, 255, 0)");
  sideGlow.addColorStop(0.84, hexToRgba(colorB, 0.065));
  sideGlow.addColorStop(1, hexToRgba(colorB, 0.11));
  ctx.fillStyle = sideGlow;
  ctx.fillRect(x, y, width, height);

  const centerWash = ctx.createLinearGradient(x, y, x + width, y);
  centerWash.addColorStop(0, hexToRgba(colorA, 0.025));
  centerWash.addColorStop(0.5, "rgba(255, 255, 255, 0)");
  centerWash.addColorStop(1, hexToRgba(colorB, 0.025));
  ctx.fillStyle = centerWash;
  ctx.fillRect(x, y, width, height);
  ctx.restore();
}

/* Measured on a post of the official site: 320 × 355, the photo 124 × 150. */
function drawOfficialProfileCard(ctx, post, theme, portrait, x, y, width, height) {
  const middle = x + width / 2;
  ctx.save();
  const cardGradient = ctx.createLinearGradient(x, y, x + width, y + height);
  cardGradient.addColorStop(0, theme.accent);
  cardGradient.addColorStop(1, theme.accent2);
  ctx.fillStyle = cardGradient;
  ctx.fillRect(x, y, width, height);
  ctx.beginPath();
  ctx.rect(x, y, width, height);
  ctx.clip();
  ctx.globalAlpha = 0.18;
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 2;
  for (let stripe = x - height; stripe < x + width; stripe += 16) {
    ctx.beginPath();
    ctx.moveTo(stripe, y + height);
    ctx.lineTo(stripe + height, y);
    ctx.stroke();
  }
  ctx.fillStyle = cardGradient;
  ctx.globalAlpha = 0.72;
  ctx.fillRect(x + 15, y + 15, width - 30, height - 30);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.lineWidth = 1.5;
  ctx.strokeRect(x + 15.5, y + 15.5, width - 31, height - 31);

  ctx.textAlign = "center";
  if (portrait.element) {
    drawPortrait(ctx, portrait.element, middle - 62, y + 37, 124, 150, 4);
  } else {
    ctx.fillStyle = "#fff8f2";
    roundRect(ctx, middle - 62, y + 37, 124, 150, 4);
    ctx.fill();
    ctx.fillStyle = theme.accent2;
    ctx.font = font(38, 900);
    ctx.fillText(memberInitials(post.member), middle, y + 126);
  }
  ctx.fillStyle = "#ffffff";
  ctx.font = font(24, 600);
  ctx.fillText(portrait.name, middle, y + 226, width - 50);
  ctx.globalAlpha = 0.86;
  ctx.font = font(15, 600);
  ctx.fillText(portrait.kana || post.roman, middle, y + 254, width - 50);
  ctx.globalAlpha = 1;
  ctx.fillStyle = "#ffffff";
  roundRect(ctx, middle - 100, y + 274, 200, 40, 3);
  ctx.fill();
  ctx.fillStyle = theme.accent;
  ctx.font = "500 16px Georgia, 'Times New Roman', serif";
  ctx.fillText("PROFILE", middle, y + 300);
  ctx.restore();
}

/* The other site: a round photo, the name and its reading below it. */
function drawHinatazakaProfile(ctx, portrait, x, y, width) {
  const size = 188;
  const middle = x + width / 2;
  ctx.save();
  ctx.fillStyle = "#ecf8fc";
  roundRect(ctx, x, y + 74, width, 256, 10);
  ctx.fill();
  ctx.textAlign = "center";
  if (portrait.element) {
    drawPortrait(ctx, portrait.element, middle - size / 2, y, size, size, size / 2);
  } else {
    ctx.fillStyle = "#5bbee5";
    ctx.beginPath();
    ctx.arc(middle, y + size / 2, size / 2, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.font = font(52, 700);
    ctx.fillText(memberInitials(portrait.name), middle, y + size / 2 + 18);
  }
  ctx.fillStyle = "#5a8f98";
  ctx.font = font(27, 600);
  ctx.fillText(portrait.name, middle, y + 250, width - 40);
  ctx.fillStyle = "#8fa9b3";
  ctx.font = font(16, 500);
  ctx.fillText(portrait.kana, middle, y + 282, width - 40);
  ctx.restore();
}

function drawTexture(ctx, width, height, theme) {
  ctx.save();
  ctx.globalAlpha = 0.35;
  ctx.strokeStyle = theme.soft;
  ctx.lineWidth = 2;
  for (let x = -height; x < width; x += 42) {
    ctx.beginPath();
    ctx.moveTo(x, height);
    ctx.lineTo(x + height, 0);
    ctx.stroke();
  }
  ctx.globalAlpha = 0.16;
  ctx.fillStyle = theme.accent2;
  ctx.beginPath();
  ctx.arc(width - 92, 124, 150, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

/* A Japanese title breaks between the parts of the sentence; only the browser itself knows where those are. */
function titleLinesOf(ctx, text, maxWidth) {
  if (!/[\u3040-\u30ff]/.test(text || "") || !CSS.supports("word-break: auto-phrase")) return wrapLines(ctx, text, maxWidth);
  const box = document.createElement("div");
  box.lang = "ja";
  box.textContent = text;
  Object.assign(box.style, {
    position: "absolute", visibility: "hidden", width: `${Math.floor(maxWidth)}px`, font: ctx.font,
    wordBreak: "auto-phrase", overflowWrap: "anywhere", whiteSpace: "pre-wrap"
  });
  document.body.append(box);
  const range = document.createRange();
  const lines = [];
  let bottom = -Infinity;
  let at = 0;
  for (const letter of segmentText(box.textContent)) {
    range.setStart(box.firstChild, at);
    range.setEnd(box.firstChild, at += letter.length);
    const place = range.getBoundingClientRect();
    if (letter === "\n") { bottom = -Infinity; continue; }
    if (place.top + place.height / 2 > bottom) { lines.push(""); bottom = place.bottom; }
    lines[lines.length - 1] += letter;
  }
  box.remove();
  return lines.map((line) => line.trim()).filter(Boolean);
}

/* Breaks a text into lines.  A word is not broken, and no line begins with a comma or a closing bracket. */
const NEVER_FIRST = /^[、。，．,.!?！？：；:;…‥・ー～〜）)」』】〉》”’々ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮ♪]/;

function wrapLines(ctx, text, maxWidth) {
  const lines = [];
  const fits = (line) => ctx.measureText(line).width <= maxWidth;
  for (const paragraph of String(text || "").split(/\r?\n/)) {
    const words = [];
    for (const letter of segmentText(paragraph)) {
      if (/^[\w'’&@#%/+-]$/.test(letter) && /[\w'’&@#%/+-]$/.test(words.at(-1) || "") && fits(words.at(-1) + letter)) words[words.length - 1] += letter;
      else words.push(letter);
    }
    let line = [];
    for (const word of words) {
      if (line.length && !fits([...line, word].join("").trimEnd())) {
        const down = [];
        if (NEVER_FIRST.test(word)) {
          while (line.length > 1) {
            down.unshift(line.pop());
            if (!NEVER_FIRST.test(down[0])) break;
          }
        }
        lines.push(line.join("").trimEnd());
        line = down;
        if (!line.length && !word.trim()) continue;
      }
      line.push(word);
    }
    if (line.join("").trim()) lines.push(line.join("").trimEnd());
  }
  return lines;
}

function segmentText(text) {
  if ("Segmenter" in Intl) {
    return [...new Intl.Segmenter("zh", { granularity: "grapheme" }).segment(text)].map((part) => part.segment);
  }
  return Array.from(text);
}

function roundRect(ctx, x, y, width, height, radius) {
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + width, y, x + width, y + height, radius);
  ctx.arcTo(x + width, y + height, x, y + height, radius);
  ctx.arcTo(x, y + height, x, y, radius);
  ctx.arcTo(x, y, x + width, y, radius);
  ctx.closePath();
}

function font(size, weight, serif = false) {
  const family = serif
    ? "Georgia, 'Times New Roman', 'Noto Serif SC', serif"
    : "\"Noto Sans SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", \"PingFang SC\", \"Hiragino Sans\", \"Meiryo\", \"Yu Gothic\", \"Noto Sans JP\", sans-serif";
  return `${weight} ${size}px ${family}`;
}
