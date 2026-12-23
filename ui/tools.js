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
  telegramServerConfigured: false,
  telegramServerChatIds: [],
  telegramTemplateDefaults: null,
  messages: [
    {
      id: crypto.randomUUID(),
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
  messageToken: document.querySelector("#messageToken"),
  rememberMessageToken: document.querySelector("#rememberMessageToken"),
  forgetMessageTokenBtn: document.querySelector("#forgetMessageTokenBtn"),
  connectMessageBtn: document.querySelector("#connectMessageBtn"),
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
  startWatchBtn: document.querySelector("#startWatchBtn"),
  enableAutoSubscribedBtn: document.querySelector("#enableAutoSubscribedBtn"),
  runWatchNowBtn: document.querySelector("#runWatchNowBtn"),
  saveWatchTranslationBtn: document.querySelector("#saveWatchTranslationBtn"),
  stopWatchBtn: document.querySelector("#stopWatchBtn"),
  refreshWatchBtn: document.querySelector("#refreshWatchBtn"),
  watchStatus: document.querySelector("#watchStatus"),
  refreshOperationsBtn: document.querySelector("#refreshOperationsBtn"),
  operationsStatus: document.querySelector("#operationsStatus"),
  failureQueue: document.querySelector("#failureQueue"),
  failureQueueCount: document.querySelector("#failureQueueCount"),
  deliveryLedger: document.querySelector("#deliveryLedger"),
  deliveryLedgerCount: document.querySelector("#deliveryLedgerCount"),
  telegramBotToken: document.querySelector("#telegramBotToken"),
  telegramChatId: document.querySelector("#telegramChatId"),
  rememberTelegramConfig: document.querySelector("#rememberTelegramConfig"),
  autoSyncTelegram: document.querySelector("#autoSyncTelegram"),
  protectTelegramContent: document.querySelector("#protectTelegramContent"),
  testTelegramBtn: document.querySelector("#testTelegramBtn"),
  loadTelegramChatsBtn: document.querySelector("#loadTelegramChatsBtn"),
  telegramChatOptions: document.querySelector("#telegramChatOptions"),
  forgetTelegramBtn: document.querySelector("#forgetTelegramBtn"),
  syncTelegramBtn: document.querySelector("#syncTelegramBtn"),
  telegramStatus: document.querySelector("#telegramStatus"),
  telegramContentTargets: document.querySelector("#telegramContentTargets"),
  telegramNotificationTargets: document.querySelector("#telegramNotificationTargets"),
  telegramTokenWarningTargets: document.querySelector("#telegramTokenWarningTargets"),
  telegramReportTargets: document.querySelector("#telegramReportTargets"),
  telegramDailyReportEnabled: document.querySelector("#telegramDailyReportEnabled"),
  telegramDailyReportTime: document.querySelector("#telegramDailyReportTime"),
  saveTelegramRoutingBtn: document.querySelector("#saveTelegramRoutingBtn"),
  sendDueDailyReportBtn: document.querySelector("#sendDueDailyReportBtn"),
  refreshTelegramRoutingBtn: document.querySelector("#refreshTelegramRoutingBtn"),
  telegramRoutingStatus: document.querySelector("#telegramRoutingStatus"),
  telegramTemplateEnabled: document.querySelector("#telegramTemplateEnabled"),
  telegramTemplateShowTimestamp: document.querySelector("#telegramTemplateShowTimestamp"),
  telegramTemplateShowTranslation: document.querySelector("#telegramTemplateShowTranslation"),
  telegramTemplateShowOriginal: document.querySelector("#telegramTemplateShowOriginal"),
  telegramTextTemplate: document.querySelector("#telegramTextTemplate"),
  telegramMediaTemplate: document.querySelector("#telegramMediaTemplate"),
  telegramTemplatePreviewType: document.querySelector("#telegramTemplatePreviewType"),
  saveTelegramTemplateBtn: document.querySelector("#saveTelegramTemplateBtn"),
  restoreTelegramTemplateBtn: document.querySelector("#restoreTelegramTemplateBtn"),
  testTelegramTemplateBtn: document.querySelector("#testTelegramTemplateBtn"),
  refreshTelegramTemplateBtn: document.querySelector("#refreshTelegramTemplateBtn"),
  telegramTemplateStatus: document.querySelector("#telegramTemplateStatus"),
  telegramTemplatePreview: document.querySelector("#telegramTemplatePreview"),
  refreshTelegramConsoleBtn: document.querySelector("#refreshTelegramConsoleBtn"),
  telegramConsoleBotToken: document.querySelector("#telegramConsoleBotToken"),
  saveTelegramConsoleBotBtn: document.querySelector("#saveTelegramConsoleBotBtn"),
  clearTelegramConsoleBotBtn: document.querySelector("#clearTelegramConsoleBotBtn"),
  telegramConsoleStatus: document.querySelector("#telegramConsoleStatus"),
  tokenMaintenanceEnabled: document.querySelector("#tokenMaintenanceEnabled"),
  tokenMaintenanceNotifySuccess: document.querySelector("#tokenMaintenanceNotifySuccess"),
  tokenMaintenanceNogizakaEnabled: document.querySelector("#tokenMaintenanceNogizakaEnabled"),
  tokenMaintenanceHinatazakaEnabled: document.querySelector("#tokenMaintenanceHinatazakaEnabled"),
  tokenMaintenanceMinutes: document.querySelector("#tokenMaintenanceMinutes"),
  saveTokenMaintenanceBtn: document.querySelector("#saveTokenMaintenanceBtn"),
  refreshTokenMaintenanceBtn: document.querySelector("#refreshTokenMaintenanceBtn"),
  refreshNogizakaTokenBtn: document.querySelector("#refreshNogizakaTokenBtn"),
  refreshHinatazakaTokenBtn: document.querySelector("#refreshHinatazakaTokenBtn"),
  loginNogizakaTokenBtn: document.querySelector("#loginNogizakaTokenBtn"),
  loginHinatazakaTokenBtn: document.querySelector("#loginHinatazakaTokenBtn"),
  tokenMaintenanceStatus: document.querySelector("#tokenMaintenanceStatus"),
  blogRssEnabled: document.querySelector("#blogRssEnabled"),
  blogRssAutoSend: document.querySelector("#blogRssAutoSend"),
  blogRssRenderPng: document.querySelector("#blogRssRenderPng"),
  blogRssUrls: document.querySelector("#blogRssUrls"),
  blogRssInterval: document.querySelector("#blogRssInterval"),
  blogRssTheme: document.querySelector("#blogRssTheme"),
  saveBlogRssBtn: document.querySelector("#saveBlogRssBtn"),
  startBlogRssBtn: document.querySelector("#startBlogRssBtn"),
  runBlogRssBtn: document.querySelector("#runBlogRssBtn"),
  stopBlogRssBtn: document.querySelector("#stopBlogRssBtn"),
  refreshBlogRssBtn: document.querySelector("#refreshBlogRssBtn"),
  blogRssStatus: document.querySelector("#blogRssStatus"),
  blogRssEntries: document.querySelector("#blogRssEntries"),
  translationStatus: document.querySelector("#translationStatus"),
  accountNogizaka: document.querySelector("#accountNogizaka"),
  accountHinatazaka: document.querySelector("#accountHinatazaka"),
  apiProvider: document.querySelector("#apiProvider"),
  apiKeyLabel: document.querySelector("#apiKeyLabel"),
  openaiKey: document.querySelector("#openaiKey"),
  saveKeyBtn: document.querySelector("#saveKeyBtn"),
  forgetKeyBtn: document.querySelector("#forgetKeyBtn"),
  ocrModel: document.querySelector("#ocrModel"),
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
  clearBtn: document.querySelector("#clearBtn"),
  renderBtn: document.querySelector("#renderBtn"),
  downloadBtn: document.querySelector("#downloadBtn"),
  addSampleBtn: document.querySelector("#addSampleBtn"),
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
const DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-pro";
const IMPORT_TRANSLATION_PROVIDER_STORAGE = "n46mesg-import-translation-provider";
const AUTO_TRANSLATE_IMPORTS_STORAGE = "n46mesg-auto-translate-imports";
const IMPORT_PREVIEW_TEXT_MODE_STORAGE = "n46mesg-import-preview-text-mode";
const IMPORT_DEFAULTS_VERSION_STORAGE = "n46mesg-import-defaults-version";
const IMPORT_DEFAULTS_VERSION = "2";
const MESSAGE_TOKEN_STORAGE = "n46mesg-message-token";
const MESSAGE_SERVICE_STORAGE = "n46mesg-message-service";
const TELEGRAM_BOT_TOKEN_STORAGE = "n46mesg-telegram-bot-token";
const TELEGRAM_CHAT_ID_STORAGE = "n46mesg-telegram-chat-id";
const AUTO_SYNC_TELEGRAM_STORAGE = "n46mesg-auto-sync-telegram";
const PROTECT_TELEGRAM_CONTENT_STORAGE = "n46mesg-protect-telegram-content";
const MAX_TRANSLATION_MESSAGES = 200;
const TRANSLATION_BATCH_SIZE = 8;
const LEGACY_DEFAULT_OPENAI_MODELS = new Set(["gpt-4.1-mini", "gpt-5-mini"]);
const LEGACY_DEFAULT_DEEPSEEK_MODELS = new Set(["deepseek-v4-flash"]);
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
    keyPlaceholder: "sk-...",
    actionLabel: "识别并翻译",
    supportsImageOcr: true
  },
  deepseek: {
    label: "DeepSeek",
    keyStorage: DEEPSEEK_KEY_STORAGE,
    modelStorage: DEEPSEEK_MODEL_STORAGE,
    defaultModel: DEFAULT_DEEPSEEK_MODEL,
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

function setTranslationStatus(text, tone = "") {
  els.translationStatus.textContent = text;
  els.translationStatus.className = `ai-status ${tone}`.trim();
}

function setImportStatus(text, tone = "") {
  els.messageImportStatus.textContent = text;
  els.messageImportStatus.className = `ai-status ${tone}`.trim();
}

function setTelegramStatus(text, tone = "") {
  els.telegramStatus.textContent = text;
  els.telegramStatus.className = `ai-status ${tone}`.trim();
}

function setTelegramRoutingStatus(text, tone = "") {
  els.telegramRoutingStatus.textContent = text;
  els.telegramRoutingStatus.className = `ai-status ${tone}`.trim();
}

function routingTargets(value, fallback = []) {
  const targets = Array.isArray(value) ? value.map(String).filter(Boolean) : [];
  return targets.length ? targets : fallback;
}

function reportRunLabel(value) {
  return {
    sent: "发送成功",
    sending: "正在发送",
    retrying: "等待重试",
    failed: "重试已停止",
    uncertain: "发送结果不确定"
  }[value] || value || "尚未发送";
}

function renderTelegramRouting(data, fillInputs = true) {
  const contentTargets = routingTargets(data.content_targets);
  const notificationTargets = routingTargets(data.notification_targets);
  const tokenTargets = routingTargets(
    data.token_expiry_warning_targets,
    notificationTargets
  );
  const reportTargets = routingTargets(data.report_targets, notificationTargets);
  const report = data.daily_report || {};
  const reportStatus = report.status || {};
  const lastRun = reportStatus.last_run || null;
  const totals = reportStatus.current_period_totals || {};
  if (fillInputs) {
    els.telegramContentTargets.value = contentTargets.join(", ");
    els.telegramNotificationTargets.value = notificationTargets.join(", ");
    els.telegramTokenWarningTargets.value = tokenTargets.join(", ");
    els.telegramReportTargets.value = reportTargets.join(", ");
    els.telegramDailyReportEnabled.checked = report.enabled !== false;
    els.telegramDailyReportTime.value = report.time || "12:00";
  }
  const lines = [
    `抓取内容 → ${contentTargets.join("、") || "未设置"}`,
    `后台通知 → ${notificationTargets.join("、") || "未设置"}`,
    `Token 提醒 → ${tokenTargets.join("、") || "未设置"}`,
    `每日报告 → ${reportTargets.join("、") || "未设置"}（${report.enabled === false ? "已关闭" : "每天 12:00"}）`,
    `统计窗口：前一日 12:00 至当日 12:00（北京时间）`,
    `下一次计划：${operationTime(reportStatus.next_report_at)}`,
    `当前周期：成功 ${totals.sent || 0}、文字 ${totals.text || 0}、图片 ${totals.photo || 0}、视频 ${totals.video || 0}、失败 ${totals.failed || 0}、重复 ${totals.duplicate || 0}`,
    lastRun
      ? `上次日报：${lastRun.period_key} · ${reportRunLabel(lastRun.status)} · 尝试 ${lastRun.attempts || 0} 次${lastRun.sent_at ? ` · ${lastRun.sent_at}` : ""}`
      : "上次日报：尚未发送"
  ];
  if (lastRun?.error) lines.push(`上次错误：${lastRun.error}`);
  if (!data.bot_configured) lines.push("提示：本机尚未保存 Bot Token，分流可先保存，但后台暂时不能发送。");
  const failed = lastRun && ["failed", "uncertain"].includes(lastRun.status);
  setTelegramRoutingStatus(lines.join("\n"), failed ? "error" : "ok");
  state.telegramServerChatIds = contentTargets;
  if (!localStorage.getItem(TELEGRAM_CHAT_ID_STORAGE)) {
    els.telegramChatId.value = contentTargets.join(", ");
  }
}

async function refreshTelegramRouting(fillInputs = true) {
  try {
    const data = await localApi("/api/telegram/routing");
    renderTelegramRouting(data, fillInputs);
  } catch (error) {
    setTelegramRoutingStatus(error.message || "无法读取 Telegram 分流设置。", "error");
  }
}

async function saveTelegramRouting() {
  const contentTargets = splitTelegramChatIds(els.telegramContentTargets.value);
  const notificationTargets = splitTelegramChatIds(els.telegramNotificationTargets.value);
  const tokenTargets = splitTelegramChatIds(els.telegramTokenWarningTargets.value);
  const reportTargets = splitTelegramChatIds(els.telegramReportTargets.value);
  if (!contentTargets.length || !notificationTargets.length || !tokenTargets.length || !reportTargets.length) {
    setTelegramRoutingStatus("四类 Telegram 目标都至少需要填写一个 Chat ID 或 @频道用户名。", "error");
    return;
  }
  setButtonBusy(els.saveTelegramRoutingBtn, true, "保存中...");
  try {
    const data = await localApi("/api/telegram/routing", {
      method: "POST",
      body: JSON.stringify({
        content_targets: contentTargets,
        notification_targets: notificationTargets,
        token_expiry_warning_targets: tokenTargets,
        report_targets: reportTargets,
        protect_content: els.protectTelegramContent.checked,
        report_enabled: els.telegramDailyReportEnabled.checked
      })
    });
    renderTelegramRouting(data, true);
    setTelegramRoutingStatus(`${els.telegramRoutingStatus.textContent}\n分流设置已保存并通知后台重新加载。`, "ok");
  } catch (error) {
    setTelegramRoutingStatus(error.message || "Telegram 分流设置保存失败。", "error");
  } finally {
    setButtonBusy(els.saveTelegramRoutingBtn, false, "保存中...");
  }
}

async function sendDueDailyReport() {
  setButtonBusy(els.sendDueDailyReportBtn, true, "检查中...");
  try {
    const status = await localApi("/api/reports/daily/send-due", {
      method: "POST",
      body: JSON.stringify({ check: true })
    });
    await refreshTelegramRouting(false);
    const lastRun = status.last_run;
    if (lastRun?.status === "sent") {
      setTelegramRoutingStatus(
        `${els.telegramRoutingStatus.textContent}\n已完成检查：最近一期日报已发送，不会重复发送。`,
        "ok"
      );
    }
  } catch (error) {
    setTelegramRoutingStatus(error.message || "检查补发日报失败。", "error");
  } finally {
    setButtonBusy(els.sendDueDailyReportBtn, false, "检查中...");
  }
}

let telegramTemplatePreviewTimer = null;
let telegramTemplatePreviewRevision = 0;

function setTelegramTemplateStatus(text, tone = "") {
  els.telegramTemplateStatus.textContent = text;
  els.telegramTemplateStatus.className = `ai-status ${tone}`.trim();
}

function telegramTemplateSettingsFromInputs() {
  return {
    enabled: els.telegramTemplateEnabled.checked,
    text_template: els.telegramTextTemplate.value,
    media_template: els.telegramMediaTemplate.value,
    show_original: els.telegramTemplateShowOriginal.checked,
    show_translation: els.telegramTemplateShowTranslation.checked,
    show_timestamp: els.telegramTemplateShowTimestamp.checked
  };
}

function fillTelegramTemplateInputs(settings) {
  els.telegramTemplateEnabled.checked = settings.enabled !== false;
  els.telegramTextTemplate.value = settings.text_template || "";
  els.telegramMediaTemplate.value = settings.media_template || "";
  els.telegramTemplateShowOriginal.checked = settings.show_original !== false;
  els.telegramTemplateShowTranslation.checked = settings.show_translation !== false;
  els.telegramTemplateShowTimestamp.checked = settings.show_timestamp !== false;
}

async function requestTelegramTemplatePreview() {
  const revision = ++telegramTemplatePreviewRevision;
  try {
    const data = await localApi("/api/telegram/template/preview", {
      method: "POST",
      body: JSON.stringify({
        settings: telegramTemplateSettingsFromInputs(),
        preview_type: els.telegramTemplatePreviewType.value
      })
    });
    if (revision !== telegramTemplatePreviewRevision) return;
    els.telegramTemplatePreview.textContent = data.rendered || "（模板没有生成内容）";
    setTelegramTemplateStatus(
      els.telegramTemplateEnabled.checked
        ? "预览有效；点击“保存模板”后，后台后续推送立即使用。"
        : "预览有效；自定义模板目前已关闭，实际推送会使用原有格式。",
      "ok"
    );
  } catch (error) {
    if (revision !== telegramTemplatePreviewRevision) return;
    els.telegramTemplatePreview.textContent = "模板暂时无法预览。";
    setTelegramTemplateStatus(error.message || "模板格式无效。", "error");
  }
}

function scheduleTelegramTemplatePreview() {
  window.clearTimeout(telegramTemplatePreviewTimer);
  telegramTemplatePreviewTimer = window.setTimeout(
    () => void requestTelegramTemplatePreview(),
    250
  );
}

async function refreshTelegramTemplate() {
  setButtonBusy(els.refreshTelegramTemplateBtn, true, "读取中...");
  try {
    const data = await localApi("/api/telegram/template");
    state.telegramTemplateDefaults = data.defaults || null;
    fillTelegramTemplateInputs(data);
    els.telegramTemplatePreview.textContent = data.preview || "（模板没有生成内容）";
    const target = data.test_target ? `；测试消息发送目标：${data.test_target}` : "；尚未配置个人测试目标";
    setTelegramTemplateStatus(`模板已读取${target}`, "ok");
  } catch (error) {
    setTelegramTemplateStatus(error.message || "无法读取 Telegram 推送模板。", "error");
  } finally {
    setButtonBusy(els.refreshTelegramTemplateBtn, false, "读取中...");
  }
}

async function saveTelegramTemplate() {
  setButtonBusy(els.saveTelegramTemplateBtn, true, "保存中...");
  try {
    const data = await localApi("/api/telegram/template", {
      method: "POST",
      body: JSON.stringify({ settings: telegramTemplateSettingsFromInputs() })
    });
    state.telegramTemplateDefaults = data.defaults || state.telegramTemplateDefaults;
    fillTelegramTemplateInputs(data);
    els.telegramTemplatePreview.textContent = data.preview || "（模板没有生成内容）";
    setTelegramTemplateStatus("模板已保存，后台后续推送立即使用。", "ok");
  } catch (error) {
    setTelegramTemplateStatus(error.message || "Telegram 推送模板保存失败。", "error");
  } finally {
    setButtonBusy(els.saveTelegramTemplateBtn, false, "保存中...");
  }
}

function restoreTelegramTemplateDefaults() {
  if (!state.telegramTemplateDefaults) {
    setTelegramTemplateStatus("默认模板还没有读取成功，请先点击“重新读取”。", "error");
    return;
  }
  fillTelegramTemplateInputs(state.telegramTemplateDefaults);
  setTelegramTemplateStatus("已恢复默认内容；点击“保存模板”后才会生效。", "ok");
  void requestTelegramTemplatePreview();
}

async function testTelegramTemplate() {
  const targetHint = "当前未保存的编辑内容也会用于这次测试。是否发送到个人通知目标？";
  if (!await appConfirm(targetHint)) return;
  setButtonBusy(els.testTelegramTemplateBtn, true, "发送中...");
  try {
    const data = await localApi("/api/telegram/template/test", {
      method: "POST",
      body: JSON.stringify({
        settings: telegramTemplateSettingsFromInputs(),
        preview_type: els.telegramTemplatePreviewType.value
      })
    });
    setTelegramTemplateStatus(`测试消息已发送到 ${data.target}。`, "ok");
  } catch (error) {
    setTelegramTemplateStatus(error.message || "模板测试消息发送失败。", "error");
  } finally {
    setButtonBusy(els.testTelegramTemplateBtn, false, "发送中...");
  }
}

async function saveTelegramConsoleBot() {
  const botToken = els.telegramConsoleBotToken.value.trim();
  if (!botToken) {
    els.telegramConsoleStatus.textContent = "请填写控制台专用 Bot Token。";
    els.telegramConsoleStatus.className = "ai-status error";
    return;
  }
  setButtonBusy(els.saveTelegramConsoleBotBtn, true, "验证并保存中...");
  try {
    const data = await localApi("/api/telegram/console/config", {
      method: "POST",
      body: JSON.stringify({ bot_token: botToken })
    });
    els.telegramConsoleBotToken.value = "";
    els.telegramConsoleStatus.textContent = `专用控制 Bot 已保存${data.bot_username ? `：@${data.bot_username}` : ""}，正在重新连接。`;
    els.telegramConsoleStatus.className = "ai-status ok";
    window.setTimeout(() => void refreshTelegramConsole(), 1500);
  } catch (error) {
    els.telegramConsoleStatus.textContent = error.message || "控制台专用 Bot 保存失败。";
    els.telegramConsoleStatus.className = "ai-status error";
  } finally {
    setButtonBusy(els.saveTelegramConsoleBotBtn, false, "验证并保存中...");
  }
}

async function clearTelegramConsoleBot() {
  if (!await appConfirm("确定改回当前推送 Bot？如果该 Bot 被其他程序轮询，按钮控制台会再次冲突。")) return;
  setButtonBusy(els.clearTelegramConsoleBotBtn, true, "切换中...");
  try {
    await localApi("/api/telegram/console/config", {
      method: "POST",
      body: JSON.stringify({ clear: true })
    });
    els.telegramConsoleBotToken.value = "";
    await refreshTelegramConsole();
  } catch (error) {
    els.telegramConsoleStatus.textContent = error.message || "无法改回推送 Bot。";
    els.telegramConsoleStatus.className = "ai-status error";
  } finally {
    setButtonBusy(els.clearTelegramConsoleBotBtn, false, "切换中...");
  }
}

async function refreshTelegramConsole() {
  setButtonBusy(els.refreshTelegramConsoleBtn, true, "读取中...");
  try {
    const data = await localApi("/api/telegram/console");
    const audit = data.audit || {};
    const last = audit.last || null;
    const lines = [
      `功能：${data.enabled === false ? "已关闭" : "已启用"}`,
      `控制线程：${data.running ? "运行中" : "未运行"}`,
      `Telegram 连接：${data.connected ? "正常" : "未连接"}`,
      `Bot：${data.bot_username ? `@${data.bot_username}` : "尚未读取"}`,
      `Token 来源：${data.dedicated_bot_configured ? "控制台专用 Bot" : "当前推送 Bot"}`,
      `管理员私聊：${(data.admin_chat_ids || []).join("、") || "未配置"}`,
      `最近轮询：${data.last_poll_at || "—"}`,
      `最近操作：${data.last_update_at || "—"}`,
      `已处理：${data.processed_updates || 0}；拒绝未授权：${data.unauthorized_updates || 0}`,
      `本地审计记录：${audit.count || 0}`
    ];
    if (last) {
      lines.push(`最后审计：${last.action || "—"} · ${last.status || "—"} · ${last.occurred_at || "—"}`);
    }
    if (data.last_error) lines.push(`最近错误：${data.last_error}`);
    if (data.bot_username && data.connected) {
      lines.push(`使用方法：在 Telegram 私聊 @${data.bot_username}，发送 /panel。`);
    }
    els.telegramConsoleStatus.textContent = lines.join("\n");
    els.telegramConsoleStatus.className = `ai-status ${data.connected ? "ok" : data.enabled && data.last_error ? "error" : ""}`.trim();
  } catch (error) {
    els.telegramConsoleStatus.textContent = error.message || "无法读取 Telegram Bot 控制台状态。";
    els.telegramConsoleStatus.className = "ai-status error";
  } finally {
    setButtonBusy(els.refreshTelegramConsoleBtn, false, "读取中...");
  }
}

function tokenMaintenanceStateLabel(value) {
  return {
    disabled: "已关闭",
    setup_required: "需要首次登录",
    queued: "已排队",
    logging_in: "等待完成登录并关闭登录窗口",
    refreshing: "后台刷新中",
    ready: "就绪",
    expired: "Token 已过期",
    needs_login: "需要重新登录",
    retrying: "刷新失败，稍后自动重试"
  }[value] || value || "尚未检查";
}

function accountSummary(item = {}, browser = "") {
  if (item.state === "logging_in") return "正在登录：完成后关闭登录窗口。";
  if (item.state === "needs_login" || item.state === "expired") return "登录已失效，请重新登录。";
  if (item.signed_in) return "已登录，会自动保持。";
  return browser ? "还没有登录。" : "登录需要 Microsoft Edge，请先安装。";
}

function renderTokenMaintenance(data, fillInputs = false) {
  const settings = data.settings || {};
  const services = data.services || {};
  if (fillInputs) {
    els.tokenMaintenanceEnabled.checked = Boolean(settings.enabled);
    els.tokenMaintenanceNotifySuccess.checked = settings.notify_success !== false;
    els.tokenMaintenanceNogizakaEnabled.checked = settings.services?.nogizaka?.enabled !== false;
    els.tokenMaintenanceHinatazakaEnabled.checked = settings.services?.hinatazaka?.enabled !== false;
    els.tokenMaintenanceMinutes.value = settings.refresh_before_minutes || 15;
  }
  const lines = [
    `自动维护线程：${data.running ? "运行中" : "未运行"}`,
    `总开关：${settings.enabled ? "已启用" : "已关闭"}；提前 ${settings.refresh_before_minutes || 15} 分钟刷新`,
    `登录浏览器：${data.browser || "未找到 Microsoft Edge 或 Google Chrome"}`
  ];
  [
    ["nogizaka", "乃木坂46"],
    ["hinatazaka", "日向坂46"]
  ].forEach(([serviceId, label]) => {
    const item = services[serviceId] || {};
    lines.push("");
    lines.push(`【${label}】${item.enabled ? "站点开启" : "站点关闭"}`);
    lines.push(`状态：${tokenMaintenanceStateLabel(item.state)}；程序内登录：${item.signed_in ? "已建立" : "未建立"}`);
    lines.push(`Token 到期：${operationTime(item.token_expires_at)}；下次刷新：${operationTime(item.next_refresh_at)}`);
    if (item.last_success_at) lines.push(`最近成功：${operationTime(item.last_success_at)}`);
    if (item.last_attempt_at) lines.push(`最近尝试：${operationTime(item.last_attempt_at)}`);
    if (item.next_retry_at) lines.push(`下次重试：${operationTime(item.next_retry_at)}`);
    if (item.last_error) lines.push(`最近错误：${item.last_error}`);
  });
  const history = Array.isArray(data.history) ? data.history.slice(0, 5) : [];
  if (history.length) {
    lines.push("", "最近维护记录：");
    history.forEach((item) => {
      const label = item.service_id === "nogizaka" ? "乃木坂" : "日向坂";
      lines.push(`${operationTime(item.occurred_at)} · ${label} · ${item.action} · ${item.status}${item.detail ? ` · ${item.detail}` : ""}`);
    });
  }
  els.tokenMaintenanceStatus.textContent = lines.join("\n");
  els.accountNogizaka.textContent = accountSummary(services.nogizaka, data.browser);
  els.accountHinatazaka.textContent = accountSummary(services.hinatazaka, data.browser);
  const hasError = Object.values(services).some((item) =>
    ["expired", "needs_login", "retrying"].includes(item?.state)
  );
  els.tokenMaintenanceStatus.className = `ai-status ${hasError ? "error" : settings.enabled ? "ok" : ""}`.trim();
}

async function refreshTokenMaintenance(fillInputs = false) {
  setButtonBusy(els.refreshTokenMaintenanceBtn, true, "读取中...");
  try {
    const data = await localApi("/api/token-maintenance/status");
    renderTokenMaintenance(data, fillInputs);
  } catch (error) {
    els.tokenMaintenanceStatus.textContent = error.message || "无法读取 Token 自动维护状态。";
    els.tokenMaintenanceStatus.className = "ai-status error";
  } finally {
    setButtonBusy(els.refreshTokenMaintenanceBtn, false, "读取中...");
  }
}

async function saveTokenMaintenance() {
  const minutes = Number(els.tokenMaintenanceMinutes.value);
  if (!Number.isInteger(minutes) || minutes < 5 || minutes > 60) {
    els.tokenMaintenanceStatus.textContent = "提前刷新时间必须是 5 到 60 分钟之间的整数。";
    els.tokenMaintenanceStatus.className = "ai-status error";
    return;
  }
  setButtonBusy(els.saveTokenMaintenanceBtn, true, "保存中...");
  try {
    const data = await localApi("/api/token-maintenance/config", {
      method: "POST",
      body: JSON.stringify({
        enabled: els.tokenMaintenanceEnabled.checked,
        refresh_before_minutes: minutes,
        notify_success: els.tokenMaintenanceNotifySuccess.checked,
        services: {
          nogizaka: { enabled: els.tokenMaintenanceNogizakaEnabled.checked },
          hinatazaka: { enabled: els.tokenMaintenanceHinatazakaEnabled.checked }
        }
      })
    });
    renderTokenMaintenance(data, true);
  } catch (error) {
    els.tokenMaintenanceStatus.textContent = error.message || "Token 自动维护设置保存失败。";
    els.tokenMaintenanceStatus.className = "ai-status error";
  } finally {
    setButtonBusy(els.saveTokenMaintenanceBtn, false, "保存中...");
  }
}

async function requestTokenMaintenance(serviceId, button, action = "refresh") {
  const label = serviceId === "nogizaka" ? "乃木坂46" : "日向坂46";
  setButtonBusy(button, true, "正在排队...");
  try {
    const data = await localApi(
      `/api/token-maintenance/${action}`,
      {
        method: "POST",
        body: JSON.stringify({ service_id: serviceId })
      }
    );
    renderTokenMaintenance(data, false);
    if (action === "login") {
      setImportStatus(`请在弹出的窗口中登录${label} Message，完成后关闭该窗口。`, "ok");
    }
    window.setTimeout(() => void refreshTokenMaintenance(false), 1500);
  } catch (error) {
    const message = error.message || `${label} Token 维护请求失败。`;
    els.tokenMaintenanceStatus.textContent = message;
    toast(message, "error");
    els.tokenMaintenanceStatus.className = "ai-status error";
    if (action === "login") setImportStatus(message, "error");
  } finally {
    setButtonBusy(button, false, "正在排队...");
  }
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
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `本地服务请求失败：${response.status}`);
  }
  return data;
}

