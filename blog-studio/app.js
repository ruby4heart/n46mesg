/* The page for long pictures of blogs: the list on the left goes on to the first blog there
   is, the post in the middle can be changed by clicking on it, and is saved as one or
   several pictures.  A changed translation is kept in the program, for the blog page too;
   everything else is only for the picture.  Uses looks.js, drawing.js and portrait.js. */

const PAGE = 30;
const MOST_ROUNDS = 3; /* without finding anything, before the user is asked */
const WRITING_PAUSE = 900;
const LANGUAGES = ["both", "translation", "original"];
const LANGUAGE_STORAGE = "nogizaka-blog-studio-language";
const LOCAL_STORAGE_KEY = "nogizaka-blog-studio-local-v1";
const DEFAULT_RSS_URL = "https://rsshub.yuk15n0w.asia/nogizaka46/blog";
const PROVIDER_DEFAULTS = {
  openai: { label: "ChatGPT", model: "gpt-5.4-mini", keyName: "OpenAI API Key" },
  gemini: { label: "Gemini", model: "gemini-2.5-flash", keyName: "Gemini API Key" },
  deepseek: { label: "DeepSeek", model: "deepseek-v4-flash", keyName: "DeepSeek API Key" }
};

const state = {
  defaultFeed: DEFAULT_RSS_URL,
  hinatazaka: { names: {}, colors: ["#2787b8", "#5bbee5"] },
  credentials: null,
  defaultModel: "gpt-5.4-mini",
  language: "translation",
  /* the list */
  items: [], next: "", last: "", older: false, whole: false, since: "", trouble: "", rounds: 0, busy: false, asked: 0,
  extra: null, /* a post that was asked for and is further down */
  picking: false, picked: new Set(),
  /* the posts that were opened, and the one that is shown */
  posts: new Map(), selectedId: "", opening: 0,
  unsaved: new Set(), saving: null, timer: 0
};

const $ = (id) => document.getElementById(id);
const els = Object.fromEntries([
  "rssUrls", "memberChoice", "targetLanguage", "provider", "apiKey", "apiKeyStatus", "saveApiKeyButton", "deleteApiKeyButton",
  "readLinksButton", "model", "toneStyle", "theme", "imageSize", "bodyFontSize", "bodyFontSizeValue", "bodyLineHeight", "bodyLineHeightValue",
  "paragraphGap", "paragraphGapValue", "rubyMode", "rubySize", "rubySizeValue", "rubyOpacity", "rubyOpacityValue", "fetchButton",
  "translateButton", "clearLocalButton", "downloadButton", "sendTelegramButton", "status", "entryCount", "entryList", "listPane",
  "pickButton", "previewPane", "previewCard", "previewNote", "languages", "moreButton", "backButton"
].map((id) => [id, $(id)]));

const selectedEntry = () => state.posts.get(state.selectedId) || null;
const onTelephone = () => matchMedia("(max-width: 760px)").matches;
const scroller = () => (onTelephone() ? document.scrollingElement : els.previewPane);
const chosenMember = () => {
  const [service, name = ""] = els.memberChoice.value.split(":");
  return service === "own" ? { service: "", name: "" } : { service, name };
};

async function init() {
  loadLocalDraft();
  bindEvents();
  els.memberChoice.value = `${document.documentElement.dataset.world === "hinatazaka" ? "hinatazaka" : "nogizaka"}:`;
  updateProviderControls(false);
  updateTypographyControls();
  const loading = parent !== window && parent.articleWaits?.() ? openWanted() : loadList();
  await Promise.all([loading, readHealth(), readMembers()]);
}

async function readHealth() {
  try {
    const health = await request("/api/blog/health");
    state.credentials = health.credentials || null;
    state.defaultModel = health.defaultModel || state.defaultModel;
    if (health.hinatazaka) {
      state.hinatazaka = health.hinatazaka;
      if (groupOf(selectedEntry() || {}) === "hinatazaka") renderPreview();
    }
    if (health.defaultFeed) {
      if (els.rssUrls.value.trim() === DEFAULT_RSS_URL) els.rssUrls.value = health.defaultFeed;
      state.defaultFeed = health.defaultFeed;
    }
    if (state.credentials?.configured && !els.apiKey.value.trim()) {
      els.provider.value = state.credentials.provider || health.defaultProvider || "openai";
      els.model.value = state.credentials.model || state.defaultModel;
      updateProviderControls(false);
    }
    renderCredentialStatus();
  } catch {
    setStatus("程序没有回应，请重新打开", true);
  }
}

/* Everybody who has a blog, those who have left included if there is something of them here. */
async function readMembers() {
  for (const group of els.memberChoice.querySelectorAll("optgroup")) {
    const { service } = group.dataset;
    const { authors } = await request(`/api/site/overview?service=${service}`).catch(() => ({ authors: [] }));
    const chosen = els.memberChoice.value;
    group.append(...authors.map(({ name }) => new Option(name, `${service}:${name}`))
      .filter((option) => ![...group.children].some((known) => known.value === option.value)));
    els.memberChoice.value = chosen;
  }
}

