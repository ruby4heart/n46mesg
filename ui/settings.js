/* The settings: five pages. A change applies at once, one sentence tells how
   things are, and whatever is rarely needed is folded away. */

const SIGNING_IN = ["queued", "logging_in"];
const set = { accounts: null, telegram: null, defaults: null, editing: false, preview: 0, following: false };

function say(id, text = "", tone = "") {
  $(id).textContent = text;
  $(id).dataset.tone = tone;
}

/* Nobody can press a button twice, and a problem is always told. */
async function busy(button, run, tell = (text) => toast(text, "error")) {
  button.disabled = true;
  button.classList.add("busy");
  try {
    return await run();
  } catch (error) {
    tell(error.message);
    return undefined;
  } finally {
    button.disabled = false;
    button.classList.remove("busy");
  }
}

/* ---------- appearance ---------- */

function applyLook() {
  document.documentElement.dataset.look = looksDark() ? "dark" : "light";
  tellGround();
  dressStudio(document.getElementById("blogStudioFrame")?.contentDocument);
}

/* The page for blog pictures is a document of its own and follows the look and the group. */
function dressStudio(page) {
  if (!page?.documentElement) return;
  page.documentElement.dataset.look = document.documentElement.dataset.look;
  page.documentElement.dataset.world = document.body?.dataset.world || "nogizaka";
}

applyLook();
darkOutside.addEventListener("change", applyLook);

/* ---------- accounts ---------- */

function accountState(world) {
  const item = set.accounts?.services?.[world] || {};
  const found = app.watch?.services?.[world]?.subscriptions_found;
  if (SIGNING_IN.includes(item.state)) return { text: "请在弹出的窗口里登录，完成后关闭那个窗口", waiting: true };
  if (item.state === "refreshing") return { text: "正在续期…", on: true };
  if (item.state === "visiting") return { text: "官网窗口开着，关掉后继续自动续期", on: item.signed_in };
  if (item.state === "checking") return { text: "正在确认登录状态…", on: item.signed_in };
  if (item.state === "needs_login") return { text: "需要重新登录一次", note: item.last_error, bad: true };
  if (item.state === "retrying" && !item.works) return { text: "暂时连不上官网，会自动再试", note: "登录没有丢，不用重新登录", on: true };
  if (item.signed_in || app.connected.includes(world)) {
    const kept = item.session_until && set.accounts?.settings?.enabled !== false;
    return { text: found ? `已登录，订阅了 ${found} 位成员` : "已登录", note: kept ? `自动保持，至少到 ${dayHere(item.session_until)}` : "", on: true };
  }
  if (set.accounts && !set.accounts.browser) return { text: "登录要用到 Microsoft Edge，请先安装", bad: true };
  return { text: "还没有登录" };
}

function drawAccounts() {
  for (const card of document.querySelectorAll("[data-account]")) {
    const state = accountState(card.dataset.account);
    const button = card.querySelector("[data-login]");
    card.classList.toggle("on", Boolean(state.on));
    card.classList.toggle("bad", Boolean(state.bad));
    card.querySelector("[data-account-state]").textContent = state.text;
    card.querySelector("[data-account-note]").textContent = state.note || "";
    button.textContent = state.waiting ? "正在登录" : state.on || state.bad ? "重新登录" : "登录";
    button.classList.toggle("secondary", Boolean(state.on && !state.bad));
    button.disabled = Boolean(state.waiting);
  }
  const { settings = {}, services = {} } = set.accounts || {};
  $("keepSignedIn").checked = settings.enabled !== false;
  const until = Object.entries(services).filter(([, item]) => item.token_expires_at)
    .map(([world, item]) => `${WORLDS[world].name.slice(0, 3)}到 ${shortTimeHere(item.token_expires_at)}`);
  $("renewState").textContent = until.length ? `平时不用点，每小时会自动续。这次${until.join("，")}` : "平时不用点，每小时会自动续";
  document.querySelectorAll("[data-renew]").forEach((button) => { button.disabled = !services[button.dataset.renew]?.signed_in; });
}

async function refreshAccounts() {
  set.accounts = await localApi("/api/token-maintenance/status");
  drawAccounts();
}

/* The window for signing in belongs to another program; this waits for its end. */
async function followSignIn() {
  if (set.following) return;
  set.following = true;
  try {
    do {
      await new Promise((done) => window.setTimeout(done, 1500));
      await refreshAccounts();
      drawGuide();
    } while (Object.values(set.accounts.services).some((item) => [...SIGNING_IN, "visiting", "checking", "refreshing"].includes(item.state)));
    app.watch = await localApi("/api/watch/status");
    await refreshLibrary();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    set.following = false;
    drawAccounts();
    drawGuide();
    if (app.page === "home") void renderHome();
  }
}

