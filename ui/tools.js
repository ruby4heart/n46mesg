/* ---------- work that a closed window still has to finish ---------- */

const work = { running: 0, unsaved: false, told: false, timer: 0 };

function tellWork() {
  window.clearTimeout(work.timer);
  const busy = work.running > 0 || work.unsaved;
  const tell = () => {
    const program = window.pywebview?.api;
    if (busy === work.told || !program?.set_unfinished) return;
    work.told = busy;
    void program.set_unfinished(busy);
  };
  /* Longer work consists of many requests with short pauses between them. */
  if (busy) tell();
  else work.timer = window.setTimeout(tell, 1500);
}

function countWork(send) {
  return async (address, options = {}) => {
    if ((options.method || "GET") === "GET") return send(address, options);
    work.running += 1;
    tellWork();
    try {
      return await send(address, options);
    } finally {
      work.running -= 1;
      tellWork();
    }
  };
}

window.fetch = countWork(window.fetch.bind(window));

/* A browser offers randomUUID only on this computer and over https, not on "http://" and the address of a server. */
const freshId = () => crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");

const COMPOSER_STORAGE = "sakamichimsg_composer";

/* Closing the window ends the page, so the picture being made is kept. */
function keepComposer() {
  const { memberName, defaultTime, avatarDataUrl, messages } = state;
  try {
    localStorage.setItem(COMPOSER_STORAGE, JSON.stringify({ memberName, defaultTime, avatarDataUrl, messages }));
    work.unsaved = false;
  } catch {
    /* Too large to keep, usually because of big pictures: the page has to stay. */
    localStorage.removeItem(COMPOSER_STORAGE);
    work.unsaved = true;
  }
  tellWork();
}

function restoreComposer() {
  try {
    const kept = JSON.parse(localStorage.getItem(COMPOSER_STORAGE));
    if (!Array.isArray(kept?.messages)) return;
    Object.assign(state, kept);
    els.memberName.value = state.memberName;
    els.defaultTime.value = state.defaultTime;
    if (state.avatarDataUrl) els.avatarPreview.src = state.avatarDataUrl;
  } catch {
    localStorage.removeItem(COMPOSER_STORAGE);
  }
}

const state = {
  memberName: "中西 アルノ",
  defaultTime: "5/26 18:03",
  avatarDataUrl: "",
  selectedType: "text",
  editingId: null,
  mediaDraft: null,
  ocrImageDataUrl: "",
  ocrImageName: "",
  importedMessages: [],
  importedMember: null,
  importedGroup: null,
  importedAvatarUrl: "",
  messageSessionRevision: 0,
  sessionPolling: false,
  messages: [
    {
      id: freshId(),
      type: "text",
      time: "5/26 18:03",
      text: "メッセージを入力すると、この形式で表示されます。"
    }
  ]
};

const els = {
  memberName: document.querySelector("#memberName"),
  defaultTime: document.querySelector("#defaultTime"),
  avatarInput: document.querySelector("#avatarInput"),
  avatarPreview: document.querySelector("#avatarPreview"),
  messageService: document.querySelector("#messageService"),
  refreshGroupsBtn: document.querySelector("#refreshGroupsBtn"),
  messageGroup: document.querySelector("#messageGroup"),
  messageFrom: document.querySelector("#messageFrom"),
  messageUntil: document.querySelector("#messageUntil"),
  messageMax: document.querySelector("#messageMax"),
  archiveMedia: document.querySelector("#archiveMedia"),
  importTranslationProvider: document.querySelector("#importTranslationProvider"),
  autoTranslateImports: document.querySelector("#autoTranslateImports"),
  importPreviewTextMode: document.querySelector("#importPreviewTextMode"),
  fetchMessagesBtn: document.querySelector("#fetchMessagesBtn"),
  translateImportsBtn: document.querySelector("#translateImportsBtn"),
  downloadImportMediaBtn: document.querySelector("#downloadImportMediaBtn"),
  selectAllImportsBtn: document.querySelector("#selectAllImportsBtn"),
  replaceImportsBtn: document.querySelector("#replaceImportsBtn"),
  appendImportsBtn: document.querySelector("#appendImportsBtn"),
  messageImportStatus: document.querySelector("#messageImportStatus"),
  messageImportResults: document.querySelector("#messageImportResults"),
  operationsStatus: document.querySelector("#operationsStatus"),
  failureQueue: document.querySelector("#failureQueue"),
  deliveryLedger: document.querySelector("#deliveryLedger"),
  syncTelegramBtn: document.querySelector("#syncTelegramBtn"),
  telegramTemplateEnabled: document.querySelector("#telegramTemplateEnabled"),
  telegramTemplateShowTimestamp: document.querySelector("#telegramTemplateShowTimestamp"),
  telegramTemplateShowTranslation: document.querySelector("#telegramTemplateShowTranslation"),
  telegramTemplateShowOriginal: document.querySelector("#telegramTemplateShowOriginal"),
  telegramTextTemplate: document.querySelector("#telegramTextTemplate"),
  telegramMediaTemplate: document.querySelector("#telegramMediaTemplate"),
  apiProvider: document.querySelector("#apiProvider"),
  openaiKey: document.querySelector("#openaiKey"),
  ocrModel: document.querySelector("#ocrModel"),
  modelChoice: document.querySelector("#modelChoice"),
  ocrImage: document.querySelector("#ocrImage"),
  ocrPrompt: document.querySelector("#ocrPrompt"),
  runOcrBtn: document.querySelector("#runOcrBtn"),
  useTimeBtn: document.querySelector("#useTimeBtn"),
  useOriginalBtn: document.querySelector("#useOriginalBtn"),
  useTranslationBtn: document.querySelector("#useTranslationBtn"),
  useBothBtn: document.querySelector("#useBothBtn"),
  ocrTime: document.querySelector("#ocrTime"),
  ocrOriginal: document.querySelector("#ocrOriginal"),
  ocrTranslation: document.querySelector("#ocrTranslation"),
  ocrStatus: document.querySelector("#ocrStatus"),
  typeTabs: document.querySelector("#typeTabs"),
  messageTime: document.querySelector("#messageTime"),
  messageText: document.querySelector("#messageText"),
  mediaInput: document.querySelector("#mediaInput"),
  noAudio: document.querySelector("#noAudio"),
  saveMessageBtn: document.querySelector("#saveMessageBtn"),
  cancelEditBtn: document.querySelector("#cancelEditBtn"),
  renderBtn: document.querySelector("#renderBtn"),
  downloadBtn: document.querySelector("#downloadBtn"),
  preview: document.querySelector("#preview"),
  messageList: document.querySelector("#messageList"),
  editorTitle: document.querySelector("#editorTitle"),
  canvas: document.querySelector("#exportCanvas"),
  exportResult: document.querySelector("#exportResult"),
  exportImage: document.querySelector("#exportImage")
};

const typeLabel = {
  text: "文字",
  photo: "照片",
  video: "视频",
  audio: "音频"
};

const OPENAI_KEY_STORAGE = "n46mesg-openai-api-key";
const OPENAI_MODEL_STORAGE = "n46mesg-openai-model";
const DEFAULT_OPENAI_MODEL = "gpt-5.4-mini";
const AI_PROVIDER_STORAGE = "n46mesg-api-provider";
const DEEPSEEK_KEY_STORAGE = "n46mesg-deepseek-api-key";
const DEEPSEEK_MODEL_STORAGE = "n46mesg-deepseek-model";
const DEFAULT_DEEPSEEK_MODEL = "deepseek-flash";
const IMPORT_TRANSLATION_PROVIDER_STORAGE = "n46mesg-import-translation-provider";
const AUTO_TRANSLATE_IMPORTS_STORAGE = "n46mesg-auto-translate-imports";
const IMPORT_PREVIEW_TEXT_MODE_STORAGE = "n46mesg-import-preview-text-mode";
const IMPORT_DEFAULTS_VERSION_STORAGE = "n46mesg-import-defaults-version";
const IMPORT_DEFAULTS_VERSION = "2";
const MESSAGE_TOKEN_STORAGE = "n46mesg-message-token";
const MESSAGE_SERVICE_STORAGE = "n46mesg-message-service";
const TELEGRAM_BOT_TOKEN_STORAGE = "n46mesg-telegram-bot-token";
const TELEGRAM_CHAT_ID_STORAGE = "n46mesg-telegram-chat-id";
const MAX_TRANSLATION_MESSAGES = 200;
const TRANSLATION_BATCH_SIZE = 8;
const LEGACY_DEFAULT_OPENAI_MODELS = new Set(["gpt-4.1-mini", "gpt-5-mini"]);
const LEGACY_DEFAULT_DEEPSEEK_MODELS = new Set(["deepseek-chat", "deepseek-reasoner", "deepseek-v4-flash"]);
const MESSAGE_SERVICES = {
  nogizaka: {
    label: "乃木坂46",
    url: "https://message.nogizaka46.com/"
  },
  hinatazaka: {
    label: "日向坂46",
    url: "https://message.hinatazaka46.com/"
  }
};
const AI_PROVIDERS = {
  openai: {
    label: "OpenAI",
    keyStorage: OPENAI_KEY_STORAGE,
    modelStorage: OPENAI_MODEL_STORAGE,
    defaultModel: DEFAULT_OPENAI_MODEL,
    models: [[DEFAULT_OPENAI_MODEL, DEFAULT_OPENAI_MODEL]],
    keyPlaceholder: "sk-...",
    actionLabel: "识别并翻译",
    supportsImageOcr: true
  },
  deepseek: {
    label: "DeepSeek",
    keyStorage: DEEPSEEK_KEY_STORAGE,
    modelStorage: DEEPSEEK_MODEL_STORAGE,
    defaultModel: DEFAULT_DEEPSEEK_MODEL,
    models: [[DEFAULT_DEEPSEEK_MODEL, `${DEFAULT_DEEPSEEK_MODEL}（快，便宜）`], ["deepseek-v4-pro", "deepseek-v4-pro（更细致，贵几倍）"]],
    keyPlaceholder: "sk-...",
    actionLabel: "翻译原文",
    supportsImageOcr: false
  }
};
const EXPORT_FONT_STACK = [
  "\"Nogizaka Message Noto Sans JP\"",
  "\"Bundled Noto Sans SC\"",
  "\"Noto Sans CJK SC\"",
  "\"Noto Sans SC\"",
  "\"Source Han Sans SC\"",
  "\"Microsoft YaHei UI\"",
  "\"Microsoft YaHei\"",
  "\"Noto Sans CJK JP\"",
  "\"Noto Sans JP\"",
  "\"Source Han Sans JP\"",
  "\"Hiragino Sans\"",
  "\"Yu Gothic UI\"",
  "\"Yu Gothic\"",
  "Meiryo",
  "sans-serif"
].join(", ");
const EXPORT_MESSAGE_FONT_STACK = EXPORT_FONT_STACK;
const MESSAGE_FONT_SIZE = 13;
const MESSAGE_LINE_HEIGHT = 23;
const MESSAGE_LETTER_SPACING = 0.33;
const PHOTO_MAX_WIDTH = 268;
const PHOTO_MAX_HEIGHT = 360;
const VIDEO_WIDTH = 202;
const VIDEO_HEIGHT = 360;
const AUDIO_HEIGHT = 127;
const AUDIO_MESSAGE_TYPES = new Set(["audio", "voice", "sound"]);