function watchStateLabel(value) {
  return {
    ok: "运行正常",
    disabled: "已禁用",
    waiting_token: "等待 Token",
    token_expired: "Token 已过期",
    renewing: "正在自动续期",
    error: "发生错误"
  }[value] || value || "尚未检查";
}

function blogStateLabel(value) {
  return {
    baseline: "历史基线（不会发送）",
    pending: "等待处理",
    processing: "翻译/排版中",
    archived: "已生成本地留档",
    sent: "已发送",
    failed: "等待自动重试",
    uncertain: "Telegram 接收状态不明"
  }[value] || value || "未知";
}

function renderBlogEntries(entries = []) {
  els.blogRssEntries.replaceChildren();
  if (!entries.length) {
    els.blogRssEntries.append(operationEmpty("暂无 Blog 记录；首次检查会建立历史基线。"));
    return;
  }
  entries.slice(0, 10).forEach((entry) => {
    const card = operationElement("article", "operation-card");
    const head = operationElement("div", "operation-card-head");
    const titleWrap = operationElement("div");
    titleWrap.append(
      operationElement("h3", "operation-card-title", entry.title || "未命名 Blog"),
      operationElement(
        "div",
        "operation-meta",
        `${entry.member_name || "乃木坂46"} · ${blogStateLabel(entry.status)} · PNG ${entry.page_count || 0} 张`
      )
    );
    head.append(titleWrap);
    card.append(head);
    if (entry.published) {
      card.append(operationElement("p", "operation-copy", `发布时间：${entry.published}`));
    }
    if (entry.last_error) {
      card.append(operationElement("p", "operation-copy error", entry.last_error));
    }
    const actions = operationElement("div", "actions");
    if (entry.link) {
      const source = operationElement("a", "btn secondary", "打开原文");
      source.href = entry.link;
      source.target = "_blank";
      source.rel = "noopener";
      actions.append(source);
    }
    if (["failed", "uncertain"].includes(entry.status)) {
      const retry = operationElement(
        "button",
        entry.status === "uncertain" ? "btn danger" : "btn secondary",
        entry.status === "uncertain" ? "确认后强制重试" : "立即重试"
      );
      retry.type = "button";
      retry.addEventListener("click", async () => {
        const force = entry.status === "uncertain";
        if (force && !await appConfirm("Telegram 可能已经收到这篇 Blog。确认频道中没有后再强制重试，否则可能重复发送。仍要继续吗？")) return;
        setButtonBusy(retry, true, "排队中...");
        try {
          await localApi("/api/blog/retry", {
            method: "POST",
            body: JSON.stringify({ entry_id: entry.entry_id, force_uncertain: force })
          });
          await refreshBlogRss(false);
        } catch (error) {
          els.blogRssStatus.textContent = error.message || "Blog 重试排队失败。";
          els.blogRssStatus.className = "ai-status error";
        } finally {
          setButtonBusy(retry, false, "排队中...");
        }
      });
      actions.append(retry);
    }
    if (actions.childElementCount) card.append(actions);
    els.blogRssEntries.append(card);
  });
}