async function signIn(world) {
  try {
    set.accounts = await post("/api/token-maintenance/login", { service_id: world });
    drawAccounts();
    drawGuide();
    void followSignIn();
  } catch (error) {
    toast(error.message, "error");
  }
}

/* The site itself, for whatever this program does not do: subscribing, sending letters, … */
async function openMessageSite(world = app.world) {
  try {
    set.accounts = await post("/api/message-site", { service_id: world });
    toast(`正在打开${WORLDS[world].name} Message 官网…`);
    drawAccounts();
    void followSignIn();
  } catch (error) {
    toast(error.message, "error");
  }
}

function saveKeeping() {
  const { settings = {} } = set.accounts || {};
  return post("/api/token-maintenance/config", {
    enabled: $("keepSignedIn").checked,
    refresh_before_minutes: settings.refresh_before_minutes || 15,
    services: { nogizaka: { enabled: true }, hinatazaka: { enabled: true } }
  });
}

/* ---------- receiving ---------- */

const ARTICLE_STATES = {
  pending: "等待处理", processing: "正在处理", archived: "已收进来", sent: "已发到 Telegram",
  failed: "没有处理成功", uncertain: "不确定 Telegram 有没有收到"
};
const CHECK_INTERVALS = { 300: "每 5 分钟", 600: "每 10 分钟", 1800: "每半小时", 3600: "每小时", 10800: "每 3 小时" };

const dayHere = (value) => { const day = new Date(value); return `${day.getMonth() + 1}月${day.getDate()}日`; };
const shortTimeHere = (value) => {
  const moment = new Date(value);
  return moment.toDateString() === new Date().toDateString()
    ? `${pad(moment.getHours())}:${pad(moment.getMinutes())}` : localTime(moment);
};

function receivingState() {
  const services = Object.entries(app.watch?.services || {});
  const failing = services.find(([, service]) => ["error", "token_expired"].includes(service.state));
  if (app.watch?.settings_error) return app.watch.settings_error;
  if (!app.watch?.settings?.enabled) return "已关闭";
  if (failing) return `${WORLDS[failing[0]].name}：${failing[1].last_error || "登录已失效"}`;
  if (!app.connected.length) return "登录账号以后开始接收";
  const checked = app.watch.last_cycle_finished;
  return checked ? `全部付费订阅 · 刚才 ${shortTimeHere(checked)} 检查过` : "准备接收";
}

