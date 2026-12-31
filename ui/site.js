/* The blogs and the official news: their two pages, what the other pages show
   of them, and their settings.  Uses the helpers of app.js. */

const SITE_PAGE = 40;
const SITE_REFRESH_SECONDS = 30;
const ARTICLE_LANGUAGE_STORAGE = "sakamichi-article-language";
const MOST_ROUNDS = 3; /* without finding anything, before the user is asked */
const SOURCE_NAMES = {
  "nogizaka:blog": "乃木坂46 博客", "hinatazaka:blog": "日向坂46 博客",
  "nogizaka:news": "乃木坂46 新闻", "hinatazaka:news": "日向坂46 新闻"
};
const SOURCE_FLAGS = { receive: "接收", notify: "通知", translate: "翻译", telegram: "Telegram", qq: "QQ" };
const NEWS_CATEGORIES = { media: "媒体出演", live: "演出活动", release: "发行", goods: "周边", other: "其他" };

/* "next" is where this computer has more, and "older" says that the official site has. */
const newShelf = (kind) => ({
  kind, items: [], next: "", last: "", older: false, whole: false, since: "", trouble: "", rounds: 0, stale: false,
  busy: false, asked: 0, article: null, language: "", query: "", filter: "", choice: "", place: ""
});
const site = {
  blog: newShelf("blog"), news: newShelf("news"), overview: null, loaded: 0,
  view: "list", settings: null,
  forStudio: "" /* the article that the page for long pictures is to open */
};