const defaultAvatarSvg = encodeURIComponent(`
  <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">
    <defs>
      <linearGradient id="g" x1="0" x2="1" y1="0" y2="1">
        <stop stop-color="#be8a51"/>
        <stop offset=".52" stop-color="#f4d5c5"/>
        <stop offset="1" stop-color="#fff7f2"/>
      </linearGradient>
    </defs>
    <rect width="120" height="120" rx="60" fill="url(#g)"/>
    <circle cx="43" cy="42" r="25" fill="#f5b8b4" opacity=".8"/>
    <circle cx="82" cy="78" r="32" fill="#fff7f2" opacity=".9"/>
    <path d="M35 88c18-20 48-19 64 2" stroke="#a87554" stroke-width="8" fill="none" stroke-linecap="round" opacity=".38"/>
  </svg>
`);
const defaultAvatarUrl = `data:image/svg+xml;charset=utf-8,${defaultAvatarSvg}`;
els.avatarPreview.src = defaultAvatarUrl;

function syncMember() {
  state.memberName = els.memberName.value.trim() || " ";
  state.defaultTime = els.defaultTime.value.trim();
  if (!els.messageTime.value.trim() && !state.editingId) {
    els.messageTime.value = state.defaultTime;
  }
  renderAll();
}

function setType(type) {
  state.selectedType = type;
  els.typeTabs.querySelectorAll("button").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.type === type);
  });
  document.querySelectorAll(".media-only").forEach((item) => {
    item.style.display = type === "text" ? "none" : "";
  });
  document.querySelectorAll(".video-only").forEach((item) => {
    item.style.display = type === "video" ? "flex" : "none";
  });
  renderAll();
}

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function setOcrStatus(text, tone = "") {
  els.ocrStatus.textContent = text;
  els.ocrStatus.className = `ai-status ${tone}`.trim();
}

function setImportStatus(text, tone = "") {
  els.messageImportStatus.textContent = text;
  els.messageImportStatus.className = `ai-status ${tone}`.trim();
}

function setButtonBusy(button, busy, busyLabel) {
  if (!button.dataset.label) button.dataset.label = button.textContent;
  button.disabled = busy;
  button.textContent = busy ? busyLabel : button.dataset.label;
}

async function localApi(path, options = {}) {
  if (location.protocol === "file:") {
    throw new Error("当前是直接打开的静态文件，请启动 sakamichimsg 桌面程序。");
  }
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {})
    }
  }).catch((error) => {
    if (error.name === "AbortError") throw error;
    throw new Error("程序在后台的部分没有回应，请退出后重新打开");
  });
  const data = await response.json().catch(() => ({}));
  if (data.door) location.reload(); /* on a server, once the password has to be entered again */
  if (!response.ok) {
    throw new Error(data.error || `没有成功，请再试一次（${response.status}）`);
  }
  return data;
}

function operationTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { hour12: false });
}

const FAILURE_STATES = {
  pending: ["等待自动重试", "warn"], retrying: ["正在重试", "warn"], failed: ["没有成功", "error"],
  uncertain: ["不确定有没有收到", "warn"], resolved: ["已解决", "ok"], dismissed: ["已忽略", ""]
};
const FAILURE_STAGES = { archive: "保存", media: "下载照片或视频", translation: "翻译", telegram: "发到 Telegram" };

function operationEmpty(text) {
  return h("div", { class: "empty" }, text);
}

/* One record: what it is about, how it went, and what can be done. */
function operationCard({ title, state: [label, tone], details = [], error = "", actions = [] }) {
  return h("article", { class: "operation-card" },
    h("div", { class: "operation-card-head" },
      h("h3", { class: "operation-card-title" }, title),
      h("span", { class: `operation-badge ${tone}`.trim() }, label)),
    h("div", { class: "operation-meta" }, details.filter(Boolean).map((text) => h("span", {}, text))),
    error ? h("p", { class: "operation-copy error" }, error) : null,
    actions.length ? h("div", { class: "actions" }, actions.map(({ label: name, ask, path, values, done }) =>
      h("button", {
        type: "button", class: "btn secondary",
        onclick: (event) => void runOperation(event.currentTarget, { ask, path, values, done })
      }, name))) : null);
}

async function runOperation(button, { ask, path, values, done }) {
  if (ask && !await appConfirm(ask)) return;
  await busy(button, async () => {
    await localApi(path, { method: "POST", body: JSON.stringify(values) });
    toast(done);
    await refreshOperations();
  });
}

function operationTitle(item) {
  return `${item.member_name || `成员 ${item.group_id ?? "—"}`}${item.message_preview ? `：${item.message_preview}` : ""}`;
}

function renderFailureQueue({ items = [] }) {
  const open = items.filter((item) => ["pending", "retrying", "failed", "uncertain"].includes(item.status));
  els.failureQueue.replaceChildren(...open.map((item) => {
    const unsure = item.status === "uncertain";
    return operationCard({
      title: operationTitle(item),
      state: FAILURE_STATES[item.status],
      details: [
        `${FAILURE_STAGES[item.stage] || "处理"}时出错`, `试过 ${item.attempts ?? 0} 次`,
        item.next_retry_at ? `${operationTime(item.next_retry_at)} 再试` : ""
      ],
      error: item.error,
      actions: item.status === "retrying" ? [] : [
        {
          label: unsure ? "再发一次（可能重复）" : "现在重试", path: "/api/watch/failures/retry",
          values: { id: item.id, force: unsure }, done: "正在重试",
          ask: unsure ? "Telegram 可能已经收到这条消息。再发一次，可能会有两条。继续吗？" : ""
        },
        {
          label: "忽略", path: "/api/watch/failures/dismiss", values: { id: item.id }, done: "已忽略",
          ask: unsure ? "会当作已经发送，以后也不再发。继续吗？" : "这条消息不会再自动重试。继续吗？"
        }
      ]
    });
  }));
}

function renderDeliveryLedger({ items = [] }) {
  els.deliveryLedger.replaceChildren(...(items.length ? items.slice(0, 20).map((item) => {
    const unsure = item.uncertain === true || item.status === "uncertain";
    const values = {
      service_id: String(item.service_id || ""), group_id: Number(item.group_id || 0),
      message_id: Number(item.message_id || 0), chat_id: String(item.chat_id || "")
    };
    const again = {
      label: "允许再发一次", path: "/api/telegram/deliveries/forget", values: { ...values, force: unsure }, done: "可以重新发送了",
      ask: `${unsure ? "Telegram 可能已经收到这条消息。" : ""}允许以后，同一条消息可以再发一次。继续吗？`
    };
    return operationCard({
      title: operationTitle(item),
      state: unsure ? FAILURE_STATES.uncertain : ["已发送", "ok"],
      details: [operationTime(item.delivered_at || item.updated_at), `发到 ${item.chat_id || "—"}`],
      error: item.error,
      actions: unsure ? [{
        label: "已经收到了", path: "/api/telegram/deliveries/assume", values, done: "已记为发送成功", ask: ""
      }, again] : [again]
    });
  }) : [operationEmpty("还没有转发过消息。")]));
}

async function refreshOperations() {
  const [failures, deliveries] = await Promise.all([
    localApi("/api/watch/failures?limit=100"), localApi("/api/telegram/deliveries?limit=100")
  ]);
  /* Drawing again would take the focus away from a button for nothing. */
  const shown = JSON.stringify([failures, deliveries]);
  if (els.deliveryLedger.dataset.shown === shown) return;
  els.deliveryLedger.dataset.shown = shown;
  renderFailureQueue(failures);
  renderDeliveryLedger(deliveries);
  const active = failures.counts?.active || 0;
  els.operationsStatus.textContent = active ? `${active} 条没有处理完` : "";
}

/* What was picked goes to the chats of the settings. */
async function sendPickedToTelegram() {
  const messages = selectedImportedMessages();
  const groupId = Number(state.importedGroup?.id || els.messageGroup.value);
  if (!messages.length || !groupId) {
    setImportStatus("请至少勾选一条消息。", "error");
    return;
  }
  setButtonBusy(els.syncTelegramBtn, true, "发送中...");
  try {
    const data = await localApi("/api/telegram/sync", {
      method: "POST",
      body: JSON.stringify({ group_id: groupId, messages: messages.map(telegramMessagePayload) })
    });
    const failed = Number(data.failed_count || 0);
    const skipped = Number(data.skipped_count || 0);
    setImportStatus(
      `已发送 ${data.delivery_count || 0} 次${skipped ? `，跳过重复 ${skipped} 次` : ""}${failed ? `，失败 ${failed} 次：${data.failures?.[0]?.error || ""}` : ""}。`,
      failed ? "error" : "ok"
    );
    const failedIds = new Set((data.failures || []).map((item) => String(item.id)));
    messages.forEach((message) => {
      if (!failedIds.has(String(message.id))) message.telegram_synced = true;
    });
    renderImportedMessages();
  } catch (error) {
    setImportStatus(error.message || "发送失败。", "error");
  } finally {
    setButtonBusy(els.syncTelegramBtn, false, "发送中...");
    els.syncTelegramBtn.disabled = state.importedMessages.length === 0;
  }
}

function telegramMessagePayload(message) {
  return {
    id: message.id,
    type: message.type,
    text: message.text || "",
    translation_zh: message.translation_zh || "",
    published_at: message.published_at || ""
  };
}

function selectedMessageServiceId() {
  return MESSAGE_SERVICES[els.messageService.value]
    ? els.messageService.value
    : "nogizaka";
}

function updateMessageServiceUi({ resetGroups = false } = {}) {
  const serviceId = selectedMessageServiceId();
  localStorage.setItem(MESSAGE_SERVICE_STORAGE, serviceId);
  if (resetGroups) {
    populateMessageGroups([]);
    els.refreshGroupsBtn.disabled = true;
    state.importedMessages = [];
    state.importedMember = null;
    state.importedGroup = null;
    state.importedAvatarUrl = "";
    renderImportedMessages();
  }
}