function renderBlogRssStatus(data, fillInputs = false) {
  const settings = data.settings || {};
  const store = data.store || {};
  if (fillInputs) {
    els.blogRssEnabled.checked = settings.enabled === true;
    els.blogRssAutoSend.checked = settings.auto_send !== false;
    els.blogRssRenderPng.checked = settings.render_png !== false;
    els.blogRssUrls.value = Array.isArray(settings.rss_urls)
      ? settings.rss_urls.join("\n")
      : "https://rsshub.yuk15n0w.asia/nogizaka46/blog";
    els.blogRssInterval.value = String(settings.poll_interval_seconds || 300);
    els.blogRssTheme.value = settings.theme || "official";
  }
  const lines = [
    `线程：${data.running ? "运行中" : "未运行"}${data.cycle_running ? "（正在抓取/翻译/排版）" : ""}`,
    `自动监控：${settings.enabled ? "已启用" : "已关闭"}；检查间隔：${settings.poll_interval_seconds || "-"} 秒`,
    `流程：RSS → ${settings.translation?.enabled ? `${settings.translation.provider} 翻译` : "不翻译"} → ${settings.render_png ? `${settings.theme || "official"} 分页 PNG` : "不生成 PNG"} → ${settings.auto_send ? "Telegram 内容目标" : "只留档"}`,
    `翻译 Key：${settings.translation?.api_key_configured ? "已配置" : "未配置"}；首次基线：${store.baseline || 0} 篇`,
    `记录：总计 ${store.total || 0} · 已发送 ${store.sent || 0} · 已留档 ${store.archived || 0} · 待处理 ${store.active || 0}`,
    `上次完成：${data.last_cycle_finished || "尚未运行"}；下次检查：${data.next_cycle || "—"}`
  ];
  if (data.last_error) lines.push(`错误：${data.last_error}`);
  if (settings.error) lines.push(`配置错误：${settings.error}`);
  els.blogRssStatus.textContent = lines.join("\n");
  els.blogRssStatus.className = `ai-status ${data.last_error || settings.error ? "error" : data.running ? "ok" : ""}`.trim();
  els.startBlogRssBtn.disabled = Boolean(data.running);
  els.stopBlogRssBtn.disabled = !data.running;
  renderBlogEntries(Array.isArray(data.entries) ? data.entries : []);
}

