/* The page to come back to: favourites, this day in earlier years, and what the
   messages of a member add up to.  Uses the helpers of app.js. */

const KIND_LABELS = { text: "文字", photo: "照片", video: "视频", audio: "语音", article: "博客和新闻" };
const HEAT_STEPS = 4;

const memories = { place: "album", tab: "favorites", group: "", kind: "", day: "", opened: "", year: "", data: null, view: null, shown: [], asked: 0 };
const FAVORITES_AT_ONCE = 60;

const memoriesMember = () => worldMembers().find((member) => String(member.group_id) === memories.group);
const memoriesUrl = (path, values = {}) =>
  `${path}?${new URLSearchParams({ service: app.world, ...(memories.group ? { group: memories.group } : {}), ...values })}`;

function resetMemories() {
  Object.assign(memories, { group: "", kind: "", opened: "", year: "", data: null, view: null });
  resetMeets();
}

/* The member is chosen once for all tabs. */
function drawMemberChoice() {
  const select = $("memoriesMember");
  select.replaceChildren(h("option", { value: "" }, "所有成员"), ...worldMembers().map((member) =>
    h("option", { value: String(member.group_id) }, member.name)));
  if (!memoriesMember()) memories.group = "";
  select.value = memories.group;
  select.hidden = memories.place === "then" || memories.place === "meets";
  $("memoriesYear").hidden = memories.place !== "footprint";
}

/* Called for the last three tabs, and again whenever the page is opened. */
async function openMemories(tab = memories.tab) {
  /* The program may stay open for days. */
  if (memories.opened !== today()) memories.day = memories.opened = today();
  if (memories.tab !== tab) memories.data = memories.view = null;
  memories.tab = tab;
  const asked = ++memories.asked;
  try {
    const [path, values] = {
      favorites: ["/api/library/favorites", {}],
      then: ["/api/library/on-this-day", { day: memories.day }],
      footprint: ["/api/library/footprint", { year: memories.year }]
    }[tab];
    const data = await localApi(memoriesUrl(path, values));
    if (tab === "favorites") data.articles = await favoriteArticles();
    if (tab === "then") await meetsLoaded();
    if (asked !== memories.asked) return;
    site.elsewhere = data.articles || data.blogs || [];
    memories.data = data;
    drawMemories();
    $(tab === "then" ? "thenScroll" : "favoriteScroll").scrollTop = 0;
  } catch (error) {
    toast(error.message, "error");
  }
}

function drawMemories() {
  ({ favorites: drawFavorites, then: drawThen, footprint: drawFootprint })[memories.tab](memories.data);
  quietIfGone();
}

/* ---------- favourites ---------- */

async function favoriteArticles() {
  const found = await Promise.all(["blog", "news"].map((kind) =>
    localApi(siteUrl("articles", { source: siteSource(kind), favorite: 1, limit: 200 }))));
  const articles = found.flatMap((page) => page.articles);
  return memories.group ? articles.filter((article) => article.members.includes(Number(memories.group))) : articles;
}

async function toggleFavorite(message) {
  if (message.article) {
    void loveArticle(articleOf(message.article));
    return;
  }
  const favorite = !message.favorite;
  const show = (value) => {
    for (const copy of [message, ...copiesOf(message.id)]) copy.favorite = value;
    document.querySelectorAll(`.letter[data-message="${message.id}"] .heart`).forEach((heart) => drawHeart(heart, value));
    document.querySelectorAll(`.tile[data-message="${message.id}"]`).forEach((tile) => {
      tile.querySelector(".loved")?.remove();
      if (value) tile.append(lovedMark());
    });
    if (app.viewer) drawHeart($("viewerHeart"), app.viewer.items[app.viewer.index].favorite);
  };
  show(favorite);
  try {
    await post("/api/library/favorite", {
      service_id: message.service_id, group_id: message.group_id, message_id: message.id, favorite
    });
    if (favorite) toast("已收藏", "", { label: "看收藏", run: () => goTo("memories", "favorites") });
    else toast("已取消收藏");
  } catch (error) {
    show(!favorite);
    toast(error.message, "error");
  }
}

const lovedMark = () => h("span", { class: "mark loved" }, icon("heart"));

function drawHeart(button, favorite) {
  button.classList.toggle("on", Boolean(favorite));
  button.setAttribute("aria-pressed", String(Boolean(favorite)));
  button.dataset.hint = favorite ? "取消收藏" : "收藏";
}