/* Both accounts can stay signed in; this picks the one the tools work with. */
async function switchMessageService() {
  updateMessageServiceUi({ resetGroups: true });
  const serviceId = selectedMessageServiceId();
  const label = MESSAGE_SERVICES[serviceId].label;
  try {
    const status = await localApi("/api/session/select", {
      method: "POST",
      body: JSON.stringify({ service_id: serviceId })
    });
    updateSessionRevision(status);
    if (serviceId !== selectedMessageServiceId()) return;
    if (status.selected) await refreshMessageGroups();
    else setImportStatus(`还没有登录${label}，请到“设置 → 账号”登录。`);
  } catch (error) {
    setImportStatus(error.message || "切换站点失败。", "error");
  }
}

function applySessionService(status) {
  if (!status?.connected) return;
  const serviceId = String(status?.service_id || "");
  if (!MESSAGE_SERVICES[serviceId] || els.messageService.value === serviceId) return;
  els.messageService.value = serviceId;
  updateMessageServiceUi();
}

/* Only what is out of the ordinary is said next to a name. */
function groupNote({ subscription }) {
  if (!subscription) return "（没有订阅）";
  return subscription.state && subscription.state !== "active" ? "（订阅已经结束）" : "";
}

function populateMessageGroups(groups) {
  els.messageGroup.replaceChildren();
  groups.forEach((group) => {
    const option = document.createElement("option");
    option.value = String(group.id);
    option.textContent = `${group.name}${groupNote(group)}`;
    els.messageGroup.append(option);
  });
  els.messageGroup.disabled = groups.length === 0;
  els.fetchMessagesBtn.disabled = groups.length === 0;
  els.refreshGroupsBtn.disabled = false;
  if (!groups.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "没有可用成员";
    els.messageGroup.append(option);
  }
}

function updateSessionRevision(status) {
  state.messageSessionRevision = Number(
    status?.session_revision ?? state.messageSessionRevision
  );
}

function startSessionPolling() {
  if (state.sessionPolling || location.protocol === "file:") return;
  state.sessionPolling = true;
  window.setInterval(async () => {
    try {
      const status = await localApi("/api/status");
      const revision = Number(status.session_revision || 0);
      const changed = revision > state.messageSessionRevision;
      updateSessionRevision(status);
      if (status.connected && changed) {
        applySessionService(status);
        await refreshMessageGroups();
        setImportStatus(
          `${status.service_name}已登录，可以选 ${status.group_count || 0} 位成员。`,
          "ok"
        );
      }
    } catch {
      // The local service may be restarting; the normal status area already explains it.
    }
  }, 2000);
}

async function refreshMessageGroups() {
  setButtonBusy(els.refreshGroupsBtn, true, "刷新中...");
  try {
    const data = await localApi("/api/groups");
    populateMessageGroups(data.groups || []);
    setImportStatus(data.groups?.length ? "" : "这个账号还没有订阅成员。");
  } catch (error) {
    setImportStatus(error.message || "刷新失败。", "error");
  } finally {
    setButtonBusy(els.refreshGroupsBtn, false, "刷新中...");
  }
}

function formatMessageTime(value) {
  if (!value) return "";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Tokyo",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).formatToParts(new Date(value));
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${values.month}/${values.day} ${values.hour}:${values.minute}`;
}

function importedTypeLabel(message) {
  const type = String(message.type || "").toLowerCase();
  if (type === "text") return "文字";
  if (type === "video") return "视频";
  if (message.file_url) return "照片";
  return type || "未知";
}

function getImportTranslationProviderId() {
  const providerId = els.importTranslationProvider.value;
  return AI_PROVIDERS[providerId] ? providerId : "none";
}

function updateImportTranslationControls(syncApiFields = false) {
  const providerId = getImportTranslationProviderId();
  const enabled = providerId !== "none";
  els.autoTranslateImports.disabled = !enabled;
  if (!enabled) els.autoTranslateImports.checked = false;
  els.translateImportsBtn.disabled = !enabled || state.importedMessages.length === 0;
  localStorage.setItem(IMPORT_TRANSLATION_PROVIDER_STORAGE, providerId);
  localStorage.setItem(
    AUTO_TRANSLATE_IMPORTS_STORAGE,
    els.autoTranslateImports.checked ? "true" : "false"
  );
  if (syncApiFields && enabled) {
    els.apiProvider.value = providerId;
    updateProviderFields(false);
    const provider = AI_PROVIDERS[providerId];
    const hasKey = Boolean(
      els.openaiKey.value.trim() || localStorage.getItem(provider.keyStorage)
    );
    setImportStatus(
      hasKey
        ? `将使用 ${provider.label} 翻译。`
        : `请先到“设置 → 翻译”填写 ${provider.label} 的 API Key。`,
      hasKey ? "ok" : ""
    );
  }
}

function defaultImportTranslationProvider(savedProvider) {
  if (AI_PROVIDERS[savedProvider] && savedProvider !== "none") {
    return savedProvider;
  }
  if (localStorage.getItem(DEEPSEEK_KEY_STORAGE)) return "deepseek";
  if (localStorage.getItem(OPENAI_KEY_STORAGE)) return "openai";
  return "deepseek";
}

function renderImportedMessages() {
  els.messageImportResults.replaceChildren();
  const hasMessages = state.importedMessages.length > 0;
  els.messageImportResults.classList.toggle("visible", hasMessages);
  document.querySelector("#importNext").hidden = !hasMessages;
  els.translateImportsBtn.disabled =
    !hasMessages || getImportTranslationProviderId() === "none";
  els.downloadImportMediaBtn.disabled =
    !state.importedMessages.some((message) => message.file_archived);
  state.importedMessages.forEach((message, index) => {
    const row = document.createElement("label");
    row.className = "import-message";

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = true;
    checkbox.dataset.importIndex = String(index);

    const body = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `${importedTypeLabel(message)} · #${message.id}${message.translation_zh ? " · 已翻译" : ""}${message.telegram_synced ? " · 已同步 TG" : ""}`;
    const text = document.createElement("p");
    text.textContent = message.text || (message.file_url || message.thumbnail_url ? "照片或视频" : "没有文字");
    body.append(title, text);
    if (message.translation_zh) {
      const translation = document.createElement("p");
      translation.className = "import-translation";
      translation.textContent = `译：${message.translation_zh}`;
      body.append(translation);
    }

    const time = document.createElement("time");
    time.textContent = formatMessageTime(message.published_at);
    row.append(checkbox, body, time);
    els.messageImportResults.append(row);
  });
}

function getTranslationCredentials(providerId) {
  const provider = AI_PROVIDERS[providerId];
  if (!provider) throw new Error("请选择 OpenAI 或 DeepSeek 翻译服务。");
  const isActive = getActiveProviderId() === providerId;
  const typedKey = isActive ? els.openaiKey.value.trim() : "";
  const typedModel = isActive ? els.ocrModel.value.trim() : "";
  const key = typedKey || localStorage.getItem(provider.keyStorage) || "";
  const model = typedModel || getSavedModel(providerId);
  if (!key) {
    throw new Error(
      `请先到“设置 → 翻译”填写并保存 ${provider.label} API Key。`
    );
  }
  localStorage.setItem(provider.keyStorage, key);
  localStorage.setItem(provider.modelStorage, model);
  return { provider, key, model };
}

function createTranslationBatches(messages) {
  const batches = [];
  let current = [];
  let currentCharacters = 0;
  messages.forEach((message) => {
    const text = String(message.text || "").trim();
    if (!text) return;
    const characters = text.length;
    if (
      current.length > 0 &&
      (current.length >= TRANSLATION_BATCH_SIZE || currentCharacters + characters > 3000)
    ) {
      batches.push(current);
      current = [];
      currentCharacters = 0;
    }
    current.push({ id: String(message.id), text });
    currentCharacters += characters;
  });
  if (current.length) batches.push(current);
  return batches;
}