function bindEvents() {
  els.memberChoice.addEventListener("change", () => {
    if (els.memberChoice.value === "own") void loadOwn();
    else void loadList();
  });
  els.fetchButton.addEventListener("click", () => void lookForNew());
  els.listPane.addEventListener("scroll", () => void moreOfList(), { passive: true });
  els.pickButton.addEventListener("click", () => {
    state.picking = !state.picking;
    state.picked = new Set(state.picking && state.selectedId ? [state.selectedId] : []);
    renderList();
    renderButtons();
  });
  els.backButton.addEventListener("click", () => { document.body.dataset.view = "list"; });
  els.languages.addEventListener("click", (event) => {
    const wanted = event.target.closest("[data-language]")?.dataset.language;
    if (wanted) readIn(wanted);
  });
  els.moreButton.addEventListener("click", () => {
    const { left, bottom } = els.moreButton.getBoundingClientRect();
    openMenu(postMenu(), left, bottom + 4, { owner: els.moreButton });
  });
  els.translateButton.addEventListener("click", () => void translateChosen(false));
  els.downloadButton.addEventListener("click", () => void saveChosen());
  els.sendTelegramButton.addEventListener("click", () => void sendToTelegram());
  els.saveApiKeyButton.addEventListener("click", saveApiKey);
  els.deleteApiKeyButton.addEventListener("click", deleteApiKey);
  els.clearLocalButton.addEventListener("click", clearLocalDraft);
  els.rssUrls.addEventListener("input", saveLocalDraft);
  els.readLinksButton.addEventListener("click", () => void loadOwn());
  els.provider.addEventListener("change", () => {
    updateProviderControls(true);
    saveLocalDraft();
  });
  els.model.addEventListener("input", saveLocalDraft);
  els.theme.addEventListener("change", renderPreview);
  for (const control of [els.bodyFontSize, els.bodyLineHeight, els.paragraphGap, els.rubyMode, els.rubySize, els.rubyOpacity]) {
    control.addEventListener("input", updateTypographyControls);
  }
  els.rubyMode.addEventListener("change", renderPreview);
  bindWriting();
  new ResizeObserver(([{ contentRect }]) => {
    els.previewCard.style.zoom = Math.min(1, contentRect.width / (onTelephone() ? 480 : 760)).toFixed(3);
  }).observe($("previewSheet"));
  window.addEventListener("pagehide", () => void keepWords());
}

/* ---------- the list ---------- */

const listQuery = () => {
  const { service, name } = chosenMember();
  return { source: `${service}:blog`, limit: PAGE, ...(name ? { member: name } : {}) };
};

async function loadList() {
  const asked = state.asked += 1;
  Object.assign(state, { items: [], next: "", last: "", older: false, whole: false, trouble: "", rounds: 0, busy: true, extra: null });
  state.picked.clear();
  els.memberChoice.querySelector('[value="own"]').hidden = true;
  els.listPane.scrollTop = 0;
  renderList();
  renderButtons();
  try {
    const data = await request(`/api/site/articles?${new URLSearchParams(listQuery())}`);
    if (asked !== state.asked) return;
    state.busy = false;
    takeItems(data);
    await moreOfList();
  } catch (error) {
    if (asked !== state.asked) return;
    Object.assign(state, { busy: false, trouble: error.message });
    renderList();
  }
  if (asked === state.asked) await openFirst();
}

function takeItems({ articles, next, last, older, whole, since, trouble = "" }) {
  state.items.push(...articles.filter((item) => !state.items.some((known) => known.entry_id === item.entry_id)));
  state.rounds = articles.length ? 0 : state.rounds + 1;
  Object.assign(state, { next, last, older, whole, since, trouble });
  renderList();
}

/* When the end comes near: first what this computer has, then what the official site has from before. */
async function moreOfList(wanted = false) {
  const pane = els.listPane;
  const near = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 500 || !state.items.length;
  if (state.busy || els.memberChoice.value === "own" || (!wanted && !near) || (!state.next && !state.older)) return;
  if (!state.next && !wanted && (state.trouble || state.rounds >= MOST_ROUNDS)) return;
  const { asked } = state;
  state.busy = true;
  if (wanted) Object.assign(state, { rounds: 0, trouble: "" });
  let again = false;
  try {
    const query = listQuery();
    const reading = state.next ? request(`/api/site/articles?${new URLSearchParams({ ...query, before: state.next })}`)
      : request("/api/site/older", { method: "POST", body: { ...query, before: state.last } });
    renderListEnd();
    const data = await reading;
    if (asked !== state.asked) return;
    ({ again } = data);
    if (again) state.items = [];
    else takeItems(data);
  } catch (error) {
    if (asked === state.asked) state.trouble = error.message;
  } finally {
    if (asked === state.asked) {
      state.busy = false;
      renderListEnd();
    }
  }
  if (asked !== state.asked) return;
  if (again) await loadList();
  else if (!state.trouble) await moreOfList();
}

async function lookForNew() {
  if (els.memberChoice.value === "own") { await loadOwn(); return; }
  const { asked } = state;
  els.fetchButton.disabled = true;
  els.fetchButton.classList.add("turning");
  els.entryCount.textContent = "正在看官网有没有新的…";
  try {
    const { added } = await request("/api/site/older", { method: "POST", body: { ...listQuery(), newest: true } });
    if (asked === state.asked) await loadList();
    if (chosenMember().service) els.entryCount.textContent = added ? `多了 ${added} 篇` : "没有更新的了";
  } catch (error) {
    els.entryCount.textContent = error.message;
  } finally {
    els.fetchButton.disabled = false;
    els.fetchButton.classList.remove("turning");
  }
}

/* From addresses that the user has filled in: only what is in the feed. */
async function loadOwn() {
  const urls = els.rssUrls.value.split(/\r?\n/).map((url) => url.trim()).filter(Boolean);
  if (!urls.length) { setStatus("请填写 RSS 链接", true); return; }
  const asked = state.asked += 1;
  els.memberChoice.querySelector('[value="own"]').hidden = false;
  els.memberChoice.value = "own";
  Object.assign(state, { items: [], next: "", last: "", older: false, whole: false, trouble: "", rounds: 0, busy: true, extra: null });
  renderList();
  try {
    for (const url of urls) {
      const { entries } = await request("/api/blog/fetch-rss", { method: "POST", body: { url, limit: 30 } });
      if (asked !== state.asked) return;
      for (const entry of entries) {
        if (!state.posts.has(entry.id)) state.posts.set(entry.id, { ...entry, translation: null, stored: false });
        state.items.push({
          entry_id: entry.id, title: entry.title, title_zh: "", member_name: entry.member || entry.feedTitle,
          published_at: entry.published, pictures: (entry.images || []).length
        });
      }
    }
  } catch (error) {
    if (asked === state.asked) state.trouble = error.message;
  }
  if (asked !== state.asked) return;
  state.busy = false;
  renderList();
  await openFirst();
}