async function refreshBlogRss(fillInputs = false) {
  try {
    renderBlogRssStatus(await localApi("/api/blog/status"), fillInputs);
  } catch (error) {
    els.blogRssStatus.textContent = error.message || "无法读取 Blog RSS 状态。";
    els.blogRssStatus.className = "ai-status error";
  }
}

async function saveBlogRss() {
  setButtonBusy(els.saveBlogRssBtn, true, "保存中...");
  try {
    const data = await localApi("/api/blog/config", {
      method: "POST",
      body: JSON.stringify({
        enabled: els.blogRssEnabled.checked,
        rss_urls: els.blogRssUrls.value,
        poll_interval_seconds: Number(els.blogRssInterval.value || 300),
        auto_send: els.blogRssAutoSend.checked,
        render_png: els.blogRssRenderPng.checked,
        theme: els.blogRssTheme.value,
        page_width: 1080,
        page_height: 1440
      })
    });
    renderBlogRssStatus(data, true);
  } catch (error) {
    els.blogRssStatus.textContent = error.message || "Blog RSS 设置保存失败。";
    els.blogRssStatus.className = "ai-status error";
  } finally {
    setButtonBusy(els.saveBlogRssBtn, false, "保存中...");
  }
}

async function blogAction(path, button, busyText) {
  setButtonBusy(button, true, busyText);
  try {
    const data = await localApi(path, { method: "POST", body: "{}" });
    renderBlogRssStatus(data, false);
    window.setTimeout(() => void refreshBlogRss(false), 1200);
  } catch (error) {
    els.blogRssStatus.textContent = error.message || "Blog RSS 操作失败。";
    els.blogRssStatus.className = "ai-status error";
  } finally {
    setButtonBusy(button, false, busyText);
  }
}

function renderWatchStatus(data) {
  const settings = data.settings || {};
  const savedTokens = new Set(data.saved_token_services || []);
  const failureQueue = data.failure_queue || {};
  const subscriptionModeLabel = settings.subscription_mode === "all_paid_active"
    ? "全部付费且有效的订阅（自动发现）"
    : settings.subscription_mode === "all_active"
      ? "全部有效订阅（自动发现）"
      : "尚未配置";
  const lines = [
    `后台线程：${data.running ? "运行中" : "未运行"}${data.cycle_running ? "（正在检查）" : ""}`,
    `订阅范围：${subscriptionModeLabel}`,
    `轮询间隔：${settings.poll_interval_seconds || "-"} 秒；首次回看：${settings.initial_lookback_hours ?? "-"} 小时`,
    `后台翻译：${settings.translation?.enabled ? `${settings.translation.provider} / ${settings.translation.model}` : "关闭"}`,
    `翻译 Key：${settings.translation?.api_key_configured ? "已配置" : "未配置"}`,
    `累计发送：${data.messages_sent || 0} 条；上次完成：${data.last_cycle_finished || "尚未运行"}`,
    `失败队列：活动 ${failureQueue.active || 0} 条（等待 ${failureQueue.pending || 0}、重试中 ${failureQueue.retrying || 0}、需处理 ${failureQueue.failed || 0}、状态不明 ${failureQueue.uncertain || 0}）`
  ];
  ["nogizaka", "hinatazaka"].forEach((serviceId) => {
    const service = data.services?.[serviceId] || {};
    const label = MESSAGE_SERVICES[serviceId]?.label || serviceId;
    const details = [
      watchStateLabel(service.state),
      `Token ${savedTokens.has(serviceId) ? "已加密保存" : "未保存"}`
    ];
    if (service.token_expires_at) details.push(`到期 ${service.token_expires_at}`);
    if (service.groups_discovered !== undefined) details.push(`发现 ${service.groups_discovered} 个成员`);
    if (service.subscriptions_found !== undefined) {
      details.push(`${settings.subscription_mode === "all_active" ? "有效订阅" : "有效付费订阅"} ${service.subscriptions_found} 个`);
    }
    if (service.groups_checked !== undefined) details.push(`检查 ${service.groups_checked} 个成员`);
    if (service.last_messages_sent !== undefined) details.push(`本轮发送 ${service.last_messages_sent} 条`);
    lines.push(`${label}：${details.join("；")}`);
    if (service.last_error) lines.push(`  错误：${service.last_error}`);
  });
  if (data.settings_error) lines.push(`配置错误：${data.settings_error}`);
  if (data.failure_queue_error) lines.push(`失败队列错误：${data.failure_queue_error}`);
  els.watchStatus.textContent = lines.join("\n");
  els.watchStatus.className = `ai-status ${data.settings_error ? "error" : data.running ? "ok" : ""}`.trim();
  els.startWatchBtn.disabled = Boolean(data.running);
  els.stopWatchBtn.disabled = !data.running;
}

async function refreshWatchStatus() {
  try {
    renderWatchStatus(await localApi("/api/watch/status"));
  } catch (error) {
    els.watchStatus.textContent = error.message || "无法读取后台监控状态。";
    els.watchStatus.className = "ai-status error";
  }
}

function operationElement(tagName, className = "", text = "") {
  const element = document.createElement(tagName);
  if (className) element.className = className;
  if (text !== "") element.textContent = String(text);
  return element;
}

function operationTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { hour12: false });
}

function appendOperationMeta(container, entries) {
  const meta = operationElement("div", "operation-meta");
  entries.filter(Boolean).forEach((entry) => {
    meta.append(operationElement("span", "", entry));
  });
  container.append(meta);
}

function operationEmpty(text) {
  return operationElement("div", "empty", text);
}

function failureStatusDetails(status) {
  return {
    pending: ["等待自动重试", "warn"],
    retrying: ["正在重试", "warn"],
    failed: ["需要处理", "error"],
    uncertain: ["状态不明", "warn"],
    resolved: ["已解决", "ok"],
    dismissed: ["已忽略", ""]
  }[status] || [status || "未知状态", ""];
}

function failureStageLabel(stage) {
  return {
    archive: "本地归档",
    media: "媒体下载",
    translation: "自动翻译",
    telegram: "Telegram 发送"
  }[stage] || stage || "未知阶段";
}

function renderFailureQueue(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  const counts = data?.counts || {};
  els.failureQueue.replaceChildren();
  els.failureQueueCount.textContent = `活动 ${counts.active || 0} / 共 ${items.length}`;
  if (!items.length) {
    els.failureQueue.append(operationEmpty("暂无失败记录。"));
    return;
  }

  items.forEach((item) => {
    const status = String(item.status || "");
    const [statusLabel, badgeTone] = failureStatusDetails(status);
    const card = operationElement("article", "operation-card");
    const head = operationElement("div", "operation-card-head");
    const serviceLabel = MESSAGE_SERVICES[item.service_id]?.label || item.service_id || "未知站点";
    const memberLabel = item.member_name || `成员 ${item.group_id ?? "—"}`;
    head.append(
      operationElement(
        "h4",
        "operation-card-title",
        `${serviceLabel} · ${memberLabel} · 消息 #${item.message_id ?? "—"}`
      ),
      operationElement("span", `operation-badge ${badgeTone}`.trim(), statusLabel)
    );
    card.append(head);
    appendOperationMeta(card, [
      `阶段：${failureStageLabel(String(item.stage || ""))}`,
      `尝试次数：${item.attempts ?? 0}`,
      item.next_retry_at ? `下次重试：${operationTime(item.next_retry_at)}` : "下次重试：—",
      item.last_failed_at ? `最近失败：${operationTime(item.last_failed_at)}` : ""
    ]);
    if (item.error) {
      card.append(operationElement("p", "operation-copy error", `错误：${item.error}`));
    }
    if (item.message_preview) {
      card.append(operationElement("p", "operation-copy", `消息预览：${item.message_preview}`));
    }

    if (["pending", "failed", "uncertain"].includes(status)) {
      const actions = operationElement("div", "actions");
      const retryButton = operationElement(
        "button",
        status === "uncertain" ? "btn danger" : "btn secondary",
        status === "uncertain" ? "强制重试（可能重复）" : "立即重试"
      );
      retryButton.type = "button";
      retryButton.addEventListener("click", () => void retryFailureRecord(item, retryButton));
      const dismissButton = operationElement("button", "btn secondary", "忽略");
      dismissButton.type = "button";
      dismissButton.addEventListener("click", () => void dismissFailureRecord(item, dismissButton));
      actions.append(retryButton, dismissButton);
      card.append(actions);
    }
    els.failureQueue.append(card);
  });
}

