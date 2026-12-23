/* The blogs and the official news: their two pages, what the other pages show
   of them, and their settings.  Uses the helpers of app.js. */

const SITE_PAGE = 40;
const SITE_REFRESH_SECONDS = 30;
const SOURCE_NAMES = {
  "nogizaka:blog": "乃木坂46 博客", "hinatazaka:blog": "日向坂46 博客",
  "nogizaka:news": "乃木坂46 新闻", "hinatazaka:news": "日向坂46 新闻"
};
const SOURCE_FLAGS = { receive: "接收", notify: "通知", translate: "翻译", telegram: "Telegram", qq: "QQ" };
const NEWS_CATEGORIES = { media: "媒体出演", live: "演出活动", release: "发行", goods: "周边", other: "其他" };

const newShelf = (kind) => ({
  kind, items: [], next: "", busy: false, asked: 0, article: null, language: "",
  query: "", filter: "", choice: "", place: ""
});
const site = {
  blog: newShelf("blog"), news: newShelf("news"), overview: null, loaded: 0,
  view: "list", schedule: null, scheduleFilter: "", settings: null,
  older: {}, gathering: "" /* what is left to read of single members */
};

const siteSource = (kind) => `${app.world}:${kind}`;
const siteUrl = (path, values) => `/api/site/${path}?${new URLSearchParams(values)}`;
const shelfList = (shelf) => $(shelf.kind === "blog" ? "blogShelf" : "newsShelf");
const shelfReader = (shelf) => $(shelf.kind === "blog" ? "reader" : "newsReader");
const articleTitle = (article) => article.title_zh || article.title || "无题";
const thumbOf = (article) => siteUrl("thumb", { id: article.entry_id });
/* News has a date and no time. */
const articleDate = (article) => {
  const then = tokyo(article.published_at);
  if (!then) return "";
  return article.kind === "news" ? then.day.replaceAll("-", ".") : `${then.day.replaceAll("-", ".")} ${then.time}`;
};
const articleShortDate = (article) => {
  if (article.kind === "blog") return shortTime(article.published_at);
  const [year, month, day] = article.day.split("-").map(Number);
  if (article.day === today()) return "今天";
  return String(year) === today().slice(0, 4) ? `${month}/${day}` : `${year}/${month}/${day}`;
};
const siteMember = (group) => app.members.find((member) => member.service_id === app.world && member.group_id === group);
const memberCalled = (name, world = app.world) =>
  app.members.find((member) => member.service_id === world && plainName(member.name) === plainName(name));

function openOutside(address) {
  const link = h("a", { href: address, target: "_blank", rel: "noopener", hidden: true });
  document.body.append(link);
  link.click();
  link.remove();
}

/* ---------- what there is ---------- */

async function refreshSite(force = false) {
  const waited = (Date.now() - site.loaded) / 1000;
  if (!force && waited < (site.overview?.checking ? 2 : SITE_REFRESH_SECONDS)) return;
  site.loaded = Date.now();
  const world = app.world;
  const data = await localApi(siteUrl("overview", { service: world }));
  if (world !== app.world) return;
  const before = JSON.stringify(site.overview);
  site.overview = data;
  if (before === JSON.stringify(data)) return;
  const newest = (state) => state && JSON.stringify([state.blogs[0]?.entry_id, state.news[0]?.entry_id, state.enabled, state.checking]);
  const changed = newest(before && JSON.parse(before)) !== newest(data);
  drawSiteBadges();
  if (app.page === "home" && app.loaded) await renderHome();
  const shelf = site[app.page];
  if (shelf) {
    drawShelfTools(shelf);
    /* Somebody reading further down is not disturbed. */
    if (changed && shelfList(shelf).scrollTop < 40) await loadShelf(shelf, true);
  }
}

function drawSiteBadges() {
  for (const kind of ["blog", "news"]) {
    const count = site.overview?.unread[siteSource(kind)] || 0;
    const badge = $(`${kind}Badge`);
    badge.hidden = !count;
    badge.textContent = count > 99 ? "99+" : String(count);
  }
}

function resetSite() {
  const { settings } = site;
  Object.assign(site, { blog: newShelf("blog"), news: newShelf("news"), overview: null, loaded: 0, schedule: null, settings });
  for (const shelf of [site.blog, site.news]) {
    $(`${shelf.kind}Search`).value = "";
    shelfList(shelf).replaceChildren();
    closeArticle(shelf);
  }
  drawSiteBadges();
}