async function requestTranslationBatch(providerId, credentials, batch) {
  const prompt = [
    "把下面每条日文偶像消息分别翻译成简体中文，不要合并不同消息。",
    /* The same words as in answering/translating.py. */
    "译文要像中文母语的人平时说话、写博客那样自然：先弄懂整句话的意思，再用中文里顺口的说法写出来，不要逐字对译，也不要照搬日语的语序和句式。撒娇、玩笑、口癖和语气词换成中文里相当的说法，语气的亲疏和原文一样。日语常常省略主语，看不出是谁时不要擅自写成“他”或“她”。颜文字、emoji、换行和段落保持原样。不要漏译，不要补充、解释或总结。",
    GOOD_WORDS,
    "专有名词一律照抄日文原文：人的姓名、团体名、歌名、专辑名、节目名、电台名、舞台和影视作品名、杂志和写真集名、演唱会和活动名。不翻译、不音译、不改成简体字，也不要换成别人的名字；名字后面的さん、くん一起照抄。「」和『』里的内容，是作品名或节目名就照抄，是说的话就正常翻译。爱称和带ちゃん的叫法不照抄，译成中文粉丝平时的叫法，比如“某某酱”“小某某”：看语境挑读起来最顺的一种，亲昵、撒娇、开玩笑、本人自称，口气都要对得上，同一个人在同一篇里前后一致。只有在说明一个爱称怎么来的、请大家以后这样叫的时候，才写出日文，后面用括号注上中文。",
    "返回严格 JSON，不要使用 Markdown。",
    "输出格式：{\"translations\":[{\"id\":\"消息ID\",\"translation_zh\":\"中文译文\"}]}",
    "输入：",
    JSON.stringify(batch)
  ].join("\n");

  for (let attempt = 0; attempt < 2; attempt += 1) {
    const retryPrompt = attempt
      ? `${prompt}\n请直接从 { 开始输出一个非空、完整的 JSON 对象，以 } 结束。`
      : prompt;
    let response;
    if (providerId === "deepseek") {
      response = await fetch("https://api.deepseek.com/chat/completions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${credentials.key}`
        },
        body: JSON.stringify({
          model: credentials.model,
          messages: [
            {
              role: "system",
              content: "你是日文到简体中文的消息翻译助手，只输出严格 JSON。"
            },
            { role: "user", content: retryPrompt }
          ],
          response_format: { type: "json_object" },
          thinking: { type: "disabled" },
          max_tokens: attempt ? 10000 : 5000,
          stream: false
        })
      });
    } else {
      response = await fetch("https://api.openai.com/v1/responses", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${credentials.key}`
        },
        body: JSON.stringify({
          model: credentials.model,
          store: false,
          input: [
            {
              role: "user",
              content: [{ type: "input_text", text: retryPrompt }]
            }
          ],
          max_output_tokens: attempt ? 10000 : 5000
        })
      });
    }

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error?.message || `翻译请求失败：${response.status}`);
    }
    try {
      return parseTranslationBatchResult(providerId, data, batch);
    } catch (error) {
      if (!error.retryable || attempt) throw error;
    }
  }
  throw new Error("翻译 API 连续返回无效内容，请稍后重试。");
}

/* The same words as in answering/translating.py. */
const GOOD_WORDS = "用词要规范：用普通读者都懂的标准中文词，除了专有名词，不把日语的汉字词原样搬过来，也不要音译，不要夹进原文没有的英文，不用和原文无关的网络流行语。アイドル是“偶像”，不是“爱豆”。中文粉丝已经通用的说法可以照用，比如ファンサ是“饭撒”，センター是“C位”，完売是“完售”，千秋楽是“千秋乐”。语气照样可以活泼、亲切。";
const PROPER = { "爱豆": "偶像", "愛豆": "偶像" }; /* until the dictionary was read, see wording.js */

function properWords(text) {
  const proper = (typeof wording === "undefined" ? null : wording.proper) || PROPER;
  const said = String(text || "").trim().replace(/里 ?center/gi, "第二排中央").replace(/(?<=[一-鿿]) ?center(?! ?[a-z])/gi, "C位");
  const longestFirst = Object.entries(proper).sort(([one], [other]) => other.length - one.length);
  return longestFirst.reduce((now, [wrong, right]) => now.replaceAll(wrong, right), said);
}

async function translateImportedMessages(messages, providerId) {
  const candidates = messages.filter((message) => String(message.text || "").trim());
  if (!candidates.length) {
    throw new Error("选中的消息没有可翻译的正文。");
  }
  if (candidates.length > MAX_TRANSLATION_MESSAGES) {
    throw new Error(`一次最多翻译 ${MAX_TRANSLATION_MESSAGES} 条有正文消息。`);
  }

  const credentials = getTranslationCredentials(providerId);
  const batches = createTranslationBatches(candidates);
  const messageById = new Map(
    state.importedMessages.map((message) => [String(message.id), message])
  );
  let translatedCount = 0;

  for (let index = 0; index < batches.length; index += 1) {
    setImportStatus(
      `正在使用 ${credentials.provider.label} 翻译，第 ${index + 1}/${batches.length} 批...`
    );
    const translations = await requestTranslationBatch(
      providerId,
      credentials,
      batches[index]
    );
    translations.forEach((item) => {
      const message = messageById.get(String(item?.id || ""));
      const translation = properWords(item?.translation_zh);
      if (!message || !translation) return;
      message.translation_zh = translation;
      message.translation_provider = providerId;
      translatedCount += 1;
    });
    renderImportedMessages();
  }
  return translatedCount;
}

async function translateSelectedImports() {
  const selected = selectedImportedMessages();
  if (!selected.length) {
    setImportStatus("请至少勾选一条消息。", "error");
    return;
  }
  const providerId = getImportTranslationProviderId();
  if (providerId === "none") {
    setImportStatus("请先选择 OpenAI 或 DeepSeek 翻译服务。", "error");
    return;
  }
  setButtonBusy(els.translateImportsBtn, true, "翻译中...");
  try {
    const translatedCount = await translateImportedMessages(selected, providerId);
    setImportStatus(
      `已使用 ${AI_PROVIDERS[providerId].label} 翻译 ${translatedCount} 条消息。`,
      "ok"
    );
  } catch (error) {
    setImportStatus(error.message || "翻译失败。", "error");
  } finally {
    setButtonBusy(els.translateImportsBtn, false, "翻译中...");
    updateImportTranslationControls(false);
  }
}

async function fetchMessageTimeline() {
  if (!els.messageGroup.value) {
    setImportStatus("请先连接账号并选择成员。", "error");
    return;
  }
  if (!els.messageFrom.value) {
    els.messageFrom.focus();
    setImportStatus("请选择抓取起始时间。", "error");
    return;
  }
  const from = new Date(els.messageFrom.value);
  const until = els.messageUntil.value ? new Date(els.messageUntil.value) : null;
  if (Number.isNaN(from.getTime()) || (until && Number.isNaN(until.getTime()))) {
    setImportStatus("时间格式无效。", "error");
    return;
  }
  if (until && until < from) {
    setImportStatus("结束时间不能早于起始时间。", "error");
    return;
  }

  setButtonBusy(els.fetchMessagesBtn, true, "抓取中...");
  setImportStatus("正在抓取，视频多的时候要等一会儿…");
  try {
    const data = await localApi("/api/messages", {
      method: "POST",
      body: JSON.stringify({
        group_id: Number(els.messageGroup.value),
        updated_from: from.toISOString(),
        until: until ? until.toISOString() : "",
        max_messages: Number(els.messageMax.value || 10),
        archive_media: els.archiveMedia.checked
      })
    });
    state.importedMessages = data.messages || [];
    state.importedMember = data.member || null;
    state.importedGroup = data.group || null;
    state.importedAvatarUrl = data.avatar_url || "";
    renderImportedMessages();
    const failureText = data.media_failures?.length
      ? `，另外 ${data.media_failures.length} 个没有下载成功`
      : "";
    const truncatedText = data.truncated ? "。更早的还有，可以把“最多几条”调大" : "";
    const fetchSummary =
      `抓到 ${state.importedMessages.length} 条消息${data.media_downloaded ? `，存好 ${data.media_downloaded} 个照片和视频` : ""}${failureText}${truncatedText}。`;
    const providerId = getImportTranslationProviderId();
    if (els.autoTranslateImports.checked && providerId !== "none") {
      try {
        const translatedCount = await translateImportedMessages(
          state.importedMessages,
          providerId
        );
        setImportStatus(
          `${fetchSummary}翻译了 ${translatedCount} 条。`,
          data.media_failures?.length ? "error" : "ok"
        );
      } catch (translationError) {
        setImportStatus(
          `${fetchSummary}翻译没有成功：${translationError.message || "未知错误"}`,
          "error"
        );
      }
    } else {
      setImportStatus(
        fetchSummary,
        data.media_failures?.length ? "error" : "ok"
      );
    }
  } catch (error) {
    setImportStatus(error.message || "抓取失败。", "error");
  } finally {
    setButtonBusy(els.fetchMessagesBtn, false, "抓取中...");
  }
}

function selectedImportedMessages() {
  return [...els.messageImportResults.querySelectorAll("input[data-import-index]:checked")]
    .map((checkbox) => state.importedMessages[Number(checkbox.dataset.importIndex)])
    .filter(Boolean);
}

async function downloadSelectedImportedMedia() {
  const selected = selectedImportedMessages().filter(
    (message) => message.file_archived
  );
  if (!selected.length) {
    setImportStatus(
      "勾选的消息里没有存下来的照片或视频。请在“更多选项”里打开“照片和视频也存到这台电脑”，再抓一次。",
      "error"
    );
    return;
  }
  const groupId = Number(state.importedGroup?.id || els.messageGroup.value);
  if (!groupId) {
    setImportStatus("不知道这些照片是谁的，请重新抓取。", "error");
    return;
  }

  setButtonBusy(els.downloadImportMediaBtn, true, "打包中...");
  try {
    const response = await fetch("/api/media-bundle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        group_id: groupId,
        message_ids: selected.map((message) => message.id)
      })
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || `没有打包成功，请再试一次（${response.status}）`);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
    link.href = objectUrl;
    link.download = `${selectedMessageServiceId()}-group-${groupId}-media-${stamp}.zip`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    const fileCount = response.headers.get("X-Media-File-Count") || selected.length;
    setImportStatus(`已生成包含 ${fileCount} 个原始图片/视频的 ZIP。`, "ok");
  } catch (error) {
    setImportStatus(error.message || "没有保存成功，请再试一次。", "error");
  } finally {
    setButtonBusy(els.downloadImportMediaBtn, false, "打包中...");
    renderImportedMessages();
  }
}

function importedPreviewText(message) {
  const originalText = String(message.text || "").trim();
  const translation = String(message.translation_zh || "").trim();
  if (els.importPreviewTextMode.value === "translation") {
    return translation;
  }
  if (els.importPreviewTextMode.value === "original") {
    return originalText;
  }
  return [originalText, translation].filter(Boolean).join("\n\n");
}

function convertImportedMessage(message, text) {
  const apiType = String(message.type || "").toLowerCase();
  const previewText = text ?? importedPreviewText(message);
  let type = "text";
  let mediaUrl = "";
  if (
    AUDIO_MESSAGE_TYPES.has(apiType) ||
    /\.(?:aac|flac|m4a|mp3|ogg|opus|wav)(?:[?#]|$)/i.test(String(message.file_url || ""))
  ) {
    type = "audio";
    mediaUrl = message.file_url || "";
  } else if (apiType === "video") {
    type = "video";
    mediaUrl = message.thumbnail_url || message.file_url || "";
  } else if (message.file_url) {
    type = "photo";
    mediaUrl = message.file_url;
  } else if (apiType !== "text" && !previewText) {
    return null;
  } else if (apiType === "text" && !previewText) {
    return null;
  }
  return {
    id: freshId(),
    type,
    time: formatMessageTime(message.published_at),
    text: previewText,
    mediaUrl,
    mediaName: `${message.id}-${apiType || type}`,
    noAudio: message.silent ?? message.is_silent ?? true,
    duration: Number(message.duration || message.audio_duration || 0) || 0
  };
}

function applyImportedMessages(mode) {
  const selected = selectedImportedMessages();
  if (!selected.length) {
    setImportStatus("请至少勾选一条消息。", "error");
    return;
  }
  const translationOnly = els.importPreviewTextMode.value === "translation";
  const missingTranslations = translationOnly
    ? selected.filter(
      (message) =>
        String(message.text || "").trim() &&
        !String(message.translation_zh || "").trim()
    ).length
    : 0;
  const converted = selected.map(convertImportedMessage).filter(Boolean);
  const skipped = selected.length - converted.length;
  if (!converted.length) {
    setImportStatus(
      missingTranslations
        ? "当前选择仅显示中文译文，请先翻译已勾选消息。"
        : "选中的消息类型暂时无法加入排版。",
      "error"
    );
    return;
  }

  const memberName = state.importedMember?.name || state.importedGroup?.name;
  if (memberName) {
    state.memberName = memberName;
    els.memberName.value = memberName;
  }
  if (state.importedAvatarUrl) {
    state.avatarDataUrl = state.importedAvatarUrl;
    els.avatarPreview.src = state.importedAvatarUrl;
  }
  state.messages = mode === "replace"
    ? converted
    : [...state.messages, ...converted];
  resetEditor();
  renderAll();
  setImportStatus(
    `已${mode === "replace" ? "替换" : "追加"} ${converted.length} 条消息${
      skipped
        ? `，跳过 ${skipped} 条${missingTranslations ? "未翻译或" : ""}无可用内容`
        : ""
    }。`,
    "ok"
  );
}

function toggleImportedSelection() {
  const checkboxes = [...els.messageImportResults.querySelectorAll("input[data-import-index]")];
  const shouldCheck = checkboxes.some((checkbox) => !checkbox.checked);
  checkboxes.forEach((checkbox) => {
    checkbox.checked = shouldCheck;
  });
}

async function initializeMessageImport() {
  const end = new Date();
  const start = new Date(end.getTime() - 24 * 60 * 60 * 1000);
  const toLocalDateTimeValue = (value) => new Date(
    value.getTime() - value.getTimezoneOffset() * 60000
  ).toISOString().slice(0, 16);
  els.messageFrom.value = toLocalDateTimeValue(start);
  els.messageUntil.value = toLocalDateTimeValue(end);
  els.messageMax.value = "10";
  const savedTranslationProvider = localStorage.getItem(
    IMPORT_TRANSLATION_PROVIDER_STORAGE
  );
  const applyNewImportDefaults =
    localStorage.getItem(IMPORT_DEFAULTS_VERSION_STORAGE) !== IMPORT_DEFAULTS_VERSION;
  els.importTranslationProvider.value = applyNewImportDefaults
    ? defaultImportTranslationProvider(savedTranslationProvider)
    : AI_PROVIDERS[savedTranslationProvider]
      ? savedTranslationProvider
      : "deepseek";
  els.autoTranslateImports.checked = applyNewImportDefaults
    ? true
    : localStorage.getItem(AUTO_TRANSLATE_IMPORTS_STORAGE) === "true" &&
      els.importTranslationProvider.value !== "none";
  const savedPreviewMode = localStorage.getItem(
    IMPORT_PREVIEW_TEXT_MODE_STORAGE
  );
  els.importPreviewTextMode.value = applyNewImportDefaults
    ? "translation"
    : ["both", "translation", "original"].includes(savedPreviewMode)
      ? savedPreviewMode
      : "translation";
  if (applyNewImportDefaults) {
    localStorage.setItem(IMPORT_DEFAULTS_VERSION_STORAGE, IMPORT_DEFAULTS_VERSION);
    localStorage.setItem(
      IMPORT_PREVIEW_TEXT_MODE_STORAGE,
      els.importPreviewTextMode.value
    );
  }
  const savedService = localStorage.getItem(MESSAGE_SERVICE_STORAGE) || "nogizaka";
  els.messageService.value = MESSAGE_SERVICES[savedService] ? savedService : "nogizaka";
  updateMessageServiceUi();
  /* The program keeps them itself now, and encrypted. */
  for (const suffix of ["", "-nogizaka", "-hinatazaka"]) localStorage.removeItem(MESSAGE_TOKEN_STORAGE + suffix);
  updateImportTranslationControls(false);
  if (location.protocol === "file:") {
    setImportStatus("请启动 sakamichimsg 桌面程序，直接打开 index.html 无法安全调用 Message API。", "error");
    return;
  }
  try {
    const status = await localApi("/api/status");
    updateSessionRevision(status);
    startSessionPolling();
    if (status.connected) {
      applySessionService(status);
      await refreshMessageGroups();
    } else {
      setImportStatus("还没有登录，请到“设置 → 账号”登录 Message 账号。");
    }
  } catch (error) {
    setImportStatus(error.message || "读不到成员，请退出后重新打开程序。", "error");
  }
}

function getActiveProviderId() {
  return AI_PROVIDERS[els.apiProvider.value] ? els.apiProvider.value : "openai";
}

function getActiveProvider() {
  return AI_PROVIDERS[getActiveProviderId()];
}

function getSavedModel(providerId) {
  const provider = AI_PROVIDERS[providerId];
  let savedModel = localStorage.getItem(provider.modelStorage);
  if (providerId === "openai" && LEGACY_DEFAULT_OPENAI_MODELS.has(savedModel)) {
    savedModel = provider.defaultModel;
    localStorage.setItem(provider.modelStorage, savedModel);
  }
  if (
    providerId === "deepseek" &&
    LEGACY_DEFAULT_DEEPSEEK_MODELS.has(savedModel)
  ) {
    savedModel = provider.defaultModel;
    localStorage.setItem(provider.modelStorage, savedModel);
  }
  return savedModel || provider.defaultModel;
}

/* The models of the service to choose from; another one can be written down. */
function drawModels(other = false) {
  const { models } = getActiveProvider();
  const known = !other && models.some(([model]) => model === els.ocrModel.value);
  els.modelChoice.replaceChildren(...[...models, ["", "其他模型…"]].map(([value, name]) => h("option", { value }, name)));
  els.modelChoice.value = known ? els.ocrModel.value : "";
  els.ocrModel.hidden = known;
}

function updateProviderFields(showStatus = true) {
  const providerId = getActiveProviderId();
  const provider = getActiveProvider();
  localStorage.setItem(AI_PROVIDER_STORAGE, providerId);
  els.openaiKey.value = "";
  els.ocrModel.value = getSavedModel(providerId);
  drawModels();
  els.runOcrBtn.textContent = provider.actionLabel;
  if (!showStatus) return;
  if (provider.supportsImageOcr) {
    setOcrStatus(`${provider.label} 会识别图片里的时间和正文，并翻译成中文。`);
  } else {
    setOcrStatus(`${provider.label} 官方 API 当前按文本接口接入：请先在“原文”里粘贴文字，再翻译。`);
  }
}

function loadLocalOpenAiSettings() {
  const savedProvider = localStorage.getItem(AI_PROVIDER_STORAGE);
  els.apiProvider.value = AI_PROVIDERS[savedProvider] ? savedProvider : "deepseek";
  updateProviderFields(false);
}

async function imageFileToJpegDataUrl(file) {
  const source = await fileToDataUrl(file);
  const img = await loadImage(source);
  const maxEdge = 1600;
  const ratio = Math.min(1, maxEdge / Math.max(img.naturalWidth, img.naturalHeight));
  const width = Math.max(1, Math.round(img.naturalWidth * ratio));
  const height = Math.max(1, Math.round(img.naturalHeight * ratio));
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  ctx.drawImage(img, 0, 0, width, height);
  return canvas.toDataURL("image/jpeg", 0.9);
}

function extractResponseText(data) {
  if (typeof data.output_text === "string" && data.output_text.trim()) {
    return data.output_text;
  }
  const chunks = [];
  (data.output || []).forEach((item) => {
    if (item.type && item.type !== "message") return;
    (item.content || []).forEach((part) => {
      if (typeof part.text === "string" && (!part.type || part.type === "output_text")) {
        chunks.push(part.text);
      }
    });
  });
  return chunks.join("\n").trim();
}

function extractChatCompletionText(data) {
  return String(data.choices?.[0]?.message?.content || "").trim();
}

function retryableTranslationError(message) {
  const error = new Error(message);
  error.retryable = true;
  return error;
}

function parseTranslationBatchResult(providerId, data, batch) {
  const refusal = providerId === "deepseek"
    ? data.choices?.[0]?.message?.refusal
    : (data.output || []).flatMap((item) => item.content || [])
      .find((part) => part.type === "refusal")?.refusal;
  if (refusal) throw new Error("翻译模型拒绝处理这批内容，请检查消息内容或更换模型。");

  const truncated = providerId === "deepseek"
    ? data.choices?.[0]?.finish_reason === "length"
    : data.status === "incomplete" &&
      ["max_output_tokens", "max_tokens"].includes(data.incomplete_details?.reason);
  if (truncated) {
    throw retryableTranslationError("模型输出长度不足，无法得到完整译文；已尝试加大输出额度。请减少一次抓取的消息量后重试。");
  }

  const rawText = providerId === "deepseek"
    ? extractChatCompletionText(data)
    : extractResponseText(data);
  if (!rawText) {
    const reason = providerId === "deepseek"
      ? "DeepSeek JSON 模式本次返回空内容"
      : `OpenAI 未返回正文（状态：${data.status || "未知"}）`;
    throw retryableTranslationError(`${reason}；已自动重试一次。请稍后重试或更换模型。`);
  }

  let parsed;
  try {
    parsed = parseOcrJson(rawText);
  } catch {
    throw retryableTranslationError("模型返回的译文 JSON 格式不完整；已自动重试一次。请减少一次抓取的消息量后重试。");
  }
  if (!Array.isArray(parsed?.translations)) {
    throw retryableTranslationError("翻译 API 未返回 translations 列表；已自动重试一次。请稍后重试。");
  }
  const expectedIds = new Set(batch.map((item) => String(item.id)));
  const translatedIds = new Set(parsed.translations
    .filter((item) => expectedIds.has(String(item?.id || "")) &&
      String(item?.translation_zh || "").trim())
    .map((item) => String(item.id)));
  if (translatedIds.size !== expectedIds.size) {
    throw retryableTranslationError("模型遗漏了部分消息译文；已自动重试一次。请减少一次抓取的消息量后重试。");
  }
  return parsed.translations;
}

function parseOcrJson(text) {
  const cleaned = String(text || "")
    .trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/i, "");
  if (!cleaned) throw new Error("模型返回空内容，请重试。");
  try {
    return JSON.parse(cleaned);
  } catch {
    const start = cleaned.indexOf("{");
    const end = cleaned.lastIndexOf("}");
    if (start >= 0 && end > start) {
      try {
        return JSON.parse(cleaned.slice(start, end + 1));
      } catch {
        // Continue to the consistent error below.
      }
    }
    throw new Error("模型返回的内容不是完整 JSON，请重试或手动复制结果。");
  }
}

function extractTimeValue(parsed) {
  if (Array.isArray(parsed.times)) {
    return parsed.times.map((item) => String(item || "").trim()).filter(Boolean).join("\n");
  }
  if (Array.isArray(parsed.messages)) {
    return parsed.messages
      .map((item) => String(item?.time || "").trim())
      .filter(Boolean)
      .join("\n");
  }
  return String(parsed.time || "").trim();
}

async function runOcrTranslation() {
  const providerId = getActiveProviderId();
  const provider = getActiveProvider();
  const originalText = els.ocrOriginal.value.trim();
  let credentials;
  try {
    credentials = getTranslationCredentials(providerId);
  } catch (error) {
    setOcrStatus(error.message, "error");
    return;
  }
  const { key, model } = credentials;
  if (provider.supportsImageOcr && !state.ocrImageDataUrl) {
    setOcrStatus("请先选择一张截图或图片。", "error");
    els.ocrImage.focus();
    return;
  }

  els.runOcrBtn.disabled = true;
  setOcrStatus(provider.supportsImageOcr ? "正在识别并翻译..." : "正在用 DeepSeek 翻译原文...");

  const prompt = [
    "你是日文消息截图 OCR 和翻译助手。",
    "请识别图片中成员发给粉丝的消息时间和正文内容，并把正文翻译成自然简体中文。",
    GOOD_WORDS,
    "时间通常在昵称旁边，例如 5/26 20:17。请保留截图里的月/日和时/分格式。",
    "忽略头像、昵称、菜单、省略号、按钮、水印和其他应用界面文字。",
    "如果有多条消息，请按从上到下的顺序保留。time 用换行分隔；original 和 translation_zh 用两个换行分隔。",
    "返回严格 JSON，不要使用 Markdown，不要添加解释。",
    "JSON 格式必须是：{\"time\":\"5/26 20:17\",\"original\":\"原文\",\"translation_zh\":\"中文翻译\"}",
    `补充要求：${els.ocrPrompt.value.trim() || "无"}`
  ].join("\n");

  try {
    let parsed;
    if (providerId === "deepseek") {
      if (!originalText) {
        throw new Error("DeepSeek 官方 API 当前按文本接口接入，不支持直接识别图片。请先在“原文”里粘贴日文，再点击翻译。");
      }
      const deepseekPrompt = [
        "请把下面的日文消息翻译成自然简体中文。",
        GOOD_WORDS,
        "如果文本中含有类似 5/26 20:17 的时间，请提取到 time；否则 time 为空字符串。",
        "返回严格 JSON，不要使用 Markdown，不要添加解释。",
        "JSON 格式必须是：{\"time\":\"5/26 20:17\",\"original\":\"原文\",\"translation_zh\":\"中文翻译\"}",
        `补充要求：${els.ocrPrompt.value.trim() || "无"}`,
        "原文：",
        originalText
      ].join("\n");
      const response = await fetch("https://api.deepseek.com/chat/completions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${key}`
        },
        body: JSON.stringify({
          model,
          messages: [
            { role: "system", content: "你是日文到简体中文的消息翻译助手，只输出 JSON。" },
            { role: "user", content: deepseekPrompt }
          ],
          response_format: { type: "json_object" },
          thinking: { type: "disabled" },
          max_tokens: 1600,
          stream: false
        })
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.error?.message || `请求失败：${response.status}`);
      }
      parsed = parseOcrJson(extractChatCompletionText(data));
    } else {
      const response = await fetch("https://api.openai.com/v1/responses", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${key}`
        },
        body: JSON.stringify({
          model,
          store: false,
          input: [
            {
              role: "user",
              content: [
                { type: "input_text", text: prompt },
                { type: "input_image", image_url: state.ocrImageDataUrl, detail: "high" }
              ]
            }
          ],
          max_output_tokens: 1600
        })
      });

      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.error?.message || `请求失败：${response.status}`);
      }
      parsed = parseOcrJson(extractResponseText(data));
    }

    els.ocrTime.value = extractTimeValue(parsed);
    els.ocrOriginal.value = String(parsed.original || "").trim();
    els.ocrTranslation.value = properWords(parsed.translation_zh);
    setOcrStatus("识别翻译完成。", "ok");
  } catch (error) {
    setOcrStatus(error.message || "识别翻译失败。", "error");
  } finally {
    els.runOcrBtn.disabled = false;
  }
}

function fillMessageTime(value) {
  const time = String(value || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .find(Boolean);
  if (!time) {
    setOcrStatus("没有可填入的时间。", "error");
    return;
  }
  els.messageTime.value = time;
  els.messageTime.focus();
  setOcrStatus("已填入消息时间。", "ok");
}

function fillMessageText(value) {
  const text = String(value || "").trim();
  if (!text) {
    setOcrStatus("没有可填入的文字。", "error");
    return;
  }
  els.messageText.value = text;
  setType("text");
  els.messageText.focus();
  setOcrStatus("已填入消息内容。", "ok");
}

function videoToPoster(file) {
  return new Promise((resolve, reject) => {
    const video = document.createElement("video");
    const url = URL.createObjectURL(file);
    video.preload = "metadata";
    video.muted = true;
    video.playsInline = true;
    video.onloadedmetadata = () => {
      video.currentTime = Math.min(0.35, Math.max(0, video.duration || 0));
    };
    video.onseeked = () => {
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth || 720;
      canvas.height = video.videoHeight || 1280;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL("image/jpeg", 0.92));
    };
    video.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("无法读取这个视频，请改用截图或封面图。"));
    };
    video.src = url;
  });
}

async function mediaFileToData(file) {
  if (!file) return null;
  if (file.type.startsWith("video/")) {
    return {
      dataUrl: await videoToPoster(file),
      name: file.name
    };
  }
  return {
    dataUrl: await fileToDataUrl(file),
    name: file.name
  };
}

function resetEditor() {
  state.editingId = null;
  state.mediaDraft = null;
  els.editorTitle.textContent = "新增消息";
  els.saveMessageBtn.textContent = "加入预览";
  els.cancelEditBtn.hidden = true;
  els.messageTime.value = state.defaultTime;
  els.messageText.value = "";
  els.mediaInput.value = "";
  els.noAudio.checked = true;
  setType("text");
}

function currentDraft() {
  return {
    type: state.selectedType,
    time: els.messageTime.value.trim() || state.defaultTime || " ",
    text: els.messageText.value,
    mediaUrl: state.mediaDraft?.dataUrl || "",
    mediaName: state.mediaDraft?.name || "",
    noAudio: els.noAudio.checked
  };
}

function saveMessage() {
  const draft = currentDraft();
  const hasText = draft.text.trim().length > 0;
  const hasMedia = draft.type === "text" || draft.mediaUrl;
  if (!hasText && draft.type === "text") {
    els.messageText.focus();
    return;
  }
  if (!hasMedia) {
    els.mediaInput.focus();
    return;
  }

  if (state.editingId) {
    state.messages = state.messages.map((msg) => (
      msg.id === state.editingId ? { ...msg, ...draft } : msg
    ));
  } else {
    state.messages.push({
      id: freshId(),
      ...draft
    });
  }
  resetEditor();
  renderAll();
}

function editMessage(id) {
  const msg = state.messages.find((item) => item.id === id);
  if (!msg) return;
  state.editingId = id;
  state.mediaDraft = msg.mediaUrl
    ? { dataUrl: msg.mediaUrl, name: msg.mediaName || "当前媒体" }
    : null;
  els.editorTitle.textContent = "编辑消息";
  els.saveMessageBtn.textContent = "保存修改";
  els.cancelEditBtn.hidden = false;
  els.messageTime.value = msg.time;
  els.messageText.value = msg.text || "";
  els.noAudio.checked = msg.noAudio !== false;
  els.mediaInput.value = "";
  setType(msg.type);
}

function deleteMessage(id) {
  state.messages = state.messages.filter((msg) => msg.id !== id);
  if (state.editingId === id) resetEditor();
  renderAll();
}

function moveMessage(id, direction) {
  const index = state.messages.findIndex((msg) => msg.id === id);
  const next = index + direction;
  if (index < 0 || next < 0 || next >= state.messages.length) return;
  const copy = [...state.messages];
  const [item] = copy.splice(index, 1);
  copy.splice(next, 0, item);
  state.messages = copy;
  renderAll();
}

function addSample() {
  state.messages = [
    ...state.messages,
    {
      id: freshId(),
      type: "text",
      time: "5/26 20:17",
      text: "改行もそのまま反映できます。\n\n長めの文章を入れると、吹き出しの中で自然に折り返します。"
    },
    {
      id: freshId(),
      type: "photo",
      time: "5/25 19:52",
      text: "写真つきのメッセージは、画像の下に本文が入ります。",
      mediaUrl: "",
      noAudio: true
    },
    {
      id: freshId(),
      type: "video",
      time: "5/16 20:46",
      text: "",
      mediaUrl: "",
      noAudio: true
    }
  ];
  renderAll();
}

function placeholderMedia(type) {
  const label = type === "video" ? "VIDEO" : "PHOTO";
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(`
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 480">
      <defs>
        <linearGradient id="g" x1="0" x2="1" y1="0" y2="1">
          <stop stop-color="#d9dee4"/>
          <stop offset="1" stop-color="#b8c2cc"/>
        </linearGradient>
      </defs>
      <rect width="320" height="480" fill="url(#g)"/>
      <circle cx="160" cy="210" r="58" fill="#f5f7f9" opacity=".78"/>
      <text x="160" y="315" text-anchor="middle" font-family="Arial, sans-serif" font-size="32" font-weight="700" fill="#7a8793">${label}</text>
    </svg>
  `)}`;
}

function formatAudioTime(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds <= 0) return "--:--";
  const rounded = Math.max(0, Math.floor(seconds));
  return `${Math.floor(rounded / 60)}:${String(rounded % 60).padStart(2, "0")}`;
}