function deliveryRecordStatus(item) {
  if (item?.uncertain === true) return "uncertain";
  const status = String(item?.status || item?.delivery_status || "delivered").toLowerCase();
  return status === "sent" ? "delivered" : status;
}

function deliveryIdentity(item) {
  return {
    service_id: String(item.service_id || ""),
    group_id: Number(item.group_id || 0),
    message_id: Number(item.message_id || 0),
    chat_id: String(item.chat_id || "")
  };
}

function renderDeliveryLedger(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  const uncertainCount = items.filter((item) => deliveryRecordStatus(item) === "uncertain").length;
  els.deliveryLedger.replaceChildren();
  els.deliveryLedgerCount.textContent = uncertainCount
    ? `共 ${items.length} / 状态不明 ${uncertainCount}`
    : `共 ${items.length}`;
  if (!items.length) {
    els.deliveryLedger.append(operationEmpty("暂无 Telegram 投递记录。"));
    return;
  }

  items.forEach((item) => {
    const status = deliveryRecordStatus(item);
    const isUncertain = status === "uncertain";
    const card = operationElement("article", "operation-card");
    const head = operationElement("div", "operation-card-head");
    const serviceLabel = item.service_name || MESSAGE_SERVICES[item.service_id]?.label || item.service_id || "未知站点";
    const memberLabel = item.member_name || `成员 ${item.group_id ?? "—"}`;
    head.append(
      operationElement(
        "h4",
        "operation-card-title",
        `${serviceLabel} · ${memberLabel} · 消息 #${item.message_id ?? "—"}`
      ),
      operationElement(
        "span",
        `operation-badge ${isUncertain ? "warn" : status === "delivered" ? "ok" : ""}`.trim(),
        isUncertain ? "状态不明" : status === "delivered" ? "已确认发送" : status || "未知状态"
      )
    );
    card.append(head);
    appendOperationMeta(card, [
      `目标：${item.chat_id || "—"}`,
      item.delivered_at ? `发送时间：${operationTime(item.delivered_at)}` : "",
      !item.delivered_at && item.updated_at ? `更新时间：${operationTime(item.updated_at)}` : ""
    ]);
    if (item.error) {
      card.append(operationElement("p", "operation-copy error", `说明：${item.error}`));
    }

    if (status === "delivered") {
      const actions = operationElement("div", "actions");
      const forgetButton = operationElement("button", "btn secondary", "允许重新发送");
      forgetButton.type = "button";
      forgetButton.addEventListener("click", () => void forgetDeliveryRecord(item, forgetButton, false));
      actions.append(forgetButton);
      card.append(actions);
    } else if (isUncertain) {
      const actions = operationElement("div", "actions");
      const assumeButton = operationElement("button", "btn secondary", "视为已发送");
      assumeButton.type = "button";
      assumeButton.addEventListener("click", () => void assumeDeliveryRecord(item, assumeButton));
      const forceButton = operationElement("button", "btn danger", "强制允许重发");
      forceButton.type = "button";
      forceButton.addEventListener("click", () => void forgetDeliveryRecord(item, forceButton, true));
      actions.append(assumeButton, forceButton);
      card.append(actions);
    }
    els.deliveryLedger.append(card);
  });
}

function setOperationsStatus(text, tone = "") {
  els.operationsStatus.textContent = text;
  els.operationsStatus.className = `ai-status ${tone}`.trim();
}

let operationsRefreshPromise = null;

async function performOperationsRefresh(showBusy = false) {
  if (showBusy) setButtonBusy(els.refreshOperationsBtn, true, "刷新中...");
  try {
    const [failureResult, deliveryResult] = await Promise.allSettled([
      localApi("/api/watch/failures?limit=100"),
      localApi("/api/telegram/deliveries?limit=100")
    ]);
    const errors = [];
    if (failureResult.status === "fulfilled") {
      renderFailureQueue(failureResult.value);
    } else {
      els.failureQueue.replaceChildren(operationEmpty("失败队列读取失败。"));
      els.failureQueueCount.textContent = "读取失败";
      errors.push(failureResult.reason?.message || "失败队列读取失败");
    }
    if (deliveryResult.status === "fulfilled") {
      renderDeliveryLedger(deliveryResult.value);
    } else {
      els.deliveryLedger.replaceChildren(operationEmpty("Telegram 投递账本读取失败。"));
      els.deliveryLedgerCount.textContent = "读取失败";
      errors.push(deliveryResult.reason?.message || "Telegram 投递账本读取失败");
    }
    if (errors.length) {
      setOperationsStatus(errors.join("；"), "error");
      return;
    }
    const counts = failureResult.value?.counts || {};
    const deliveries = Array.isArray(deliveryResult.value?.items) ? deliveryResult.value.items : [];
    const uncertainDeliveries = deliveries.filter(
      (item) => deliveryRecordStatus(item) === "uncertain"
    ).length;
    setOperationsStatus(
      `失败队列活动 ${counts.active || 0} 条；Telegram 投递记录 ${deliveries.length} 条${uncertainDeliveries ? `，其中状态不明 ${uncertainDeliveries} 条` : ""}。每 15 秒自动刷新。`,
      (counts.failed || counts.uncertain || uncertainDeliveries) ? "error" : "ok"
    );
  } finally {
    if (showBusy) setButtonBusy(els.refreshOperationsBtn, false, "刷新中...");
  }
}

function refreshOperations(showBusy = false) {
  if (operationsRefreshPromise) return operationsRefreshPromise;
  operationsRefreshPromise = performOperationsRefresh(showBusy)
    .catch((error) => {
      setOperationsStatus(error.message || "记录刷新失败。", "error");
    })
    .finally(() => {
      operationsRefreshPromise = null;
    });
  return operationsRefreshPromise;
}

async function refreshOperationsAfterAction() {
  const previousRefresh = operationsRefreshPromise;
  if (previousRefresh) await previousRefresh;
  await refreshOperations();
}

async function runOperationsAction(path, payload, button, busyLabel, successLabel) {
  setButtonBusy(button, true, busyLabel);
  setOperationsStatus(busyLabel);
  try {
    await localApi(path, {
      method: "POST",
      body: JSON.stringify(payload)
    });
    setOperationsStatus(successLabel, "ok");
    await refreshOperationsAfterAction();
  } catch (error) {
    setOperationsStatus(error.message || "记录操作失败。", "error");
  } finally {
    setButtonBusy(button, false, busyLabel);
  }
}

async function retryFailureRecord(item, button) {
  const uncertain = String(item.status || "") === "uncertain";
  if (uncertain && !await appConfirm(
    "这条消息的 Telegram 发送结果不明，目标可能已经收到。仍要强制重试吗？这可能产生重复消息。"
  )) return;
  await runOperationsAction(
    "/api/watch/failures/retry",
    uncertain ? { id: item.id, force: true } : { id: item.id },
    button,
    "提交重试中...",
    uncertain ? "已提交强制重试，请留意是否出现重复消息。" : "已提交立即重试。"
  );
}

async function dismissFailureRecord(item, button) {
  const uncertain = String(item.status || "") === "uncertain";
  const prompt = uncertain
    ? "这条消息的发送结果不明。忽略后，系统会把原目标视为已发送并继续阻止重复投递。确定忽略吗？"
    : "忽略后，此消息会被标记为已处理且不再自动重试。确定忽略吗？";
  if (!await appConfirm(prompt)) return;
  await runOperationsAction(
    "/api/watch/failures/dismiss",
    { id: item.id },
    button,
    "忽略中...",
    "已忽略这条失败记录。"
  );
}

async function forgetDeliveryRecord(item, button, uncertain = false) {
  const confirmed = uncertain
    ? await appConfirm(
      "发送结果不明，Telegram 可能已经收到。强制允许重发会解除去重保护，之后重试可能产生重复消息。确定继续吗？"
    )
    : await appConfirm("移除这条去重记录后，同一消息可再次发送到这个目标。确定继续吗？");
  if (!confirmed) return;
  await runOperationsAction(
    "/api/telegram/deliveries/forget",
    uncertain ? { ...deliveryIdentity(item), force: true } : deliveryIdentity(item),
    button,
    "处理中...",
    "已允许这条消息重新发送。"
  );
}

async function assumeDeliveryRecord(item, button) {
  if (!await appConfirm(
    "确定 Telegram 已收到这条消息吗？确认后系统会把它记为已发送，并继续阻止重复投递。"
  )) return;
  await runOperationsAction(
    "/api/telegram/deliveries/assume",
    deliveryIdentity(item),
    button,
    "确认中...",
    "已将这条记录视为发送成功。"
  );
}

async function watchAction(path, button, busyLabel) {
  setButtonBusy(button, true, busyLabel);
  try {
    const data = await localApi(path, {
      method: "POST",
      body: JSON.stringify({})
    });
    renderWatchStatus(data);
    window.setTimeout(refreshWatchStatus, 800);
  } catch (error) {
    els.watchStatus.textContent = error.message || "后台监控操作失败。";
    els.watchStatus.className = "ai-status error";
  } finally {
    setButtonBusy(button, false, busyLabel);
  }
}

async function saveCurrentTranslationForWatch() {
  const selected = getImportTranslationProviderId();
  const providerId = selected === "none" ? getActiveProviderId() : selected;
  const provider = AI_PROVIDERS[providerId];
  const visibleKey = els.apiProvider.value === providerId ? els.openaiKey.value.trim() : "";
  const apiKey = visibleKey || localStorage.getItem(provider.keyStorage) || "";
  const model = localStorage.getItem(provider.modelStorage) || provider.defaultModel;
  if (!apiKey) {
    setTranslationStatus(`请先填写 ${provider.label} API Key 并保存。`, "error");
    return;
  }
  setButtonBusy(els.saveWatchTranslationBtn, true, "保存中...");
  try {
    const data = await localApi("/api/watch/translation", {
      method: "POST",
      body: JSON.stringify({ provider: providerId, api_key: apiKey, model })
    });
    renderWatchStatus(data);
    setTranslationStatus("之后收到的新消息会自动翻译。", "ok");
  } catch (error) {
    setTranslationStatus(error.message || "后台翻译设置保存失败。", "error");
  } finally {
    setButtonBusy(els.saveWatchTranslationBtn, false, "保存中...");
  }
}