const siteSource = (kind) => `${app.world}:${kind}`;
const siteUrl = (path, values) => `/api/site/${path}?${new URLSearchParams(values)}`;
const shelfList = (shelf) => $(shelf.kind === "blog" ? "blogShelf" : "newsShelf");
const shelfReader = (shelf) => $(shelf.kind === "blog" ? "reader" : "newsReader");
const articleTitle = (article) => article.title_zh || article.title || "无题";
/* News has a date and no time. */
const articleDate = (article) => {
  const then = tokyo(article.published_at);
  if (!then) return "";
  return article.kind === "news" ? then.day.replaceAll("-", ".") : `${then.day.replaceAll("-", ".")} ${then.time}`;
};
const articleShortDate = (article, list = false) => {
  if (article.kind === "blog") return list ? shortTime(article.published_at).replace(/^昨天 .*/, "昨天") : shortTime(article.published_at);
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

/* ---------- pictures from the official sites ---------- */

/* They take their time, and a window only talks about six things at once with the program.
   So a few are asked for at a time, those of the open article first: it would not even
   open while a whole list is waiting for its small pictures. */
const PICTURES_AT_ONCE = 4;
const THUMBS_AT_ONCE = 2;
const FOR_LIST = 1000; /* the photos of an article come in their order before that */
const NOTHING_YET = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E"; /* without a source it gets a frame */
const gallery = { waiting: [], loading: new Map(), here: new Set(), due: 0 };
const nearby = new IntersectionObserver((seen) => {
  for (const { target, isIntersecting } of seen) {
    if (!isIntersecting) continue;
    nearby.unobserve(target);
    askPicture(target.wanted);
  }
}, { rootMargin: "500px", scrollMargin: "500px" });

function askPicture(wanted) {
  gallery.waiting.push(wanted);
  gallery.due ||= window.setTimeout(nextPictures, 0);
}

function nextPictures() {
  gallery.due = 0;
  /* Nobody looks at what has left the page. */
  for (const [image, { done }] of gallery.loading) if (!image.isConnected) { image.src = NOTHING_YET; done(false); }
  gallery.waiting = gallery.waiting.filter(({ image }) => image.isConnected).sort((a, b) => a.rank - b.rank);
  while (gallery.waiting.length && gallery.loading.size < PICTURES_AT_ONCE) {
    const small = [...gallery.loading.values()].filter(({ rank }) => rank >= FOR_LIST).length;
    if (gallery.waiting[0].rank >= FOR_LIST && small >= THUMBS_AT_ONCE) return;
    const wanted = gallery.waiting.shift();
    const { image, url } = wanted;
    wanted.done = (arrived) => {
      image.onload = image.onerror = null;
      gallery.loading.delete(image);
      gallery.due ||= window.setTimeout(nextPictures, 0);
      if (arrived) gallery.here.add(url);
      if (image.isConnected) wanted.then?.(arrived);
    };
    gallery.loading.set(image, wanted);
    image.onload = () => wanted.done(true);
    image.onerror = () => wanted.done(false);
    image.src = url;
  }
}

/* "then" learns whether it has arrived. */
function sitePicture(url, rank, then, attributes = {}) {
  const image = h("img", { alt: "", ...attributes });
  if (gallery.here.has(url)) { /* the window still has it */
    image.onerror = () => then?.(false);
    image.src = url;
    return image;
  }
  image.src = NOTHING_YET;
  image.wanted = { image, url, rank, then };
  if (rank < FOR_LIST) askPicture(image.wanted);
  else nearby.observe(image);
  return image;
}

const thumbPicture = (article, attributes) => {
  const image = sitePicture(siteUrl("thumb", { id: article.entry_id }), FOR_LIST,
    (arrived) => { if (!arrived) image.remove(); }, attributes);
  return image;
};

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
  if (app.page === "blog" || app.page === "news") {
    const shelf = site[app.page];
    drawShelfTools(shelf);
    drawFront(shelf);
    /* Somebody reading further down is not disturbed, and sees it when back at the top. */
    if (changed) shelf.stale = true;
    if (shelf.stale && shelfList(shelf).scrollTop < 40) await loadShelf(shelf, true);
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
  Object.assign(site, { blog: newShelf("blog"), news: newShelf("news"), overview: null, loaded: 0, settings });
  resetPlan();
  for (const shelf of [site.blog, site.news]) {
    $(`${shelf.kind}Search`).value = "";
    $(`${shelf.kind}SearchBox`).hidden = true;
    $(`${shelf.kind}Find`).setAttribute("aria-pressed", "false");
    shelfList(shelf).replaceChildren();
    closeArticle(shelf);
  }
  drawSiteBadges();
}

async function openSitePage(kind) {
  const shelf = site[kind];
  drawShelfTools(shelf);
  try {
    if (isSchedule(shelf)) await loadPlan();
    else if (!shelf.items.length) await loadShelf(shelf);
    /* Read while the schedule was on the page. */
    else if (!shelfList(shelf).children.length) drawArticles(shelf);
    await refreshSite(true);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- the lists ---------- */

const SHELF_FILTERS = { unread: "未读", favorite: "收藏" };
const MINE = "@mine"; /* chosen like a member or a category */
const isSchedule = (shelf) => shelf.kind === "news" && site.view === "schedule";

function drawShelfTools(shelf) {
  const { kind } = shelf;
  const unread = site.overview?.unread[siteSource(kind)] || 0;
  const planned = isSchedule(shelf);
  $(`${kind}Chips`).replaceChildren(...Object.entries(SHELF_FILTERS).map(([filter, label]) => h("button", {
    type: "button", "aria-pressed": String(shelf.filter === filter),
    onclick: () => {
      shelf.filter = shelf.filter === filter ? "" : filter;
      drawShelfTools(shelf);
      showShelf(shelf);
    }
  }, filter === "unread" && unread ? `${label} ${unread}` : label)));
  const select = $(`${kind}Choice`);
  const options = kind === "blog"
    ? (site.overview?.authors || []).map((author) => [author.name, author.count ? `${author.name}（${author.count}）` : author.name])
    : Object.entries(NEWS_CATEGORIES);
  if (shelf.choice && shelf.choice !== MINE && !options.some(([value]) => value === shelf.choice)) options.unshift([shelf.choice, shelf.choice]);
  options.unshift(["", kind === "blog" ? "所有成员" : "所有类别"], [MINE, "我的成员"]);
  if (select.dataset.options !== JSON.stringify(options)) {
    select.dataset.options = JSON.stringify(options);
    select.replaceChildren(...options.map(([value, label]) => h("option", { value }, label)));
  }
  select.value = shelf.choice;
  if (kind === "news") {
    press($("newsView"), "view", site.view);
    $("newsFind").hidden = planned;
    if (planned) $("newsSearchBox").hidden = true;
    for (const id of ["newsTools", "newsShelf", "newsReader"]) $(id).hidden = planned;
    for (const id of ["planSide", "plan"]) $(id).hidden = !planned;
  }
}

/* The field to search in only takes its place while it is needed. */
function findInShelf(shelf, open) {
  const { kind } = shelf;
  if (open && isSchedule(shelf)) return;
  $(`${kind}SearchBox`).hidden = !open;
  $(`${kind}Find`).setAttribute("aria-pressed", String(open));
  if (open) $(`${kind}Search`).focus();
  else if (shelf.query) {
    $(`${kind}Search`).value = shelf.query = "";
    void loadShelf(shelf);
  }
}

/* After something else was chosen above the list. */
function showShelf(shelf) {
  shelfList(shelf).scrollTop = 0;
  void loadShelf(shelf);
}

/* "quietly" replaces the list only once the new one is here. */
async function loadShelf(shelf, quietly = false) {
  const { kind } = shelf;
  const asked = ++shelf.asked;
  shelf.busy = false;
  if (!quietly) shelfList(shelf).scrollTop = 0;
  try {
    const shown = quietly && shelfList(shelf).scrollTop > 40 ? Math.min(200, shelf.items.length) : 0;
    const data = await localApi(siteUrl("articles", shelfQuery(shelf, shown > SITE_PAGE ? { limit: shown } : {})));
    if (asked !== shelf.asked || shelf !== site[kind]) return;
    shelf.items = [];
    shelf.rounds = 0;
    shelf.stale = false;
    takeArticles(shelf, data);
    drawArticles(shelf);
    void moreArticles(shelf); /* a short list does not scroll */
  } catch (error) {
    toast(error.message, "error");
  }
}

const shelfQuery = (shelf, more = {}) => ({
  source: siteSource(shelf.kind), limit: SITE_PAGE,
  ...(shelf.query ? { q: shelf.query } : {}),
  ...(shelf.filter ? { [shelf.filter]: 1 } : {}),
  ...(shelf.choice === MINE ? { mine: 1 } : shelf.choice ? { [shelf.kind === "blog" ? "member" : "category"]: shelf.choice } : {}),
  ...more
});

function takeArticles(shelf, { articles, next, last, older, whole, since, trouble = "" }) {
  shelf.items.push(...articles);
  shelf.rounds = articles.length ? 0 : shelf.rounds + 1;
  Object.assign(shelf, { next, last, older, whole, since, trouble });
}

/* When the end of the list comes near.  What this computer does not have is read from the
   official site, so that no blog is missing in between and the first one can be reached. */
async function moreArticles(shelf, wanted = false) {
  const list = shelfList(shelf);
  const near = list.clientHeight && list.scrollHeight - list.scrollTop - list.clientHeight < 600;
  if (shelf.busy || isSchedule(shelf) || (!wanted && !near) || (!shelf.next && !shelf.older)) return;
  if (!shelf.next && !wanted && (shelf.trouble || shelf.rounds >= MOST_ROUNDS || (!shelf.items.length && !site.overview?.enabled))) return;
  shelf.busy = true;
  const { asked } = shelf;
  let again = false;
  try {
    const reading = shelf.next ? localApi(siteUrl("articles", shelfQuery(shelf, { before: shelf.next }))) : post("/api/site/older", {
      source: siteSource("blog"), limit: SITE_PAGE, before: shelf.last,
      ...(shelf.choice === MINE ? { mine: true } : { member: shelf.choice })
    });
    drawEnd(shelf);
    const data = await reading;
    if (asked !== shelf.asked || shelf !== site[shelf.kind]) return;
    if (wanted) shelf.rounds = 0;
    ({ again } = data);
    takeArticles(shelf, data);
    list.querySelector(".empty-note")?.remove();
    list.append(...data.articles.map((article) => articleNode(shelf, article)));
  } catch (error) {
    if (asked === shelf.asked) shelf.trouble = error.message;
  } finally {
    if (asked === shelf.asked) {
      shelf.busy = false;
      drawEnd(shelf);
    }
  }
  if (asked !== shelf.asked) return;
  if (again) await loadShelf(shelf, true);
  else if (!shelf.trouble) await moreArticles(shelf);
}

function drawEnd(shelf) {
  const list = shelfList(shelf);
  list.querySelectorAll(".shelf-end").forEach((end) => end.remove());
  if (!shelf.items.length && !shelf.busy) {
    if (!list.querySelector(".empty-note")) list.append(emptyShelf(shelf));
    if (!shelf.older || !site.overview?.enabled) return;
  }
  list.append(...endOfShelf(shelf));
}

function drawArticles(shelf) {
  const list = shelfList(shelf);
  if (isSchedule(shelf)) return;
  const place = list.scrollTop;
  list.replaceChildren(...shelf.items.map((article) => articleNode(shelf, article)));
  drawEnd(shelf);
  list.scrollTop = place;
  drawFront(shelf);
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
        h("time", {}, articleShortDate(article, true))),
      h("b", { lang: "ja" }, article.title || "无题"),
      article.title_zh && article.title_zh !== article.title ? h("small", {}, article.title_zh) : null,
      names.length ? h("div", { class: "post-people" }, names.slice(0, 5).map((member) => avatar(member.avatar_url, member.name)),
        h("span", { lang: "ja" }, names.length === 1 ? names[0].name : `${names.length} 位我的成员`)) : null),
    isBlog && article.pictures ? thumbPicture(article, { class: "post-picture" }) : null);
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
      h("button", { type: "button", class: "btn", onclick: () => goTo("settings", "receive") }, "看看设置"));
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
    ...(isSchedule(shelf) ? ["-", ...planMenu(), "-"] : []),
    { label: "现在检查有没有更新", disabled: !site.overview?.enabled, run: () => void checkSite() },
    shelf.kind === "blog" && mine && {
      label: "收齐我的成员的全部博客…", disabled: Boolean(collecting.status?.job), run: collectMine
    },
    shelf.kind === "blog" && {
      label: "照片打包成 ZIP…", run: () => void openPack({ kind: "blogs", name: shelf.choice === MINE ? "" : shelf.choice })
    },
    "-", { label: "博客和新闻的设置", run: () => goTo("settings", "receive") }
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
  void finishWriting();
  shelf.article = null;
  shelf.opening = (shelf.opening || 0) + 1; /* one that is still on its way does not open any more */
  noteWay();
  const reader = shelfReader(shelf);
  reader.classList.remove("open");
  reader.dataset.front = "";
  markOpen(shelf, "");
  drawFront(shelf);
}

