const state = {
  defaultFeed: "https://rsshub.yuk15n0w.asia/nogizaka46/blog",
  hinatazaka: { names: {}, colors: ["#2787b8", "#5bbee5"] },
  entries: [],
  turn: 0,
  opened: false,
  feeds: [],
  selectedId: null,
  hasServerKey: false,
  credentials: null,
  defaultModel: "gpt-5.4-mini"
};

const LOCAL_STORAGE_KEY = "nogizaka-blog-studio-local-v1";
const DEFAULT_RSS_URL = "https://rsshub.yuk15n0w.asia/nogizaka46/blog";
const PROVIDER_DEFAULTS = {
  openai: { label: "ChatGPT", model: "gpt-5.4-mini", keyName: "OpenAI API Key" },
  gemini: { label: "Gemini", model: "gemini-2.5-flash", keyName: "Gemini API Key" },
  deepseek: { label: "DeepSeek", model: "deepseek-v4-flash", keyName: "DeepSeek API Key" }
};

const themes = {
  official: {
    layout: "official",
    memberAccent: true,
    bg: "#ffffff",
    ink: "#3f4350",
    muted: "#8f93a3",
    accent: "#b447c8",
    accent2: "#7f2aa5",
    line: "#b447c8",
    soft: "#f7f5f8"
  },
  violet: {
    bg: "#fffdf9",
    ink: "#24232d",
    muted: "#74707c",
    accent: "#6e4aa8",
    accent2: "#cf5e7d",
    line: "#c9953a",
    soft: "#f4edf8"
  },
  sakura: {
    bg: "#fffafa",
    ink: "#2d2530",
    muted: "#7b6f77",
    accent: "#cf5e7d",
    accent2: "#18847d",
    line: "#d9a255",
    soft: "#fff0f4"
  },
  ink: {
    bg: "#fcfbf7",
    ink: "#202029",
    muted: "#64616a",
    accent: "#202029",
    accent2: "#6e4aa8",
    line: "#18847d",
    soft: "#eeeeea"
  }
};

const memberPalettes = [
  { accent: "#b447c8", accent2: "#7f2aa5", soft: "#f8f1fb", line: "#b447c8" },
  { accent: "#8e67d7", accent2: "#a84bb8", soft: "#f3effd", line: "#8e67d7" },
  { accent: "#d05b89", accent2: "#a342b3", soft: "#fff1f6", line: "#d05b89" },
  { accent: "#2b9d94", accent2: "#7f2aa5", soft: "#eef8f7", line: "#2b9d94" },
  { accent: "#c28a2c", accent2: "#9b4ec1", soft: "#fff8ea", line: "#c28a2c" },
  { accent: "#4d78c7", accent2: "#a342b3", soft: "#eef4ff", line: "#4d78c7" }
];

const penlightColors = {
  "白": "#ffffff",
  "オレンジ": "#f28a24",
  "青": "#2f66d8",
  "黄": "#f4d23a",
  "紫": "#7f2aa5",
  "紫色": "#7f2aa5",
  "緑": "#22a65d",
  "ピンク": "#f06aa7",
  "赤": "#df3f45",
  "水色": "#5bc8ee",
  "黄緑": "#9bd84a",
  "ターコイズ": "#28bfc3"
};

const memberProfiles = [
  ["伊藤理々杏", "Ito Riria", "紫", "赤"],
  ["岩本蓮加", "Iwamoto Renka", "赤", "ピンク"],
  ["梅澤美波", "Umezawa Minami", "青", "水色"],
  ["吉田綾乃クリスティー", "Yoshida Ayano Christie", "ピンク", "紫"],
  ["遠藤さくら", "Endo Sakura", "ピンク", "白"],
  ["賀喜遥香", "Kaki Haruka", "オレンジ", "緑"],
  ["金川紗耶", "Kanagawa Saya", "水色", "赤"],
  ["黒見明香", "Kuromi Haruka", "紫", "緑"],
  ["柴田柚菜", "Shibata Yuna", "青", "黄緑"],
  ["田村真佑", "Tamura Mayu", "紫", "水色"],
  ["筒井あやめ", "Tsutsui Ayame", "紫", "紫色"],
  ["林瑠奈", "Hayashi Runa", "ピンク", "ピンク"],
  ["弓木奈於", "Yumiki Nao", "赤", "黄緑"],
  ["五百城茉央", "Ioki Mao", "ターコイズ", "青"],
  ["池田瑛紗", "Ikeda Teresa", "緑", "白"],
  ["一ノ瀬美空", "Ichinose Miku", "水色", "水色"],
  ["井上和", "Inoue Nagi", "赤", "白"],
  ["岡本姫奈", "Okamoto Hina", "紫", "青"],
  ["小川彩", "Ogawa Aya", "白", "白"],
  ["奥田いろは", "Okuda Iroha", "黄緑", "ピンク"],
  ["川﨑桜", "Kawasaki Sakura", "ピンク", "緑"],
  ["菅原咲月", "Sugawara Satsuki", "ピンク", "水色"],
  ["冨里奈央", "Tomisato Nao", "ターコイズ", "ターコイズ"],
  ["中西アルノ", "Nakanishi Aruno", "水色", "ターコイズ"],
  ["愛宕心響", "Atago Kokone", "ピンク", "青"],
  ["大越ひなの", "Okoshi Hinano", "白", "黄"],
  ["小津玲奈", "Ozu Reina", "紫", "ターコイズ"],
  ["川端晃菜", "Kawabata Hina", "水色", "緑"],
  ["海邉朱莉", "Kaibe Akari", "青", "赤"],
  ["鈴木佑捺", "Suzuki Yuna", "水色", "白"],
  ["瀬戸口心月", "Setoguchi Mitsuki", "青", "黄"],
  ["長嶋凛桜", "Nagashima Rio", "ピンク", "オレンジ"],
  ["増田三莉音", "Masuda Mirine", "青", "青"],
  ["森平麗心", "Morihira Urumi", "黄", "黄"],
  ["矢田萌華", "Yada Moeka", "白", "紫"]
].map(([name, roman, colorA, colorB]) => ({
  name,
  key: normalizeMemberName(name),
  roman,
  colorNames: [colorA, colorB],
  colors: [penlightColors[colorA], penlightColors[colorB]]
}));

const rubyDictionary = [
  ["リアルミーグリ", "real meet"],
  ["バースデーライブ", "birthday live"],
  ["東京ドーム", "tokyo dome"],
  ["サウナハット", "sauna hat"],
  ["イベント", "event"],
  ["ライブ", "live"],
  ["タイプ", "type"],
  ["サウナ", "sauna"],
  ["ハット", "hat"],
  ["ゲット", "get"],
  ["パック", "pack"],
  ["ドーム", "dome"]
].sort((a, b) => b[0].length - a[0].length);