async function openFirst() {
  if (onTelephone() || state.opening || !state.items.length || state.items.some((item) => item.entry_id === state.selectedId)) return;
  if (state.extra?.entry_id === state.selectedId && state.selectedId) return;
  await openPost(state.items[0].entry_id);
}

function renderList() {
  const items = state.extra && !state.items.some((item) => item.entry_id === state.extra.entry_id) ? [state.extra, ...state.items] : state.items;
  els.pickButton.hidden = !items.length;
  els.pickButton.textContent = state.picking ? "取消多选" : "多选";
  els.entryList.classList.toggle("picking", state.picking);
  els.entryList.replaceChildren(...items.map(listItem));
  renderListEnd();
}

function listItem(item) {
  const id = item.entry_id;
  const chosen = state.picking ? state.picked.has(id) : id === state.selectedId;
  return h("button", {
    type: "button", class: `entry-item ${chosen ? "is-selected" : ""}`, role: "option", "aria-selected": String(chosen), "data-id": id,
    onclick: () => choosePost(id)
  },
    h("span", { class: "entry-title", lang: "ja" }, item.title || "无题"),
    item.title_zh && item.title_zh !== item.title ? h("span", { class: "entry-below" }, item.title_zh) : null,
    h("span", { class: "entry-meta" }, [
      formatDate(item.published_at).replace(`${new Date().getFullYear()}/`, ""), chosenMember().name ? item.pictures && `${item.pictures} 图` : item.member_name
    ].filter(Boolean).join(" · ")));
}

function renderListEnd() {
  const link = (label) => h("button", { type: "button", class: "text-button", onclick: () => void moreOfList(true) }, label);
  const end = [];
  if (state.busy) end.push(state.items.length || state.older ? "正在从官网读更早的…" : "正在读取…");
  else if (state.trouble) end.push(h("p", {}, state.trouble), els.memberChoice.value === "own" ? "" : link("再试一次"));
  else if (state.older && state.rounds >= MOST_ROUNDS) end.push(link("继续往前找"));
  else if (!state.items.length) end.push("没有找到博客");
  else if (state.whole) end.push("已经是最早的一篇了");
  els.entryCount.textContent = state.items.length ? `${state.items.length} 篇` : "博客";
  $("listEnd").replaceChildren(...end);
}

function choosePost(id) {
  if (state.picking) {
    if (!state.picked.delete(id)) state.picked.add(id);
    renderButtons();
  }
  if (!state.picking || state.picked.has(id)) void openPost(id);
  renderList();
}

/* ---------- one post ---------- */

async function openPost(id) {
  const opening = state.opening = (state.opening || 0) + 1;
  try {
    document.body.dataset.view = "post";
    if (!state.posts.has(id)) setStatus("正在打开…");
    await postOf(id);
    if (opening !== state.opening) return;
    state.selectedId = id;
    renderList();
    renderPreview();
    scroller().scrollTop = 0;
    setStatus("");
  } catch (error) {
    if (opening === state.opening) setStatus(error.message, true);
  } finally {
    if (opening === state.opening) state.opening = 0;
  }
}

async function postOf(id) {
  if (!state.posts.has(id)) state.posts.set(id, await request(`/api/blog/article?id=${encodeURIComponent(id)}`));
  return state.posts.get(id);
}

/* When this page comes into view: the post that the blog page wants to have here, however
   old it is, or the one that is here as it is now.  Also called by the program. */
async function openWanted() {
  const id = parent !== window && parent.articleForStudio?.();
  await keepWords();
  if (!id) { await readAgain(); return; }
  state.posts.delete(id);
  await openPost(id);
  const entry = selectedEntry();
  if (entry?.id !== id) return;
  const service = groupOf(entry);
  const wanted = `${service}:${entry.member}`;
  const option = [...els.memberChoice.options].find((item) => item.value.startsWith(`${service}:`) && normalizeMemberName(item.value) === normalizeMemberName(wanted));
  if (!option) $(`${service}Members`).append(new Option(entry.member, wanted));
  els.memberChoice.value = option?.value || wanted;
  state.picking = false;
  const card = {
    entry_id: id, title: entry.title, title_zh: entry.translation?.titleZh || "", member_name: entry.member,
    published_at: entry.published, pictures: entry.images.length
  };
  const loading = loadList();
  state.extra = card;
  await loading;
}

/* Its translation may have been changed on the blog page. */
async function readAgain() {
  const entry = selectedEntry();
  if (!entry?.stored || entry.here || state.unsaved.has(entry.id)) return;
  const now = await request(`/api/blog/article?id=${encodeURIComponent(entry.id)}`).catch(() => null);
  if (!now || selectedEntry() !== entry || state.unsaved.has(entry.id)) return;
  if (JSON.stringify([now.version, now.translation?.titleZh, now.rows.map((row) => row.zh)])
    === JSON.stringify([entry.version, entry.translation?.titleZh, entry.rows.map((row) => row.zh)])) return;
  if (now.version === entry.version) now.rows.forEach((row, index) => Object.assign(row, { off: entry.rows[index].off, own: entry.rows[index].own }));
  state.posts.set(entry.id, now);
  const place = scroller().scrollTop;
  renderPreview();
  scroller().scrollTop = place;
}

const isTranslated = (entry) => Boolean(entry.writing || entry.translation?.bodyZh || entry.rows.some((row) => row.zh));
const shownLanguage = (entry) => (isTranslated(entry) ? state.language : "original");
const ownWords = (row) => row.own ?? row.ja; /* the original as it is to be in the picture */