function appendAudioPlayer(bubble, msg) {
  const player = document.createElement("div");
  player.className = "audio-player";

  const progress = document.createElement("span");
  progress.className = "audio-progress";

  const play = document.createElement("button");
  play.className = "audio-play";
  play.type = "button";
  play.setAttribute("aria-label", "播放音频");

  const time = document.createElement("span");
  time.className = "audio-time";
  time.textContent = formatAudioTime(msg.duration);

  player.append(progress, play, time);

  if (msg.mediaUrl) {
    const audio = document.createElement("audio");
    audio.className = "audio-element";
    audio.preload = "metadata";
    audio.src = msg.mediaUrl;
    audio.addEventListener("loadedmetadata", () => {
      if (Number.isFinite(audio.duration)) {
        msg.duration = audio.duration;
        time.textContent = formatAudioTime(audio.duration);
      }
    });
    audio.addEventListener("timeupdate", () => {
      const ratio = audio.duration > 0 ? audio.currentTime / audio.duration : 0;
      player.style.setProperty("--audio-progress", String(Math.min(1, Math.max(0, ratio))));
    });
    audio.addEventListener("play", () => {
      play.classList.add("playing");
      play.setAttribute("aria-label", "暂停音频");
    });
    audio.addEventListener("pause", () => {
      play.classList.remove("playing");
      play.setAttribute("aria-label", "播放音频");
    });
    audio.addEventListener("ended", () => {
      player.style.setProperty("--audio-progress", "0");
    });
    play.addEventListener("click", () => {
      if (audio.paused) {
        void audio.play().catch(() => {});
      } else {
        audio.pause();
      }
    });
    player.append(audio);
  } else {
    play.disabled = true;
  }

  bubble.append(player);
}