const els = {
  rssUrls: document.querySelector("#rssUrls"),
  memberChoice: document.querySelector("#memberChoice"),
  translationOptions: document.querySelector("#translationOptions"),
  entryLimit: document.querySelector("#entryLimit"),
  targetLanguage: document.querySelector("#targetLanguage"),
  provider: document.querySelector("#provider"),
  apiKey: document.querySelector("#apiKey"),
  apiKeyStatus: document.querySelector("#apiKeyStatus"),
  saveApiKeyButton: document.querySelector("#saveApiKeyButton"),
  deleteApiKeyButton: document.querySelector("#deleteApiKeyButton"),
  model: document.querySelector("#model"),
  toneStyle: document.querySelector("#toneStyle"),
  theme: document.querySelector("#theme"),
  imageSize: document.querySelector("#imageSize"),
  bodyFontSize: document.querySelector("#bodyFontSize"),
  bodyFontSizeValue: document.querySelector("#bodyFontSizeValue"),
  bodyLineHeight: document.querySelector("#bodyLineHeight"),
  bodyLineHeightValue: document.querySelector("#bodyLineHeightValue"),
  paragraphGap: document.querySelector("#paragraphGap"),
  paragraphGapValue: document.querySelector("#paragraphGapValue"),
  rubyMode: document.querySelector("#rubyMode"),
  rubySize: document.querySelector("#rubySize"),
  rubySizeValue: document.querySelector("#rubySizeValue"),
  rubyOpacity: document.querySelector("#rubyOpacity"),
  rubyOpacityValue: document.querySelector("#rubyOpacityValue"),
  fetchButton: document.querySelector("#fetchButton"),
  translateButton: document.querySelector("#translateButton"),
  clearLocalButton: document.querySelector("#clearLocalButton"),
  downloadButton: document.querySelector("#downloadButton"),
  downloadAllButton: document.querySelector("#downloadAllButton"),
  sendTelegramButton: document.querySelector("#sendTelegramButton"),
  status: document.querySelector("#status"),
  entryCount: document.querySelector("#entryCount"),
  feedChips: document.querySelector("#feedChips"),
  entryList: document.querySelector("#entryList"),
  previewCard: document.querySelector("#previewCard"),
  previewTitle: document.querySelector("#previewTitle"),
  sourceLink: document.querySelector("#sourceLink")
};

init();

async function init() {
  loadLocalDraft();
  bindEvents();
  setBusy(false);
  updateProviderControls(false);
  try {
    const health = await request("/api/blog/health");
    state.hasServerKey = health.hasServerKey;
    state.credentials = health.credentials || null;
    state.defaultModel = health.defaultModel || state.defaultModel;
    if (health.hinatazaka) state.hinatazaka = health.hinatazaka;
    if (health.defaultFeed) {
      if (els.rssUrls.value.trim() === DEFAULT_RSS_URL) els.rssUrls.value = health.defaultFeed;
      state.defaultFeed = health.defaultFeed;
    }
    if (state.credentials?.configured && !els.apiKey.value.trim()) {
      els.provider.value = state.credentials.provider || health.defaultProvider || "openai";
      els.model.value = state.credentials.model || state.defaultModel;
      updateProviderControls(false);
    } else if (els.provider.value === "openai" && !els.model.value.trim()) {
      els.model.value = state.defaultModel;
    }
    renderCredentialStatus();
  } catch {
    setStatus("程序没有回应，请重新打开", true);
  }
  if (els.rssUrls.value.trim() === state.defaultFeed && document.documentElement.dataset.world === "hinatazaka") {
    els.rssUrls.value = feedOf("hinatazaka");
  }
  showMemberChoice();
  await openWanted();
  if (!state.opened && els.rssUrls.value.trim()) {
    await fetchFeeds({ silentIfEmpty: true });
  }
}

/* A post from the program's blog page, however old it is. Also called by that page. */
async function openWanted() {
  const id = parent !== window && parent.articleForStudio?.();
  if (!id) return;
  state.opened = true;
  state.turn += 1; // what is still being read does not replace it
  setBusy(true);
  setStatus("正在打开…");
  try {
    const entry = await request(`/api/blog/article?id=${encodeURIComponent(id)}`);
    state.entries = [entry, ...state.entries.filter((item) => item.id !== id)];
    state.selectedId = id;
    chooseMember(entry.member);
    renderEntries();
    renderPreview();
    setStatus("");
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

function bindEvents() {
  els.fetchButton.addEventListener("click", fetchFeeds);
  els.translateButton.addEventListener("click", translateSelected);
  els.saveApiKeyButton.addEventListener("click", saveApiKey);
  els.deleteApiKeyButton.addEventListener("click", deleteApiKey);
  els.clearLocalButton.addEventListener("click", clearLocalDraft);
  els.rssUrls.addEventListener("input", () => {
    showMemberChoice();
    saveLocalDraft();
  });
  els.memberChoice.addEventListener("change", () => {
    els.rssUrls.value = feedOf(els.memberChoice.value);
    showMemberChoice();
    saveLocalDraft();
    void fetchFeeds();
  });
  els.entryLimit.addEventListener("change", () => void fetchFeeds());
  els.provider.addEventListener("change", () => {
    updateProviderControls(true);
    saveLocalDraft();
  });
  els.model.addEventListener("input", saveLocalDraft);
  els.downloadButton.addEventListener("click", () => downloadCurrent());
  els.downloadAllButton.addEventListener("click", downloadAll);
  els.sendTelegramButton.addEventListener("click", sendCurrentToTelegram);
  els.theme.addEventListener("change", renderPreview);
  els.imageSize.addEventListener("change", renderPreview);
  for (const control of [
    els.bodyFontSize,
    els.bodyLineHeight,
    els.paragraphGap,
    els.rubyMode,
    els.rubySize,
    els.rubyOpacity
  ]) {
    control?.addEventListener("input", updateTypographyControls);
    control?.addEventListener("change", updateTypographyControls);
  }
  updateTypographyControls();
}

/* A member is only the last part of the address: "55397", or "hinatazaka/37" of the other group. */
function feedOf(member) {
  const other = member.startsWith("hinatazaka");
  const feed = other ? state.defaultFeed.replace("/nogizaka46/", "/hinatazaka46/") : state.defaultFeed;
  const number = other ? member.split("/")[1] : member;
  return number ? `${feed}/${number}` : feed;
}

/* So that "重新读取" goes on with the posts of the same member. */
function chooseMember(name) {
  const key = normalizeMemberName(name);
  const option = [...els.memberChoice.options].find((item) => item.value !== "own" && normalizeMemberName(item.text) === key);
  if (!option) return;
  els.rssUrls.value = feedOf(option.value);
  showMemberChoice();
}

function showMemberChoice() {
  const url = els.rssUrls.value.trim().replace(/\/$/, "");
  const known = [...els.memberChoice.options].find((option) => option.value !== "own" && feedOf(option.value) === url);
  els.memberChoice.querySelector('[value="own"]').hidden = Boolean(known);
  els.memberChoice.value = known ? known.value : "own";
}

function loadLocalDraft() {
  try {
    const raw = localStorage.getItem(LOCAL_STORAGE_KEY);
    if (!raw) {
      els.rssUrls.value = DEFAULT_RSS_URL;
      return;
    }
    const draft = JSON.parse(raw);
    if (typeof draft.rssUrls === "string" && draft.rssUrls.trim()) {
      els.rssUrls.value = draft.rssUrls;
    } else {
      els.rssUrls.value = DEFAULT_RSS_URL;
    }
    if (typeof draft.provider === "string" && PROVIDER_DEFAULTS[draft.provider]) els.provider.value = draft.provider;
    if (typeof draft.model === "string") els.model.value = draft.model;
    if (typeof draft.apiKey === "string" && draft.apiKey.trim()) {
      els.apiKey.value = draft.apiKey;
      delete draft.apiKey;
      localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(draft));
    }
  } catch {
    localStorage.removeItem(LOCAL_STORAGE_KEY);
    els.rssUrls.value = DEFAULT_RSS_URL;
  }
}

function saveLocalDraft() {
  try {
    const draft = {
      rssUrls: els.rssUrls.value,
      provider: els.provider.value,
      model: els.model.value
    };
    if (!draft.rssUrls.trim() && draft.provider === "openai" && !draft.model.trim()) {
      localStorage.removeItem(LOCAL_STORAGE_KEY);
      return;
    }
    localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(draft));
  } catch {
    setStatus("这次填的内容没能记住。", true);
  }
}