/* Everything that the preview and the picture need to know. */
function viewModel(entry) {
  const group = groupOf(entry);
  const member = entry.translation?.member || entry.member || entry.feedTitle || "乃木坂46";
  const profile = group === "hinatazaka" ? hinatazakaProfile(entry.member || member) : findMemberProfile(member);
  const language = shownLanguage(entry);
  const original = entry.titleOwn ?? entry.title ?? "";
  const translated = entry.translation?.titleZh || "";
  const lines = [];
  let gap = 0;
  for (const row of entry.rows) {
    gap = Math.max(gap, row.gap);
    const line = row.photo ? { photo: row.photo } : {
      ja: language === "translation" ? "" : ownWords(row), zh: language === "original" ? "" : row.zh
    };
    if (row.off || !(line.photo || line.ja || line.zh)) continue;
    lines.push({ ...line, gap });
    gap = 0;
  }
  return {
    group, member, profile, language, lines, both: language === "both",
    title: (language === "original" ? original : translated || original) || "无题",
    titleBelow: language === "both" && translated && original !== translated ? original : "",
    roman: profile?.roman || (normalizeMemberName(member) === "乃木坂46" ? "Nogizaka46" : "Member"),
    feedTitle: entry.feedTitle || (group === "hinatazaka" ? "日向坂46 Blog" : "乃木坂46 Blog"),
    published: entry.published || "", link: entry.link || ""
  };
}

function readIn(language) {
  localStorage.setItem(LANGUAGE_STORAGE, state.language = language);
  const pane = scroller();
  const top = 70;
  /* The line that is read stays where it is. */
  const line = pane.scrollTop > 200 && [...pane.querySelectorAll("[data-row]")].find((item) => item.getBoundingClientRect().bottom > top);
  const before = line && line.getBoundingClientRect().top;
  renderPreview();
  const after = line && [...pane.querySelectorAll("[data-row]")].find((item) => Number(item.dataset.row) >= Number(line.dataset.row));
  if (after) pane.scrollTop += after.getBoundingClientRect().top - before;
}