function messageNode(msg) {
  const article = document.createElement("article");
  article.className = "msg";

  const avatar = document.createElement("img");
  avatar.className = "msg-avatar";
  avatar.alt = "";
  avatar.src = state.avatarDataUrl || defaultAvatarUrl;

  const body = document.createElement("div");
  const head = document.createElement("div");
  head.className = "msg-head";

  const meta = document.createElement("div");
  meta.className = "msg-meta";
  const name = document.createElement("span");
  name.className = "msg-name";
  name.textContent = state.memberName;
  const time = document.createElement("span");
  time.className = "msg-time";
  time.textContent = msg.time;
  meta.append(name, time);

  const dots = document.createElement("div");
  dots.className = "dots";
  dots.textContent = "...";
  head.append(meta, dots);

  const bubble = document.createElement("div");
  bubble.className = `bubble ${
    msg.type === "text" ? "text" : msg.type === "audio" ? "audio" : "media"
  }`;

  if (msg.type === "text") {
    bubble.textContent = msg.text;
  } else if (msg.type === "photo") {
    const img = document.createElement("img");
    img.className = "media-img photo";
    img.alt = "";
    img.src = msg.mediaUrl || placeholderMedia("photo");
    bubble.append(img);
    if (msg.text.trim()) {
      const caption = document.createElement("p");
      caption.className = "media-caption";
      caption.textContent = msg.text;
      bubble.append(caption);
    }
  } else if (msg.type === "audio") {
    appendAudioPlayer(bubble, msg);
  } else {
    const wrap = document.createElement("div");
    wrap.className = "video-wrap";
    const img = document.createElement("img");
    img.className = "media-img";
    img.alt = "";
    img.src = msg.mediaUrl || placeholderMedia("video");
    const play = document.createElement("span");
    play.className = "play-mark";
    wrap.append(img, play);
    if (msg.noAudio !== false) {
      const noAudio = document.createElement("span");
      noAudio.className = "no-audio";
      noAudio.textContent = "↘ 此视频无音频";
      wrap.append(noAudio);
    }
    bubble.append(wrap);
    if (msg.text.trim()) {
      const caption = document.createElement("p");
      caption.className = "media-caption";
      caption.textContent = msg.text;
      bubble.append(caption);
    }
  }

  body.append(head, bubble);
  article.append(avatar, body);
  return article;
}