async function refreshSiteSettings() {
  try {
    site.settings = await localApi("/api/blog/status");
    drawSiteSettings();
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

/* One switch for both groups; the table in the more options tells them apart. */
function drawSourceSwitches({ enabled, sources = {} }) {
  for (const input of document.querySelectorAll("[data-source-flag]")) {
    const { sourceKind: kind, sourceFlag: flag } = input.dataset;
    const wanted = Object.keys(WORLDS).filter((world) => sources[`${world}:${kind}`]?.receive);
    const on = wanted.filter((world) => sources[`${world}:${kind}`][flag]);
    input.checked = enabled && on.length > 0;
    input.disabled = !enabled || !wanted.length;
    input.closest(".setting").querySelector("[data-source-note]").textContent =
      input.disabled ? "先在“接收和提醒”里打开" : on.length && on.length < wanted.length ? `只有${WORLDS[on[0]].name}` : "";
  }
}

function drawSiteSettings() {
  const status = site.settings;
  if (!status) return;
  const { settings } = status;
  $("siteEnabled").checked = settings.enabled === true;
  $("siteCheck").disabled = !settings.enabled || status.cycle_running;
  const checked = status.last_cycle_finished ? shortTimeHere(status.last_cycle_finished) : "";
  const broken = Object.entries(status.sources || {}).find(([source, state]) => state.error && settings.sources?.[source]?.receive);
  $("siteState").textContent = settings.error || (!settings.enabled ? "两个团体的成员博客和官方新闻"
    : status.cycle_running ? "正在检查…" : broken ? `${SOURCE_NAMES[broken[0]]}：${broken[1].error}` : checked ? `刚才 ${checked} 检查过` : "准备检查");
  if (settings.error) return;
  drawSiteMatrix(settings.sources, status.sources || {});
  drawSourceSwitches(settings);
  drawSiteRecords(status.entries || []);
  $("siteSubscribed").checked = settings.subscribed_only;
  $("sitePng").checked = settings.render_png;
  const intervals = { ...CHECK_INTERVALS };
  const seconds = settings.poll_interval_seconds;
  intervals[seconds] ||= `每 ${Math.round(seconds / 60)} 分钟`;
  if (document.activeElement !== $("siteInterval")) {
    $("siteInterval").replaceChildren(...Object.entries(intervals).map(([value, label]) => h("option", { value }, label)));
    $("siteInterval").value = String(seconds);
  }
  $("sitePictures").value = settings.pictures;
  $("siteTheme").value = settings.theme;
  $("siteTheme").disabled = !settings.render_png;
  $("siteServerName").textContent = settings.server.replace(/^https?:\/\//, "") + (settings.extra_urls.length ? `，另有 ${settings.extra_urls.length} 个地址` : "");
}

function drawSiteRecords(records) {
  const shown = records.slice(0, 8);
  $("siteRecords").hidden = !shown.length;
  $("siteRecords").replaceChildren(...shown.map((record) => h("div", { class: "site-record" },
    h("button", { type: "button", onclick: () => visitArticle({ entry_id: record.entry_id, service: record.source.split(":")[0], kind: record.source.split(":")[1] }) },
      h("b", { lang: "ja" }, record.title || "无题"),
      h("small", {}, [record.member_name, ARTICLE_STATES[record.status], record.page_count ? `长图 ${record.page_count} 张` : ""].filter(Boolean).join(" · ")),
      record.last_error ? h("small", { class: "bad" }, record.last_error) : null),
    ["failed", "uncertain"].includes(record.status) ? h("button", { type: "button", class: "btn secondary", onclick: () => void retryArticle(record) }, "重试") : null)));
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

async function saveSite(values) {
  try {
    site.settings = await post("/api/site/settings", values);
    if (site.overview) site.overview.enabled = site.settings.settings.enabled;
    drawSiteSettings();
    drawSettingsList();
    return true;
  } catch (error) {
    toast(error.message, "error");
    $("siteMatrix").dataset.shown = "";
    await refreshSiteSettings();
    return false;
  }
}

async function changeServer() {
  const { settings } = site.settings;
  const field = (label, input, small = "") => h("label", { class: "field" }, h("span", { class: "field-name" }, label, small ? h("small", {}, small) : null), input);
  const server = h("input", { value: settings.server, placeholder: "https://rsshub.example.com" });
  const key = h("input", { type: "password", autocomplete: "off", placeholder: settings.server_key_set ? "已保存，留空就不改" : "服务器没有要求就留空" });
  const extra = h("textarea", { class: "short", rows: 2, placeholder: "一般不用填，每行一个完整地址" });
  extra.value = settings.extra_urls.join("\n");
  const results = h("div", { class: "site-results", "aria-live": "polite" });
  const tryIt = h("button", { type: "button", class: "btn secondary", onclick: () => void busy(tryIt, async () => {
    results.replaceChildren(h("p", { class: "hint" }, "正在读取四个来源…"));
    const { results: found } = await post("/api/site/try-server", { server: server.value, server_key: key.value });
    results.replaceChildren(...found.map((result) => h("p", { class: result.error ? "bad" : "good" },
      h("b", {}, SOURCE_NAMES[result.source]),
      h("span", { lang: "ja" }, result.error || `${result.count} 篇 · ${result.seconds} 秒`))));
  }, (text) => results.replaceChildren(h("p", { class: "bad" }, text))) }, "试一下");
  const wanted = await askDialog({
    title: "RSS 服务器",
    body: h("div", { class: "form" },
      field("地址", server, "RSSHub 服务器。换了也不会重复收旧文章"), field("访问密钥", key), field("另外的 RSS 地址", extra),
      h("div", { class: "actions" }, tryIt), results),
    ok: "保存"
  });
  if (!wanted) return;
  const values = { server: server.value, extra_urls: extra.value };
  if (key.value) values.server_key = key.value;
  if (await saveSite(values)) toast("已保存");
}

/* ---------- translation ---------- */

function drawTranslation() {
  const saved = app.watch?.settings?.translation || {};
  const ready = Boolean(saved.api_key_configured);
  $("translateMessages").checked = ready && saved.enabled;
  $("translateMessages").disabled = !ready;
  $("translateChoices").hidden = !ready;
  $("forgetKeyBtn").disabled = !ready && !localStorage.getItem(getActiveProvider().keyStorage);
  const same = saved.provider === getActiveProviderId();
  if (ready && same && saved.model && document.activeElement !== els.ocrModel && els.modelChoice.value) {
    els.ocrModel.value = saved.model;
    drawModels();
  }
  els.openaiKey.placeholder = ready && same ? "已保存，留空就不改" : "sk-...";
}

async function saveTranslation(values = {}, test = false) {
  const provider = getActiveProvider();
  const typed = els.openaiKey.value.trim();
  const result = await post("/api/watch/translation", {
    provider: getActiveProviderId(), model: els.ocrModel.value.trim(), enabled: true, try: test,
    api_key: typed || localStorage.getItem(provider.keyStorage) || "", ...values
  });
  if (typed) localStorage.setItem(provider.keyStorage, typed);
  localStorage.setItem(provider.modelStorage, els.ocrModel.value.trim() || provider.defaultModel);
  app.watch = result;
  drawTranslation();
  drawSettingsList();
  return result;
}

async function forgetTranslation() {
  if (!await askDialog({ title: "删除 API Key", body: "之后的新内容不再翻译，已有的译文会保留。", ok: "删除" })) return;
  await busy($("forgetKeyBtn"), async () => {
    app.watch = await post("/api/watch/translation", { remove: true });
    for (const provider of Object.values(AI_PROVIDERS)) localStorage.removeItem(provider.keyStorage);
    els.openaiKey.value = "";
    say("translationStatus", "已删除");
    drawTranslation();
    drawSettingsList();
  });
}

/* ---------- Telegram ---------- */

const splitChats = (text) => [...new Set(String(text || "").split(/[\s,;，；]+/).filter(Boolean))];

function drawTelegram() {
  const data = set.telegram;
  if (!data) return;
  const form = !data.configured || set.editing;
  $("telegramForm").hidden = !form;
  $("telegramConnected").hidden = form;
  $("telegramKeep").hidden = !data.configured;
  if (!data.configured) return;
  $("telegramTargets").textContent = `发到 ${data.targets.map((target) => target.name).join("、")}`;
  $("telegramBot").textContent = data.bot_username ? `通过 @${data.bot_username}` : "已连接";
  $("telegramSend").checked = data.send;
  $("telegramProtect").checked = data.protect_content;
}

async function findChats(quietly = false) {
  const token = $("telegramBotToken").value.trim();
  if (!token && !set.telegram?.configured) {
    if (!quietly) say("telegramStatus", "请先粘贴机器人的 Token。", "error");
    return;
  }
  const { chats } = await post("/api/telegram/chats", { bot_token: token });
  $("telegramChatOptions").replaceChildren(...chats.map((chat) => h("button", { type: "button", onclick: () => {
    $("telegramChatId").value = [...new Set([...splitChats($("telegramChatId").value), String(chat.id)])].join(", ");
  } }, chat.name || String(chat.id))));
  if (!$("telegramChatId").value.trim() && chats.length === 1) $("telegramChatId").value = String(chats[0].id);
  say("telegramStatus", chats.length || quietly ? "" : "还没有找到会话。先在 Telegram 里给机器人发一句话，再点一次。");
}

async function connectTelegram() {
  say("telegramStatus", "正在连接…");
  set.telegram = await post("/api/telegram/connect", {
    bot_token: $("telegramBotToken").value.trim(), chat_ids: splitChats($("telegramChatId").value)
  });
  /* Older versions kept them here. */
  for (const name of [TELEGRAM_BOT_TOKEN_STORAGE, TELEGRAM_CHAT_ID_STORAGE]) localStorage.removeItem(name);
  $("telegramBotToken").value = "";
  set.editing = false;
  say("telegramStatus");
  drawTelegram();
  drawSettingsList();
  if (app.watch?.settings?.enabled) toast("连接好了，以后的新消息会自动发过去");
  else toast("连接好了，打开自动接收后就会发过去", "", { label: "打开", run: () => void setReceiving(true).then(drawSettingsList) });
}

async function changeTelegram(values) {
  try {
    set.telegram = await post("/api/telegram/settings", values);
  } catch (error) {
    toast(error.message, "error");
  }
  drawTelegram();
  drawSettingsList();
}

function telegramMenu() {
  return [
    { label: "换机器人或发送目标", run: () => {
      set.editing = true;
      $("telegramChatId").value = set.telegram.chat_ids.join(", ");
      drawTelegram();
      void findChats(true).catch(() => {});
    } },
    { label: "检查连接", run: () => void busy($("telegramMore"), async () => {
      const found = await post("/api/telegram/test", { chat_ids: set.telegram.chat_ids });
      toast(`连接正常：${found.targets.map((target) => target.chat_name).join("、")}`);
    }) },
    "-",
    { label: "断开", run: async () => {
      if (await askDialog({ title: "断开 Telegram", body: "机器人的 Token 会从这台电脑删除，新消息不再转发。", ok: "断开" })) await changeTelegram({ disconnect: true });
    } }
  ];
}

const templateValues = () => ({
  enabled: els.telegramTemplateEnabled.checked,
  text_template: els.telegramTextTemplate.value,
  media_template: els.telegramMediaTemplate.value,
  show_original: els.telegramTemplateShowOriginal.checked,
  show_translation: els.telegramTemplateShowTranslation.checked,
  show_timestamp: els.telegramTemplateShowTimestamp.checked
});

function fillTemplate(settings) {
  els.telegramTemplateEnabled.checked = settings.enabled !== false;
  els.telegramTextTemplate.value = settings.text_template || "";
  els.telegramMediaTemplate.value = settings.media_template || "";
  els.telegramTemplateShowOriginal.checked = settings.show_original !== false;
  els.telegramTemplateShowTranslation.checked = settings.show_translation !== false;
  els.telegramTemplateShowTimestamp.checked = settings.show_timestamp !== false;
}

async function openTemplate() {
  const data = await localApi("/api/telegram/template");
  set.defaults = data.defaults;
  fillTemplate(data);
  $("telegramTemplatePreview").textContent = data.preview;
}

function previewTemplate() {
  window.clearTimeout(set.preview);
  set.preview = window.setTimeout(async () => {
    try {
      const { rendered } = await post("/api/telegram/template/preview", { settings: templateValues(), preview_type: "text" });
      $("telegramTemplatePreview").textContent = rendered || "（没有内容）";
      say("telegramTemplateStatus");
    } catch (error) {
      say("telegramTemplateStatus", error.message, "error");
    }
  }, 250);
}

async function openRouting() {
  const data = await localApi("/api/telegram/routing");
  set.routing = data;
  const same = data.notification_targets.join() === data.content_targets.join();
  $("telegramNotificationTargets").value = same ? "" : data.notification_targets.join(", ");
  $("telegramDailyReportEnabled").checked = data.daily_report?.enabled !== false;
  const last = data.daily_report?.status?.last_run;
  say("telegramRoutingStatus", last ? `上一份日报：${{ sent: "已发送", sending: "正在发送", retrying: "等待重试", failed: "没有发出", uncertain: "不确定有没有发出" }[last.status] || last.status}${last.error ? `（${last.error}）` : ""}` : "");
}

async function saveRouting() {
  const { routing } = set;
  const targets = splitChats($("telegramNotificationTargets").value);
  /* Who once gave each kind its own target keeps it. */
  const own = (name) => (routing[name].join() === routing.notification_targets.join() ? targets : routing[name]);
  await post("/api/telegram/routing", {
    content_targets: routing.content_targets,
    notification_targets: targets,
    token_expiry_warning_targets: own("token_expiry_warning_targets"),
    report_targets: own("report_targets"),
    protect_content: routing.protect_content,
    report_enabled: $("telegramDailyReportEnabled").checked
  });
  await openRouting();
  toast("已保存");
}

async function openConsole() {
  const data = await localApi("/api/telegram/console");
  const name = data.bot_username ? `@${data.bot_username}` : "机器人";
  $("clearTelegramConsoleBotBtn").disabled = !data.dedicated_bot_configured;
  if (data.connected) say("telegramConsoleStatus", `可以用了：在 Telegram 里私聊 ${name}，发送 /panel。只有你自己能用。`, "ok");
  else say("telegramConsoleStatus", data.last_error || "正在连接…", data.last_error ? "error" : "");
}

/* What can be folded reads its content when it is opened. */
const FOLDS = {
  foldTemplate: openTemplate, foldRouting: openRouting, foldConsole: openConsole,
  foldRecords: () => refreshOperations()
};

/* ---------- backup ---------- */

const plainSize = (bytes) => (bytes < 1e6 ? "不到 1 MB" : bytes < 1e9 ? `约 ${Math.round(bytes / 1e6)} MB` : `约 ${(bytes / 1e9).toFixed(1)} GB`);

async function saveBackup() {
  const sizes = await localApi("/api/backup");
  const all = h("input", { type: "checkbox" });
  const wanted = await askDialog({
    title: "备份到一个文件",
    body: [
      h("p", {}, `包括全部消息、博客、收藏、小图和设置，大小${plainSize(sizes.small)}。登录、API Key 和机器人的 Token 不会放进去。`),
      sizes.originals ? h("label", { class: "checkline" }, all, h("span", {}, `连同原图、视频和语音（再加 ${plainSize(sizes.originals)}）`)) : null
    ].filter(Boolean),
    ok: "备份"
  });
  if (!wanted) return;
  const query = new URLSearchParams({ nickname: app.nickname });
  if (all.checked) query.set("originals", "1");
  toast("正在整理备份文件…");
  saveFile(`/api/backup/file?${query}`, "sakamichimsg-backup.zip");
}

async function restoreBackup(file) {
  if (!await askDialog({
    title: "从备份恢复",
    body: `把“${file.name}”里的内容加进来。这台电脑上已有的消息和收藏都会保留，设置会换成备份里的。`,
    ok: "恢复"
  })) return;
  toast("正在恢复，请稍等…");
  await busy($("backupRestore"), async () => {
    const response = await fetch("/api/backup/restore", { method: "POST", body: file });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    if (result.nickname && !app.nickname) setNickname(result.nickname);
    app.watch = await localApi("/api/watch/status");
    await refreshLibrary();
    await refreshSite(true);
    await refreshSettings();
    const again = [app.connected.length ? "" : "登录账号", ...result.again.map((name) => (name === "翻译" ? "填写翻译的 API Key" : `连接 ${name}`))].filter(Boolean);
    await askDialog({
      title: "恢复好了",
      body: [
        h("p", {}, `新加进来 ${result.messages} 条消息、${result.articles} 篇文章和 ${result.files} 个文件。`),
        again.length ? h("p", {}, `还需要重新${again.join("、")}。`) : null
      ].filter(Boolean),
      ok: "好的", cancel: false
    });
  });
}

function setNickname(name) {
  app.nickname = name.trim();
  localStorage.setItem(NICKNAME_STORAGE, app.nickname);
  if (document.activeElement !== $("nickname")) $("nickname").value = app.nickname;
  renderMembers();
  redrawLetters();
}

/* ---------- the program ---------- */

function drawRunning() {
  const { watch } = app;
  if (!watch) return;
  const queue = watch.failure_queue || {};
  const lines = [
    `后台：${watch.running ? "运行中" : "没有运行"}${watch.cycle_running ? "，正在检查" : ""}，每 ${watch.settings?.poll_interval_seconds || "-"} 秒检查一次`,
    `上次检查：${operationTime(watch.last_cycle_finished)}，这次启动后转发 ${watch.messages_sent || 0} 条`,
    `没处理完的消息：${queue.active || 0} 条`
  ];
  for (const [world, { name }] of Object.entries(WORLDS)) {
    const service = watch.services?.[world] || {};
    const token = set.accounts?.services?.[world]?.token_expires_at;
    lines.push(`${name}：${WATCH_STATES[service.state] || "尚未检查"}${service.subscriptions_found === undefined ? "" : `，有效订阅 ${service.subscriptions_found} 个`}${token ? `，登录有效到 ${operationTime(token)}` : ""}`);
    if (service.last_error) lines.push(`　${service.last_error}`);
  }
  if (set.accounts) lines.push(`登录用的浏览器：${set.accounts.browser || "没有找到"}`);
  $("watchStatus").textContent = lines.join("\n");
}

const WATCH_STATES = {
  ok: "正常", disabled: "已关闭", waiting_token: "还没有登录", token_expired: "登录已失效", renewing: "正在续期", error: "有问题"
};

/* ---------- the list on the left, and keeping everything up to date ---------- */

function drawSettingsList() {
  const translation = app.watch?.settings?.translation || {};
  const signedIn = Object.keys(WORLDS).filter((world) => accountState(world).on);
  const troubled = Object.keys(WORLDS).some((world) => accountState(world).bad);
  const chats = (set.qq?.chats || []).filter((chat) => chat.state === "on").length;
  const forward = [
    set.telegram?.configured && set.telegram.send ? "Telegram" : "", chats && set.qq.connected ? "QQ" : ""
  ].filter(Boolean);
  const texts = {
    aboutAccount: troubled ? "需要重新登录" : signedIn.length ? `已登录${signedIn.length > 1 ? "两个站点" : WORLDS[signedIn[0]].name}` : "还没有登录",
    aboutReceive: [app.watch?.settings?.enabled ? "消息" : "", site.settings?.settings.enabled ? "博客和新闻" : ""].filter(Boolean).join("、") || "已关闭",
    aboutTranslate: !translation.api_key_configured ? "还没有设置" : `${AI_PROVIDERS[translation.provider]?.label || ""}${translation.enabled ? "" : "，只在需要时"}`,
    aboutForward: forward.length ? forward.join("、") : chats ? "AstrBot 没有连接" : "没有连接",
    aboutApp: "外观、保存位置、备份"
  };
  for (const [id, text] of Object.entries(texts)) if ($(id).textContent !== text) $(id).textContent = text;
}

async function refreshSettings() {
  void readKit().catch(() => {});
  const [accounts, sites, telegram, qq, watch] = await Promise.all([
    localApi("/api/token-maintenance/status"), localApi("/api/blog/status"), localApi("/api/telegram/config"),
    localApi("/api/qq"), localApi("/api/watch/status")
  ]);
  Object.assign(set, { accounts, telegram, qq });
  site.settings = sites;
  app.watch = watch;
  drawAccounts();
  drawSiteSettings();
  drawTelegram();
  renderQq(qq);
  renderReceiving();
  drawTranslation();
  await refreshWords();
  drawRunning();
  drawSettingsList();
  await refreshPlaces();
  if ($("foldConsole").open && $("foldConsole").offsetParent) await openConsole();
  if ($("foldRecords").open && $("foldRecords").offsetParent) await refreshOperations();
}

function showForward(to) {
  press($("forwardTo"), "to", to);
  document.querySelectorAll("[data-forward]").forEach((part) => { part.hidden = part.dataset.forward !== to; });
}

function connectSettings() {
  const on = (id, run, event = "click") => $(id).addEventListener(event, run);
  const told = (id) => (text) => say(id, text, "error");

  document.addEventListener("click", (event) => {
    const { login: world, renew } = event.target.dataset || {};
    if (world) void signIn(world);
    if (renew) void busy(event.target, async () => {
      set.accounts = await post("/api/token-maintenance/refresh", { service_id: renew });
      void followSignIn();
    });
  });
  on("keepSignedIn", () => void saveKeeping().then((data) => { set.accounts = data; }).catch((error) => toast(error.message, "error")), "change");
  on("connectMessageBtn", () => void busy($("connectMessageBtn"), async () => {
    const token = $("messageToken").value.trim().replace(/^Bearer\s+/i, "");
    if (!token) throw new Error("请先粘贴 Token");
    const { groups } = await post("/api/connect", { token, service_id: app.world });
    $("messageToken").value = "";
    populateMessageGroups(groups);
    toast(`${WORLDS[app.world].name}已连接`);
    await refreshLibrary();
    await refreshSettings();
  }));

  on("siteEnabled", (event) => void saveSite({ enabled: event.target.checked }), "change");
  on("siteSubscribed", (event) => void saveSite({ subscribed_only: event.target.checked }), "change");
  on("sitePng", (event) => void saveSite({ render_png: event.target.checked }), "change");
  on("siteInterval", (event) => { event.target.blur(); void saveSite({ poll_interval_seconds: Number(event.target.value) }); }, "change");
  on("sitePictures", (event) => void saveSite({ pictures: event.target.value }), "change");
  on("siteTheme", (event) => void saveSite({ theme: event.target.value }), "change");
  on("siteCheck", () => void checkSite().then(refreshSiteSettings));
  on("siteServerChange", () => void changeServer());
  document.querySelectorAll("[data-source-flag]").forEach((input) => input.addEventListener("change", () => {
    const { sourceKind: kind, sourceFlag: flag } = input.dataset;
    void saveSite({ sources: Object.fromEntries(Object.keys(WORLDS).map((world) => [`${world}:${kind}`, { [flag]: input.checked }])) });
  }));

  els.apiProvider.addEventListener("change", () => { updateProviderFields(true); say("translationStatus"); drawTranslation(); });
  on("saveKeyBtn", () => void busy($("saveKeyBtn"), async () => {
    say("translationStatus", "正在翻译一句话…");
    const { original, sample } = await saveTranslation({}, true);
    els.openaiKey.value = "";
    say("translationStatus", `可以用了：${original} → ${sample}`, "ok");
  }, told("translationStatus")));
  els.openaiKey.addEventListener("keydown", (event) => { if (event.key === "Enter") $("saveKeyBtn").click(); });
  on("translateMessages", (event) => void saveTranslation({ enabled: event.target.checked })
    .catch((error) => { toast(error.message, "error"); drawTranslation(); }), "change");
  on("modelChoice", (event) => {
    if (!event.target.value) {
      drawModels(true);
      els.ocrModel.select();
      return;
    }
    els.ocrModel.value = event.target.value;
    els.ocrModel.hidden = true;
    els.ocrModel.dispatchEvent(new Event("change"));
  }, "change");
  els.ocrModel.addEventListener("change", () => {
    localStorage.setItem(getActiveProvider().modelStorage, els.ocrModel.value.trim() || getActiveProvider().defaultModel);
    if (!app.watch?.settings?.translation?.api_key_configured) return;
    void saveTranslation({ enabled: $("translateMessages").checked }).then(() => toast("已保存")).catch((error) => toast(error.message, "error"));
  });
  on("forgetKeyBtn", () => void forgetTranslation());
  on("wordOpen", () => void openGlossary().catch((error) => toast(error.message, "error")));

  on("forwardTo", (event) => { if (event.target.dataset.to) showForward(event.target.dataset.to); });
  $("telegramBotToken").value = localStorage.getItem(TELEGRAM_BOT_TOKEN_STORAGE) || "";
  $("telegramChatId").value = localStorage.getItem(TELEGRAM_CHAT_ID_STORAGE) || "";
  on("telegramBotToken", () => void findChats(true).catch(() => {}), "change");
  on("loadTelegramChatsBtn", () => void busy($("loadTelegramChatsBtn"), () => findChats(), told("telegramStatus")));
  on("telegramConnect", () => void busy($("telegramConnect"), connectTelegram, told("telegramStatus")));
  on("telegramKeep", () => { set.editing = false; say("telegramStatus"); drawTelegram(); });
  on("telegramMore", (event) => menuBelow(event.currentTarget, telegramMenu()));
  on("telegramSend", (event) => void changeTelegram({ send: event.target.checked }), "change");
  on("telegramProtect", (event) => void changeTelegram({ protect_content: event.target.checked }), "change");

  for (const [id, open] of Object.entries(FOLDS)) {
    $(id).addEventListener("toggle", () => { if ($(id).open) void Promise.resolve(open()).catch((error) => toast(error.message, "error")); });
  }
  $("foldTemplate").addEventListener("input", previewTemplate);
  on("saveTelegramTemplateBtn", () => void busy($("saveTelegramTemplateBtn"), async () => {
    fillTemplate(await post("/api/telegram/template", { settings: templateValues() }));
    say("telegramTemplateStatus");
    toast("已保存，之后的消息会用新的格式");
  }, told("telegramTemplateStatus")));
  on("testTelegramTemplateBtn", () => void busy($("testTelegramTemplateBtn"), async () => {
    const { target } = await post("/api/telegram/template/test", { settings: templateValues(), preview_type: "text" });
    toast(`已发到 ${target}`);
  }, told("telegramTemplateStatus")));
  on("restoreTelegramTemplateBtn", () => { fillTemplate(set.defaults || {}); previewTemplate(); });
  on("saveTelegramRoutingBtn", () => void busy($("saveTelegramRoutingBtn"), saveRouting, told("telegramRoutingStatus")));
  on("sendDueDailyReportBtn", () => void busy($("sendDueDailyReportBtn"), async () => {
    await post("/api/reports/daily/send-due", { check: true });
    await openRouting();
  }, told("telegramRoutingStatus")));
  on("saveTelegramConsoleBotBtn", () => void busy($("saveTelegramConsoleBotBtn"), async () => {
    const token = $("telegramConsoleBotToken").value.trim();
    if (!token) throw new Error("请先填写 Token");
    await post("/api/telegram/console/config", { bot_token: token });
    $("telegramConsoleBotToken").value = "";
    say("telegramConsoleStatus", "已保存，正在连接…");
  }, told("telegramConsoleStatus")));
  on("clearTelegramConsoleBotBtn", () => void busy($("clearTelegramConsoleBotBtn"), async () => {
    await post("/api/telegram/console/config", { clear: true });
    await openConsole();
  }, told("telegramConsoleStatus")));

  on("appearance", (event) => {
    if (!event.target.dataset.look) return;
    localStorage.setItem(LOOK_STORAGE, event.target.dataset.look);
    applyLook();
    press($("appearance"), "look", chosenLook());
  });
  on("splashKind", (event) => {
    if (!event.target.dataset.splash) return;
    localStorage.setItem("sakamichimsg-splash", event.target.dataset.splash);
    void drawSplashChoice().catch(() => {});
  });
  on("nickname", () => setNickname($("nickname").value), "input");
  on("findOldData", () => void busy($("findOldData"), searchOldData));
  on("backupSave", () => void busy($("backupSave"), saveBackup));
  on("backupRestore", () => $("backupFile").click());
  on("backupFile", () => {
    const [file] = $("backupFile").files;
    $("backupFile").value = "";
    if (file) void restoreBackup(file);
  }, "change");
  on("runWatchNowBtn", () => void busy($("runWatchNowBtn"), async () => {
    app.watch = await post("/api/watch/run-once");
    drawRunning();
    toast("正在检查");
  }));
  on("welcomeAgain", () => openGuide());
  showForward("telegram");
  press($("appearance"), "look", chosenLook());
}