function renderPreview() {
  const entry = selectedEntry();
  const theme = els.theme.value;
  els.previewCard.className = `blog-card theme-${theme}`;
  renderButtons();
  if (!entry) {
    portraits.row.hidden = true;
    els.previewCard.replaceChildren(h("div", { class: "empty-state" }, h("strong", {}, "选一篇博客"), h("span", {}, "在这里改好，再存成图片。")));
    return;
  }
  const post = viewModel(entry);
  setPreviewTheme(themeForPost(themes[theme], post.member, post.profile));
  const translated = post.language !== "original";
  const title = translated
    ? [writable("h3", "title-zh", entry.translation?.titleZh || "", "写标题的译文"), post.both ? writable("p", "title-ja", entry.titleOwn ?? entry.title ?? "", "标题") : null]
    : [writable("h3", "title-ja", entry.titleOwn ?? entry.title ?? "", "标题")];
  title[0].classList.add("blog-title");
  title[1]?.classList.add("blog-title-below");
  els.previewCard.classList.toggle("of-hinatazaka", post.group === "hinatazaka");
  els.previewCard.replaceChildren(
    h("div", { class: "blog-kicker" }, h("span", { class: "blog-member-stack" },
      h("span", { class: "blog-roman" }, post.roman), h("span", { class: "blog-member" }, post.member))),
    h("div", { class: "blog-title-row" },
      h("div", { class: "blog-title-meta" }, title, h("span", { class: "blog-date" }, formatDateTime(post.published))),
      h("span", { class: "blog-share", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
      theme === "official" ? h("div", { class: "blog-profile empty" }, h("img", { alt: "" }), h("i", { lang: "ja" }), h("b", { lang: "ja" }), h("small", { lang: "ja" })) : null),
    h("div", { class: "blog-source" }, post.feedTitle),
    previewBody(entry, post.language));
  showPortrait(entry);
}

function previewBody(entry, language) {
  const body = h("div", { class: `blog-body ${language} ${entry.writing ? "writing" : ""}` });
  let gap = 0;
  let before = null;
  entry.rows.forEach((row, index) => {
    gap = Math.max(gap, row.gap);
    if (row.off || (!row.photo && language === "translation" && !row.zh)) return;
    const node = row.photo ? previewPhoto(entry, row, index) : h("div", { class: "blog-line", "data-row": index },
      language !== "translation" ? writable("p", "ja", ownWords(row), "原文") : null,
      language !== "original" ? writable("p", "zh", row.zh, "写这句的译文") : null);
    if (!node) return;
    node.append(h("button", {
      type: "button", class: "take-away", "aria-label": "图里不要这一段", "data-hint": row.photo ? "图里不要这张" : "图里不要这句", onclick: () => takeAway(entry, row)
    }, "×"));
    node.style.setProperty("--gap", before ? Math.min(gap, 2) : 0);
    body.append(node);
    before = node;
    gap = 0;
  });
  return body;
}

function previewPhoto(entry, row, index) {
  const image = entry.images[row.photo - 1];
  if (!image) return null;
  const figure = h("figure", { class: "blog-photo arriving", "data-row": index });
  const show = () => {
    const picture = h("img", { alt: image.alt || "", loading: "lazy" });
    picture.addEventListener("load", () => figure.classList.remove("arriving"));
    picture.addEventListener("error", () => {
      figure.classList.remove("arriving");
      picture.replaceWith(h("div", { class: "lost-photo" }, "这张照片暂时读不到 ", h("button", {
        type: "button", class: "text-button", onclick: (event) => { event.currentTarget.parentElement.remove(); show(); }
      }, "再试一次")));
    });
    picture.src = photoAddress(image, true);
    figure.prepend(picture);
  };
  show();
  return figure;
}

/* A smaller one is enough to look at. */
const photoAddress = (image, reading = false) => (image.proxyUrl?.startsWith("/api/site/picture") && reading ? `${image.proxyUrl}&reading=1` : image.proxyUrl || image.url);

function takeAway(entry, row) {
  row.off = true;
  const place = scroller().scrollTop;
  renderPreview();
  scroller().scrollTop = place;
}

function bringBack(entry) {
  for (const row of entry.rows) row.off = false;
  const place = scroller().scrollTop;
  renderPreview();
  scroller().scrollTop = place;
}

function setPreviewTheme(theme) {
  const type = getTypographySettings();
  const [colorA, colorB] = [theme.memberA || theme.accent, theme.memberB || theme.accent2];
  for (const [name, value] of Object.entries({
    "--member-a": theme.accent, "--card-a": theme.accent, "--card-b": theme.accent2,
    "--member-soft-a": hexToRgba(colorA, 0.055), "--member-soft-b": hexToRgba(colorB, 0.055), "--member-mid-a": hexToRgba(colorA, 0.3),
    "--body-font-size": `${type.bodyFontSize}px`, "--body-line-height": type.bodyLineHeight, "--body-paragraph-gap": `${type.paragraphGap}px`,
    "--ruby-size": `${type.rubySize}px`, "--ruby-opacity": type.rubyOpacity
  })) els.previewCard.style.setProperty(name, String(value));
}

function updateTypographyControls() {
  const type = getTypographySettings();
  els.bodyFontSizeValue.textContent = String(type.bodyFontSize);
  els.bodyLineHeightValue.textContent = type.bodyLineHeight.toFixed(2);
  els.paragraphGapValue.textContent = String(type.paragraphGap);
  els.rubySizeValue.textContent = String(type.rubySize);
  els.rubyOpacityValue.textContent = type.rubyOpacity.toFixed(2);
  const entry = selectedEntry();
  const post = entry && viewModel(entry);
  setPreviewTheme(themeForPost(themes[els.theme.value], post?.member || "", post?.profile));
}

function getTypographySettings() {
  const read = (control, min, max) => clampNumber(Number(control.value), min, max);
  const bodyFontSize = read(els.bodyFontSize, 16, 28);
  const bodyLineHeight = read(els.bodyLineHeight, 1.35, 2.4);
  const paragraphGap = read(els.paragraphGap, 0, 72);
  const rubySize = read(els.rubySize, 8, 16);
  const canvasScale = 1.5;
  return {
    bodyFontSize, bodyLineHeight, paragraphGap, rubySize,
    rubyOpacity: read(els.rubyOpacity, 0.25, 1),
    rubyEnabled: els.rubyMode.value !== "off",
    canvasFontSize: Math.round(bodyFontSize * canvasScale),
    canvasLineHeight: Math.round(bodyFontSize * bodyLineHeight * canvasScale),
    canvasParagraphGap: Math.round(paragraphGap * canvasScale),
    canvasRubySize: Math.round(rubySize * canvasScale),
    canvasRubyOffset: Math.round(bodyFontSize * 0.86 * canvasScale)
  };
}

/* ---------- writing in the preview ---------- */

function writable(tag, part, text, hint) {
  const field = h(tag, {
    class: "writable", contentEditable: "plaintext-only", spellcheck: false, role: "textbox", "aria-label": hint, "data-hint-text": hint,
    "data-part": part, lang: part.endsWith("ja") ? "ja" : "zh-CN"
  });
  if (field.contentEditable !== "plaintext-only") field.contentEditable = "true"; /* an older browser on a phone */
  showWords(field, text);
  return field;
}

/* With the reading above some words, except where a translation is right below. */
function showWords(field, text) {
  const { part } = field.dataset;
  const reading = ["ja", "zh"].includes(part) && els.rubyMode.value !== "off" && !(state.language === "both" && isTranslated(selectedEntry()));
  const words = [];
  let at = 0;
  for (const { word, ruby, index } of reading ? rubyMatches(text) : []) {
    words.push(text.slice(at, index), h("ruby", {}, word, h("rt", { contentEditable: "false" }, ruby)));
    at = index + word.length;
  }
  field.replaceChildren(...[...words, text.slice(at)].filter(Boolean));
}

function wordsOf(field) {
  const read = (node) => {
    if (node.nodeType === Node.TEXT_NODE) return node.data;
    if (node.nodeName === "RT") return "";
    if (node.nodeName === "BR") return "\n";
    return [...node.childNodes].map(read).join("");
  };
  return read(field).replace(/\u00a0/g, " ").replace(/\r/g, "").trim();
}

function bindWriting() {
  const card = els.previewCard;
  card.addEventListener("input", (event) => {
    const field = event.target.closest(".writable");
    if (field) takeWords(field);
  });
  card.addEventListener("focusout", (event) => {
    const field = event.target.closest?.(".writable");
    if (!field) return;
    showWords(field, wordsOf(field));
    void keepWords();
  });
  card.addEventListener("keydown", (event) => {
    const field = event.target.closest?.(".writable");
    if (!field || event.isComposing) return;
    if (event.key === "Escape") field.blur();
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    const fields = [...card.querySelectorAll(`.writable[data-part="${field.dataset.part}"]`)];
    const next = field.dataset.part.startsWith("title") ? card.querySelector(`.blog-body .writable[data-part="${field.dataset.part.slice(-2)}"]`)
      : fields[fields.indexOf(field) + 1];
    if (!next) { field.blur(); return; }
    next.focus({ preventScroll: true });
    window.getSelection().selectAllChildren(next);
    window.getSelection().collapseToEnd();
    next.scrollIntoView({ block: "nearest" });
  });
}

function takeWords(field) {
  const entry = selectedEntry();
  const { part } = field.dataset;
  const text = wordsOf(field);
  if (!text) field.replaceChildren(); /* so that the hint is there again */
  const row = entry.rows[field.closest("[data-row]")?.dataset.row];
  if (part === "title-ja") entry.titleOwn = text;
  else if (part === "ja") row.own = text;
  else {
    entry.translation ||= { member: entry.member, titleZh: "", bodyZh: "" };
    if (part === "zh") row.zh = text;
    else entry.translation.titleZh = text;
    if (entry.stored && !entry.here) {
      state.unsaved.add(entry.id);
      window.clearTimeout(state.timer);
      state.timer = window.setTimeout(() => void keepWords(), WRITING_PAUSE);
    }
  }
}

/* A changed translation goes to the program, so that it is the same everywhere. */
async function keepWords() {
  window.clearTimeout(state.timer);
  if (state.saving) await state.saving;
  const ids = [...state.unsaved];
  if (!ids.length) return true;
  state.unsaved.clear();
  note("正在保存…");
  let kept = true;
  state.saving = (async () => {
    for (const id of ids) {
      const entry = state.posts.get(id);
      try {
        const lines = entry.rows.filter((row) => !row.photo).map((row) => row.zh);
        const changed = await request("/api/site/change", {
          method: "POST", body: { id, words: { title: entry.translation?.titleZh || "", lines, of: entry.version } }
        });
        keepEntry(entry, changed);
        tellProgram(changed);
      } catch (error) {
        kept = false;
        state.unsaved.add(id);
        note(`没有保存：${error.message}`, true);
      }
    }
  })();
  await state.saving;
  state.saving = null;
  if (kept) note("已保存");
  renderButtons(false);
  return kept;
}

/* What the program says about it after a change; the words themselves stay as they are written here. */
function keepEntry(entry, changed) {
  Object.assign(entry, { edited: changed.edited, had_translation: changed.had_translation, version: changed.version });
  for (const item of [...state.items, state.extra]) if (item?.entry_id === entry.id) item.title_zh = changed.title_zh;
  const card = els.entryList.querySelector(`[data-id="${CSS.escape(entry.id)}"]`);
  const item = [...state.items, state.extra].find((one) => one?.entry_id === entry.id);
  if (card && item) card.replaceWith(listItem(item));
}

/* The blog page shows the same article. */
function tellProgram(changed) {
  if (parent !== window) parent.articleWritten?.(changed);
}

function note(text = "", bad = false) {
  els.previewNote.textContent = text || (selectedEntry() ? "点文字就能改" : "");
  els.previewNote.classList.toggle("is-error", bad);
}

/* ---------- what can be done with it ---------- */

const chosenIds = () => (state.picking ? [state.extra, ...state.items].map((item) => item?.entry_id)
  .filter((id, index, all) => state.picked.has(id) && all.indexOf(id) === index) : [state.selectedId].filter(Boolean));

function renderButtons(withNote = true) {
  const entry = selectedEntry();
  const ids = chosenIds();
  const many = state.picking && ids.length !== 1 ? ` ${ids.length} 篇` : "";
  const translated = !state.picking && entry && isTranslated(entry);
  els.downloadButton.textContent = many ? `保存${many}` : "保存图片";
  els.sendTelegramButton.textContent = many ? `把${many}发到 Telegram` : "发到 Telegram";
  els.translateButton.textContent = many ? `翻译${many}` : "翻译";
  els.translateButton.hidden = translated;
  for (const button of [els.downloadButton, els.sendTelegramButton, els.translateButton]) button.disabled = Boolean(state.working) || !ids.length;
  els.moreButton.hidden = !entry;
  els.languages.hidden = !entry;
  for (const button of els.languages.children) {
    button.setAttribute("aria-pressed", String(entry && button.dataset.language === shownLanguage(entry)));
    button.disabled = Boolean(entry) && !isTranslated(entry) && button.dataset.language !== "original";
  }
  const off = entry?.rows.filter((row) => row.off).length;
  $("bringBack").hidden = !off;
  $("bringBack").textContent = `去掉了 ${off} 处，放回来`;
  $("bringBack").onclick = () => bringBack(entry);
  if (withNote) note();
}

function postMenu() {
  const entry = selectedEntry();
  const off = entry.rows.some((row) => row.off || row.own !== undefined) || entry.titleOwn !== undefined;
  return [
    !isTranslated(entry) && { label: "自己写译文", run: () => writeMyself(entry) },
    isTranslated(entry) && { label: "重新翻译", run: () => void translateChosen(true) },
    entry.edited && !entry.here && { label: entry.had_translation ? "恢复自动译文" : "删掉自己写的译文", run: () => void unwrite(entry) },
    off && {
      label: "恢复原文和去掉的内容", run: () => {
        for (const row of entry.rows) { delete row.own; row.off = false; }
        delete entry.titleOwn;
        renderPreview();
      }
    },
    "-",
    entry.link && { label: "在官网打开", run: () => {
      const link = h("a", { href: entry.link, target: "_blank", rel: "noreferrer", hidden: true });
      document.body.append(link);
      link.click();
      link.remove();
    } }
  ];
}

/* Begins with an empty translation below each line. */
function writeMyself(entry) {
  entry.writing = true;
  readIn("both");
  els.previewCard.querySelector('.blog-body [data-part="zh"]')?.focus();
}

async function unwrite(entry) {
  try {
    await keepWords();
    const changed = await request("/api/site/change", { method: "POST", body: { id: entry.id, words: "auto" } });
    tellProgram(changed);
    await openFresh(entry);
    setStatus(entry.had_translation ? "换回了自动译文" : "已删掉");
  } catch (error) {
    setStatus(error.message, true);
  }
}

/* The post as the program has it now; what is only for the picture stays. */
async function openFresh(entry) {
  const now = await request(`/api/blog/article?id=${encodeURIComponent(entry.id)}`);
  if (now.version === entry.version) now.rows.forEach((row, index) => Object.assign(row, { off: entry.rows[index].off, own: entry.rows[index].own }));
  now.titleOwn = entry.titleOwn;
  state.posts.set(entry.id, now);
  keepEntry(now, { ...now, title_zh: now.translation?.titleZh || "" });
  if (state.selectedId !== entry.id) return;
  const place = scroller().scrollTop;
  renderPreview();
  scroller().scrollTop = place;
}

/* One after the other, so that nothing is asked for twice. */
async function work(run) {
  if (state.working) return;
  state.working = true;
  renderButtons(false);
  try {
    await keepWords();
    await run(chosenIds());
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    state.working = false;
    renderButtons(false);
  }
}

/* As the program translates everything, which is then the same everywhere; or in the way that
   was chosen here, which is only for the picture. */
const hasOwnWay = () => els.targetLanguage.selectedIndex > 0 || els.toneStyle.selectedIndex > 0 || Boolean(els.apiKey.value.trim())
  || (state.credentials?.configured && (els.provider.value !== state.credentials.provider || els.model.value.trim() !== state.credentials.model));

async function translateChosen(again) {
  const entry = selectedEntry();
  if (again && entry.edited && !await askFirst("重新翻译会换掉改过的译文。", "重新翻译")) return;
  await work(async (ids) => {
    let done = 0;
    for (const id of ids) {
      setStatus(ids.length > 1 ? `正在翻译第 ${done + 1} / ${ids.length} 篇…` : "正在翻译…");
      const post = await postOf(id);
      if (!isTranslated(post) || again) await translate(post, again);
      done += 1;
    }
    if (state.language === "original") localStorage.setItem(LANGUAGE_STORAGE, state.language = "translation");
    renderPreview();
    setStatus(ids.length > 1 ? `翻译好了 ${done} 篇` : "翻译好了，点文字可以改");
  });
}

async function translate(entry, again) {
  if (entry.stored && !hasOwnWay()) {
    const changed = await request("/api/site/translate", { method: "POST", body: { id: entry.id, ...(again ? { again: true } : {}) } });
    tellProgram(changed);
    await openFresh(entry);
    return;
  }
  const { posts } = await request("/api/blog/translate", {
    method: "POST", headers: providerHeaders(),
    body: {
      provider: els.provider.value, entries: [{ ...entry, rows: undefined, translation: undefined }],
      targetLanguage: els.targetLanguage.value, toneStyle: els.toneStyle.value, model: els.model.value
    }
  });
  const [post] = posts || [];
  if (!post) throw new Error("没有得到译文，请再试一次");
  const { rows, ...translation } = post;
  entry.translation = translation;
  entry.here = true;
  rows.forEach((row, index) => { if (entry.rows[index] && !row.photo) entry.rows[index].zh = row.zh; });
}

/* The program's own question, or the one of a browser when this page is open by itself. */
async function askFirst(body, ok) {
  if (parent !== window && parent.askDialog) return parent.askDialog({ title: body, ok, cancel: "取消" });
  return window.confirm(body);
}

/* ---------- the pictures ---------- */

function loadPhoto(address) {
  return new Promise((resolve) => {
    const element = new Image();
    element.onload = () => resolve(element);
    element.onerror = () => resolve(null);
    element.src = address;
  });
}

/* Three at a time, and each once more if it does not come. */
async function loadPhotos(entry, wanted, tell) {
  const photos = new Map();
  const waiting = [...new Set(wanted)];
  const lost = [];
  let done = 0;
  await Promise.all(Array.from({ length: 3 }, async () => {
    while (waiting.length) {
      const number = waiting.shift();
      const image = entry.images[number - 1];
      const address = image && photoAddress(image);
      const element = address && (await loadPhoto(address) || (await wait(1200), await loadPhoto(address)));
      if (element) photos.set(number, element);
      else lost.push(number);
      tell(done += 1);
    }
  }));
  return { photos, lost };
}

/* Makes the pictures of one post, and hands each of them over before the next is drawn. */
async function makePictures(entry, before, take) {
  const post = viewModel(entry);
  const wanted = post.lines.flatMap((line) => line.photo || []);
  const { photos, lost } = await loadPhotos(entry, wanted, (done) => setStatus(`${before}正在取照片 ${done} / ${wanted.length}…`));
  const theme = themeForPost(themes[els.theme.value], post.member, post.profile);
  const portrait = theme.layout === "official" ? await portraitForCanvas(entry, post) : null;
  const { count, draw } = layOutPost(post, { theme, shape: els.imageSize.value, typography: getTypographySettings(), photos, portrait });
  for (let number = 0; number < count; number += 1) {
    setStatus(count > 1 ? `${before}正在生成第 ${number + 1} / ${count} 张…` : `${before}正在生成图片…`);
    await wait(0); /* so that this can be read */
    const canvas = draw(number);
    const blob = await canvasToBlob(canvas);
    canvas.width = canvas.height = 0;
    await take(blob, number, count, post);
  }
  return { count, lost: lost.length };
}

const lostWords = (lost) => (lost ? `。有 ${lost} 张照片读不到，图里没有它们，可以过一会儿再存一次` : "");
const newBatch = (kind) => `${kind}-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;

async function saveChosen() {
  await work(async (ids) => {
    let [pictures, missing] = [0, 0];
    for (const [index, id] of ids.entries()) {
      const { count, lost } = await makePictures(await postOf(id), ids.length > 1 ? `第 ${index + 1} / ${ids.length} 篇，` : "", async (blob, number, all, post) => {
        await downloadPicture(blob, `${fileBase(post.title)}${all > 1 ? `-${number + 1}` : ""}.png`);
      });
      pictures += count;
      missing += lost;
    }
    setStatus(`${pictures > 1 ? `存好了 ${pictures} 张图片` : "图片已保存"}${lostWords(missing)}`, missing > 0);
  });
}

async function sendToTelegram() {
  await work(async (ids) => {
    let [missing, targets] = [0, []];
    for (const [index, id] of ids.entries()) {
      const entry = await postOf(id);
      const batch = newBatch("blog");
      const { count, lost } = await makePictures(entry, ids.length > 1 ? `第 ${index + 1} / ${ids.length} 篇，` : "", async (blob, number, all) => {
        if (all > 20) throw new Error("这样会有 20 张以上，请把形状换成“长图”再发");
        await uploadPicture(blob, batch, number + 1, all);
      });
      setStatus("正在发送…");
      const { translation } = entry;
      ({ targets } = await request("/api/blog/manual-send", {
        method: "POST",
        body: {
          batch_id: batch, page_count: count, member: entry.member || entry.feedTitle || "乃木坂46", title: entry.title || "",
          published: entry.published || "", link: entry.link || "", contentText: entry.contentText || entry.summary || "",
          translation: isTranslated(entry) ? { member: translation?.member || entry.member || "", titleZh: translation?.titleZh || "", bodyZh: translatedText(entry) } : {}
        }
      }));
      missing += lost;
    }
    setStatus(`已发送到 ${targets?.join("、") || "Telegram"}${lostWords(missing)}`, missing > 0);
  });
}

/* The translation as it has been changed, with its empty lines. */
function translatedText(entry) {
  let text = "";
  let gap = 0;
  for (const row of entry.rows) {
    gap = Math.max(gap, row.gap, row.photo ? 1 : 0);
    if (row.photo || !row.zh) continue;
    text += `${text ? (gap ? "\n\n" : "\n") : ""}${row.zh}`;
    gap = 0;
  }
  return text;
}

async function uploadPicture(blob, batch, index, total) {
  const answer = await fetch(`/api/blog/manual-upload?batch_id=${encodeURIComponent(batch)}&index=${index}&total=${total}`, {
    method: "POST", headers: { "Content-Type": "image/png" }, body: blob
  });
  const result = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Error(result.error || `图片没有保存：${answer.status}`);
}

async function downloadPicture(blob, filename) {
  const batch = newBatch("download");
  await uploadPicture(blob, batch, 1, 1);
  const link = h("a", {
    href: `/api/blog/manual-download?batch_id=${encodeURIComponent(batch)}&index=1&filename=${encodeURIComponent(filename)}`, download: filename, hidden: true
  });
  document.body.append(link);
  link.click();
  await wait(700);
  link.remove();
}

/* ---------- translation settings and what is remembered ---------- */

function loadLocalDraft() {
  els.rssUrls.value = DEFAULT_RSS_URL;
  const language = localStorage.getItem(LANGUAGE_STORAGE);
  if (LANGUAGES.includes(language)) state.language = language;
  try {
    const draft = JSON.parse(localStorage.getItem(LOCAL_STORAGE_KEY) || "{}");
    if (typeof draft.rssUrls === "string" && draft.rssUrls.trim()) els.rssUrls.value = draft.rssUrls;
    if (PROVIDER_DEFAULTS[draft.provider]) els.provider.value = draft.provider;
    if (typeof draft.model === "string") els.model.value = draft.model;
    if (typeof draft.apiKey === "string" && draft.apiKey.trim()) { /* it was kept here long ago */
      els.apiKey.value = draft.apiKey;
      delete draft.apiKey;
      localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(draft));
    }
  } catch {
    localStorage.removeItem(LOCAL_STORAGE_KEY);
  }
}

function saveLocalDraft() {
  try {
    localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify({ rssUrls: els.rssUrls.value, provider: els.provider.value, model: els.model.value }));
  } catch {
    setStatus("这次填的内容没能记住。", true);
  }
}

function clearLocalDraft() {
  localStorage.removeItem(LOCAL_STORAGE_KEY);
  els.rssUrls.value = state.defaultFeed;
  els.apiKey.value = "";
  els.memberChoice.value = "nogizaka:";
  void loadList();
}

function renderCredentialStatus() {
  const { credentials } = state;
  const provider = PROVIDER_DEFAULTS[credentials?.provider]?.label || credentials?.provider;
  els.apiKeyStatus.textContent = credentials?.configured ? `由 ${provider} 翻译` : "还没有设置翻译，请到“设置 → 翻译”填写。不翻译也可以直接保存原文。";
}

async function saveApiKey() {
  const apiKey = els.apiKey.value.trim();
  if (!apiKey) { setStatus("请先填写 API Key。", true); return; }
  setStatus("正在保存…");
  try {
    state.credentials = await request("/api/blog/credentials", {
      method: "POST", body: { provider: els.provider.value, api_key: apiKey, model: els.model.value }
    });
    els.apiKey.value = "";
    saveLocalDraft();
    renderCredentialStatus();
    setStatus("已保存。");
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function deleteApiKey() {
  setStatus("正在删除…");
  try {
    state.credentials = await request("/api/blog/credentials/delete", { method: "POST", body: {} });
    els.apiKey.value = "";
    renderCredentialStatus();
    setStatus(state.credentials.configured ? "已删除，改用“设置 → 翻译”里的。" : "已删除。");
  } catch (error) {
    setStatus(error.message, true);
  }
}

function updateProviderControls(resetModel) {
  const provider = PROVIDER_DEFAULTS[els.provider.value] || PROVIDER_DEFAULTS.openai;
  if (resetModel || !els.model.value.trim()) els.model.value = provider.model;
  els.apiKey.placeholder = provider.keyName;
}

function providerHeaders() {
  const key = els.apiKey.value.trim();
  return { "x-ai-provider": els.provider.value, ...(key ? { "x-provider-api-key": key } : {}) };
}

/* ---------- small helpers ---------- */

async function request(url, { method = "GET", headers = {}, body } = {}) {
  const response = await fetch(url, {
    method, headers: { "Content-Type": "application/json", ...headers }, body: body ? JSON.stringify(body) : undefined
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `请求失败：${response.status}`);
  return data;
}

function setStatus(message, isError = false) {
  els.status.textContent = message;
  els.status.classList.toggle("is-error", Boolean(isError));
}

/* Dates as on the official sites, which are in Japan. */
function dateIn(value, more = {}) {
  if (!value) return "未注明日期";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Tokyo", ...more }).format(date);
}

function formatDate(value) {
  return dateIn(value);
}

function formatDateTime(value) {
  return dateIn(value, { hour: "2-digit", minute: "2-digit", hour12: false }).replace(/\//g, ".");
}

function fileBase(value) {
  return String(value || "").replace(/[\\/:*?"<>|\n]/g, "").replace(/\s+/g, "-").slice(0, 42) || "nogizaka-blog";
}

function canvasToBlob(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("图片没有生成，可能有照片暂时读不到。"))), "image/png");
  });
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function clampNumber(value, min, max) {
  return Number.isFinite(value) ? Math.max(min, Math.min(max, value)) : min;
}

void init();