async function enableAutoSubscribedWatch() {
  const selected = getImportTranslationProviderId();
  const providerId = selected === "none" ? getActiveProviderId() : selected;
  const provider = AI_PROVIDERS[providerId];
  const visibleKey = els.apiProvider.value === providerId ? els.openaiKey.value.trim() : "";
  const apiKey = visibleKey || localStorage.getItem(provider.keyStorage) || "";
  const model = localStorage.getItem(provider.modelStorage) || provider.defaultModel;
  if (!apiKey) {
    setTelegramStatus(`请先到“设置 → 翻译”保存 ${provider.label} API Key。`, "error");
    return;
  }
  let telegram;
  try {
    telegram = telegramCredentials();
  } catch (error) {
    setTelegramStatus(error.message || "请先配置 Telegram。", "error");
    return;
  }
  setButtonBusy(els.enableAutoSubscribedBtn, true, "启用中...");
  try {
    const data = await localApi("/api/watch/enable-auto-subscribed", {
      method: "POST",
      body: JSON.stringify({
        provider: providerId,
        api_key: apiKey,
        model,
        bot_token: telegram.botToken,
        chat_ids: telegram.chatIds,
        protect_content: els.protectTelegramContent.checked
      })
    });
    saveTelegramSettings();
    renderWatchStatus(data);
    setTelegramStatus("已启用：全部付费订阅的新消息会保存、翻译，并发送到这里填写的 Telegram 目标。", "ok");
    window.setTimeout(refreshWatchStatus, 800);
  } catch (error) {
    setTelegramStatus(error.message || "全部订阅自动同步启用失败。", "error");
  } finally {
    setButtonBusy(els.enableAutoSubscribedBtn, false, "启用中...");
  }
}

function splitTelegramChatIds(value) {
  return [...new Set(
    String(value || "")
      .split(/[\s,;，；]+/)
      .map((item) => item.trim())
      .filter(Boolean)
  )];
}

function telegramCredentials() {
  const botToken = els.telegramBotToken.value.trim();
  const enteredChatIds = splitTelegramChatIds(els.telegramChatId.value);
  const chatIds = enteredChatIds.length ? enteredChatIds : state.telegramServerChatIds;
  if (!botToken && !state.telegramServerConfigured) {
    els.telegramBotToken.focus();
    throw new Error("请填写 Telegram Bot Token，或在本地配置文件中设置。");
  }
  if (!chatIds.length) {
    els.telegramChatId.focus();
    throw new Error("请至少填写一个 Telegram Chat ID 或 @频道用户名。");
  }
  return { botToken, chatIds };
}

function saveTelegramSettings() {
  localStorage.setItem(
    AUTO_SYNC_TELEGRAM_STORAGE,
    els.autoSyncTelegram.checked ? "true" : "false"
  );
  localStorage.setItem(
    PROTECT_TELEGRAM_CONTENT_STORAGE,
    els.protectTelegramContent.checked ? "true" : "false"
  );
  if (els.rememberTelegramConfig.checked) {
    const botToken = els.telegramBotToken.value.trim();
    if (botToken) {
      localStorage.setItem(TELEGRAM_BOT_TOKEN_STORAGE, botToken);
    } else {
      localStorage.removeItem(TELEGRAM_BOT_TOKEN_STORAGE);
    }
    localStorage.setItem(TELEGRAM_CHAT_ID_STORAGE, els.telegramChatId.value.trim());
  } else {
    localStorage.removeItem(TELEGRAM_BOT_TOKEN_STORAGE);
    localStorage.removeItem(TELEGRAM_CHAT_ID_STORAGE);
  }
}

function forgetTelegramSettings() {
  localStorage.removeItem(TELEGRAM_BOT_TOKEN_STORAGE);
  localStorage.removeItem(TELEGRAM_CHAT_ID_STORAGE);
  localStorage.removeItem(AUTO_SYNC_TELEGRAM_STORAGE);
  localStorage.removeItem(PROTECT_TELEGRAM_CONTENT_STORAGE);
  els.telegramBotToken.value = "";
  els.telegramChatId.value = "";
  els.rememberTelegramConfig.checked = false;
  els.autoSyncTelegram.checked = false;
  els.protectTelegramContent.checked = true;
  if (state.telegramServerConfigured) {
    els.telegramChatId.value = state.telegramServerChatIds.join(", ");
    setTelegramStatus("已删除保存的配置，仍会使用 config.local.json。", "ok");
  } else {
    setTelegramStatus("已删除本机保存的 Telegram 配置。", "ok");
  }
}

async function testTelegramConnection() {
  setButtonBusy(els.testTelegramBtn, true, "测试中...");
  try {
    const { botToken, chatIds } = telegramCredentials();
    const data = await localApi("/api/telegram/test", {
      method: "POST",
      body: JSON.stringify({ bot_token: botToken, chat_ids: chatIds })
    });
    saveTelegramSettings();
    const username = data.bot_username ? `@${data.bot_username}` : data.bot_name;
    const targetNames = (data.targets || []).map((target) => target.chat_name || target.chat_id);
    setTelegramStatus(
      `连接成功：${username || "Telegram Bot"} → ${targetNames.join("、") || chatIds.join("、")}（${data.target_count || chatIds.length} 个目标）。`,
      "ok"
    );
  } catch (error) {
    setTelegramStatus(error.message || "Telegram 连接测试失败。", "error");
  } finally {
    setButtonBusy(els.testTelegramBtn, false, "测试中...");
  }
}

async function loadTelegramChats() {
  setButtonBusy(els.loadTelegramChatsBtn, true, "读取中...");
  try {
    const botToken = els.telegramBotToken.value.trim();
    if (!botToken && !state.telegramServerConfigured) {
      els.telegramBotToken.focus();
      throw new Error("请先填写 Telegram Bot Token，或配置 config.local.json。");
    }
    const data = await localApi("/api/telegram/chats", {
      method: "POST",
      body: JSON.stringify({ bot_token: botToken })
    });
    const chats = Array.isArray(data.chats) ? data.chats : [];
    els.telegramChatOptions.replaceChildren();
    chats.forEach((chat) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = `${chat.name || chat.id}${chat.type ? ` · ${chat.type}` : ""}`;
      button.addEventListener("click", () => {
        const targets = new Set([...splitTelegramChatIds(els.telegramChatId.value), String(chat.id)]);
        els.telegramChatId.value = [...targets].join(", ");
        els.telegramChatId.dispatchEvent(new Event("change"));
      });
      els.telegramChatOptions.append(button);
    });
    if (!els.telegramChatId.value.trim() && chats.length === 1) {
      els.telegramChatId.value = String(chats[0].id);
    }
    setTelegramStatus(
      chats.length
        ? `读取到 ${chats.length} 个最近会话，点名字就会填进去。`
        : "没有读取到会话。请先在 Telegram 中给机器人发送 /start，再重试。",
      chats.length ? "ok" : ""
    );
  } catch (error) {
    setTelegramStatus(error.message || "无法读取 Telegram 最近会话。", "error");
  } finally {
    setButtonBusy(els.loadTelegramChatsBtn, false, "读取中...");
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

async function syncMessagesToTelegram(messages, automatic = false) {
  if (!messages.length) {
    throw new Error("请至少勾选一条消息。");
  }
  const groupId = Number(state.importedGroup?.id || els.messageGroup.value);
  if (!groupId) {
    throw new Error("无法确定消息所属成员，请先抓取消息。");
  }
  const { botToken, chatIds } = telegramCredentials();
  saveTelegramSettings();
  setButtonBusy(els.syncTelegramBtn, true, automatic ? "自动同步中..." : "同步中...");
  setTelegramStatus(
    automatic ? `正在自动同步 ${messages.length} 条消息...` : `正在同步 ${messages.length} 条消息...`
  );
  try {
    const data = await localApi("/api/telegram/sync", {
      method: "POST",
      body: JSON.stringify({
        bot_token: botToken,
        chat_ids: chatIds,
        group_id: groupId,
        protect_content: els.protectTelegramContent.checked,
        messages: messages.map(telegramMessagePayload)
      })
    });
    const failed = Number(data.failed_count || 0);
    const skipped = Number(data.skipped_count || 0);
    const firstFailure = data.failures?.[0]?.error;
    const targetCount = Number(data.target_count || chatIds.length);
    setTelegramStatus(
      `已检查 ${data.complete_count || 0} 条消息；向 ${targetCount} 个目标新增投递 ${data.delivery_count || 0} 次${skipped ? `，跳过重复 ${skipped} 次` : ""}${failed ? `，失败 ${failed} 次${firstFailure ? `：${firstFailure}` : ""}` : ""}。`,
      failed ? "error" : "ok"
    );
    const failedIds = new Set((data.failures || []).map((item) => String(item.id)));
    messages.forEach((message) => {
      if (!failedIds.has(String(message.id))) message.telegram_synced = true;
    });
    renderImportedMessages();
    return data;
  } finally {
    setButtonBusy(els.syncTelegramBtn, false, "同步中...");
    els.syncTelegramBtn.disabled = state.importedMessages.length === 0;
  }
}

async function syncSelectedTelegramMessages() {
  try {
    await syncMessagesToTelegram(selectedImportedMessages());
  } catch (error) {
    setTelegramStatus(error.message || "Telegram 同步失败。", "error");
  }
}

async function initializeTelegramSettings() {
  const savedToken = localStorage.getItem(TELEGRAM_BOT_TOKEN_STORAGE) || "";
  const savedChatId = localStorage.getItem(TELEGRAM_CHAT_ID_STORAGE) || "";
  els.telegramBotToken.value = savedToken;
  els.telegramChatId.value = savedChatId;
  els.rememberTelegramConfig.checked = Boolean(savedToken || savedChatId);
  els.autoSyncTelegram.checked =
    localStorage.getItem(AUTO_SYNC_TELEGRAM_STORAGE) === "true";
  els.protectTelegramContent.checked =
    localStorage.getItem(PROTECT_TELEGRAM_CONTENT_STORAGE) !== "false";
  if (savedToken && savedChatId) {
    setTelegramStatus("已从本机载入 Telegram 配置，可测试连接或直接同步。", "ok");
  }
  if (location.protocol === "file:") return;
  try {
    const config = await localApi("/api/telegram/config");
    state.telegramServerConfigured = Boolean(config.configured);
    state.telegramServerChatIds = Array.isArray(config.chat_ids)
      ? config.chat_ids.map(String)
      : splitTelegramChatIds(config.chat_id || "");
    if (!savedChatId && state.telegramServerChatIds.length) {
      els.telegramChatId.value = state.telegramServerChatIds.join(", ");
    }
    if (localStorage.getItem(PROTECT_TELEGRAM_CONTENT_STORAGE) === null) {
      els.protectTelegramContent.checked = config.protect_content !== false;
    }
    if (state.telegramServerConfigured && !savedToken) {
      setTelegramStatus(
        "已加载本机 config.local.json，可直接测试连接或同步。",
        "ok"
      );
    }
  } catch (error) {
    setTelegramStatus(error.message || "无法读取本机 Telegram 配置。", "error");
  }
}

function selectedMessageServiceId() {
  return MESSAGE_SERVICES[els.messageService.value]
    ? els.messageService.value
    : "nogizaka";
}

function messageTokenStorageKey(serviceId = selectedMessageServiceId()) {
  return `${MESSAGE_TOKEN_STORAGE}-${serviceId}`;
}

function getSavedMessageToken(serviceId = selectedMessageServiceId()) {
  const scoped = localStorage.getItem(messageTokenStorageKey(serviceId)) || "";
  if (scoped) return scoped;
  return serviceId === "nogizaka"
    ? localStorage.getItem(MESSAGE_TOKEN_STORAGE) || ""
    : "";
}

function updateMessageServiceUi({ loadToken = true, resetGroups = false } = {}) {
  const serviceId = selectedMessageServiceId();
  localStorage.setItem(MESSAGE_SERVICE_STORAGE, serviceId);
  if (loadToken) {
    const token = getSavedMessageToken(serviceId);
    els.messageToken.value = token;
    els.rememberMessageToken.checked = Boolean(token);
  }
  if (resetGroups) {
    populateMessageGroups([]);
    els.refreshGroupsBtn.disabled = true;
    state.importedMessages = [];
    state.importedMember = null;
    state.importedGroup = null;
    state.importedAvatarUrl = "";
    renderImportedMessages();
  }
  updateSavedMessageTokenControls();
}

/* Both accounts can stay signed in; this picks the one the tools work with. */
async function switchMessageService() {
  updateMessageServiceUi({ loadToken: true, resetGroups: true });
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
  updateMessageServiceUi({ loadToken: true, resetGroups: false });
}

function groupSubscriptionLabel(group) {
  const subscription = group.subscription;
  if (!subscription) return "未订阅";
  const type = subscription.type === "paid" ? "付费" : "免费";
  const state = subscription.state === "active" ? "有效" : subscription.state || "未知";
  return `${type}/${state}`;
}

function populateMessageGroups(groups) {
  els.messageGroup.replaceChildren();
  groups.forEach((group) => {
    const option = document.createElement("option");
    option.value = String(group.id);
    option.textContent = `${group.name} · ${groupSubscriptionLabel(group)} · ID ${group.id}`;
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

function updateSavedMessageTokenControls() {
  els.forgetMessageTokenBtn.disabled =
    !getSavedMessageToken();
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
          `${status.service_name}已登录，读取到 ${status.group_count || 0} 个可见分组。`,
          "ok"
        );
      }
    } catch {
      // The local service may be restarting; the normal status area already explains it.
    }
  }, 2000);
}