const favoriteMenu = (message) =>
  ({ label: message.favorite ? "取消收藏" : "收藏", run: () => void toggleFavorite(message) });

function drawFavorites(data) {
  memories.view = data;
  const { messages, articles } = data;
  const counts = { article: articles.length };
  for (const { type } of messages) counts[type] = (counts[type] || 0) + 1;
  if (!counts[memories.kind]) memories.kind = "";
  const kinds = Object.keys(KIND_LABELS).filter((kind) => counts[kind]);
  const chip = (kind, label, count) => h("button", {
    type: "button", "aria-pressed": String(memories.kind === kind),
    onclick: () => { memories.kind = kind; drawFavorites(data); quietIfGone(); }
  }, `${label} ${count}`);
  $("favoriteKinds").replaceChildren(...(kinds.length > 1
    ? [chip("", "全部", messages.length + articles.length), ...kinds.map((kind) => chip(kind, KIND_LABELS[kind], counts[kind]))] : []));
  memories.shown = messages.filter((message) => !memories.kind || message.type === memories.kind);
  $("favoriteOriginals").hidden = !app.connected.includes(app.world) || !smallFavorites().length;
  $("favoriteBar").hidden = !messages.length && !articles.length;
  const box = $("favoriteLetters");
  const before = box.children.length;
  $("favoriteArticles").replaceChildren(...(articles.length && ["", "article"].includes(memories.kind)
    ? articles.map((article) => articleLine(article)) : []));
  box.className = memories.kind === "photo" || memories.kind === "video" ? "album-grid" : "timeline plain";
  box.replaceChildren();
  if (memories.kind === "article" || (!messages.length && articles.length)) return;
  if (!messages.length) {
    box.append(h("div", { class: "memory-empty" }, icon("heart"),
      h("h2", {}, memoriesMember() ? `还没有收藏过${memoriesMember().name}的消息` : "把喜欢的消息留在这里"),
      h("p", {}, "把鼠标移到消息上，点右上角的心；看照片时按 F 也可以。收藏的照片会自动存一张小图，以后退订了也还能看。"),
      h("button", { type: "button", class: "btn", onclick: () => goTo("messages") }, "去翻翻消息")));
    return;
  }
  do moreFavorites(); while (box.children.length < Math.min(before, memories.shown.length));
}

/* Called again when somebody scrolls towards the end. */
function moreFavorites() {
  const box = $("favoriteLetters");
  const { shown, view } = memories;
  const start = box.children.length;
  box.append(...shown.slice(start, start + FAVORITES_AT_ONCE).map((message, index) =>
    (box.className === "album-grid" ? mediaTile(message, () => openViewer(shown, start + index)) : letterNode(message, view))));
}

const smallFavorites = () =>
  memories.view.messages.filter((message) => message.type === "photo" && message.cached !== "original");

/* ---------- on this day ---------- */