/* From anywhere in the program. */
function visitArticle(article) {
  if (article.service !== app.world) setWorld(article.service);
  if (article.kind === "news") site.view = "list";
  goTo(article.kind);
  void openArticle(article.entry_id, article.kind);
}

/* How translated articles are read, as it was chosen the last time. */
const ARTICLE_LANGUAGES = { both: "双语", translation: "译文", original: "原文" };
const articleLanguage = () => {
  const chosen = localStorage.getItem(ARTICLE_LANGUAGE_STORAGE);
  return chosen in ARTICLE_LANGUAGES ? chosen : "translation";
};

function readArticleIn(shelf, language) {
  localStorage.setItem(ARTICLE_LANGUAGE_STORAGE, language);
  const box = shelfReader(shelf).querySelector(".scroll");
  const top = box.getBoundingClientRect().top;
  /* The line that is read stays where it is. */
  const line = box.scrollTop > 120 && [...box.querySelectorAll("[data-row]")].find((item) => item.getBoundingClientRect().bottom > top + 8);
  const above = line && line.getBoundingClientRect().top;
  shelf.language = language;
  drawArticle(shelf);
  const after = line && shelfReader(shelf).querySelector(`[data-row="${line.dataset.row}"]`);
  if (after) shelfReader(shelf).querySelector(".scroll").scrollTop += after.getBoundingClientRect().top - above;
}