function forgetSavedMessageToken() {
  const serviceId = selectedMessageServiceId();
  const savedToken = getSavedMessageToken(serviceId);
  localStorage.removeItem(messageTokenStorageKey(serviceId));
  if (serviceId === "nogizaka") {
    localStorage.removeItem(MESSAGE_TOKEN_STORAGE);
  }
  els.rememberMessageToken.checked = false;
  if (els.messageToken.value.trim() === savedToken) {
    els.messageToken.value = "";
  }
  updateSavedMessageTokenControls();
  setImportStatus("已从本机删除保存的 Token。", "ok");
}

async function connectMessageAccount() {
  const token = els.messageToken.value
    .trim()
    .replace(/^Bearer\s+/i, "")
    .trim();
  if (!token) {
    els.messageToken.focus();
    setImportStatus("请粘贴最新 Bearer Token。", "error");
    return;
  }
  setButtonBusy(els.connectMessageBtn, true, "连接中...");
  const serviceId = selectedMessageServiceId();
  const service = MESSAGE_SERVICES[serviceId];
  setImportStatus(`正在验证${service.label}账号并读取成员列表...`);
  try {
    const data = await localApi("/api/connect", {
      method: "POST",
      body: JSON.stringify({ token, service_id: serviceId })
    });
    populateMessageGroups(data.groups || []);
    if (els.rememberMessageToken.checked) {
      localStorage.setItem(messageTokenStorageKey(serviceId), token);
      if (serviceId === "nogizaka") {
        localStorage.removeItem(MESSAGE_TOKEN_STORAGE);
      }
      els.messageToken.value = token;
    } else {
      localStorage.removeItem(messageTokenStorageKey(serviceId));
      els.messageToken.value = "";
    }
    updateSavedMessageTokenControls();
    setImportStatus(
      `连接成功，读取到 ${data.groups?.length || 0} 个可见分组。${
        els.rememberMessageToken.checked ? " Token 已保存在本机。" : ""
      }`,
      "ok"
    );
  } catch (error) {
    setImportStatus(error.message || "连接失败。", "error");
  } finally {
    setButtonBusy(els.connectMessageBtn, false, "连接中...");
  }
}

async function refreshMessageGroups() {
  setButtonBusy(els.refreshGroupsBtn, true, "刷新中...");
  try {
    const data = await localApi("/api/groups");
    populateMessageGroups(data.groups || []);
    setImportStatus(`成员列表已刷新，共 ${data.groups?.length || 0} 项。`, "ok");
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
  if (message.file_url) return "照片/媒体";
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
        ? `将使用 ${provider.label} 翻译。API Key 已在本机配置。`
        : `将使用 ${provider.label} 翻译。请到“设置 → 翻译”填写并保存 API Key。`,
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
  els.translateImportsBtn.disabled =
    !hasMessages || getImportTranslationProviderId() === "none";
  els.downloadImportMediaBtn.disabled =
    !state.importedMessages.some((message) => message.file_archived);
  els.selectAllImportsBtn.disabled = !hasMessages;
  els.replaceImportsBtn.disabled = !hasMessages;
  els.appendImportsBtn.disabled = !hasMessages;
  els.syncTelegramBtn.disabled = !hasMessages;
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
    text.textContent = message.text || (message.file_url || message.thumbnail_url ? "媒体消息" : "无文字内容");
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
    "把下面每条日文偶像消息分别翻译成自然简体中文。",
    "保留原文语气、称呼、表情符号和换行，不要合并不同消息，不要补充解释。",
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
      const translation = String(item?.translation_zh || "").trim();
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
  setImportStatus("正在抓取消息并保存媒体，视频较多时需要一些时间...");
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
      ? `，${data.media_failures.length} 个媒体失败，可稍后重试`
      : "";
    const truncatedText = data.truncated ? "，已达到最多抓取数量" : "";
    const fetchSummary =
      `抓取到 ${state.importedMessages.length} 条消息，下载 ${data.media_downloaded || 0} 个媒体文件${failureText}${truncatedText}。归档：${data.archive_directory}`;
    const providerId = getImportTranslationProviderId();
    if (els.autoTranslateImports.checked && providerId !== "none") {
      try {
        const translatedCount = await translateImportedMessages(
          state.importedMessages,
          providerId
        );
        setImportStatus(
          `${fetchSummary} 已使用 ${AI_PROVIDERS[providerId].label} 翻译 ${translatedCount} 条正文。`,
          data.media_failures?.length ? "error" : "ok"
        );
      } catch (translationError) {
        setImportStatus(
          `${fetchSummary} 自动翻译失败：${translationError.message || "未知错误"}`,
          "error"
        );
      }
    } else {
      setImportStatus(
        fetchSummary,
        data.media_failures?.length ? "error" : "ok"
      );
    }
    if (els.autoSyncTelegram.checked && state.importedMessages.length) {
      try {
        await syncMessagesToTelegram(state.importedMessages, true);
      } catch (telegramError) {
        setTelegramStatus(
          telegramError.message || "抓取完成，但 Telegram 自动同步失败。",
          "error"
        );
      }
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
      "勾选的消息没有已归档原始媒体，请勾选“保存原始媒体到本地归档”后重新抓取。",
      "error"
    );
    return;
  }
  const groupId = Number(state.importedGroup?.id || els.messageGroup.value);
  if (!groupId) {
    setImportStatus("无法确定媒体所属成员分组。", "error");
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
      throw new Error(data.error || `媒体打包失败：${response.status}`);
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
    setImportStatus(error.message || "媒体下载失败。", "error");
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
    id: crypto.randomUUID(),
    type,
    time: formatMessageTime(message.published_at),
    text: previewText,
    mediaUrl,
    mediaName: `${message.id}-${apiType || type}`,
    noAudio: true,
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
  updateMessageServiceUi({ loadToken: true, resetGroups: false });
  const savedMessageToken = getSavedMessageToken();
  if (savedMessageToken) {
    els.messageToken.value = savedMessageToken;
    els.rememberMessageToken.checked = true;
  }
  updateSavedMessageTokenControls();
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
      setImportStatus(
        savedMessageToken
          ? "已载入记住的 Token，请到“设置 → 账号”连接。"
          : "还没有登录，请到“设置 → 账号”登录 Message 账号。",
        "ok"
      );
    }
  } catch (error) {
    setImportStatus(error.message || "无法连接本地服务。", "error");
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

function updateProviderFields(showStatus = true) {
  const providerId = getActiveProviderId();
  const provider = getActiveProvider();
  localStorage.setItem(AI_PROVIDER_STORAGE, providerId);
  els.apiKeyLabel.textContent = `${provider.label} API Key（本机保存）`;
  els.openaiKey.value = localStorage.getItem(provider.keyStorage) || "";
  els.openaiKey.placeholder = provider.keyPlaceholder;
  els.ocrModel.value = getSavedModel(providerId);
  els.runOcrBtn.textContent = provider.actionLabel;
  if (!showStatus) return;
  if (provider.supportsImageOcr) {
    setOcrStatus(`${provider.label} 会识别图片里的时间和正文，并翻译成中文。`);
  } else {
    setOcrStatus(`${provider.label} 官方 API 当前按文本接口接入：请先在“原文”里粘贴文字，再翻译。`);
  }
}

function saveOpenAiKey() {
  const key = els.openaiKey.value.trim();
  const provider = getActiveProvider();
  if (!key) {
    setTranslationStatus("请输入 API Key 后再保存。", "error");
    return;
  }
  localStorage.setItem(provider.keyStorage, key);
  localStorage.setItem(provider.modelStorage, els.ocrModel.value.trim() || provider.defaultModel);
  setTranslationStatus(`已保存 ${provider.label} 设置到本机。`, "ok");
}

function forgetOpenAiKey() {
  const provider = getActiveProvider();
  localStorage.removeItem(provider.keyStorage);
  localStorage.removeItem(provider.modelStorage);
  els.openaiKey.value = "";
  els.ocrModel.value = provider.defaultModel;
  setTranslationStatus(`已从本机删除 ${provider.label} 设置。`, "ok");
}

function loadLocalOpenAiSettings() {
  const savedProvider = localStorage.getItem(AI_PROVIDER_STORAGE);
  els.apiProvider.value = AI_PROVIDERS[savedProvider] ? savedProvider : "openai";
  updateProviderFields(false);
  const provider = getActiveProvider();
  if (els.openaiKey.value) {
    setTranslationStatus(`已从本机读取 ${provider.label} API Key。`, "ok");
  } else {
    setTranslationStatus("填好 API Key 后，消息和截图就能翻译成中文。Key 只保存在这台电脑。");
  }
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
  const key = els.openaiKey.value.trim();
  const model = els.ocrModel.value.trim() || provider.defaultModel;
  const originalText = els.ocrOriginal.value.trim();
  if (!key) {
    setOcrStatus(`请输入 ${provider.label} API Key。`, "error");
    els.openaiKey.focus();
    return;
  }
  if (provider.supportsImageOcr && !state.ocrImageDataUrl) {
    setOcrStatus("请先选择一张截图或图片。", "error");
    els.ocrImage.focus();
    return;
  }

  localStorage.setItem(provider.keyStorage, key);
  localStorage.setItem(provider.modelStorage, model);
  els.runOcrBtn.disabled = true;
  setOcrStatus(provider.supportsImageOcr ? "正在识别并翻译..." : "正在用 DeepSeek 翻译原文...");

  const prompt = [
    "你是日文消息截图 OCR 和翻译助手。",
    "请识别图片中成员发给粉丝的消息时间和正文内容，并把正文翻译成自然简体中文。",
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
    els.ocrTranslation.value = String(parsed.translation_zh || "").trim();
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
      id: crypto.randomUUID(),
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
      id: crypto.randomUUID(),
      type: "text",
      time: "5/26 20:17",
      text: "改行もそのまま反映できます。\n\n長めの文章を入れると、吹き出しの中で自然に折り返します。"
    },
    {
      id: crypto.randomUUID(),
      type: "photo",
      time: "5/25 19:52",
      text: "写真つきのメッセージは、画像の下に本文が入ります。",
      mediaUrl: "",
      noAudio: true
    },
    {
      id: crypto.randomUUID(),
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
      tinyButton("↑", "上移", () => moveMessage(msg.id, -1)),
      tinyButton("↓", "下移", () => moveMessage(msg.id, 1)),
      tinyButton("✎", "编辑", () => editMessage(msg.id)),
      tinyButton("×", "删除", () => deleteMessage(msg.id), "danger")
    );

    item.append(info, actions);
    els.messageList.append(item);
  });
}