function moveThen(step) {
  const date = new Date(`${memories.day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + step);
  const day = date.toISOString().slice(0, 10);
  if (day > today()) return;
  memories.day = day;
  void openMemories();
}

function drawThen(data) {
  const { moments, senders } = data;
  memories.view = { messages: moments.flatMap((moment) => moment.messages), senders };
  const [, month, day] = data.day.split("-").map(Number);
  $("thenTitle").textContent = `${month}月${day}日`;
  $("thenNext").disabled = data.day >= today();
  $("thenToday").hidden = data.day === today();
  const total = memories.view.messages.length;
  const blogs = data.blogs.length ? [
    h("header", { class: "moment-head" }, h("h2", {}, "以前的这一天写的博客")),
    h("div", { class: "article-lines" }, data.blogs.map((article) => articleLine(article, `${article.years} 年前`)))
  ] : [];
  const met = meets.list.filter((meet) => meet.day.slice(5) === data.day.slice(5) && meet.day < data.day);
  const reports = met.length ? [
    h("header", { class: "moment-head" }, h("h2", {}, "以前的这一天见过面")),
    h("div", { class: "article-lines" }, met.map((meet) => meetLine(meet, `${data.day.slice(0, 4) - meet.day.slice(0, 4)} 年前`)))
  ] : [];
  $("thenCount").textContent = total ? `以前的这一天，一共收到过 ${total} 条消息` : "以前的这一天";
  if (!total && (reports.length || blogs.length)) $("thenLetters").replaceChildren(...reports, ...blogs);
  else if (!total) {
    $("thenLetters").replaceChildren(h("div", { class: "memory-empty" }, icon("history"),
      h("h2", {}, "这一天还没有过去的消息"),
      h("p", {}, "把以前的消息都整理进来以后，每天都可以在这里看到往年的今天。"),
      h("button", { type: "button", class: "btn", onclick: () => goTo("days") }, "去整理")));
  } else {
    $("thenLetters").replaceChildren(...reports, ...moments.flatMap((moment) => [
      h("header", { class: "moment-head" },
        h("h2", {}, moment.label),
        h("button", { type: "button", class: "link", onclick: () => openDay(moment.day) }, `${niceDay(moment.day)} · ${moment.messages.length} 条`)),
      ...moment.messages.map((message) => letterNode(message, memories.view))
    ]), ...blogs);
  }
}

function openDay(day, group = "") {
  Object.assign(days, { day, month: day.slice(0, 7), query: "", group });
  $("daysSearch").value = "";
  goTo("days");
}

/* The same as a teaser on the first page. */
async function thenBlock() {
  const day = today();
  const data = await localApi(`/api/library/on-this-day?${new URLSearchParams({ service: app.world, day, limit: 2 })}`);
  if (!data.total) return null;
  const open = () => { memories.day = day; goTo("memories", "then"); };
  return h("section", { class: "home-block" },
    h("header", {}, h("h2", {}, "那年今天"), h("button", { type: "button", class: "link", onclick: open }, `全部 ${data.total} 条`)),
    h("div", { class: "then-cards" }, data.messages.map((message) => {
      const picture = previewOf(message);
      return h("button", { type: "button", class: `then-card ${picture ? "" : "words-only"}`, "data-message": message.id, onclick: open },
        picture ? h("img", { src: picture, alt: "", loading: "lazy" }) : null,
        h("span", {},
          h("small", {}, message.label.replace("的今天", "")),
          h("span", { class: "words" }, peekText(message)),
          h("b", { lang: "ja" }, memberName(message)?.name || "")));
    })));
}

/* ---------- footprint ---------- */

function openFootprint(member) {
  Object.assign(memories, { group: String(member.group_id), year: "" });
  goTo("memories", "footprint");
}

const number = (value) => value.toLocaleString("en-US");

/* Where the shades of the calendar change: a quarter of the days in each. */
function heatLimits(counts) {
  const sorted = Object.values(counts).sort((a, b) => a - b);
  const limits = [];
  for (let step = 1; step < HEAT_STEPS; step += 1) {
    const limit = sorted[Math.floor((sorted.length * step) / HEAT_STEPS)];
    limits.push(Math.max(limit || 1, (limits.at(-1) || 1) + 1));
  }
  return limits;
}

const heatLevel = (count, limits) => (count ? 1 + limits.filter((limit) => count >= limit).length : 0);

function yearDays(year) {
  const start = new Date(Date.UTC(year, 0, 1));
  const offset = (start.getUTCDay() + 6) % 7;
  const length = (Date.UTC(year + 1, 0, 1) - start) / 86400000;
  return Array.from({ length }, (_, index) => {
    const date = new Date(start.getTime() + index * 86400000);
    return {
      day: date.toISOString().slice(0, 10), month: date.getUTCMonth(), date: date.getUTCDate(),
      week: Math.floor((index + offset) / 7), weekday: (index + offset) % 7
    };
  });
}

/* Months before the first message are left out when other years follow. */
function heatmap(year, counts, limits, first) {
  const now = today();
  const list = yearDays(Number(year)).filter(({ day }) => day.slice(0, 7) >= first.slice(0, 7));
  return h("div", { class: "heat" },
    h("b", {}, year),
    h("div", { class: "heat-grid" },
      list.filter(({ date }) => date === 1).map(({ month, week }) =>
        h("i", { style: `grid-column:${week + 1}/span 4` }, `${month + 1}月`)),
      list.map(({ day, week, weekday }) => h("button", {
        type: "button", tabIndex: -1, disabled: day > now, class: `l${heatLevel(counts[day], limits)}`,
        style: `grid-area:${weekday + 2}/${week + 1}`,
        "data-hint": `${niceDay(day)} · ${counts[day] ? `${counts[day]} 条` : "没有消息"}`,
        onclick: () => openDay(day, memories.group)
      }))));
}

function heatLegend(limits) {
  const ranges = [0, 1, ...limits].map((from, index, all) => {
    const next = all[index + 1];
    return !from ? "没有消息" : !next ? `${from} 条以上` : next - 1 === from ? `${from} 条` : `${from}–${next - 1} 条`;
  });
  return h("span", { class: "heat-legend" }, "少",
    ranges.map((range, level) => h("i", { class: `l${level}`, "data-hint": range })), "多");
}

const peakHour = (hours) => hours.indexOf(Math.max(...hours));

function hourWords(hours, total) {
  const peak = peakHour(hours);
  const late = hours.slice(0, 5).reduce((sum, count) => sum + count, 0);
  return `最常在 ${peak} 点到 ${peak + 1} 点之间发来${late ? `，凌晨 5 点前有 ${number(late)} 条，占 ${Math.max(1, Math.round((late / total) * 100))}%` : ""}`;
}

function hourChart(hours) {
  const most = Math.max(...hours);
  const peak = peakHour(hours);
  return h("div", { class: "hours", role: "img", "aria-label": hours.map((count, hour) => `${hour} 点 ${count} 条`).join("，") },
    hours.map((count, hour) => h("div", { class: `hour ${hour === peak ? "peak" : ""}`, "data-hint": `${hour}:00–${hour}:59 · ${count} 条` },
      h("i", { style: `height:${(count / most) * 100}%` }, hour === peak ? h("b", {}, String(count)) : null),
      h("small", {}, hour % 6 === 0 || hour === 23 ? `${hour}点` : ""))));
}

function memberBars(groups) {
  const most = groups[0].count;
  return h("div", { class: "member-bars" }, groups.map(({ group_id: group, count }) => {
    const member = worldMembers().find((item) => item.group_id === group);
    return h("button", { type: "button", "data-member": group, onclick: () => openFootprint(member) },
      avatar(member?.avatar_url, member?.name), h("span", { lang: "ja" }, member?.name || ""),
      h("i", {}, h("em", { style: `width:${(count / most) * 100}%` })), h("small", {}, number(count)));
  }));
}

function sinceWords(data) {
  const { year } = memories;
  if (year) return `${year} 年，在 ${Object.keys(data.days).length} 天里发来`;
  const passed = Math.round((new Date(`${today()}T00:00:00Z`) - new Date(`${data.first}T00:00:00Z`)) / 86400000) + 1;
  return `从 ${niceDay(data.first)} 到今天，第 ${number(passed)} 天`;
}

function drawFootprint(data) {
  const member = memoriesMember();
  const select = $("memoriesYear");
  select.replaceChildren(h("option", { value: "" }, "全部年份"), ...data.years.map((year) => h("option", { value: year }, `${year}年`)));
  if (memories.year && !data.years.includes(memories.year)) {
    memories.year = "";
    void openMemories();
    return;
  }
  select.value = memories.year;
  const box = $("footprint");
  if (!data.total) {
    box.replaceChildren(h("div", { class: "memory-empty" }, icon("steps"),
      h("h2", {}, "还没有可以统计的消息"),
      h("p", {}, "接收或整理过消息以后，这里会画出每一天的足迹。"),
      h("button", { type: "button", class: "btn", onclick: () => goTo("days") }, "去整理")));
    return;
  }
  const dayCount = Object.keys(data.days).length;
  const limits = heatLimits(data.days);
  const shownYears = memories.year ? [memories.year] : data.years;
  const tile = (label, value, unit, note = "", run = null) => h(run ? "button" : "div", { class: "stat", ...(run ? { type: "button", onclick: run } : {}) },
    h("small", {}, label), h("b", {}, value, h("i", {}, unit)), h("span", {}, note));
  const share = (count) => `占 ${Math.round((count / data.total) * 100)}%`;
  const quote = (label, message) => {
    const words = h("p", { class: "words", lang: message.translation_zh && app.textMode !== "original" ? "zh-CN" : "ja" }, peekText(message));
    const more = h("button", { type: "button", class: "link", hidden: true, onclick: () => { more.textContent = words.classList.toggle("whole") ? "收起" : "展开全文"; } }, "展开全文");
    requestAnimationFrame(() => { more.hidden = words.scrollHeight <= words.clientHeight + 1; });
    return h("div", { class: "quote", "data-message": message.id },
      h("small", {}, `${label} · ${niceDay(tokyo(message.published_at).day)}`), words,
      h("footer", {}, more, h("button", { type: "button", class: "link", onclick: () => void openChat(member, message.id) }, "在消息里看")));
  };
  const quotes = [["第一条消息", data.first_message], ["最长的一条", data.longest_message]]
    .filter(([, message], index, all) => message && (index === 0 || message.id !== all[0][1]?.id));
  const portraits = h("section", { class: "foot-card", hidden: true });
  box.replaceChildren(
    h("header", { class: "foot-hero" }, slopeArt(),
      member ? avatar(member.avatar_url, member.name) : null,
      h("div", {},
        h("h2", { lang: member ? "ja" : null }, member?.name || `${WORLDS[app.world].name}的所有成员`),
        h("p", {}, sinceWords(data)),
        h("p", { class: "hero-number" }, h("b", {}, number(data.total)), "条消息")),
      h("div", { class: "hero-buttons" },
        member ? h("button", { type: "button", class: "btn", onclick: () => void openStory(member, memories.year || yearToReview()) }, icon("play"), `${memories.year || yearToReview()} 年度回顾`) : null,
        h("button", { type: "button", class: "btn", onclick: () => void shareFootprint() }, "做成图片"))),
    h("div", { class: "stats" },
      tile("照片", number(data.kinds.photo), "张", share(data.kinds.photo)),
      tile("语音", number(data.kinds.audio), "条", share(data.kinds.audio)),
      tile("视频", number(data.kinds.video), "个", share(data.kinds.video)),
      tile("写下的字", number(data.letters), "个", `平均每条 ${Math.round(data.letters / data.total)} 个`),
      tile("最长连续", number(data.streak.days), "天", data.streak.days > 1 ? `从 ${shortDay(data.streak.first)} 起` : ""),
      tile("最热闹的一天", `${data.busiest.count}`, "条", shortDay(data.busiest.day), () => openDay(data.busiest.day, memories.group))),
    h("section", { class: "foot-card" },
      h("header", {}, h("h3", {}, "每一天"), h("p", {}, `${number(dayCount)} 天有消息，点一天看当天的内容`), heatLegend(limits)),
      shownYears.map((year) => heatmap(year, data.days, limits, shownYears.length > 1 ? data.first : ""))),
    h("div", { class: "foot-pair" },
      h("section", { class: "foot-card" },
        h("header", {}, h("h3", {}, "一天里的时间"), h("p", {}, `${hourWords(data.hours, data.total)}（日本时间）`)),
        hourChart(data.hours)),
      data.emoji.length ? h("section", { class: "foot-card" },
        h("header", {}, h("h3", {}, "常用的表情"), h("p", {}, "原文里出现的次数")),
        h("div", { class: "moods" }, data.emoji.map(({ text, count }) => h("span", {}, h("b", {}, text), number(count))))) : null),
    ...(quotes.length ? [h("div", { class: "foot-pair even" }, quotes.map(([label, message]) => quote(label, message)))] : []),
    ...(member ? [portraits] : []),
    ...(!member && data.groups.length > 1 ? [h("section", { class: "foot-card" },
      h("header", {}, h("h3", {}, "每位成员"), h("p", {}, "发来的消息数，点名字看这位成员的足迹")), memberBars(data.groups))] : [])
  );
  if (member) void drawPortraits(portraits, member).catch(() => {});
}

/* How the official photo has changed, as far as it is known here. */
async function drawPortraits(box, member) {
  const { found } = await localApi(`/api/blog/portraits?${new URLSearchParams({ member: member.name })}`);
  if (!found || !box.isConnected) return;
  const look = (id, ...inside) => h("button", { type: "button", "aria-label": "放大看", onclick: () => void openLooks(member.name, id) }, inside);
  const year = memories.year;
  const photos = found.photos.map((photo, index, all) => ({ ...photo, until: all[index + 1]?.since || "" }))
    .filter(({ since, until }) => !year || since.slice(0, 4) <= year && (!until || until.slice(0, 4) >= year));
  if (!photos.length) return;
  box.replaceChildren(
    h("header", {}, h("h3", {}, "公式照"), h("p", {}, photos.length > 1 ? `换过 ${photos.length - 1} 次` : "从现在起，每次更换都会记在这里"),
      h("button", { type: "button", class: "link", onclick: () => void openLooks(member.name) }, "看历代公式照")),
    h("div", { class: "portraits" }, photos.map(({ id, since }, index) => h("figure", {},
      look(id, h("img", { src: `/api/blog/portrait?${new URLSearchParams({ service: found.service, id })}`, alt: "", loading: "lazy" })),
      h("figcaption", {}, index === photos.length - 1 && !year ? h("b", {}, "现在") : null, `${since.slice(0, 7).replace("-", ".")} 起`)))));
  box.hidden = false;
  box.querySelector(".portraits").scrollLeft = 1e6;
}

function shortDay(day) {
  const [year, month, date] = day.split("-").map(Number);
  return memories.year || String(year) === today().slice(0, 4) ? `${month}/${date}` : `${year}/${month}/${date}`;
}

/* ---------- the footprint as a picture ---------- */

async function footprintSheet(data, member, year = "") {
  const sheet = await newSheet();
  const { context, width, height, margin, font, write, fit, face } = sheet;
  let left = margin;
  if (member) {
    const size = 148;
    await face(member, margin, margin, size);
    left += size + 36;
  }
  const name = member?.name || WORLDS[app.world].name;
  fit(name, width - left - margin, 58, 600, Boolean(member));
  write(name, left, margin + 68);
  font(30);
  write(year ? `${year} 年的足迹` : `${data.first.replaceAll("-", ".")} 至今`, left, margin + 122, 0.82);

  font(176, 700);
  const total = number(data.total);
  write(total, margin - 6, 486);
  const after = context.measureText(total).width;
  font(38, 600);
  write("条消息", margin + after + 14, 486, 0.9);

  const facts = [
    [number(data.kinds.photo), "张照片"], [number(data.kinds.audio), "条语音"],
    [number(data.streak.days), "天最长连续"], [`${peakHour(data.hours)} 点`, "最常发来消息"]
  ];
  const column = (width - margin * 2) / facts.length;
  facts.forEach(([value, label], index) => {
    font(52, 700);
    write(value, margin + column * index, 632);
    font(25);
    write(label, margin + column * index, 676, 0.8);
  });

  /* One year of days, in shades of white. */
  const shown = year || data.last.slice(0, 4);
  const limits = heatLimits(data.days);
  const list = yearDays(Number(shown));
  const step = (width - margin * 2 + 3) / (list.at(-1).week + 1);
  const top = 838;
  font(28, 600);
  write(`${shown} 年的每一天`, margin, top - 48);
  font(19);
  for (const { month, week } of list.filter(({ date }) => date === 1)) write(`${month + 1}`, margin + week * step, top - 12, 0.7);
  for (const { day, week, weekday } of list) {
    context.globalAlpha = [0.12, 0.34, 0.55, 0.78, 1][heatLevel(data.days[day], limits)];
    context.beginPath();
    context.roundRect(margin + week * step, top + weekday * step, step - 3, step - 3, 3);
    context.fill();
  }
  context.globalAlpha = 1;

  const moods = data.emoji.slice(0, 6);
  if (moods.length) {
    const row = top + step * 7 + 108;
    font(28, 600);
    write("常用的表情", margin, row);
    moods.forEach(({ text, count }, index) => {
      const x = margin + ((width - margin * 2) / 6) * index;
      font(62);
      write(text, x, row + 96);
      font(24);
      write(`${number(count)} 次`, x, row + 142, 0.8);
    });
  }
  font(24, 600);
  write("sakamichimsg", width - margin, height - 62, 0.7, "right");
  if (app.nickname) {
    font(26);
    write(`${app.nickname} 收`, margin, height - 62, 0.85);
  }
  return sheet;
}

async function shareFootprint() {
  const member = memoriesMember();
  try {
    const blob = await sheetBlob((await footprintSheet(memories.data, member, memories.year)).canvas);
    const url = URL.createObjectURL(blob);
    const confirmed = await askDialog({
      title: "足迹图片", ok: "保存图片", body: h("img", { class: "card-preview", src: url, alt: "足迹图片预览" })
    });
    if (confirmed) saveFile(url, `${member?.name || WORLDS[app.world].name}-${memories.year || "全部"}-足迹.png`);
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (error) {
    toast(error.message, "error");
  }
}

function connectMemories() {
  $("memoriesMember").addEventListener("change", (event) => { memories.group = event.target.value; goTo("memories", memories.place); });
  $("memoriesYear").addEventListener("change", (event) => { memories.year = event.target.value; void openMemories(); });
  $("favoriteScroll").addEventListener("scroll", () => {
    const box = $("favoriteScroll");
    if (memories.view?.messages.length && box.scrollHeight - box.scrollTop - box.clientHeight < 600) moreFavorites();
  }, { passive: true });
  $("favoriteOriginals").addEventListener("click", () => void keepMedia({
    service_id: app.world, ids: smallFavorites().map((message) => message.id), photo: "original"
  }));
  $("thenPrevious").addEventListener("click", () => moveThen(-1));
  $("thenNext").addEventListener("click", () => moveThen(1));
  $("thenToday").addEventListener("click", () => { memories.day = today(); void openMemories(); });
}