async function openArticle(entryId, kind) {
  await finishWriting();
  const shelf = site[kind];
  const asked = shelf.opening = (shelf.opening || 0) + 1;
  markOpen(shelf, entryId);
  showPart();
  try {
    const article = await post("/api/site/change", { id: entryId, unread: false });
    if (asked !== shelf.opening || shelf !== site[kind]) return;
    shelf.article = article;
    noteWay();
    shelf.language = article.translation ? articleLanguage() : "original";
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
    const open = post.dataset.entry === entryId;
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
    if (writing.shelf === shelf) return changed; /* what is being written stays */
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
  if (article.edited && !await appConfirm("重新翻译会换掉改过的译文。")) return;
  if (button) {
    button.disabled = true;
    button.lastChild.textContent = "正在翻译…";
  } else toast("正在重新翻译…");
  const shelf = site[article.kind];
  try {
    if (shelf.article?.entry_id === article.entry_id) shelf.language = articleLanguage();
    await changeArticle(article, button ? {} : { again: true }, "/api/site/translate");
    if (!button) toast("换成了新的译文");
  } catch (error) {
    if (shelf.article?.entry_id === article.entry_id) {
      shelf.language = article.translation ? articleLanguage() : "original";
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
function articleMenu(article, row = "") {
  const member = article.kind === "blog" && memberCalled(article.member_name, article.service);
  const details = article.body !== undefined;
  const more = [
    details && article.pictures > article.kept && { label: `保存照片到这台电脑（${article.pictures} 张）`, run: () => void keepArticle(article, "small") },
    details && article.pictures > 0 && { label: "保存全部原图", run: () => void keepArticle(article, "original") },
    "-",
    article.kind === "blog" && { label: `只看 ${article.member_name} 的博客`, run: () => openBlogOf(article.member_name, article.service) },
    member && { label: `看 ${member.name} 的消息`, run: () => void openChat(member) }
  ];
  return [
    !details && { label: "打开", run: () => visitArticle(article) },
    { label: article.favorite ? "取消收藏" : "收藏", run: () => void loveArticle(article) },
    { label: article.unread ? "标为已读" : "标为未读", run: () => void markArticle(article) },
    "-",
    article.link && { label: "复制链接", run: () => void copyText(article.link) },
    article.link && { label: "在官网打开", run: () => openOutside(article.link) },
    article.kind === "blog" && { label: "做成长图", run: () => toStudio(article) },
    article.kind === "blog" && article.pictures > 0 && { label: `照片打包成 ZIP（${article.pictures} 张原图）`, run: () => void packArticle(article) },
    details && article.body && {
      label: row ? (article.translation ? "改这句译文" : "写这句的译文") : article.translation ? "改译文" : "自己写译文",
      run: () => writeArticle(site[article.kind], row)
    },
    details && article.translation && { label: "重新翻译", run: () => void translateArticle(article) },
    details && article.edited && { label: article.had_translation ? "恢复自动译文" : "删掉自己写的译文", run: () => void unwriteArticle(article) },
    "-", more.some((item) => item && item !== "-") && { label: "更多", more }
  ];
}

/* The page for long pictures asks for the article itself, as it may have to load first. */
function toStudio(article) {
  site.forStudio = article.entry_id;
  goTo("studio", "blog");
}

function articleWaits() {
  return Boolean(site.forStudio);
}

/* The words of an article were changed there. */
function articleWritten(article) {
  const shelf = site[article.kind];
  keepCard(article);
  if (shelf.article?.entry_id !== article.entry_id || writing.shelf === shelf) return;
  shelf.article = article;
  shelf.language = article.translation ? articleLanguage() : "original";
  drawArticle(shelf);
}

function articleForStudio() {
  const wanted = site.forStudio;
  site.forStudio = "";
  return wanted;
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

const articlePhotos = (article) => Object.entries(article.images).map(([number, url]) => ({
  type: "photo", article: article.entry_id, number: Number(number), id: `${article.entry_id}-${number}`,
  service_id: article.service, group_id: 0, author: article.member_name, text: articleTitle(article),
  file_url: url, favorite: article.favorite, published_at: article.published_at
}));

/* The body line by line, with the pictures where they belong.  The empty lines are where
   the author has left them, as on the official site.  "both" has each line in Japanese
   with its translation below it. */
function articleBody(article, language) {
  const photos = articlePhotos(article);
  const body = h("div", { class: `blog-body ${language}` });
  let paragraph = null;
  let gap = 0;
  const add = (node) => {
    node.style.setProperty("--gap", body.firstChild ? gap : 0);
    body.append(node);
    gap = 0;
  };
  article.rows.forEach((row, index) => {
    gap = Math.max(gap, row.gap);
    if (row.photo) {
      const position = photos.findIndex((photo) => photo.number === row.photo);
      if (position >= 0) add(blogPhoto(photos, position));
      paragraph = null;
    } else if (language === "both") {
      add(h("div", { class: "blog-pair", "data-row": index }, h("p", { lang: "ja" }, withLinks(row.ja)),
        row.zh ? h("p", { lang: "zh-CN" }, withLinks(row.zh)) : null));
    } else {
      const text = language === "original" ? row.ja : row.zh;
      if (!text) return;
      const line = h("span", { "data-row": index }, withLinks(text));
      if (paragraph && !gap) { paragraph.append("\n", line); return; }
      paragraph = h("p", { lang: language === "original" ? "ja" : "zh-CN" }, line);
      add(paragraph);
    }
  });
  return body;
}

function blogPhoto(photos, position) {
  const { file_url: url, number: place } = photos[position];
  const figure = Object.assign(h("figure", { class: "blog-photo" }), { shown: photos[position] });
  const show = () => {
    const arrived = (here) => {
      figure.classList.remove("arriving");
      if (!here) figure.replaceChildren(h("div", { class: "lost-picture" }, "这张照片暂时读不到",
        h("button", { type: "button", class: "btn secondary", onclick: show }, "再试一次")));
    };
    figure.classList.toggle("arriving", !gallery.here.has(url));
    figure.replaceChildren(h("button", { type: "button", "aria-label": "看大图", onclick: () => openViewer(photos, position) },
      sitePicture(url, place, arrived)));
  };
  show();
  return figure;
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
    Object.entries(ARTICLE_LANGUAGES).map(([language, label]) => h("button", {
      type: "button", "aria-pressed": String(shelf.language === language), onclick: () => readArticleIn(shelf, language)
    }, label)));
  const heart = h("button", { type: "button", class: "icon-button heart-button", "aria-label": "收藏", onclick: () => void loveArticle(article) }, icon("heart"));
  drawHeart(heart, article.favorite);
  const place = reader.querySelector(".scroll")?.scrollTop || 0;
  const translated = !japanese && article.title_zh;
  const title = h("h1", { class: "blog-title", lang: translated ? "zh-CN" : "ja" }, translated || article.title || "无题",
    shelf.language === "both" && translated && article.title !== translated ? h("small", { lang: "ja" }, article.title) : null);
  const content = article.body
    ? articleBody(article, shelf.language)
    : h("div", { class: "empty-note" }, "RSS 里没有这篇的正文，可以在官网看。");
  reader.replaceChildren(
    h("div", { class: "reader-head", "data-drag": true },
      article.translation ? mode : null,
      article.body && (!article.translation || article.outdated) ? h("button", {
        type: "button", class: "btn secondary", onclick: (event) => void translateArticle(article, event.currentTarget)
      }, icon("translate"), article.translation ? "原文改过了，重新翻译" : "翻译成中文") : null,
      article.body ? h("button", {
        type: "button", class: "btn secondary write", title: article.translation ? "改译文" : "自己写译文", onclick: () => writeArticle(shelf)
      }, icon("pen"), "编辑") : null,
      h("span", { class: "reader-gap" }),
      isBlog && article.body ? h("button", {
        type: "button", class: "btn secondary roomy", title: "做成长图", "aria-label": "做成长图", onclick: () => toStudio(article)
      }, icon("photo"), "长图") : null,
      heart,
      article.link ? h("a", { class: "btn secondary icon roomy", href: article.link, target: "_blank", rel: "noopener" }, "在官网打开") : null,
      h("button", {
        type: "button", class: "icon-button", title: "更多", "aria-label": "更多",
        onclick: (event) => menuBelow(event.currentTarget, articleMenu(article))
      }, icon("more"))),
    h("div", { class: "scroll" }, isBlog ? blogArticle(article, title, content) : newsArticle(article, title, content)));
  reader.querySelector(".scroll").scrollTop = place;
}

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
    if (app.page === "news" && site.view === "schedule") await loadPlan();
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- for the other pages ---------- */

const homeSection = (title, link, run, ...content) => h("section", { class: "home-block" },
  h("header", {}, h("h2", {}, title), h("button", { type: "button", class: "link", onclick: run }, link)), ...content);

function blogCard(article) {
  return h("button", { type: "button", class: `blog-card ${article.unread ? "fresh" : ""}`, "data-entry": article.entry_id, onclick: () => visitArticle(article) },
    h("span", { class: "face-of" }, icon("blog"),
      article.pictures ? thumbPicture(article) : null),
    h("b", { lang: article.title_zh ? "zh-CN" : "ja" }, articleTitle(article)),
    h("span", { lang: "ja" }, `${article.member_name} · ${articleShortDate(article)}`));
}

function blogBlock() {
  const blogs = site.overview?.blogs.slice(0, 3) || [];
  return blogs.length ? homeSection("博客", "全部博客", () => goTo("blog"),
    h("div", { class: "blog-cards" }, blogs.map(blogCard))) : null;
}

function newsBlock() {
  const news = site.overview?.news.slice(0, 5) || [];
  return news.length ? homeSection("官方新闻", "全部新闻", () => { site.view = "list"; goTo("news"); },
    h("div", { class: "lines" }, news.map((article) => articleLine(article)))) : null;
}

/* ---------- birthdays ---------- */

/* The own members well ahead, the others when it is about time. */
const BIRTHDAY_NOTICE = { own: 45, others: 7 };

function birthdaysWithin(own, others) {
  return (app.birthdays?.[app.world] || []).filter((item) => item.in_days <= (item.group_id ? own : others));
}

/* Messages for an own member, blogs for everybody else. */
function visitBirthday({ name, group_id: group }) {
  if (group) return () => void openChat(app.members.find((member) => member.service_id === app.world && member.group_id === group));
  const author = site.overview?.authors?.find((one) => plainName(one.name) === plainName(name));
  return author ? () => openBlogOf(author.name) : null;
}

function birthdayName({ name, group_id: group }) {
  return app.members.find((member) => member.service_id === app.world && member.group_id === group)?.name || name;
}

function birthdayRow(item, marked) {
  const run = visitBirthday(item);
  const [, month, day] = item.day.split("-").map(Number);
  return h(run ? "button" : "div", { ...(run ? { type: "button", onclick: run } : {}), class: `coming birthday ${item.in_days ? "" : "now"}` },
    marked ? h("span", { class: "coming-day" }, h("b", {}, String(day)), h("small", {}, `${month}月`)) : h("span", { class: "coming-day" }, icon("cake")),
    h("span", { class: "coming-words" }, h("b", {}, h("span", { lang: "ja" }, birthdayName(item)), item.in_days ? " 的生日" : " 今天生日"),
      h("span", {}, item.in_days ? `还有 ${item.in_days} 天` : "记得说一声生日快乐")));
}

function upcomingBlock() {
  const entry = (item) => item.official?.id || item.article.entry_id;
  const dates = (site.overview?.upcoming || []).filter(isComing)
    .filter((item, index, all) => all.findIndex((other) => other.day === item.day && entry(other) === entry(item)) === index);
  const soonest = (one, other) => one.day.localeCompare(other.day);
  const others = [
    ...birthdaysWithin(BIRTHDAY_NOTICE.own, BIRTHDAY_NOTICE.others).map((item) => ({ day: item.day, node: () => birthdayRow(item, true) })),
    ...dates.map((item) => ({ day: item.day, node: () => {
      const [, month, day] = item.day.split("-").map(Number);
      const mark = h("span", { class: `coming-day ${daysUntil(item.day) ? "" : "now"}` }, h("b", {}, String(day)), h("small", {}, `${month}月`));
      const { official } = item;
      if (official) {
        return h("button", { type: "button", class: "coming", onclick: () => (official.signup ? void showSignUps() : openPlan(item.day, `${official.id}|${item.day}|${item.time}`)) }, mark,
          h("span", { class: "coming-words" }, h("b", { lang: "ja" }, official.title),
            h("span", { lang: "ja" }, [item.time, official.where || PLAN_KINDS[official.kind][0], official.members.slice(0, 3).join("、")].filter(Boolean).join(" · "))));
      }
      return h("button", { type: "button", class: "coming", onclick: () => visitArticle(item.article) }, mark,
        h("span", { class: "coming-words" }, h("b", { lang: "ja" }, articleTitle(item.article)),
          h("span", { lang: "ja" }, [item.time, item.deadline ? "截止" : "", dateText(item, item.article) || item.article.category_name].filter(Boolean).join(" · "))));
    } }))
  ].sort(soonest);
  /* What the user is going to do comes before what else there is. */
  const own = comingMeets().filter(waitsForPayment).slice(0, 2).map((meet) => ({ day: meet.pay_by.slice(0, 10), node: () => paymentRow(meet) })).concat(comingMeets().slice(0, 3).map((meet) => ({ day: meet.day, node: () => {
    const [, month, day] = meet.day.split("-").map(Number);
    return h("button", { type: "button", class: "coming", onclick: () => void visitMeet(meet.id) },
      h("span", { class: `coming-day ${daysUntil(meet.day) ? "" : "now"}` }, h("b", {}, String(day)), h("small", {}, `${month}月`)),
      h("span", { class: "coming-words" }, h("b", {}, "和 ", h("span", { lang: "ja" }, meet.member), " 见面"),
        h("span", { lang: "ja" }, [partWords(meet), meet.time, meet.stage === "applied" ? STAGES.applied : "", `${meet.tickets} 张`, meet.event].filter(Boolean).join(" · "))));
  } }))).concat(togetherWithin(TOGETHER_NOTICE).slice(0, 2).map((member) => ({ day: member.together.next.day, node: () => togetherRow(member) })));
  const rows = [...own, ...others.slice(0, 5 - own.length)].sort(soonest);
  return rows.length ? homeSection("接下来", "全部日程", () => openPlan(),
    h("div", { class: "lines" }, rows.map(({ node }) => node()))) : null;
}

function paymentRow(meet) {
  const [, month, day] = meet.pay_by.slice(0, 10).split("-").map(Number);
  return h("button", { type: "button", class: "coming due", onclick: () => void visitMeet(meet.id) },
    h("span", { class: "coming-day now" }, h("b", {}, String(day)), h("small", {}, `${month}月`)),
    h("span", { class: "coming-words" }, h("b", {}, "付款截止：和 ", h("span", { lang: "ja" }, meet.member), " 见面"),
      h("span", {}, `日本时间 ${meet.pay_by.slice(11)} · ${momentLeft(meet.pay_by)}`)));
}

/* One article in a list of another page. */
function articleLine(article, note = "") {
  const isBlog = article.kind === "blog";
  return h("button", { type: "button", class: `blog-line ${article.unread ? "fresh" : ""}`, "data-entry": article.entry_id, onclick: () => visitArticle(article) },
    isBlog && article.pictures ? thumbPicture(article) : null,
    h("div", {}, h("b", { lang: article.title_zh ? "zh-CN" : "ja" }, articleTitle(article)),
      h("span", { lang: "ja" }, [note, isBlog ? article.member_name : article.category_name, articleShortDate(article)].filter(Boolean).join(" · "))));
}

/* Found by the articles that are on some page right now. */
function articleOf(entryId) {
  return [
    site.blog.article, site.news.article, ...site.blog.items, ...site.news.items,
    ...(site.overview ? [...site.overview.blogs, ...site.overview.news] : []),
    ...(plan.data?.items || []).map((item) => item.article), ...site.elsewhere || []
  ].find((article) => article?.entry_id === entryId);
}

async function findArticles(text) {
  const found = await Promise.all(["blog", "news"].map((kind) =>
    localApi(siteUrl("articles", { source: siteSource(kind), q: text, limit: 3 }))));
  return found.flatMap(({ articles }) => articles);
}

/* ---------- controls ---------- */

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
    $(`${kind}Find`).addEventListener("click", () => findInShelf(site[kind], $(`${kind}SearchBox`).hidden));
    $(`${kind}More`).addEventListener("click", (event) => menuBelow(event.currentTarget, shelfMenu(site[kind])));
    const list = shelfList(site[kind]);
    list.addEventListener("scroll", () => {
      void moreArticles(site[kind]);
      if (site[kind].stale && list.scrollTop < 40) void loadShelf(site[kind], true);
    }, { passive: true });
  }
  $("newsView").addEventListener("click", (event) => {
    if (!event.target.dataset.view || event.target.dataset.view === site.view) return;
    site.view = event.target.dataset.view;
    drawShelfTools(site.news);
    void (site.view === "schedule" ? loadPlan() : loadShelf(site.news)).catch((error) => toast(error.message, "error"));
  });
  connectPlan();
}