function renderPreview() {
  els.preview.replaceChildren();
  if (!state.messages.length) {
    const msg = {
      id: "empty",
      type: "text",
      time: state.defaultTime || "5/26 18:03",
      text: "这里会显示你加入的消息。"
    };
    els.preview.append(messageNode(msg));
    return;
  }
  state.messages.forEach((msg) => els.preview.append(messageNode(msg)));
}

function renderMessageList() {
  els.messageList.replaceChildren();
  if (!state.messages.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "还没有消息，先在上方添加一条。";
    els.messageList.append(empty);
    return;
  }

  state.messages.forEach((msg, index) => {
    const item = document.createElement("div");
    item.className = "message-item";

    const info = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `${index + 1}. ${typeLabel[msg.type]} · ${msg.time}`;
    const text = document.createElement("p");
    text.textContent = msg.text.trim() || (msg.mediaName ? msg.mediaName : "无文字内容");
    info.append(title, text);

    const actions = document.createElement("div");
    actions.className = "item-actions";
    actions.append(
      tinyButton("up", "上移", () => moveMessage(msg.id, -1), !index),
      tinyButton("down", "下移", () => moveMessage(msg.id, 1), index === state.messages.length - 1),
      tinyButton("studio", "编辑", () => editMessage(msg.id)),
      tinyButton("close", "删除", () => deleteMessage(msg.id))
    );

    item.append(info, actions);
    els.messageList.append(item);
  });
}

const tinyButton = (sign, title, onclick, disabled = false) =>
  h("button", { type: "button", class: "icon-button", title, "aria-label": title, onclick, disabled }, icon(sign));

function renderAll() {
  renderPreview();
  renderMessageList();
  keepComposer();
}

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}

function roundRect(ctx, x, y, width, height, radius) {
  const r = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + width, y, x + width, y + height, r);
  ctx.arcTo(x + width, y + height, x, y + height, r);
  ctx.arcTo(x, y + height, x, y, r);
  ctx.arcTo(x, y, x + width, y, r);
  ctx.closePath();
}

function drawRoundedImage(ctx, img, x, y, width, height, radius, cover = true) {
  ctx.save();
  roundRect(ctx, x, y, width, height, radius);
  ctx.clip();
  if (cover) {
    const scale = Math.max(width / img.naturalWidth, height / img.naturalHeight);
    const sw = width / scale;
    const sh = height / scale;
    const sx = (img.naturalWidth - sw) / 2;
    const sy = (img.naturalHeight - sh) / 2;
    ctx.drawImage(img, sx, sy, sw, sh, x, y, width, height);
  } else {
    ctx.drawImage(img, x, y, width, height);
  }
  ctx.restore();
}

function drawAvatar(ctx, img, x, y, size) {
  ctx.save();
  ctx.beginPath();
  ctx.arc(x + size / 2, y + size / 2, size / 2, 0, Math.PI * 2);
  ctx.clip();
  ctx.drawImage(img, x, y, size, size);
  ctx.restore();
}

function measureTextWidth(ctx, text, letterSpacing = 0) {
  const chars = Array.from(text);
  return ctx.measureText(text).width + Math.max(0, chars.length - 1) * letterSpacing;
}

function wrapText(ctx, text, maxWidth, letterSpacing = 0) {
  const lines = [];
  const paragraphs = String(text || "").split("\n");
  paragraphs.forEach((paragraph, pIndex) => {
    if (paragraph === "") {
      lines.push("");
      return;
    }
    let line = "";
    Array.from(paragraph).forEach((char) => {
      const test = line + char;
      if (measureTextWidth(ctx, test, letterSpacing) > maxWidth && line) {
        lines.push(line);
        line = char;
      } else {
        line = test;
      }
    });
    lines.push(line);
    if (pIndex < paragraphs.length - 1 && paragraph !== "") {
      // The next paragraph contributes its own blank line when needed.
    }
  });
  return lines.length ? lines : [""];
}

function roundedFill(ctx, x, y, width, height, radius, color) {
  ctx.fillStyle = color;
  roundRect(ctx, x, y, width, height, radius);
  ctx.fill();
}

function drawBubbleBase(ctx, x, y, width, height) {
  roundedFill(ctx, x, y, width, height, 4, "#f7f7f7");
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x - 10, y);
  ctx.lineTo(x, y + 10);
  ctx.closePath();
  ctx.fillStyle = "#f7f7f7";
  ctx.fill();
}

function getMediaRenderSize(msg, img) {
  if (msg.type === "video") {
    return { width: VIDEO_WIDTH, height: VIDEO_HEIGHT, cover: true };
  }

  const naturalWidth = img?.naturalWidth || PHOTO_MAX_WIDTH;
  const naturalHeight = img?.naturalHeight || PHOTO_MAX_HEIGHT;
  const scale = Math.min(PHOTO_MAX_WIDTH / naturalWidth, PHOTO_MAX_HEIGHT / naturalHeight, 1);
  return {
    width: Math.max(1, Math.round(naturalWidth * scale)),
    height: Math.max(1, Math.round(naturalHeight * scale)),
    cover: false
  };
}

function measureMessage(ctx, msg, mediaImage = null) {
  const bubbleWidth = 407;
  const lineHeight = MESSAGE_LINE_HEIGHT;
  ctx.font = messageFont(MESSAGE_FONT_SIZE);
  if (msg.type === "text") {
    const lines = wrapText(ctx, msg.text, bubbleWidth - 48, MESSAGE_LETTER_SPACING);
    return 27 + 4 + Math.max(58, 33 + lines.length * lineHeight);
  }
  if (msg.type === "audio") {
    return 27 + 4 + AUDIO_HEIGHT;
  }

  const mediaSize = getMediaRenderSize(msg, mediaImage);
  let captionHeight = 0;
  if ((msg.text || "").trim()) {
    const lines = wrapText(ctx, msg.text, bubbleWidth - 50, MESSAGE_LETTER_SPACING);
    captionHeight = 20 + lines.length * lineHeight;
  }
  return 27 + 4 + 47 + mediaSize.height + captionHeight;
}

function font(size, weight = 400) {
  return `${weight} ${size}px ${EXPORT_FONT_STACK}`;
}

function messageFont(size, weight = 400) {
  return `${weight} ${size}px ${EXPORT_MESSAGE_FONT_STACK}`;
}

function drawTextWithSpacing(ctx, text, x, y, letterSpacing = 0) {
  let cursor = x;
  Array.from(text).forEach((char) => {
    ctx.fillText(char, cursor, y);
    cursor += ctx.measureText(char).width + letterSpacing;
  });
}

function drawMultiline(ctx, text, x, y, maxWidth, lineHeight, size = MESSAGE_FONT_SIZE, color = "#33363a") {
  ctx.font = messageFont(size);
  ctx.fillStyle = color;
  ctx.textBaseline = "top";
  const lines = wrapText(ctx, text, maxWidth, MESSAGE_LETTER_SPACING);
  lines.forEach((line, index) => {
    if (line) drawTextWithSpacing(ctx, line, x, y + index * lineHeight, MESSAGE_LETTER_SPACING);
  });
  return lines.length * lineHeight;
}

async function loadMessageFonts() {
  if (!document.fonts) return;
  await Promise.all([
    document.fonts.load('400 16px "Nogizaka Message Noto Sans JP"'),
    document.fonts.load('600 16px "Nogizaka Message Noto Sans JP"'),
    document.fonts.load('400 16px "Bundled Noto Sans SC"'),
    document.fonts.load('600 16px "Bundled Noto Sans SC"')
  ]);
}

const PICTURE_SPACE = { width: 560, top: 22, bottom: 26, gap: 42 };

async function renderCanvas() {
  await loadMessageFonts();
  const messages = state.messages.length ? state.messages : [{
    type: "text",
    time: state.defaultTime || "5/26 18:03",
    text: "这里会显示你加入的消息。"
  }];

  const mediaImages = await Promise.all(messages.map((msg) => {
    if (msg.type === "text" || msg.type === "audio") return Promise.resolve(null);
    return loadImage(msg.mediaUrl || placeholderMedia(msg.type));
  }));

  const ctxMeasure = els.canvas.getContext("2d");
  const heights = messages.map((msg, index) => measureMessage(ctxMeasure, msg, mediaImages[index]));
  const avatar = await loadImage(state.avatarDataUrl || defaultAvatarUrl);
  const height = drawMessages(els.canvas, messages.map((msg, index) => (
    { msg, height: heights[index], media: mediaImages[index], name: state.memberName, avatar }
  )));
  els.canvas.style.width = `${PICTURE_SPACE.width}px`;
  els.canvas.style.height = `${height}px`;
  return els.canvas.toDataURL("image/png");
}