async function openSitePage(kind) {
  const shelf = site[kind];
  drawShelfTools(shelf);
  try {
    if (kind === "news" && site.view === "schedule") await loadSchedule();
    else if (!shelf.items.length) await loadShelf(shelf);
    await refreshSite(true);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- the lists ---------- */

const SHELF_FILTERS = { unread: "未读", mine: "我的成员", favorite: "收藏" };
const SCHEDULE_FILTERS = { deadline: "截止", mine: "我的成员", reminded: "已设提醒" };
const isSchedule = (shelf) => shelf.kind === "news" && site.view === "schedule";

function drawShelfTools(shelf) {
  const { kind } = shelf;
  const unread = site.overview?.unread[siteSource(kind)] || 0;
  const planned = isSchedule(shelf);
  const chosen = planned ? site.scheduleFilter : shelf.filter;
  $(`${kind}Chips`).replaceChildren(...Object.entries(planned ? SCHEDULE_FILTERS : SHELF_FILTERS).map(([filter, label]) => h("button", {
    type: "button", "aria-pressed": String(chosen === filter),
    onclick: () => {
      const next = chosen === filter ? "" : filter;
      if (planned) site.scheduleFilter = next;
      else shelf.filter = next;
      drawShelfTools(shelf);
      showShelf(shelf);
    }
  }, filter === "unread" && unread ? `${label} ${unread}` : label)));
  const select = $(`${kind}Choice`);
  const options = kind === "blog"
    ? (site.overview?.authors || []).map((author) => [author.name, `${author.name}（${author.count}）`])
    : Object.entries(NEWS_CATEGORIES);
  if (shelf.choice && !options.some(([value]) => value === shelf.choice)) options.unshift([shelf.choice, shelf.choice]);
  options.unshift(["", kind === "blog" ? "所有成员" : "所有类别"]);
  if (select.dataset.options !== JSON.stringify(options)) {
    select.dataset.options = JSON.stringify(options);
    select.replaceChildren(...options.map(([value, label]) => h("option", { value }, label)));
  }
  select.value = shelf.choice;
  if (kind === "news") {
    press($("newsView"), "view", site.view);
    $("newsSearchBox").hidden = planned;
  }
}

/* After something else was chosen above the list. */
function showShelf(shelf) {
  shelfList(shelf).scrollTop = 0;
  if (isSchedule(shelf) && site.schedule) drawSchedule();
  else void loadShelf(shelf);
}

/* "quietly" replaces the list only once the new one is here. */
async function loadShelf(shelf, quietly = false) {
  const { kind } = shelf;
  const asked = ++shelf.asked;
  shelf.busy = false;
  if (!quietly) shelfList(shelf).scrollTop = 0;
  try {
    const data = await localApi(siteUrl("articles", shelfQuery(shelf)));
    if (asked !== shelf.asked || shelf !== site[kind]) return;
    shelf.items = data.articles;
    shelf.next = data.next;
    drawArticles(shelf);
  } catch (error) {
    toast(error.message, "error");
  }
}

const shelfQuery = (shelf, more = {}) => ({
  source: siteSource(shelf.kind), limit: SITE_PAGE,
  ...(shelf.query ? { q: shelf.query } : {}),
  ...(shelf.filter ? { [shelf.filter]: 1 } : {}),
  ...(shelf.choice ? { [shelf.kind === "blog" ? "member" : "category"]: shelf.choice } : {}),
  ...more
});

async function moreArticles(shelf) {
  if (!shelf.next || shelf.busy || isSchedule(shelf)) return;
  shelf.busy = true;
  const { asked } = shelf;
  try {
    const data = await localApi(siteUrl("articles", shelfQuery(shelf, { before: shelf.next })));
    if (asked !== shelf.asked) return;
    shelf.items.push(...data.articles);
    shelf.next = data.next;
    shelfList(shelf).append(...data.articles.map((article) => articleNode(shelf, article)), ...endOfShelf(shelf));
  } catch (error) {
    toast(error.message, "error");
  } finally {
    if (asked === shelf.asked) shelf.busy = false;
  }
}

function drawArticles(shelf) {
  const list = shelfList(shelf);
  if (isSchedule(shelf)) return;
  const place = list.scrollTop;
  list.replaceChildren(...(shelf.items.length
    ? shelf.items.map((article) => articleNode(shelf, article)) : [emptyShelf(shelf)]), ...endOfShelf(shelf));
  list.scrollTop = place;
}

/* Below the last blog of a member: the server knows some more of them. */
function endOfShelf(shelf) {
  if (shelf.kind !== "blog" || !shelf.choice || shelf.next || shelf.query || shelf.filter || !site.overview?.enabled) return [];
  const oldest = site.older[`${app.world}:${shelf.choice}`];
  if (oldest) return [h("p", { class: "shelf-end" }, `RSS 服务器最早只给到 ${Number(oldest.slice(0, 4))}年${Number(oldest.slice(5, 7))}月`)];
  return [h("div", { class: "shelf-end" }, h("button", {
    type: "button", class: "btn secondary",
    onclick: async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      button.textContent = "正在读取…";
      const added = await gatherOlder([shelf.choice]);
      if (added !== null) toast(added ? `又收进 ${added} 篇` : "没有更早的了");
      if (site.blog === shelf) await loadShelf(shelf, true);
    }
  }, "收进更早的博客"))];
}

/* One member after the other; gives back how many blogs are new, or null if none could be read. */
async function gatherOlder(names) {
  const world = app.world;
  let added = null;
  let problem = "";
  for (const [index, name] of names.entries()) {
    site.gathering = `${index + 1}/${names.length}`;
    try {
      const found = await post("/api/site/older", { service: world, name });
      site.older[`${world}:${name}`] = found.oldest;
      added = (added || 0) + found.added;
    } catch (error) {
      problem = error.message;
    }
  }
  site.gathering = "";
  if (added === null) toast(problem, "error");
  else if (world === app.world) await refreshSite(true);
  return added;
}

async function gatherMine() {
  const names = app.members.filter((member) => member.service_id === app.world).map((member) => member.name);
  toast(`正在读取 ${names.length} 位成员以前的博客，可以继续做别的`);
  const shelf = site.blog;
  const added = await gatherOlder(names);
  if (added === null) return;
  toast(added ? `收进了 ${added} 篇以前的博客` : "以前的博客都已经收好了");
  if (site.blog === shelf) await loadShelf(shelf, true);
}

function articleNode(shelf, article) {
  const isBlog = article.kind === "blog";
  const names = isBlog ? [] : article.members.map(siteMember).filter(Boolean);
  return h("button", {
    type: "button", class: `post ${article.unread ? "fresh" : ""}`, role: "option", "data-entry": article.entry_id,
    "aria-selected": String(shelf.article?.entry_id === article.entry_id),
    onclick: () => void openArticle(article.entry_id, shelf.kind)
  },
    h("div", {},
      h("div", { class: "post-top" },
        h("span", { lang: "ja" }, isBlog ? article.member_name : article.category_name),
        article.favorite ? h("i", { class: "post-loved" }, icon("heart")) : null,
        h("time", {}, articleShortDate(article))),
      h("b", { lang: "ja" }, article.title || "无题"),
      article.title_zh && article.title_zh !== article.title ? h("small", {}, article.title_zh) : null,
      names.length ? h("div", { class: "post-people" }, names.slice(0, 5).map((member) => avatar(member.avatar_url, member.name)),
        h("span", { lang: "ja" }, names.length === 1 ? names[0].name : `${names.length} 位我的成员`)) : null),
    isBlog && article.pictures ? h("img", { class: "post-picture", src: thumbOf(article), alt: "", loading: "lazy", onerror: (event) => event.target.remove() }) : null);
}

function emptyShelf(shelf) {
  const what = shelf.kind === "blog" ? "博客" : "新闻";
  const state = site.overview;
  const problem = state?.sources[siteSource(shelf.kind)]?.error;
  if (shelf.query || shelf.filter || shelf.choice) return h("div", { class: "empty-note" }, `没有符合的${what}`);
  if (state && !state.enabled) {
    return h("div", { class: "empty-note" },
      h("p", {}, `打开后，${WORLDS[app.world].name}的${shelf.kind === "blog" ? "成员博客" : "官方新闻"}会自动收到这里。`),
      h("button", { type: "button", class: "btn", onclick: (event) => void receiveSite(event.currentTarget) }, "开始接收"));
  }
  if (problem && !state.checking) {
    return h("div", { class: "empty-note" }, h("p", {}, problem),
      h("button", { type: "button", class: "btn", onclick: () => goTo("settings", "blog") }, "看看设置"));
  }
  return h("div", { class: "empty-note" }, !state || state.checking ? `正在读取${what}…` : `还没有收到${what}`);
}

async function receiveSite(button) {
  button.disabled = true;
  try {
    site.settings = await post("/api/site/settings", { enabled: true });
    if (site.overview) Object.assign(site.overview, { enabled: true, checking: true });
    for (const shelf of [site.blog, site.news]) if (!shelf.items.length) drawArticles(shelf);
    await refreshSite(true);
  } catch (error) {
    button.disabled = false;
    toast(error.message, "error");
  }
}

function shelfMenu(shelf) {
  const mine = app.members.some((member) => member.service_id === app.world);
  return [
    { label: "全部标为已读", disabled: !site.overview?.unread[siteSource(shelf.kind)], run: () => void readAll(shelf) },
    { label: "现在检查有没有更新", disabled: !site.overview?.enabled, run: () => void checkSite() },
    shelf.kind === "blog" && mine && {
      label: site.gathering ? `正在收进以前的博客（${site.gathering}）` : "收进我的成员以前的博客",
      disabled: !site.overview?.enabled || Boolean(site.gathering), run: () => void gatherMine()
    },
    "-", { label: "博客和新闻的设置", run: () => goTo("settings", "blog") }
  ];
}

async function readAll(shelf) {
  try {
    await post("/api/site/read-all", { source: siteSource(shelf.kind) });
    await Promise.all([loadShelf(shelf, true), refreshSite(true)]);
  } catch (error) {
    toast(error.message, "error");
  }
}

async function checkSite() {
  try {
    await post("/api/blog/run-once");
    toast("正在检查…");
    if (site.overview) site.overview.checking = true; /* so that it asks again soon */
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- one article ---------- */

function closeArticle(shelf) {
  shelf.article = null;
  const reader = shelfReader(shelf);
  reader.classList.remove("open");
  reader.replaceChildren(h("div", { class: "blank", "data-drag": true }, icon(shelf.kind),
    h("p", {}, shelf.kind === "blog" ? "选一篇博客开始读" : "选一条新闻看看")));
}

/* From anywhere in the program. */
function visitArticle(article) {
  if (article.service !== app.world) setWorld(article.service);
  if (article.kind === "news") site.view = "list";
  goTo(article.kind);
  void openArticle(article.entry_id, article.kind);
}

async function openArticle(entryId, kind) {
  const shelf = site[kind];
  const asked = shelf.opening = (shelf.opening || 0) + 1;
  markOpen(shelf, entryId);
  try {
    const article = await post("/api/site/change", { id: entryId, unread: false });
    if (asked !== shelf.opening || shelf !== site[kind]) return;
    shelf.article = article;
    shelf.language = article.translation ? "translation" : "original";
    keepCard(article);
    drawArticle(shelf);
    shelfReader(shelf).querySelector(".scroll").scrollTop = 0;
    if (site.overview) {
      const source = siteSource(kind);
      const known = [...shelf.items, ...site.overview.blogs, ...site.overview.news].find((item) => item.entry_id === entryId);
      if (known?.wasUnread) site.overview.unread[source] = Math.max(0, site.overview.unread[source] - 1);
      drawSiteBadges();
      drawShelfTools(shelf);
    }
  } catch (error) {
    toast(error.message, "error");
  }
}

function markOpen(shelf, entryId) {
  shelfList(shelf).querySelectorAll("[data-entry]").forEach((post) => {
    const open = post.dataset.date ? post.dataset.date === site.openDate : post.dataset.entry === entryId;
    post.setAttribute("aria-selected", String(open));
  });
}

/* The lists show the same article and have to say the same. */
function keepCard(article) {
  const shelf = site[article.kind];
  for (const item of [...shelf.items, ...(site.overview ? [...site.overview.blogs, ...site.overview.news] : [])]) {
    if (item.entry_id !== article.entry_id) continue;
    item.wasUnread = item.unread && !article.unread;
    for (const name of ["unread", "favorite", "title", "title_zh"]) item[name] = article[name];
  }
  const old = shelfList(shelf).querySelector(`.post[data-entry="${CSS.escape(article.entry_id)}"]`);
  const card = shelf.items.find((item) => item.entry_id === article.entry_id);
  if (old && card) old.replaceWith(articleNode(shelf, card));
}

/* Sends a change and shows the article as it is afterwards. */
async function changeArticle(article, values, path = "/api/site/change") {
  const changed = await post(path, { id: article.entry_id, ...values });
  const shelf = site[article.kind];
  keepCard(changed);
  if (shelf.article?.entry_id === article.entry_id) {
    shelf.article = changed;
    const box = shelfReader(shelf).querySelector(".scroll");
    const place = box?.scrollTop || 0;
    drawArticle(shelf);
    shelfReader(shelf).querySelector(".scroll").scrollTop = place;
  }
  return changed;
}

async function loveArticle(article) {
  try {
    const { favorite } = await changeArticle(article, { favorite: !article.favorite });
    article.favorite = favorite;
    if (app.viewer) {
      for (const item of app.viewer.items) item.favorite = favorite;
      drawHeart($("viewerHeart"), favorite);
    }
    if (favorite) toast("已收藏，照片会存一份小图到这台电脑");
    else toast("已取消收藏");
  } catch (error) {
    toast(error.message, "error");
  }
}

async function translateArticle(article, button) {
  button.disabled = true;
  button.lastChild.textContent = "正在翻译…";
  const shelf = site[article.kind];
  try {
    if (shelf.article?.entry_id === article.entry_id) shelf.language = "translation";
    await changeArticle(article, {}, "/api/site/translate");
  } catch (error) {
    if (shelf.article?.entry_id === article.entry_id) {
      shelf.language = article.translation ? "translation" : "original";
      drawArticle(shelf);
    }
    toast(error.message, "error", /API Key/.test(error.message) ? { label: "去填写", run: () => goTo("settings", "translate") } : null);
  }
}

async function keepArticle(article, size) {
  toast(size === "original" ? "正在保存原图…" : "正在保存照片…");
  try {
    await changeArticle(article, { keep: size });
    toast("照片已经保存到这台电脑");
  } catch (error) {
    toast(error.message, "error");
  }
}

/* For the menu of an open article and of the lists. */
function articleMenu(article) {
  const member = article.kind === "blog" && memberCalled(article.member_name, article.service);
  const details = article.body !== undefined;
  return [
    !details && { label: "打开", run: () => visitArticle(article) },
    { label: article.favorite ? "取消收藏" : "收藏", run: () => void loveArticle(article) },
    { label: article.unread ? "标为已读" : "标为未读", run: () => void markArticle(article) },
    "-",
    article.link && { label: "复制链接", run: () => void copyText(article.link) },
    article.link && { label: "在官网打开", run: () => openOutside(article.link) },
    details && article.pictures > 0 && "-",
    details && article.pictures > article.kept && { label: `保存照片到这台电脑（${article.pictures} 张）`, run: () => void keepArticle(article, "small") },
    details && article.pictures > 0 && { label: "保存原图", run: () => void keepArticle(article, "original") },
    "-",
    article.kind === "blog" && { label: `只看 ${article.member_name} 的博客`, run: () => openBlogOf(article.member_name, article.service) },
    member && { label: `看 ${member.name} 的消息`, run: () => void openChat(member) }
  ];
}

async function markArticle(article) {
  try {
    await changeArticle(article, { unread: !article.unread });
    await refreshSite(true);
  } catch (error) {
    toast(error.message, "error");
  }
}

function openBlogOf(name, world = app.world) {
  if (world !== app.world) setWorld(world);
  Object.assign(site.blog, { choice: name, filter: "", query: "", items: [] });
  $("blogSearch").value = "";
  goTo("blog");
}

/* Addresses in a text can be followed. */
const withLinks = (text) => text.split(/(https?:\/\/[^\s、。，）)」』】〉>]+)/).map((part, index) =>
  (index % 2 ? h("a", { href: part, target: "_blank", rel: "noopener" }, part) : part));

/* The body in one language, with the pictures where they belong. */
function articleBody(article, language) {
  const japanese = language === "original";
  const text = japanese ? article.body : article.translation;
  const photos = Object.entries(article.images).map(([number, url]) => ({
    type: "photo", article: article.entry_id, number: Number(number), id: `${article.entry_id}-${number}`,
    service_id: article.service, group_id: 0, author: article.member_name, text: articleTitle(article),
    file_url: url, favorite: article.favorite, published_at: article.published_at
  }));
  return text.split(/\[IMAGE_(\d+)\]/).flatMap((part, index) => {
    if (index % 2) {
      const position = photos.findIndex((photo) => photo.number === Number(part));
      return position < 0 ? [] : [h("figure", { class: "blog-photo" }, h("button", {
        type: "button", "aria-label": "看大图", onclick: () => openViewer(photos, position)
      }, h("img", { src: photos[position].file_url, alt: "", loading: "lazy", onerror: lostPicture })))];
    }
    return part.split(/\n{2,}/).map((item) => item.trim()).filter(Boolean)
      .map((item) => h("p", { lang: japanese ? "ja" : "zh-CN" }, withLinks(item)));
  });
}

function lostPicture(event) {
  event.target.closest("figure").replaceChildren(h("span", { class: "lost-picture" }, "这张照片暂时读不到"));
}

function drawArticle(shelf) {
  const { article } = shelf;
  const reader = shelfReader(shelf);
  const isBlog = article.kind === "blog";
  if (isBlog) {
    reader.style.setProperty("--member-a", article.colors[0]);
    reader.style.setProperty("--member-b", article.colors[1]);
  }
  reader.classList.add("open");
  const japanese = shelf.language === "original";
  const mode = h("div", { class: "segmented", role: "group", "aria-label": "显示的语言" },
    [["translation", "译文"], ["original", "原文"]].map(([language, label]) => h("button", {
      type: "button", "aria-pressed": String(shelf.language === language),
      onclick: () => { shelf.language = language; drawArticle(shelf); }
    }, label)));
  const heart = h("button", { type: "button", class: "icon-button heart-button", "aria-label": "收藏", onclick: () => void loveArticle(article) }, icon("heart"));
  drawHeart(heart, article.favorite);
  const place = reader.querySelector(".scroll")?.scrollTop || 0;
  const title = h("h1", { class: "blog-title", lang: !japanese && article.title_zh ? "zh-CN" : "ja" },
    (!japanese && article.title_zh) || article.title || "无题");
  const content = article.body
    ? h("div", { class: "blog-body" }, articleBody(article, shelf.language))
    : h("div", { class: "empty-note" }, "RSS 里没有这篇的正文，可以在官网看。");
  reader.replaceChildren(
    h("div", { class: "reader-head", "data-drag": true },
      article.translation ? mode : null,
      article.body && (!article.translation || article.outdated) ? h("button", {
        type: "button", class: "btn secondary", onclick: (event) => void translateArticle(article, event.currentTarget)
      }, icon("translate"), article.translation ? "原文改过了，重新翻译" : "翻译成中文") : null,
      h("span", { class: "reader-gap" }),
      heart,
      article.link ? h("a", { class: "btn secondary icon", href: article.link, target: "_blank", rel: "noopener" }, "在官网打开") : null,
      h("button", {
        type: "button", class: "icon-button", title: "更多", "aria-label": "更多",
        onclick: (event) => menuBelow(event.currentTarget, articleMenu(article))
      }, icon("more"))),
    h("div", { class: "scroll" }, isBlog ? blogArticle(article, title, content) : newsArticle(article, title, content)));
  reader.querySelector(".scroll").scrollTop = place;
}

const menuBelow = (button, items) => {
  const box = button.getBoundingClientRect();
  openMenu(items, box.left, box.bottom + 4);
};

/* As on the official site, in the colours of the member. */
function blogArticle(article, title, content) {
  return h("article", { class: "official-blog selectable" },
    h("div", { class: "blog-kicker" }, h("span", { class: "blog-roman" }, article.roman), h("span", { lang: "ja" }, article.member_name)),
    h("header", { class: "blog-title-row" },
      h("div", { class: "blog-title-meta" }, title, h("time", { class: "blog-date" }, articleDate(article))),
      article.link ? h("button", {
        type: "button", class: "blog-share", title: "复制链接", "aria-label": "复制链接", onclick: () => void copyText(article.link)
      }, icon("share")) : null),
    content, articleSteps(article));
}

function newsArticle(article, title, content) {
  const people = article.members.map(siteMember).filter(Boolean);
  return h("article", { class: "official-blog news selectable" },
    h("header", { class: "news-title" },
      h("div", { class: "news-kicker" }, h("span", {}, article.category_name), h("time", {}, articleDate(article))),
      title,
      people.length ? h("div", { class: "news-people" }, people.map((member) => h("button", {
        type: "button", title: `看 ${member.name} 的消息`, onclick: () => void openChat(member)
      }, avatar(member.avatar_url, member.name), h("span", { lang: "ja" }, member.name)))) : null),
    articleDates(article), content,
    article.links.length ? h("section", { class: "news-links" }, h("h2", {}, "文中的链接"),
      article.links.map((link) => h("a", { href: link.url, target: "_blank", rel: "noopener" },
        h("span", { lang: "ja" }, link.text), h("small", {}, new URL(link.url).hostname)))) : null,
    articleSteps(article));
}

function articleSteps(article) {
  const { newer, older } = article.neighbours;
  if (!newer && !older) return null;
  const step = (other, label, side) => (other ? h("button", {
    type: "button", class: side, onclick: () => void openArticle(other.entry_id, other.kind)
  }, h("small", {}, label), h("span", { lang: "ja" }, other.title || "无题")) : h("span"));
  return h("nav", { class: "article-steps" }, step(newer, "更新的一篇", "newer"), step(older, "更早的一篇", "older"));
}

/* ---------- dates and reminders ---------- */

const eventMoment = ({ day, time }) => new Date(`${day}T${time || "00:00"}:00+09:00`);
/* Until the end of the day, if only that is known. */
const isComing = (date) => (date.time ? eventMoment(date) > Date.now() : date.day >= today());
const reminderKey = (entryId, date) => `${entryId}|${date.day}|${date.time}`;

function articleDates(article) {
  const coming = article.dates.filter(isComing);
  if (!coming.length) return null;
  return h("section", { class: "news-dates" }, h("h2", {}, "文中的日期"),
    coming.map((date) => dateRow(date, article, article.reminders)));
}

/* What the announcement says about the date, unless that is only its title. */
function dateText(date, article) {
  const plain = (text) => plainName(text.normalize("NFKC"));
  const rest = plain(date.text).replace(plain(article.title), "");
  return /\p{L}{2}/u.test(rest) ? date.text : "";
}

/* In the list of all dates ("onclick") the day is above and the title has to be there. */
function dateRow(date, article, reminders, onclick = null) {
  const reminder = reminders.find((item) => item.id === reminderKey(article.entry_id, date));
  const words = h(onclick ? "button" : "div", onclick ? { type: "button", class: "date-words", onclick } : { class: "date-words" },
    h("span", { class: "date-day" }, onclick ? null : h("b", {}, niceDay(date.day)),
      date.time ? h("b", {}, date.time) : null, date.deadline ? h("em", {}, "截止") : null),
    onclick ? h("b", { class: "date-title", lang: "ja" }, articleTitle(article)) : null,
    h("span", { lang: "ja" }, onclick ? dateText(date, article) : date.text));
  return h("div", { class: "date-row" }, words, h("button", {
    type: "button", class: `icon-button bell ${reminder ? "on" : ""}`, "aria-label": "提醒我",
    title: reminder ? `会在 ${localTime(new Date(reminder.at * 1000))} 提醒` : "提醒我",
    onclick: (event) => menuBelow(event.currentTarget, reminderMenu(date, article, reminder))
  }, icon("bell")));
}

const localTime = (moment) =>
  `${moment.getMonth() + 1}/${moment.getDate()} ${pad(moment.getHours())}:${pad(moment.getMinutes())}`;

/* The times are those of this computer, not of Japan. */
function reminderMenu(date, article, reminder) {
  const moment = eventMoment(date);
  const before = (label, minutes) => [label, new Date(moment - minutes * 60000)];
  const at = (label, back, hour) => {
    const [year, month, day] = date.day.split("-").map(Number);
    return [label, new Date(year, month - 1, day - back, hour)];
  };
  const choices = date.time
    ? [before("到时间提醒", 0), before("提前 30 分钟", 30), before("提前 3 小时", 180), before("提前 1 天", 1440)]
    : [at("当天早上", 0, 8), at("前一天晚上", 1, 20), at("提前 3 天", 3, 12)];
  const open = choices.filter(([, time]) => time > Date.now());
  return [
    ...open.map(([label, time]) => ({
      label, key: localTime(time), checked: reminder?.at * 1000 === time.getTime(),
      run: () => void setReminder(article, { id: article.entry_id, day: date.day, time: date.time, text: date.text, at: time.toISOString() }, time)
    })),
    !open.length && !reminder && { label: "已经来不及提醒了", disabled: true },
    "-", reminder && { label: "取消提醒", run: () => void setReminder(article, { remove: reminder.id }) }
  ];
}

async function setReminder(article, values, time = null) {
  try {
    await post("/api/site/reminder", values);
    toast(time ? `会在 ${localTime(time)} 用桌面通知提醒` : "已取消提醒");
    await refreshSite(true);
    if (site.news.article) await changeArticle(site.news.article, {});
    if (app.page === "news" && site.view === "schedule") await loadSchedule();
  } catch (error) {
    toast(error.message, "error");
  }
}

async function loadSchedule() {
  const world = app.world;
  const data = await localApi(siteUrl("schedule", { service: world }));
  if (world !== app.world || site.view !== "schedule") return;
  site.schedule = data;
  drawSchedule();
}

function drawSchedule() {
  const data = site.schedule;
  const list = $("newsShelf");
  const place = list.scrollTop;
  const nodes = [];
  let day = "";
  const wanted = {
    deadline: (item) => item.deadline,
    mine: (item) => item.article.members.length,
    reminded: (item) => data.reminders.some((reminder) => reminder.id === reminderKey(item.article.entry_id, item))
  }[site.scheduleFilter] || (() => true);
  const coming = data.items.filter(isComing);
  for (const item of coming.filter((one) => wanted(one) && (!site.news.choice || one.article.category === site.news.choice))) {
    if (item.day !== day) {
      day = item.day;
      nodes.push(h("h2", {}, dayFromNow(day)));
    }
    const key = `${item.article.entry_id}|${item.day}|${item.time}`;
    const row = dateRow(item, item.article, data.reminders, () => {
      site.openDate = key;
      void openArticle(item.article.entry_id, "news");
    });
    Object.assign(row.dataset, { entry: item.article.entry_id, date: key });
    nodes.push(row);
  }
  list.replaceChildren(...(nodes.length ? nodes : [h("div", { class: "empty-note" },
    coming.length ? "没有符合的日程" : "新闻里提到的日期会按先后排在这里，比如抽选截止和播出时间。")]));
  list.scrollTop = place;
  markOpen(site.news, site.news.article?.entry_id);
}

function dayFromNow(day) {
  const distance = Math.round((new Date(`${day}T00:00:00Z`) - new Date(`${today()}T00:00:00Z`)) / 86400000);
  return `${niceDay(day)} · ${["今天", "明天", "后天"][distance] || `${distance} 天后`}`;
}

/* ---------- for the other pages ---------- */

const homeSection = (title, link, run, ...content) => h("section", { class: "home-block" },
  h("header", {}, h("h2", {}, title), h("button", { type: "button", class: "link", onclick: run }, link)), ...content);

function blogBlock() {
  const blogs = site.overview?.blogs.slice(0, 4) || [];
  return blogs.length ? homeSection("博客", "全部博客", () => goTo("blog"),
    h("div", { class: "lines" }, blogs.map((article) => articleLine(article)))) : null;
}

function newsBlock() {
  const news = site.overview?.news.slice(0, 5) || [];
  return news.length ? homeSection("官方新闻", "全部新闻", () => { site.view = "list"; goTo("news"); },
    h("div", { class: "lines" }, news.map((article) => articleLine(article)))) : null;
}

function upcomingBlock() {
  const upcoming = (site.overview?.upcoming || []).filter(isComing)
    .filter((item, index, all) => all.findIndex((other) => other.day === item.day && other.article.entry_id === item.article.entry_id) === index)
    .slice(0, 4);
  return upcoming.length ? homeSection("接下来", "全部日程", () => { site.view = "schedule"; goTo("news"); },
    h("div", { class: "lines" }, upcoming.map((item) => {
      const [, month, day] = item.day.split("-").map(Number);
      return h("button", { type: "button", class: "coming", onclick: () => visitArticle(item.article) },
        h("span", { class: "coming-day" }, h("b", {}, String(day)), h("small", {}, `${month}月`)),
        h("span", { class: "coming-words" }, h("b", { lang: "ja" }, articleTitle(item.article)),
          h("span", { lang: "ja" }, [item.time, item.deadline ? "截止" : "", dateText(item, item.article) || item.article.category_name].filter(Boolean).join(" · "))));
    }))) : null;
}

/* One article in a list of another page. */
function articleLine(article, note = "") {
  const isBlog = article.kind === "blog";
  return h("button", { type: "button", class: `blog-line ${article.unread ? "fresh" : ""}`, "data-entry": article.entry_id, onclick: () => visitArticle(article) },
    isBlog && article.pictures ? h("img", { src: thumbOf(article), alt: "", loading: "lazy", onerror: (event) => event.target.remove() }) : null,
    h("div", {}, h("b", { lang: article.title_zh ? "zh-CN" : "ja" }, articleTitle(article)),
      h("span", { lang: "ja" }, [note, isBlog ? article.member_name : article.category_name, articleShortDate(article)].filter(Boolean).join(" · "))));
}

/* Found by the articles that are on some page right now. */
function articleOf(entryId) {
  return [
    site.blog.article, site.news.article, ...site.blog.items, ...site.news.items,
    ...(site.overview ? [...site.overview.blogs, ...site.overview.news] : []),
    ...(site.schedule?.items || []).map((item) => item.article), ...site.elsewhere || []
  ].find((article) => article?.entry_id === entryId);
}

async function findArticles(text) {
  const found = await Promise.all(["blog", "news"].map((kind) =>
    localApi(siteUrl("articles", { source: siteSource(kind), q: text, limit: 3 }))));
  return found.flatMap(({ articles }) => articles);
}

/* ---------- settings ---------- */

const ARTICLE_STATES = {
  pending: "等待处理", processing: "正在处理", archived: "已收好", sent: "已发到 Telegram",
  failed: "没有处理成功", uncertain: "不确定 Telegram 有没有收到"
};
const CHECK_INTERVALS = { 300: "每 5 分钟", 600: "每 10 分钟", 1800: "每半小时", 3600: "每小时", 10800: "每 3 小时" };

async function refreshSiteSettings(fill = false) {
  try {
    site.settings = await localApi("/api/blog/status");
    drawSiteSettings(fill);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* Only drawn again if it changes, so that it can be used with the keyboard. */
function drawSiteMatrix(sources, states) {
  const shown = JSON.stringify([sources, Object.values(states).map((state) => [state.error, state.count])]);
  if ($("siteMatrix").dataset.shown === shown) return;
  $("siteMatrix").dataset.shown = shown;
  const focused = $("siteMatrix").contains(document.activeElement) && document.activeElement.getAttribute("aria-label");
  $("siteMatrix").replaceChildren(
    h("div", { class: "matrix-head" }, h("span"), Object.values(SOURCE_FLAGS).map((label) => h("b", {}, label))),
    ...Object.entries(sources).map(([source, flags]) => {
      const state = states[source] || {};
      const note = !flags.receive ? "" : state.error || (state.count ? `RSS 里有 ${state.count} 篇` : "");
      return h("div", { class: "matrix-row" },
        h("span", { class: state.error && flags.receive ? "bad" : "" }, SOURCE_NAMES[source], note ? h("small", {}, note) : null),
        Object.entries(SOURCE_FLAGS).map(([flag, label]) => h("label", {}, h("input", {
          type: "checkbox", checked: flags[flag], disabled: flag !== "receive" && !flags.receive,
          "aria-label": `${SOURCE_NAMES[source]}：${label}`,
          onchange: (event) => void saveSite({ sources: { [source]: { [flag]: event.target.checked } } })
        }))));
    }));
  if (focused) $("siteMatrix").querySelector(`[aria-label="${focused}"]`)?.focus();
}

function drawSiteSettings(fill = false) {
  const status = site.settings;
  const { settings } = status;
  $("siteEnabled").checked = settings.enabled === true;
  $("siteCheck").disabled = !settings.enabled || status.cycle_running;
  const checked = status.last_cycle_finished ? shortTimeHere(status.last_cycle_finished) : "";
  $("siteState").textContent = settings.error || (!settings.enabled ? "已关闭"
    : status.cycle_running ? "正在检查…" : checked ? `上次检查 ${checked}` : "准备检查");
  drawSiteRecords(status.entries || []);
  if (settings.error) return;
  drawSiteMatrix(settings.sources, status.sources || {});
  $("siteSubscribed").checked = settings.subscribed_only;
  $("sitePng").checked = settings.render_png;
  const intervals = { ...CHECK_INTERVALS };
  const seconds = settings.poll_interval_seconds;
  intervals[seconds] ||= `每 ${Math.round(seconds / 60)} 分钟`;
  $("siteInterval").replaceChildren(...Object.entries(intervals).map(([value, label]) => h("option", { value }, label)));
  $("siteInterval").value = String(seconds);
  $("sitePictures").value = settings.pictures;
  $("siteTheme").value = settings.theme;
  $("siteTheme").disabled = !settings.render_png;
  $("siteKey").placeholder = settings.server_key_set ? "已保存，留空就不改" : "服务器没有要求就留空";
  if (fill) {
    $("siteServer").value = settings.server;
    $("siteExtra").value = settings.extra_urls.join("\n");
    $("siteKey").value = "";
  }
}

const shortTimeHere = (value) => {
  const moment = new Date(value);
  return moment.toDateString() === new Date().toDateString()
    ? `${pad(moment.getHours())}:${pad(moment.getMinutes())}` : localTime(moment);
};

function drawSiteRecords(records) {
  const shown = records.slice(0, 12);
  $("siteRecords").replaceChildren(...(shown.length ? shown.map((record) => h("div", { class: "site-record" },
    h("button", { type: "button", onclick: () => visitArticle({ entry_id: record.entry_id, service: record.source.split(":")[0], kind: record.source.split(":")[1] }) },
      h("b", { lang: "ja" }, record.title || "无题"),
      h("small", {}, [record.member_name, ARTICLE_STATES[record.status], record.page_count ? `长图 ${record.page_count} 张` : ""].filter(Boolean).join(" · ")),
      record.last_error ? h("small", { class: "bad" }, record.last_error) : null),
    ["failed", "uncertain"].includes(record.status) ? h("button", { type: "button", class: "btn secondary", onclick: () => void retryArticle(record) }, "重试") : null))
    : [h("p", { class: "hint" }, "开始接收以后，新文章的处理情况会列在这里。")]));
}

async function retryArticle(record) {
  const unsure = record.status === "uncertain";
  if (unsure && !await appConfirm("Telegram 可能已经收到这一篇。请先确认频道里没有，再重试，否则会重复。仍要重试吗？")) return;
  try {
    site.settings = await post("/api/blog/retry", { entry_id: record.entry_id, force_uncertain: unsure });
    drawSiteSettings();
  } catch (error) {
    toast(error.message, "error");
  }
}

async function saveSite(values, fill = false) {
  try {
    site.settings = await post("/api/site/settings", values);
    drawSiteSettings(fill);
    if (site.overview) site.overview.enabled = site.settings.settings.enabled;
    return true;
  } catch (error) {
    toast(error.message, "error");
    $("siteMatrix").dataset.shown = "";
    await refreshSiteSettings();
    return false;
  }
}

async function tryServer() {
  const button = $("siteTry");
  button.disabled = true;
  $("siteResults").replaceChildren(h("p", { class: "hint" }, "正在读取四个来源…"));
  try {
    const { results } = await post("/api/site/try-server", { server: $("siteServer").value, server_key: $("siteKey").value });
    $("siteResults").replaceChildren(...results.map((result) => h("p", { class: result.error ? "bad" : "good" },
      h("b", {}, SOURCE_NAMES[result.source]),
      h("span", { lang: "ja" }, result.error || `${result.count} 篇 · ${result.seconds} 秒 · 最新：${result.newest}`))));
  } catch (error) {
    $("siteResults").replaceChildren(h("p", { class: "bad" }, error.message));
  } finally {
    button.disabled = false;
  }
}

function connectSite() {
  for (const kind of ["blog", "news"]) {
    let timer = 0;
    $(`${kind}Search`).addEventListener("input", () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        site[kind].query = $(`${kind}Search`).value.trim();
        void loadShelf(site[kind]);
      }, 250);
    });
    $(`${kind}Choice`).addEventListener("change", (event) => { site[kind].choice = event.target.value; showShelf(site[kind]); });
    $(`${kind}More`).addEventListener("click", (event) => menuBelow(event.currentTarget, shelfMenu(site[kind])));
    const list = shelfList(site[kind]);
    list.addEventListener("scroll", () => {
      if (list.scrollHeight - list.scrollTop - list.clientHeight < 600) void moreArticles(site[kind]);
    }, { passive: true });
  }
  $("newsView").addEventListener("click", (event) => {
    if (!event.target.dataset.view || event.target.dataset.view === site.view) return;
    site.view = event.target.dataset.view;
    drawShelfTools(site.news);
    $("newsShelf").scrollTop = 0;
    void (site.view === "schedule" ? loadSchedule() : loadShelf(site.news)).catch((error) => toast(error.message, "error"));
  });
  $("siteEnabled").addEventListener("change", (event) => void saveSite({ enabled: event.target.checked }));
  $("siteSubscribed").addEventListener("change", (event) => void saveSite({ subscribed_only: event.target.checked }));
  $("sitePng").addEventListener("change", (event) => void saveSite({ render_png: event.target.checked }));
  $("siteInterval").addEventListener("change", (event) => void saveSite({ poll_interval_seconds: Number(event.target.value) }));
  $("sitePictures").addEventListener("change", (event) => void saveSite({ pictures: event.target.value }));
  $("siteTheme").addEventListener("change", (event) => void saveSite({ theme: event.target.value }));
  $("siteCheck").addEventListener("click", () => void checkSite().then(() => refreshSiteSettings()));
  $("siteTry").addEventListener("click", () => void tryServer());
  $("siteSave").addEventListener("click", async () => {
    const values = { server: $("siteServer").value, extra_urls: $("siteExtra").value };
    if ($("siteKey").value) values.server_key = $("siteKey").value;
    if (await saveSite(values, true)) toast("已保存");
  });
}