function clearLocalDraft() {
  try {
    localStorage.removeItem(LOCAL_STORAGE_KEY);
  } catch {
    // Ignore storage errors; clearing the visible fields is still useful.
  }
  els.rssUrls.value = state.defaultFeed;
  els.apiKey.value = "";
  showMemberChoice();
  void fetchFeeds();
}

function renderCredentialStatus() {
  const credentials = state.credentials;
  if (!credentials?.configured) {
    els.apiKeyStatus.textContent = "还没有设置翻译，请到“设置 → 翻译”填写。不翻译也可以直接保存原文。";
    els.apiKeyStatus.classList.remove("is-configured");
    return;
  }
  const provider = PROVIDER_DEFAULTS[credentials.provider] || { label: credentials.provider };
  els.apiKeyStatus.textContent = `由 ${provider.label} 翻译`;
  els.apiKeyStatus.classList.add("is-configured");
}

async function saveApiKey() {
  const apiKey = els.apiKey.value.trim();
  if (!apiKey) {
    setStatus("请先填写 API Key。", true);
    return;
  }
  setBusy(true);
  setStatus("正在保存…");
  try {
    state.credentials = await request("/api/blog/credentials", {
      method: "POST",
      body: {
        provider: els.provider.value,
        api_key: apiKey,
        model: els.model.value
      }
    });
    state.hasServerKey = Boolean(state.credentials.configured);
    els.apiKey.value = "";
    saveLocalDraft();
    renderCredentialStatus();
    setStatus("已保存。");
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function deleteApiKey() {
  setBusy(true);
  setStatus("正在删除…");
  try {
    state.credentials = await request("/api/blog/credentials/delete", {
      method: "POST",
      body: {}
    });
    state.hasServerKey = Boolean(state.credentials.configured);
    els.apiKey.value = "";
    renderCredentialStatus();
    setStatus(state.credentials.configured
      ? "已删除，改用“设置 → 翻译”里的。"
      : "已删除。");
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

function updateProviderControls(resetModel) {
  const provider = PROVIDER_DEFAULTS[els.provider.value] || PROVIDER_DEFAULTS.openai;
  const previousDefaults = Object.values(PROVIDER_DEFAULTS).map((item) => item.model);
  if (resetModel || !els.model.value.trim() || previousDefaults.includes(els.model.value.trim())) {
    els.model.value = provider.model;
  }
  els.apiKey.placeholder = provider.keyName;
}

async function fetchFeeds(options = {}) {
  const urls = els.rssUrls.value
    .split(/\r?\n/)
    .map((url) => url.trim())
    .filter(Boolean);

  if (!urls.length) {
    if (options.silentIfEmpty) return;
    setStatus("请先选一位成员，或填写 RSS 链接。", true);
    return;
  }

  const turn = state.turn += 1;
  setBusy(true);
  setStatus("正在读取…");

  try {
    const results = [];
    for (const url of urls) {
      const parsed = await request("/api/blog/fetch-rss", {
        method: "POST",
        body: {
          url,
          limit: Number(els.entryLimit.value || 3)
        }
      });
      results.push(parsed);
    }

    if (turn !== state.turn) return; // another member has been chosen in the meantime
    state.feeds = results.map((result) => result.feed);
    state.entries = results.flatMap((result) => result.entries).map((entry) => ({
      ...entry,
      translation: null
    }));
    state.selectedId = state.entries[0]?.id || null;
    renderEntries();
    renderPreview();
    setStatus(`读到 ${state.entries.length} 篇`);
  } catch (error) {
    if (turn === state.turn) setStatus(error.message, true);
  } finally {
    if (turn === state.turn) setBusy(false);
  }
}

async function translateSelected() {
  const entries = state.entries;
  if (!entries.length) {
    setStatus("没有可翻译的文章。", true);
    return;
  }

  setBusy(true);
  const provider = PROVIDER_DEFAULTS[els.provider.value] || PROVIDER_DEFAULTS.openai;
  setStatus(`${provider.label} 正在翻译…`);

  try {
    const result = await request("/api/blog/translate", {
      method: "POST",
      headers: providerHeaders(),
      body: {
        provider: els.provider.value,
        entries,
        targetLanguage: els.targetLanguage.value,
        toneStyle: els.toneStyle.value,
        model: els.model.value
      }
    });

    const translations = new Map((result.posts || []).map((post) => [post.id, post]));
    state.entries = state.entries.map((entry) => ({
      ...entry,
      translation: translations.get(entry.id) || entry.translation
    }));

    renderEntries();
    renderPreview();
    setStatus(`翻译好了 ${result.posts?.length || 0} 篇`);
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

function renderEntries() {
  els.entryCount.textContent = String(state.entries.length);
  els.feedChips.innerHTML = state.feeds
    .map((feed) => `<span class="chip">${escapeHtml(feed.title)}</span>`)
    .join("");

  els.entryList.innerHTML = state.entries
    .map((entry) => {
      const translated = Boolean(entry.translation);
      const title = translated ? entry.translation.titleZh : entry.title;
      const imageCount = normalizeImages(entry.images || entry.image).length;
      const imageMeta = imageCount ? ` · ${imageCount} 图` : "";
      return `
        <button class="entry-item ${entry.id === state.selectedId ? "is-selected" : ""} ${translated ? "is-translated" : ""}" data-id="${escapeHtml(entry.id)}" type="button">
          <span class="entry-title" lang="ja">${escapeHtml(title)}</span>
          <span class="entry-meta">${escapeHtml(entry.member || entry.feedTitle)} · ${escapeHtml(formatDate(entry.published).replace(`${new Date().getFullYear()}/`, ""))}${imageMeta}</span>
        </button>
      `;
    })
    .join("");

  for (const item of els.entryList.querySelectorAll(".entry-item")) {
    item.addEventListener("click", () => {
      state.selectedId = item.dataset.id;
      renderEntries();
      renderPreview();
    });
  }
}

function renderPreview() {
  const entry = selectedEntry();
  const themeName = els.theme.value;
  els.previewCard.className = `blog-card theme-${themeName}`;

  if (!entry) {
    portraits.row.hidden = true;
    els.previewTitle.textContent = "还没有文章";
    els.sourceLink.href = "#";
    els.previewCard.innerHTML = `
      <div class="empty-state">
        <strong>选一位成员</strong>
        <span>抓取后选择文章，翻译完成即可导出图片。</span>
      </div>
    `;
    return;
  }

  const post = viewModel(entry);
  const theme = themeForPost(themes[themeName] || themes.violet, post.member, post.profile);
  setPreviewTheme(theme);
  els.previewTitle.textContent = post.title;
  els.sourceLink.href = entry.link || "#";

  const content = post.blocks.map((block) => renderPreviewBlock(block, post)).join("");
  const titleDate = formatDateTime(post.published);

  els.previewCard.innerHTML = `
    <div class="blog-kicker">
      <span class="blog-member-stack">
        <span class="blog-roman">${escapeHtml(post.roman)}</span>
        <span class="blog-member">${escapeHtml(post.member)}</span>
      </span>
    </div>
    <div class="blog-title-row">
      <div class="blog-title-meta">
        <h3 class="blog-title"${/[\u3040-\u30ff]/.test(post.title || "") ? ' lang="ja"' : ""} contenteditable="true" spellcheck="false" data-editable="title">${escapeHtml(post.title)}</h3>
        <span class="blog-date">${escapeHtml(titleDate)}</span>
      </div>
      <span class="blog-share" aria-hidden="true"><i></i><i></i><i></i></span>
      ${themeName === "official" ? '<div class="blog-profile empty"><img alt=""><i lang="ja"></i><b lang="ja"></b><small lang="ja"></small></div>' : ""}
    </div>
    <div class="blog-source">${escapeHtml(post.feedTitle)}</div>
    <div class="blog-body">${content}</div>
  `;

  for (const image of els.previewCard.querySelectorAll(".blog-photo img")) {
    image.addEventListener("error", () => image.closest(".blog-photo")?.remove());
  }
  els.previewCard.classList.toggle("of-hinatazaka", post.group === "hinatazaka");
  bindPreviewEditing();
  showPortrait(entry);
}

function setPreviewTheme(theme) {
  const settings = getTypographySettings();
  els.previewCard.style.setProperty("--member-a", theme.memberA || theme.accent);
  els.previewCard.style.setProperty("--member-b", theme.memberB || theme.accent2);
  els.previewCard.style.setProperty("--card-a", theme.accent);
  els.previewCard.style.setProperty("--card-b", theme.accent2);
  els.previewCard.style.setProperty("--member-soft-a", hexToRgba(theme.memberA || theme.accent, 0.055));
  els.previewCard.style.setProperty("--member-soft-b", hexToRgba(theme.memberB || theme.accent2, 0.055));
  els.previewCard.style.setProperty("--member-mid-a", hexToRgba(theme.memberA || theme.accent, 0.14));
  els.previewCard.style.setProperty("--member-mid-b", hexToRgba(theme.memberB || theme.accent2, 0.14));
  els.previewCard.style.setProperty("--body-font-size", `${settings.bodyFontSize}px`);
  els.previewCard.style.setProperty("--body-line-height", String(settings.bodyLineHeight));
  els.previewCard.style.setProperty("--body-paragraph-gap", `${settings.paragraphGap}px`);
  els.previewCard.style.setProperty("--ruby-size", `${settings.rubySize}px`);
  els.previewCard.style.setProperty("--ruby-opacity", String(settings.rubyOpacity));
}

function updateTypographyControls() {
  const settings = getTypographySettings();
  if (els.bodyFontSizeValue) els.bodyFontSizeValue.textContent = String(settings.bodyFontSize);
  if (els.bodyLineHeightValue) els.bodyLineHeightValue.textContent = settings.bodyLineHeight.toFixed(2);
  if (els.paragraphGapValue) els.paragraphGapValue.textContent = String(settings.paragraphGap);
  if (els.rubySizeValue) els.rubySizeValue.textContent = String(settings.rubySize);
  if (els.rubyOpacityValue) els.rubyOpacityValue.textContent = settings.rubyOpacity.toFixed(2);

  if (selectedEntry()) {
    renderPreview();
  } else {
    const theme = themeForPost(themes[els.theme?.value] || themes.violet, "");
    setPreviewTheme(theme);
  }
}

function getTypographySettings() {
  const bodyFontSize = clampNumber(Number(els.bodyFontSize?.value || 20), 16, 28);
  const bodyLineHeight = clampNumber(Number(els.bodyLineHeight?.value || 1.85), 1.35, 2.4);
  const paragraphGap = clampNumber(Number(els.paragraphGap?.value || 34), 0, 72);
  const rubySize = clampNumber(Number(els.rubySize?.value || 10), 8, 16);
  const rubyOpacity = clampNumber(Number(els.rubyOpacity?.value || 0.6), 0.25, 1);
  const rubyEnabled = (els.rubyMode?.value || "auto") !== "off";
  const canvasScale = 1.5;

  return {
    bodyFontSize,
    bodyLineHeight,
    paragraphGap,
    rubyEnabled,
    rubySize,
    rubyOpacity,
    canvasFontSize: Math.round(bodyFontSize * canvasScale),
    canvasLineHeight: Math.round(bodyFontSize * bodyLineHeight * canvasScale),
    canvasParagraphGap: Math.round(paragraphGap * canvasScale),
    canvasRubySize: Math.round(rubySize * canvasScale),
    canvasRubyOffset: Math.round(bodyFontSize * 0.86 * canvasScale)
  };
}

function bindPreviewEditing() {
  const title = els.previewCard.querySelector("[data-editable='title']");
  const body = els.previewCard.querySelector(".blog-body");

  title?.addEventListener("input", () => {
    const entry = selectedEntry();
    if (!entry) return;
    const value = normalizeEditableText(title.innerText) || "Untitled";
    if (entry.translation) {
      entry.translation.titleZh = value;
    } else {
      entry.title = value;
    }
    els.previewTitle.textContent = value;
  });

  title?.addEventListener("blur", renderEntries);

  body?.addEventListener("input", () => {
    saveEditableBody();
  });

  for (const paragraph of els.previewCard.querySelectorAll("[data-editable='body']")) {
    paragraph.addEventListener("focus", () => {
      paragraph.textContent = paragraph.dataset.text || normalizeEditableText(paragraph.innerText);
    });
    paragraph.addEventListener("input", () => {
      paragraph.dataset.text = normalizeEditableText(paragraph.innerText);
    });
    paragraph.addEventListener("blur", () => {
      paragraph.dataset.text = normalizeEditableText(paragraph.innerText);
      saveEditableBody();
      renderPreview();
    });
  }
}

function saveEditableBody() {
  const entry = selectedEntry();
  const body = els.previewCard.querySelector(".blog-body");
  if (!entry || !body) return;

  const parts = [];
  for (const child of body.children) {
    if (child.matches(".blog-photo")) {
      const imageIndex = Number(child.dataset.imageIndex);
      if (Number.isFinite(imageIndex)) parts.push(`[IMAGE_${imageIndex + 1}]`);
      continue;
    }

    if (child.matches("p")) {
      const text = normalizeEditableText(child.dataset.text || child.innerText);
      if (text) parts.push(text);
    }
  }

  const value = parts.join("\n\n");
  if (entry.translation) {
    entry.translation.bodyZh = value;
  } else {
    entry.contentTextMarked = value;
    entry.contentText = parts.filter((part) => !/^\[IMAGE_\d+\]$/.test(part)).join("\n\n");
  }
}

function normalizeEditableText(value) {
  return String(value || "")
    .replace(/\u00a0/g, " ")
    .replace(/\r/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function renderPreviewBlock(block, post) {
  if (block.type === "image" && block.image) {
    return `
      <figure class="blog-photo blog-photo-inline" data-image-index="${block.imageIndex}">
        <img src="${escapeHtml(imageSrc(block.image))}" alt="${escapeHtml(block.image.alt || post.title)}" loading="lazy">
      </figure>
    `;
  }

  return splitParagraphs(block.text)
    .map((paragraph) => `<p contenteditable="true" spellcheck="false" data-editable="body" data-text="${escapeHtml(paragraph)}">${renderRubyText(paragraph)}</p>`)
    .join("");
}

function renderRubyText(text) {
  const settings = getTypographySettings();
  if (!settings.rubyEnabled) return escapeHtml(text);

  let output = "";
  let index = 0;
  const value = String(text || "");
  while (index < value.length) {
    const found = findRubyEntry(value, index);
    if (found) {
      output += `<ruby>${escapeHtml(found[0])}<rt>${escapeHtml(found[1])}</rt></ruby>`;
      index += found[0].length;
      continue;
    }
    output += escapeHtml(value[index]);
    index += 1;
  }
  return output;
}

function findRubyEntry(text, index) {
  return rubyDictionary.find(([word]) => text.startsWith(word, index));
}

async function downloadCurrent() {
  const entry = selectedEntry();
  if (!entry) {
    setStatus("没有可导出的文章。", true);
    return;
  }
  setBusy(true);
  setStatus("正在生成图片…");
  try {
    const post = viewModel(entry);
    const canvas = await renderPostCanvas(post);
    await downloadCanvas(canvas, `${fileBase(post.title)}.png`);
    setStatus("图片已保存。");
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function sendCurrentToTelegram() {
  const entry = selectedEntry();
  if (!entry) {
    setStatus("没有可发送的文章。", true);
    return;
  }
  setBusy(true);
  setStatus("正在生成图片并发送…");
  try {
    saveEditableBody();
    const post = viewModel(entry);
    const canvas = await renderPostCanvas(post);
    const blob = await canvasToBlob(canvas);
    const batchId = typeof globalThis.crypto?.randomUUID === "function"
      ? globalThis.crypto.randomUUID()
      : `blog-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
    const uploadResponse = await fetch(
      `/api/blog/manual-upload?batch_id=${encodeURIComponent(batchId)}&index=1&total=1`,
      {
        method: "POST",
        headers: { "Content-Type": "image/png" },
        body: blob
      }
    );
    const uploadResult = await uploadResponse.json().catch(() => ({}));
    if (!uploadResponse.ok) {
      throw new Error(uploadResult.error || `图片没有传上去：${uploadResponse.status}`);
    }
    const result = await request("/api/blog/manual-send", {
      method: "POST",
      body: {
        batch_id: batchId,
        page_count: 1,
        member: entry.member || entry.feedTitle || "乃木坂46",
        title: entry.title || "",
        published: entry.published || "",
        link: entry.link || "",
        contentText: entry.contentText || entry.summary || "",
        translation: entry.translation ? {
          member: entry.translation.member || entry.member || "",
          titleZh: entry.translation.titleZh || "",
          bodyZh: entry.translation.bodyZh || ""
        } : {}
      }
    });
    setStatus(`已发送到 ${result.targets?.join("、") || "Telegram"}。`);
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function downloadAll() {
  if (!state.entries.length) {
    setStatus("没有可导出的文章。", true);
    return;
  }

  setBusy(true);
  setStatus("正在生成图片…");
  try {
    for (const entry of state.entries) {
      const post = viewModel(entry);
      const canvas = await renderPostCanvas(post);
      await downloadCanvas(canvas, `${fileBase(post.title)}.png`);
      await wait(260);
    }
    setStatus(`保存了 ${state.entries.length} 张图片`);
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function renderPostCanvas(post) {
  const theme = themeForPost(themes[els.theme.value] || themes.violet, post.member, post.profile);
  const typography = getTypographySettings();
  const size = els.imageSize.value;
  const imageLimit = 12;
  const loadedImages = await loadCanvasImages(post.images.slice(0, imageLimit));

  if (theme.layout === "official") {
    return renderOfficialCanvas(post, theme, size, loadedImages, typography, await portraitForCanvas(post));
  }

  const width = 1080;
  const fixedHeight = size === "square" ? 1080 : size === "portrait" ? 1350 : null;
  const paddingX = 92;
  const maxWidth = width - paddingX * 2;

  const measureCanvas = document.createElement("canvas");
  const measure = measureCanvas.getContext("2d");
  measure.font = font(42, 800);
  const titleLines = titleLinesOf(measure, post.title, maxWidth);
  measure.font = font(typography.canvasFontSize, 500);
  const bodyBlocks = prepareCanvasBlocks(measure, post.blocks, maxWidth, loadedImages, {
    lineHeight: typography.canvasLineHeight,
    paragraphGap: typography.canvasParagraphGap,
    imageGap: 42,
    maxImageHeight: 760
  });

  let height = fixedHeight || 270 + titleLines.length * 58 + measureBlockHeight(bodyBlocks) + 210;
  height = Math.max(height, fixedHeight || 1350);
  height = Math.min(height, size === "long" ? 9000 : height);

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = theme.bg;
  ctx.fillRect(0, 0, width, height);
  drawTexture(ctx, width, height, theme);

  ctx.fillStyle = theme.accent;
  ctx.fillRect(0, 0, 18, height);
  ctx.fillStyle = theme.soft;
  ctx.fillRect(18, 0, 18, height);

  let y = 92;
  ctx.fillStyle = theme.accent;
  ctx.font = font(24, 800);
  ctx.fillText(post.member.toUpperCase(), paddingX, y);
  ctx.fillStyle = theme.muted;
  ctx.textAlign = "right";
  ctx.fillText(formatDate(post.published), width - paddingX, y);
  ctx.textAlign = "left";

  y += 78;
  ctx.fillStyle = theme.ink;
  ctx.font = font(54, 900);
  for (const line of titleLines) {
    ctx.fillText(line, paddingX, y);
    y += 64;
  }

  y += 12;
  ctx.fillStyle = theme.muted;
  ctx.font = font(25, 700);
  ctx.fillText(post.feedTitle, paddingX, y);

  y += 56;
  ctx.fillStyle = theme.ink;
  ctx.font = font(typography.canvasFontSize, 500);
  const bottomLimit = height - 132;
  y = drawCanvasBlocks(ctx, bodyBlocks, paddingX, y, maxWidth, bottomLimit, fixedHeight, theme, {
    fontSize: typography.canvasFontSize,
    fontWeight: 500,
    lineHeight: typography.canvasLineHeight,
    paragraphGap: typography.canvasParagraphGap,
    imageGap: 42,
    rubyEnabled: typography.rubyEnabled,
    rubySize: typography.canvasRubySize,
    rubyOpacity: typography.rubyOpacity,
    rubyOffset: typography.canvasRubyOffset
  });
  if (fixedHeight && y > bottomLimit - 40) {
    ctx.fillStyle = theme.muted;
    ctx.fillText("...", paddingX, bottomLimit);
  }

  ctx.fillStyle = theme.muted;
  ctx.font = font(20, 700);
  ctx.textAlign = "right";
  ctx.fillText(post.link.replace(/\?.*$/, ""), width - paddingX, height - 42);
  ctx.textAlign = "left";

  return canvas;
}

function renderOfficialCanvas(post, theme, size, loadedImages, typography, portrait) {
  const width = size === "square" ? 1080 : 1440;
  const fixedHeight = size === "square" ? 1080 : size === "portrait" ? 1800 : null;
  const paddingX = size === "square" ? 86 : 150;
  const sideWidth = size === "square" ? 0 : 320;
  const sideGap = sideWidth ? 86 : 0;
  const contentWidth = width - paddingX * 2 - sideWidth - sideGap;
  const headerHeight = size === "square" ? 210 : 285;
  const titleBandHeight = size === "square" ? 210 : 245;

  const measureCanvas = document.createElement("canvas");
  const measure = measureCanvas.getContext("2d");
  measure.font = font(44, 500, true);
  const titleSideSpace = size === "square" ? (portrait.element ? 190 : 120) : 160;
  const titleLines = titleLinesOf(measure, post.title, Math.max(360, contentWidth - titleSideSpace));
  measure.font = font(typography.canvasFontSize, 500);
  const bodyBlocks = prepareCanvasBlocks(measure, post.blocks, contentWidth, loadedImages, {
    lineHeight: typography.canvasLineHeight,
    paragraphGap: typography.canvasParagraphGap,
    imageGap: 48,
    maxImageHeight: 760
  });

  let height = fixedHeight || headerHeight + titleBandHeight + measureBlockHeight(bodyBlocks) + 190;
  height = Math.max(height, fixedHeight || 1500);
  height = Math.min(height, size === "long" ? 9500 : height);

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  drawSupportColorBackground(ctx, width, height, theme);
  ctx.fillStyle = theme.accent;
  ctx.fillRect(0, 0, width, 7);
  drawOfficialHeader(ctx, post, theme, width, headerHeight);

  const bandY = headerHeight;
  const bandGradient = ctx.createLinearGradient(0, bandY, width, bandY + titleBandHeight);
  bandGradient.addColorStop(0, hexToRgba(theme.memberA || theme.accent, 0.018));
  bandGradient.addColorStop(0.5, "#f7f7f8");
  bandGradient.addColorStop(1, hexToRgba(theme.memberB || theme.accent2, 0.018));
  ctx.fillStyle = bandGradient;
  ctx.fillRect(0, bandY, width, titleBandHeight);
  const bodyY = bandY + titleBandHeight;
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = "source-over";
  drawReadableSupportColorBody(ctx, 0, bodyY, width, height - bodyY, theme);
  ctx.fillStyle = theme.accent;
  ctx.font = font(42, 500, true);
  let titleY = bandY + 78;
  const titleDate = formatDateTime(post.published);
  const visibleTitleLines = titleLines.slice(0, 3);
  for (const [index, line] of visibleTitleLines.entries()) {
    ctx.fillText(line, paddingX, titleY);
    titleY += 54;
  }
  ctx.fillStyle = theme.muted;
  ctx.font = font(21, 700);
  ctx.fillText(titleDate, paddingX, titleY + 14);

  ctx.save();
  if (!sideWidth && portrait.element) {
    const round = post.group === "hinatazaka";
    const wide = round ? 156 : 132;
    drawPortrait(ctx, portrait.element, width - paddingX - wide, bandY + 26, wide, round ? 156 : 160, round ? 78 : 5);
  }
  const shareX = paddingX + contentWidth - 30;
  const shareY = !sideWidth && portrait.element ? -100 : bandY + 108;
  ctx.strokeStyle = "#d9dce4";
  ctx.lineWidth = 2;
  ctx.fillStyle = "rgba(255, 255, 255, 0.72)";
  ctx.beginPath();
  ctx.arc(shareX, shareY, 26, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#4c5260";
  ctx.strokeStyle = "#4c5260";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(shareX - 7, shareY);
  ctx.lineTo(shareX + 8, shareY - 8);
  ctx.moveTo(shareX - 7, shareY);
  ctx.lineTo(shareX + 8, shareY + 8);
  ctx.stroke();
  for (const [dotX, dotY] of [[shareX - 10, shareY], [shareX + 11, shareY - 10], [shareX + 11, shareY + 10]]) {
    ctx.beginPath();
    ctx.arc(dotX, dotY, 4, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();

  const sideX = width - paddingX - sideWidth;
  if (sideWidth) {
    if (post.group === "hinatazaka") drawHinatazakaProfile(ctx, portrait, sideX, bandY + 58, sideWidth);
    else drawOfficialProfileCard(ctx, post, theme, portrait, sideX, bandY + 58, sideWidth, 355);
  }

  let y = bodyY + 76;
  const bottomLimit = height - 118;
  ctx.fillStyle = "#202638";
  ctx.font = font(typography.canvasFontSize, 500);
  y = drawCanvasBlocks(ctx, bodyBlocks, paddingX, y, contentWidth, bottomLimit, fixedHeight, { ...theme, ink: "#202638" }, {
    fontSize: typography.canvasFontSize,
    fontWeight: 500,
    lineHeight: typography.canvasLineHeight,
    paragraphGap: typography.canvasParagraphGap,
    imageGap: 48,
    rubyEnabled: typography.rubyEnabled,
    rubySize: typography.canvasRubySize,
    rubyOpacity: typography.rubyOpacity,
    rubyOffset: typography.canvasRubyOffset
  });
  if (fixedHeight && y > bottomLimit - 44) {
    ctx.fillStyle = theme.muted;
    ctx.fillText("...", paddingX, bottomLimit);
  }

  drawOfficialFooter(ctx, post, theme, width, height, paddingX);
  return canvas;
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

function drawOfficialFooter(ctx, post, theme, width, height, paddingX) {
  ctx.save();
  ctx.fillStyle = theme.accent;
  ctx.font = "500 28px Georgia, 'Times New Roman', serif";
  ctx.fillText(`${post.group.toUpperCase()}46`, paddingX, height - 58);
  ctx.fillStyle = theme.muted;
  ctx.font = font(18, 700);
  ctx.textAlign = "right";
  ctx.fillText(post.link.replace(/\?.*$/, ""), width - paddingX, height - 58, width - paddingX * 2 - 260);
  ctx.restore();
}

function prepareCanvasBlocks(ctx, blocks, width, loadedImages, options) {
  const imageMap = new Map(loadedImages.map((image) => [image.sourceIndex, image]));
  const prepared = [];

  for (const block of blocks) {
    if (block.type === "image") {
      const image = imageMap.get(block.imageIndex);
      if (!image) continue;
      prepared.push({
        type: "image",
        image,
        height: inlineImageHeight(image.element, width, options.maxImageHeight),
        gapAfter: options.imageGap
      });
      continue;
    }

    const paragraphs = splitParagraphs(block.text)
      .map((paragraph) => wrapLines(ctx, paragraph, width))
      .filter((lines) => lines.length);
    if (!paragraphs.length) continue;
    prepared.push({
      type: "text",
      paragraphs,
      gapAfter: options.paragraphGap,
      lineHeight: options.lineHeight
    });
  }

  return prepared;
}

function measureBlockHeight(blocks) {
  let height = 0;
  for (const block of blocks) {
    if (block.type === "image") {
      height += block.height + block.gapAfter;
      continue;
    }
    for (const lines of block.paragraphs) {
      height += lines.length * block.lineHeight + block.gapAfter;
    }
  }
  return height;
}

function drawCanvasBlocks(ctx, blocks, x, y, width, bottomLimit, fixedHeight, theme, options) {
  ctx.font = font(options.fontSize, options.fontWeight);

  for (const block of blocks) {
    if (block.type === "image") {
      if (fixedHeight && y + block.height > bottomLimit) return bottomLimit + 1;
      drawInlineImageFrame(ctx, block.image.element, x, y, width, block.height, theme);
      y += block.height + options.imageGap;
      continue;
    }

    ctx.fillStyle = theme.ink;
    ctx.font = font(options.fontSize, options.fontWeight);
    for (const lines of block.paragraphs) {
      for (const line of lines) {
        if (fixedHeight && y > bottomLimit - options.lineHeight) return bottomLimit + 1;
        drawTextLine(ctx, line, x, y, theme, options);
        y += options.lineHeight;
      }
      y += options.paragraphGap;
    }
  }

  return y;
}

function drawTextLine(ctx, line, x, y, theme, options) {
  ctx.fillStyle = theme.ink;
  ctx.font = font(options.fontSize, options.fontWeight);
  ctx.fillText(line, x, y);

  if (!options.rubyEnabled) return;

  ctx.save();
  ctx.globalAlpha = options.rubyOpacity;
  ctx.fillStyle = theme.ink;
  ctx.font = font(options.rubySize, 800);
  for (const match of rubyMatches(line)) {
    const prefix = line.slice(0, match.index);
    const mainFont = font(options.fontSize, options.fontWeight);
    ctx.font = mainFont;
    const wordWidth = ctx.measureText(match.word).width;
    const prefixWidth = ctx.measureText(prefix).width;
    ctx.font = font(options.rubySize, 800);
    const rubyWidth = ctx.measureText(match.ruby).width;
    ctx.fillText(match.ruby, x + prefixWidth + (wordWidth - rubyWidth) / 2, y - options.rubyOffset);
  }
  ctx.restore();
}

function rubyMatches(text) {
  const value = String(text || "");
  const matches = [];
  let index = 0;
  while (index < value.length) {
    const found = findRubyEntry(value, index);
    if (found) {
      matches.push({ word: found[0], ruby: found[1], index });
      index += found[0].length;
    } else {
      index += 1;
    }
  }
  return matches;
}

function inlineImageHeight(image, width, maxHeight) {
  const naturalWidth = image.naturalWidth || image.width || width;
  const naturalHeight = image.naturalHeight || image.height || width * 0.66;
  const ratioHeight = width * (naturalHeight / naturalWidth);
  return Math.max(260, Math.min(maxHeight, Math.round(ratioHeight)));
}

function drawInlineImageFrame(ctx, image, x, y, width, height, theme) {
  ctx.save();
  ctx.fillStyle = "#ffffff";
  roundRect(ctx, x, y, width, height, 18);
  ctx.fill();
  ctx.clip();
  drawImageContain(ctx, image, x, y, width, height);
  ctx.restore();

  ctx.save();
  ctx.strokeStyle = theme.soft;
  ctx.lineWidth = 6;
  roundRect(ctx, x + 3, y + 3, width - 6, height - 6, 15);
  ctx.stroke();
  ctx.restore();
}

function drawImageContain(ctx, image, x, y, width, height) {
  const sourceWidth = image.naturalWidth || image.width || width;
  const sourceHeight = image.naturalHeight || image.height || height;
  const scale = Math.min(width / sourceWidth, height / sourceHeight);
  const drawWidth = sourceWidth * scale;
  const drawHeight = sourceHeight * scale;
  const drawX = x + (width - drawWidth) / 2;
  const drawY = y + (height - drawHeight) / 2;
  ctx.drawImage(image, drawX, drawY, drawWidth, drawHeight);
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

function drawImageGallery(ctx, images, x, y, width, height, theme) {
  const gap = 18;
  const cols = images.length === 1 ? 1 : 2;
  const rows = Math.ceil(images.length / cols);
  const cellWidth = (width - gap * (cols - 1)) / cols;
  const cellHeight = (height - gap * (rows - 1)) / rows;

  images.forEach((image, index) => {
    const col = index % cols;
    const row = Math.floor(index / cols);
    drawImageFrame(
      ctx,
      image.element,
      x + col * (cellWidth + gap),
      y + row * (cellHeight + gap),
      cellWidth,
      cellHeight,
      theme
    );
  });
}

function drawImageFrame(ctx, image, x, y, width, height, theme) {
  ctx.save();
  roundRect(ctx, x, y, width, height, 22);
  ctx.clip();
  drawImageCover(ctx, image, x, y, width, height);
  ctx.restore();

  ctx.save();
  ctx.strokeStyle = theme.soft;
  ctx.lineWidth = 6;
  roundRect(ctx, x + 3, y + 3, width - 6, height - 6, 19);
  ctx.stroke();
  ctx.restore();
}

function drawImageCover(ctx, image, x, y, width, height) {
  const sourceWidth = image.naturalWidth || image.width || width;
  const sourceHeight = image.naturalHeight || image.height || height;
  const scale = Math.max(width / sourceWidth, height / sourceHeight);
  const drawWidth = sourceWidth * scale;
  const drawHeight = sourceHeight * scale;
  const drawX = x + (width - drawWidth) / 2;
  const drawY = y + (height - drawHeight) / 2;
  ctx.drawImage(image, drawX, drawY, drawWidth, drawHeight);
}

async function loadCanvasImages(images) {
  const loaded = await Promise.all(images.map((image, index) => loadCanvasImage({ ...image, sourceIndex: index })));
  return loaded.filter(Boolean);
}

function loadCanvasImage(image) {
  return new Promise((resolve) => {
    const element = new Image();
    element.onload = () => resolve({ ...image, element });
    element.onerror = () => resolve(null);
    element.src = imageSrc(image);
  });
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

function wrapLines(ctx, text, maxWidth) {
  const paragraphs = String(text || "").split(/\r?\n/);
  const lines = [];
  for (const paragraph of paragraphs) {
    const tokens = segmentText(paragraph);
    let line = "";
    for (const token of tokens) {
      const next = line + token;
      if (line && ctx.measureText(next).width > maxWidth) {
        lines.push(line);
        line = token.trimStart();
      } else {
        line = next;
      }
    }
    if (line) lines.push(line);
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

function viewModel(entry) {
  const translation = entry.translation;
  const memberName = translation?.member || entry.member || entry.feedTitle || "乃木坂46";
  const group = groupOf(entry);
  const profile = group === "hinatazaka" ? hinatazakaProfile(entry.member || memberName) : findMemberProfile(memberName);
  const images = normalizeImages(entry.images || entry.image);
  const titleText = cleanDisplayText(translation?.titleZh || entry.title || "Untitled");
  const bodyText = cleanDisplayText(translation?.bodyZh || entry.contentTextMarked || entry.contentText || "暂无正文");
  const blocks = buildPostBlocks(
    bodyText,
    images,
    entry.contentBlocks || [],
    Boolean(translation)
  );

  return {
    id: entry.id,
    title: titleText,
    body: bodyText,
    summary: "",
    group,
    member: memberName,
    roman: profile?.roman || romanizeFallback(memberName),
    profile,
    feedTitle: entry.feedTitle || (group === "hinatazaka" ? "日向坂46 Blog" : "乃木坂46 Blog"),
    published: entry.published || "",
    link: entry.link || "",
    images,
    blocks,
    tags: []
  };
}

function buildPostBlocks(text, images, originalBlocks, isTranslated) {
  const blocksWithMarkers = parseMarkedBlocks(text, images);
  if (blocksWithMarkers.some((block) => block.type === "image")) {
    return blocksWithMarkers;
  }

  const normalizedOriginal = normalizeContentBlocks(originalBlocks, images);
  if (isTranslated && normalizedOriginal.some((block) => block.type === "image")) {
    return distributeTranslatedText(text, normalizedOriginal, images);
  }

  if (normalizedOriginal.length) {
    return normalizedOriginal;
  }

  return [
    ...splitParagraphs(text).map((paragraph) => ({ type: "text", text: paragraph })),
    ...images.map((image, imageIndex) => ({ type: "image", image, imageIndex }))
  ];
}

function parseMarkedBlocks(text, images) {
  const blocks = [];
  const parts = String(text || "").split(/(\[IMAGE_\d+\])/g);

  for (const part of parts) {
    const marker = part.match(/^\[IMAGE_(\d+)\]$/);
    if (marker) {
      const imageIndex = Number(marker[1]) - 1;
      const image = images[imageIndex];
      if (image) blocks.push({ type: "image", image, imageIndex });
      continue;
    }

    for (const paragraph of splitParagraphs(part)) {
      blocks.push({ type: "text", text: paragraph });
    }
  }

  return blocks;
}

function cleanDisplayText(value) {
  return String(value || "")
    .replace(/<\/?(?:strong|b|em|i|span)[^>]*>/gi, "")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .trim();
}

function normalizeContentBlocks(blocks, images) {
  if (!Array.isArray(blocks)) return [];

  return blocks.flatMap((block) => {
    if (block.type === "image") {
      const imageIndex = Number(block.imageIndex);
      const image = images[imageIndex];
      return image ? [{ type: "image", image, imageIndex }] : [];
    }

    return splitParagraphs(block.text).map((paragraph) => ({ type: "text", text: paragraph }));
  });
}

function distributeTranslatedText(text, originalBlocks, images) {
  const paragraphs = splitParagraphs(text.replace(/\[IMAGE_\d+\]/g, ""));
  const textBlockCount = Math.max(1, originalBlocks.filter((block) => block.type === "text").length);
  const output = [];
  let paragraphIndex = 0;
  let remainingTextBlocks = textBlockCount;

  for (const block of originalBlocks) {
    if (block.type === "image") {
      const image = images[block.imageIndex];
      if (image) output.push({ type: "image", image, imageIndex: block.imageIndex });
      continue;
    }

    const remainingParagraphs = paragraphs.length - paragraphIndex;
    const take = Math.max(remainingParagraphs > 0 ? 1 : 0, Math.ceil(remainingParagraphs / remainingTextBlocks));
    const textPart = paragraphs.slice(paragraphIndex, paragraphIndex + take).join("\n\n");
    if (textPart) output.push({ type: "text", text: textPart });
    paragraphIndex += take;
    remainingTextBlocks -= 1;
  }

  const leftovers = paragraphs.slice(paragraphIndex).join("\n\n");
  if (leftovers) output.push({ type: "text", text: leftovers });
  return output.length ? output : [{ type: "text", text }];
}

function normalizeImages(value) {
  const rawImages = Array.isArray(value) ? value : value ? [{ url: value }] : [];
  const seen = new Set();
  const images = [];
  for (const image of rawImages) {
    const url = typeof image === "string" ? image : image.url;
    if (!url || seen.has(url)) continue;
    seen.add(url);
    images.push({
      url,
      proxyUrl: typeof image === "object" ? image.proxyUrl : "",
      alt: typeof image === "object" ? image.alt || "" : ""
    });
  }
  return images;
}

function imageSrc(image) {
  return image.proxyUrl || image.url;
}

function themeForPost(baseTheme, member, profile = findMemberProfile(member)) {
  if (!baseTheme.memberAccent) return baseTheme;
  if (profile?.colors?.length === 2) {
    const [memberA, memberB] = profile.colors;
    const textAccent = readableAccent(memberA, memberB, baseTheme.accent);
    const textAccent2 = readableAccent(memberB, memberA, baseTheme.accent2);
    return {
      ...baseTheme,
      accent: textAccent,
      accent2: textAccent2,
      line: textAccent,
      soft: blendHex(memberA, memberB, 0.5, 0.06),
      memberA,
      memberB
    };
  }

  const palette = memberPalettes[stableHash(member) % memberPalettes.length];
  return { ...baseTheme, ...palette, memberA: palette.accent, memberB: palette.accent2 };
}

function readableAccent(primary, secondary, fallback) {
  if (relativeLuminance(primary) < 0.78) return primary;
  if (relativeLuminance(secondary) < 0.78) return secondary;
  return fallback;
}

function relativeLuminance(hex) {
  const { red, green, blue } = hexToRgb(hex);
  const transform = (value) => {
    const channel = value / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * transform(red) + 0.7152 * transform(green) + 0.0722 * transform(blue);
}

function memberInitials(member) {
  const compact = String(member || "46").replace(/\s+/g, "");
  if (!compact) return "46";
  return Array.from(compact).slice(0, 2).join("");
}

function stableHash(value) {
  let hash = 0;
  const text = String(value || "");
  for (let index = 0; index < text.length; index += 1) {
    hash = (hash * 31 + text.charCodeAt(index)) >>> 0;
  }
  return hash;
}

function findMemberProfile(member) {
  const key = normalizeMemberName(member);
  return memberProfiles.find((profile) => profile.key === key || key.includes(profile.key) || profile.key.includes(key));
}

function normalizeMemberName(value) {
  return String(value || "")
    .replace(/\s+/g, "")
    .replace(/髙/g, "高")
    .replace(/﨑/g, "崎")
    .replace(/ヶ/g, "ケ")
    .trim();
}

function romanizeFallback(member) {
  return normalizeMemberName(member) === "乃木坂46" ? "Nogizaka46" : "Member";
}

function hexToRgba(hex, alpha) {
  const normalized = String(hex || "#000000").replace("#", "");
  const full = normalized.length === 3
    ? normalized.split("").map((char) => char + char).join("")
    : normalized.padEnd(6, "0").slice(0, 6);
  const value = parseInt(full, 16);
  const red = (value >> 16) & 255;
  const green = (value >> 8) & 255;
  const blue = value & 255;
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

function blendHex(colorA, colorB, ratio = 0.5, alpha = 1) {
  const a = hexToRgb(colorA);
  const b = hexToRgb(colorB);
  const red = Math.round(a.red * (1 - ratio) + b.red * ratio);
  const green = Math.round(a.green * (1 - ratio) + b.green * ratio);
  const blue = Math.round(a.blue * (1 - ratio) + b.blue * ratio);
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

function hexToRgb(hex) {
  const normalized = String(hex || "#000000").replace("#", "");
  const full = normalized.length === 3
    ? normalized.split("").map((char) => char + char).join("")
    : normalized.padEnd(6, "0").slice(0, 6);
  const value = parseInt(full, 16);
  return {
    red: (value >> 16) & 255,
    green: (value >> 8) & 255,
    blue: value & 255
  };
}

function selectedEntry() {
  return state.entries.find((entry) => entry.id === state.selectedId) || null;
}

function splitParagraphs(value) {
  return String(value || "")
    .split(/\n{1,}/)
    .map((line) => line.trim())
    .filter(Boolean);
}

async function request(url, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {})
  };
  const response = await fetch(url, {
    method: options.method || "GET",
    headers,
    body: options.body ? JSON.stringify(options.body) : undefined
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `请求失败：${response.status}`);
  }
  return data;
}

function providerHeaders() {
  const key = els.apiKey.value.trim();
  return key ? { "x-provider-api-key": key, "x-openai-api-key": key } : {};
}

function setBusy(isBusy) {
  for (const button of [
    els.fetchButton,
    els.translateButton,
    els.saveApiKeyButton,
    els.deleteApiKeyButton,
    els.downloadButton,
    els.downloadAllButton,
    els.sendTelegramButton
  ]) {
    button.disabled = isBusy;
  }
}

function setStatus(message, isError = false) {
  els.status.textContent = message;
  els.status.classList.toggle("is-error", Boolean(isError));
}

function formatDate(value) {
  if (!value) return "未注明日期";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone: "Asia/Tokyo"
  }).format(date);
}

function formatDateTime(value) {
  if (!value) return "未注明日期";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "Asia/Tokyo" // as on the official site
  }).format(date).replace(/\//g, ".");
}

function escapeHtml(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function fileBase(value) {
  const base = String(value || "nogizaka-blog")
    .replace(/[\\/:*?"<>|]/g, "")
    .replace(/\s+/g, "-")
    .slice(0, 42);
  return base || "nogizaka-blog";
}

function canvasToBlob(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (!blob) {
        reject(new Error("图片没有生成，可能有照片暂时读不到。"));
        return;
      }
      resolve(blob);
    }, "image/png");
  });
}

async function downloadCanvas(canvas, filename) {
  const blob = await canvasToBlob(canvas);
  const batchId = typeof globalThis.crypto?.randomUUID === "function"
    ? `download-${globalThis.crypto.randomUUID()}`
    : `download-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
  const uploadResponse = await fetch(
    `/api/blog/manual-upload?batch_id=${encodeURIComponent(batchId)}&index=1&total=1`,
    {
      method: "POST",
      headers: { "Content-Type": "image/png" },
      body: blob
    }
  );
  const uploadResult = await uploadResponse.json().catch(() => ({}));
  if (!uploadResponse.ok) {
    throw new Error(uploadResult.error || `图片没有保存：${uploadResponse.status}`);
  }

  const link = document.createElement("a");
  link.href = `/api/blog/manual-download?batch_id=${encodeURIComponent(batchId)}&index=1&filename=${encodeURIComponent(filename)}`;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  try {
    link.click();
    await wait(1000);
  } finally {
    link.remove();
  }
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function clampNumber(value, min, max) {
  if (!Number.isFinite(value)) return min;
  return Math.max(min, Math.min(max, value));
}