function tinyButton(text, title, action, tone = "secondary") {
  const btn = document.createElement("button");
  btn.className = `btn icon ${tone}`;
  btn.type = "button";
  btn.title = title;
  btn.setAttribute("aria-label", title);
  btn.textContent = text;
  btn.addEventListener("click", action);
  return btn;
}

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

async function renderCanvas() {
  if (document.fonts) {
    await Promise.all([
      document.fonts.load('400 16px "Nogizaka Message Noto Sans JP"'),
      document.fonts.load('600 16px "Nogizaka Message Noto Sans JP"'),
      document.fonts.load('400 16px "Bundled Noto Sans SC"'),
      document.fonts.load('600 16px "Bundled Noto Sans SC"')
    ]);
  }
  const scale = 2;
  const width = 560;
  const paddingTop = 22;
  const paddingBottom = 26;
  const gap = 42;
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
  const height = Math.ceil(
    paddingTop + paddingBottom + heights.reduce((sum, value) => sum + value, 0) + gap * (messages.length - 1)
  );

  els.canvas.width = width * scale;
  els.canvas.height = height * scale;
  els.canvas.style.width = `${width}px`;
  els.canvas.style.height = `${height}px`;

  const ctx = els.canvas.getContext("2d");
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

  const avatar = await loadImage(state.avatarDataUrl || defaultAvatarUrl);

  let y = paddingTop;
  messages.forEach((msg, index) => {
    const xAvatar = 23;
    const xBody = 100;
    const bubbleX = 100;
    const bubbleY = y + 31;
    const bubbleWidth = 407;
    const messageHeight = heights[index];

    drawAvatar(ctx, avatar, xAvatar, y, 55);

    ctx.textBaseline = "top";
    ctx.font = font(16);
    ctx.fillStyle = "#333333";
    ctx.fillText(state.memberName, xBody, y + 1);
    const nameWidth = Math.min(ctx.measureText(state.memberName).width, 210);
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
      const img = mediaImages[index];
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

  return els.canvas.toDataURL("image/png");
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
        reject(new Error("PNG 生成失败，请检查消息中的媒体文件。"));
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
    const batchId = typeof globalThis.crypto?.randomUUID === "function"
      ? `message-${globalThis.crypto.randomUUID()}`
      : `message-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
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
      throw new Error(uploadResult.error || `PNG 暂存失败：${uploadResponse.status}`);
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
    els.downloadBtn.title = error.message || "PNG 下载失败";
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
els.connectMessageBtn.addEventListener("click", connectMessageAccount);
els.messageService.addEventListener("change", () => void switchMessageService());
els.rememberMessageToken.addEventListener("change", () => {
  if (!els.rememberMessageToken.checked) {
    const serviceId = selectedMessageServiceId();
    localStorage.removeItem(messageTokenStorageKey(serviceId));
    if (serviceId === "nogizaka") {
      localStorage.removeItem(MESSAGE_TOKEN_STORAGE);
    }
    updateSavedMessageTokenControls();
    setImportStatus("已关闭 Token 保存；本地服务内存中的当前登录不受影响。", "ok");
  }
});
els.forgetMessageTokenBtn.addEventListener("click", forgetSavedMessageToken);
els.refreshGroupsBtn.addEventListener("click", refreshMessageGroups);
els.fetchMessagesBtn.addEventListener("click", fetchMessageTimeline);
els.translateImportsBtn.addEventListener("click", translateSelectedImports);
els.downloadImportMediaBtn.addEventListener("click", downloadSelectedImportedMedia);
els.testTelegramBtn.addEventListener("click", testTelegramConnection);
els.enableAutoSubscribedBtn.addEventListener("click", () => {
  void enableAutoSubscribedWatch();
});
els.startWatchBtn.addEventListener("click", () => {
  void watchAction("/api/watch/start", els.startWatchBtn, "启动中...");
});
els.runWatchNowBtn.addEventListener("click", () => {
  void watchAction("/api/watch/run-once", els.runWatchNowBtn, "检查中...");
});
els.saveWatchTranslationBtn.addEventListener("click", () => {
  void saveCurrentTranslationForWatch();
});
els.stopWatchBtn.addEventListener("click", () => {
  void watchAction("/api/watch/stop", els.stopWatchBtn, "停止中...");
});
els.refreshWatchBtn.addEventListener("click", () => void refreshWatchStatus());
els.refreshOperationsBtn.addEventListener("click", () => void refreshOperations(true));
els.saveTelegramRoutingBtn.addEventListener("click", () => void saveTelegramRouting());
els.sendDueDailyReportBtn.addEventListener("click", () => void sendDueDailyReport());
els.refreshTelegramRoutingBtn.addEventListener("click", () => void refreshTelegramRouting(true));
els.saveTelegramTemplateBtn.addEventListener("click", () => void saveTelegramTemplate());
els.restoreTelegramTemplateBtn.addEventListener("click", restoreTelegramTemplateDefaults);
els.testTelegramTemplateBtn.addEventListener("click", () => void testTelegramTemplate());
els.refreshTelegramTemplateBtn.addEventListener("click", () => void refreshTelegramTemplate());
els.refreshTelegramConsoleBtn.addEventListener("click", () => void refreshTelegramConsole());
els.saveTelegramConsoleBotBtn.addEventListener("click", () => void saveTelegramConsoleBot());
els.clearTelegramConsoleBotBtn.addEventListener("click", () => void clearTelegramConsoleBot());
els.saveTokenMaintenanceBtn.addEventListener("click", () => void saveTokenMaintenance());
els.refreshTokenMaintenanceBtn.addEventListener("click", () => void refreshTokenMaintenance(true));
els.refreshNogizakaTokenBtn.addEventListener("click", () => {
  void requestTokenMaintenance("nogizaka", els.refreshNogizakaTokenBtn);
});
els.refreshHinatazakaTokenBtn.addEventListener("click", () => {
  void requestTokenMaintenance("hinatazaka", els.refreshHinatazakaTokenBtn);
});
els.loginNogizakaTokenBtn.addEventListener("click", () => {
  void requestTokenMaintenance("nogizaka", els.loginNogizakaTokenBtn, "login");
});
els.loginHinatazakaTokenBtn.addEventListener("click", () => {
  void requestTokenMaintenance("hinatazaka", els.loginHinatazakaTokenBtn, "login");
});
els.saveBlogRssBtn.addEventListener("click", () => void saveBlogRss());
els.startBlogRssBtn.addEventListener("click", () => {
  void blogAction("/api/blog/start", els.startBlogRssBtn, "启动中...");
});
els.runBlogRssBtn.addEventListener("click", () => {
  void blogAction("/api/blog/run-once", els.runBlogRssBtn, "检查中...");
});
els.stopBlogRssBtn.addEventListener("click", () => {
  void blogAction("/api/blog/stop", els.stopBlogRssBtn, "停止中...");
});
els.refreshBlogRssBtn.addEventListener("click", () => void refreshBlogRss(false));
[els.telegramTextTemplate, els.telegramMediaTemplate].forEach((input) => {
  input.addEventListener("input", scheduleTelegramTemplatePreview);
});
[
  els.telegramTemplateEnabled,
  els.telegramTemplateShowTimestamp,
  els.telegramTemplateShowTranslation,
  els.telegramTemplateShowOriginal,
  els.telegramTemplatePreviewType
].forEach((input) => input.addEventListener("change", scheduleTelegramTemplatePreview));
els.loadTelegramChatsBtn.addEventListener("click", loadTelegramChats);
els.forgetTelegramBtn.addEventListener("click", forgetTelegramSettings);
els.syncTelegramBtn.addEventListener("click", syncSelectedTelegramMessages);
els.rememberTelegramConfig.addEventListener("change", saveTelegramSettings);
els.autoSyncTelegram.addEventListener("change", saveTelegramSettings);
els.protectTelegramContent.addEventListener("change", saveTelegramSettings);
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
els.saveKeyBtn.addEventListener("click", saveOpenAiKey);
els.forgetKeyBtn.addEventListener("click", forgetOpenAiKey);
els.apiProvider.addEventListener("change", () => updateProviderFields(true));
els.ocrModel.addEventListener("change", () => {
  const provider = getActiveProvider();
  localStorage.setItem(provider.modelStorage, els.ocrModel.value.trim() || provider.defaultModel);
});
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
els.clearBtn.addEventListener("click", () => {
  state.messages = [];
  resetEditor();
  renderAll();
});
els.renderBtn.addEventListener("click", showExport);
els.downloadBtn.addEventListener("click", downloadImage);
els.addSampleBtn.addEventListener("click", addSample);

void initializeTelegramSettings();
void refreshTelegramRouting(true);
void refreshTelegramTemplate();
void refreshTelegramConsole();
window.setInterval(() => void refreshTelegramConsole(), 15000);
void refreshTokenMaintenance(true);
window.setInterval(() => void refreshTokenMaintenance(false), 10000);
void refreshBlogRss(true);
window.setInterval(() => void refreshBlogRss(false), 10000);
void refreshWatchStatus();
window.setInterval(refreshWatchStatus, 5000);
void refreshOperations();
window.setInterval(() => void refreshOperations(), 15000);
initializeMessageImport();
loadLocalOpenAiSettings();
restoreComposer();
setType("text");
resetEditor();
renderAll();