/* Messages the way the app of the site shows them, one below the other. */
function drawMessages(canvas, items, scale = 2) {
  const { width, top, bottom, gap } = PICTURE_SPACE;
  const height = Math.ceil(top + bottom + items.reduce((sum, item) => sum + item.height, 0) + gap * (items.length - 1));
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);

  const ctx = canvas.getContext("2d");
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

  let y = top;
  items.forEach(({ msg, height: messageHeight, media: img, name, avatar }) => {
    const xAvatar = 23;
    const xBody = 100;
    const bubbleX = 100;
    const bubbleY = y + 31;
    const bubbleWidth = 407;

    drawAvatar(ctx, avatar, xAvatar, y, 55);

    ctx.textBaseline = "top";
    ctx.font = font(16);
    ctx.fillStyle = "#333333";
    ctx.fillText(name, xBody, y + 1);
    const nameWidth = Math.min(ctx.measureText(name).width, 210);
    ctx.fillStyle = "#4b4f53";
    ctx.fillText(msg.time, xBody + nameWidth + 23, y + 1);
    ctx.font = font(20, 700);
    ctx.fillStyle = "#9a9a9a";
    ctx.fillText("...", 482, y - 1);

    if (msg.type === "text") {
      ctx.font = messageFont(MESSAGE_FONT_SIZE);
      const lines = wrapText(ctx, msg.text, bubbleWidth - 48, MESSAGE_LETTER_SPACING);
      const bubbleHeight = Math.max(58, 33 + lines.length * MESSAGE_LINE_HEIGHT);
      drawBubbleBase(ctx, bubbleX, bubbleY, bubbleWidth, bubbleHeight);
      drawMultiline(ctx, msg.text, bubbleX + 24, bubbleY + 17, bubbleWidth - 48, MESSAGE_LINE_HEIGHT);
    } else if (msg.type === "audio") {
      drawBubbleBase(ctx, bubbleX, bubbleY, bubbleWidth, AUDIO_HEIGHT);

      const trackX = bubbleX + 34;
      const trackY = bubbleY + 34;
      const trackWidth = bubbleWidth - 68;
      roundedFill(ctx, trackX, trackY, trackWidth, 3, 1.5, "#dedede");

      ctx.beginPath();
      ctx.arc(trackX, trackY + 1.5, 10, 0, Math.PI * 2);
      ctx.fillStyle = "#999999";
      ctx.fill();

      const playX = bubbleX + bubbleWidth / 2;
      const playY = bubbleY + 87;
      ctx.beginPath();
      ctx.moveTo(playX - 14, playY - 17);
      ctx.lineTo(playX - 14, playY + 17);
      ctx.lineTo(playX + 16, playY);
      ctx.closePath();
      ctx.fillStyle = "#8f2bac";
      ctx.fill();

      ctx.font = "11px Arial, sans-serif";
      ctx.fillStyle = "#a4a4a4";
      ctx.textAlign = "right";
      ctx.textBaseline = "top";
      ctx.fillText(formatAudioTime(msg.duration), bubbleX + bubbleWidth - 24, bubbleY + 96);
      ctx.textAlign = "left";
    } else {
      const mediaSize = getMediaRenderSize(msg, img);
      const mediaWidth = mediaSize.width;
      const mediaHeight = mediaSize.height;
      ctx.font = messageFont(MESSAGE_FONT_SIZE);
      const captionLines = (msg.text || "").trim()
        ? wrapText(ctx, msg.text, bubbleWidth - 50, MESSAGE_LETTER_SPACING)
        : [];
      const captionHeight = captionLines.length ? 20 + captionLines.length * MESSAGE_LINE_HEIGHT : 0;
      const bubbleHeight = 47 + mediaHeight + captionHeight;
      drawBubbleBase(ctx, bubbleX, bubbleY, bubbleWidth, bubbleHeight);

      const mediaX = bubbleX + (bubbleWidth - mediaWidth) / 2;
      const mediaY = bubbleY + 23;
      drawRoundedImage(ctx, img, mediaX, mediaY, mediaWidth, mediaHeight, 4, mediaSize.cover);

      if (msg.type === "video") {
        ctx.save();
        ctx.globalAlpha = 0.3;
        ctx.fillStyle = "#000000";
        ctx.beginPath();
        ctx.arc(mediaX + mediaWidth / 2, mediaY + mediaHeight / 2, 31, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        ctx.beginPath();
        ctx.moveTo(mediaX + mediaWidth / 2 - 7, mediaY + mediaHeight / 2 - 15);
        ctx.lineTo(mediaX + mediaWidth / 2 - 7, mediaY + mediaHeight / 2 + 15);
        ctx.lineTo(mediaX + mediaWidth / 2 + 17, mediaY + mediaHeight / 2);
        ctx.closePath();
        ctx.fillStyle = "#ffffff";
        ctx.fill();

        if (msg.noAudio !== false) {
          const tagX = mediaX;
          const tagY = mediaY + mediaHeight - 48;
          roundedFill(ctx, tagX, tagY, 126, 34, 9, "rgba(132, 132, 132, 0.72)");
          ctx.font = font(14, 700);
          ctx.fillStyle = "#ffffff";
          ctx.textBaseline = "middle";
          ctx.fillText("↘ 此视频无音频", tagX + 8, tagY + 17);
        }
      }

      if (captionLines.length) {
        ctx.font = messageFont(MESSAGE_FONT_SIZE);
        ctx.fillStyle = "#33363a";
        ctx.textBaseline = "top";
        captionLines.forEach((line, lineIndex) => {
          drawTextWithSpacing(
            ctx,
            line,
            bubbleX + 25,
            mediaY + mediaHeight + 20 + lineIndex * MESSAGE_LINE_HEIGHT,
            MESSAGE_LETTER_SPACING
          );
        });
      }
    }

    y += messageHeight + gap;
  });
  return height;
}

async function showExport() {
  const dataUrl = await renderCanvas();
  els.exportImage.src = dataUrl;
  els.exportResult.classList.add("visible");
  return dataUrl;
}

function exportCanvasToBlob() {
  return new Promise((resolve, reject) => {
    els.canvas.toBlob((blob) => {
      if (blob) {
        resolve(blob);
      } else {
        reject(new Error("图片没有做成，请看看用到的照片能不能打开。"));
      }
    }, "image/png");
  });
}

async function downloadImage() {
  let succeeded = false;
  setButtonBusy(els.downloadBtn, true, "准备下载...");
  try {
    await showExport();
    const blob = await exportCanvasToBlob();
    const batchId = `message-${freshId()}`;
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
      throw new Error(uploadResult.error || `图片没有存下来，请再试一次（${uploadResponse.status}）`);
    }

    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
    const filename = `message-${stamp}.png`;
    const link = document.createElement("a");
    link.href = `/api/blog/manual-download?batch_id=${encodeURIComponent(batchId)}&index=1&filename=${encodeURIComponent(filename)}`;
    link.download = filename;
    link.style.display = "none";
    document.body.append(link);
    try {
      link.click();
      await new Promise((resolve) => setTimeout(resolve, 1000));
    } finally {
      link.remove();
    }
    succeeded = true;
  } catch (error) {
    console.error(error);
    els.downloadBtn.title = error.message || "图片没有保存成功";
  } finally {
    els.downloadBtn.disabled = false;
    els.downloadBtn.textContent = succeeded
      ? els.downloadBtn.dataset.label
      : "下载失败，点击重试";
  }
}

els.memberName.addEventListener("input", syncMember);
els.defaultTime.addEventListener("input", syncMember);
els.avatarInput.addEventListener("change", async () => {
  const file = els.avatarInput.files?.[0];
  if (!file) return;
  state.avatarDataUrl = await fileToDataUrl(file);
  els.avatarPreview.src = state.avatarDataUrl;
  renderAll();
});
els.messageService.addEventListener("change", () => void switchMessageService());
els.refreshGroupsBtn.addEventListener("click", refreshMessageGroups);
els.fetchMessagesBtn.addEventListener("click", fetchMessageTimeline);
els.translateImportsBtn.addEventListener("click", translateSelectedImports);
els.downloadImportMediaBtn.addEventListener("click", downloadSelectedImportedMedia);
els.syncTelegramBtn.addEventListener("click", () => void sendPickedToTelegram());
els.importTranslationProvider.addEventListener("change", () => {
  updateImportTranslationControls(true);
});
els.autoTranslateImports.addEventListener("change", () => {
  updateImportTranslationControls(false);
});
els.importPreviewTextMode.addEventListener("change", () => {
  localStorage.setItem(
    IMPORT_PREVIEW_TEXT_MODE_STORAGE,
    els.importPreviewTextMode.value
  );
});
els.selectAllImportsBtn.addEventListener("click", toggleImportedSelection);
els.replaceImportsBtn.addEventListener("click", () => applyImportedMessages("replace"));
els.appendImportsBtn.addEventListener("click", () => applyImportedMessages("append"));
els.ocrImage.addEventListener("change", async () => {
  const file = els.ocrImage.files?.[0];
  if (!file) return;
  try {
    setOcrStatus("正在读取图片...");
    state.ocrImageDataUrl = await imageFileToJpegDataUrl(file);
    state.ocrImageName = file.name;
    setOcrStatus(`已读取图片：${file.name}`, "ok");
  } catch (error) {
    state.ocrImageDataUrl = "";
    state.ocrImageName = "";
    setOcrStatus(error.message || "无法读取这张图片。", "error");
  }
});
els.runOcrBtn.addEventListener("click", runOcrTranslation);
els.useTimeBtn.addEventListener("click", () => fillMessageTime(els.ocrTime.value));
els.useOriginalBtn.addEventListener("click", () => fillMessageText(els.ocrOriginal.value));
els.useTranslationBtn.addEventListener("click", () => fillMessageText(els.ocrTranslation.value));
els.useBothBtn.addEventListener("click", () => {
  const original = els.ocrOriginal.value.trim();
  const translation = els.ocrTranslation.value.trim();
  fillMessageText([original, translation].filter(Boolean).join("\n\n"));
});
els.typeTabs.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-type]");
  if (btn) setType(btn.dataset.type);
});
els.mediaInput.addEventListener("change", async () => {
  const file = els.mediaInput.files?.[0];
  if (!file) return;
  state.mediaDraft = await mediaFileToData(file);
  renderAll();
});
els.saveMessageBtn.addEventListener("click", saveMessage);
els.cancelEditBtn.addEventListener("click", resetEditor);
document.querySelector("#studioMore").addEventListener("click", (event) => menuBelow(event.currentTarget, [
  { label: "加入一条示例", run: addSample },
  { label: "清空图上的消息", disabled: !state.messages.length, run: () => { state.messages = []; resetEditor(); renderAll(); } }
]));
els.renderBtn.addEventListener("click", showExport);

/* The preview is as wide as the finished picture; where there is less room it becomes smaller as a whole. */
const PREVIEW_WIDTH = 560;
new ResizeObserver(([{ contentRect }]) => {
  if (contentRect.width) els.preview.parentElement.style.setProperty("--fit", Math.min(1, contentRect.width / PREVIEW_WIDTH).toFixed(3));
}).observe(document.querySelector(".preview-shell"));
els.downloadBtn.addEventListener("click", downloadImage);

initializeMessageImport();
loadLocalOpenAiSettings();
restoreComposer();
setType("text");
resetEditor();
renderAll();
