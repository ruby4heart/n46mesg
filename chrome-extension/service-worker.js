const MAINTENANCE_ALARM = "sakamichimsg-maintenance-poll";
const TASK_TIMEOUT_ALARM = "sakamichimsg-maintenance-timeout";
const DEFAULT_SERVER_URL = "http://127.0.0.1:5173";
const EXTENSION_VERSION = chrome.runtime.getManifest().version;
const MESSAGE_SITES = [
  {
    serviceId: "nogizaka",
    label: "乃木坂46",
    pageOrigin: "https://message.nogizaka46.com",
    apiPrefix: "https://api.message.nogizaka46.com/v2/"
  },
  {
    serviceId: "hinatazaka",
    label: "日向坂46",
    pageOrigin: "https://message.hinatazaka46.com",
    apiPrefix: "https://api.message.hinatazaka46.com/v2/"
  }
];

const submittingServices = new Set();

function normalizeServerUrl(value) {
  const parsed = new URL(value || DEFAULT_SERVER_URL);
  const allowedHost = parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost";
  if (parsed.protocol !== "http:" || !allowedHost || parsed.username || parsed.password) {
    throw new Error("本地服务地址必须是 http://127.0.0.1:端口 或 http://localhost:端口");
  }
  parsed.pathname = "";
  parsed.search = "";
  parsed.hash = "";
  return parsed.toString().replace(/\/$/, "");
}

function normalizePairingCode(value) {
  const code = String(value || "").trim().toUpperCase();
  if (!/^[A-F0-9-]{12,48}$/.test(code)) {
    throw new Error("请填写管理页面显示的扩展配对码");
  }
  return code;
}

function siteForRequest(url) {
  return MESSAGE_SITES.find((site) => String(url || "").startsWith(site.apiPrefix)) || null;
}

function authorizationHeader(headers) {
  const entry = (headers || []).find(
    (header) => String(header?.name || "").toLowerCase() === "authorization"
  );
  const value = String(entry?.value || "").trim();
  return /^Bearer\s+\S+/i.test(value) ? value.replace(/^Bearer\s+/i, "").trim() : "";
}

async function loadConfig() {
  const saved = await chrome.storage.local.get([
    "pairingCode",
    "serverUrl",
    "autoMaintenanceEnabled"
  ]);
  const pairingCode = String(saved.pairingCode || "").trim();
  return {
    pairingCode,
    serverUrl: normalizeServerUrl(saved.serverUrl || DEFAULT_SERVER_URL),
    enabled: Boolean(pairingCode) && saved.autoMaintenanceEnabled !== false
  };
}

async function setStatus(state, message, extra = {}) {
  await chrome.storage.session.set({
    captureStatus: {
      state,
      message,
      updatedAt: Date.now(),
      ...extra
    }
  });
}

async function setBadge(text, color) {
  await chrome.action.setBadgeBackgroundColor({ color });
  await chrome.action.setBadgeText({ text });
}

async function browserSessionId() {
  const saved = await chrome.storage.session.get(["browserSessionId"]);
  if (saved.browserSessionId) return String(saved.browserSessionId);
  const value = crypto.randomUUID();
  await chrome.storage.session.set({ browserSessionId: value });
  return value;
}

async function activeTask() {
  const saved = await chrome.storage.session.get(["maintenanceTask"]);
  return saved.maintenanceTask || null;
}

async function clearTask({ closeTab = false } = {}) {
  const task = await activeTask();
  await chrome.storage.session.remove(["maintenanceTask"]);
  await chrome.alarms.clear(TASK_TIMEOUT_ALARM);
  if (closeTab && Number.isInteger(task?.tabId)) {
    try {
      await chrome.tabs.remove(task.tabId);
    } catch {
      // The user or Chrome may already have closed the temporary tab.
    }
  }
}

async function localRequest(path, payload) {
  const config = await loadConfig();
  if (!config.enabled) throw new Error("扩展自动维护尚未启用");
  const response = await fetch(`${config.serverUrl}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...payload,
      pairing_code: normalizePairingCode(config.pairingCode),
      extension_version: EXTENSION_VERSION
    })
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `本地服务返回 HTTP ${response.status}`);
  }
  return data;
}

async function tokenFingerprint(token) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return Array.from(new Uint8Array(digest), (value) => value.toString(16).padStart(2, "0")).join("");
}

async function finishTaskSuccess(task) {
  await clearTask({ closeTab: true });
  await setBadge("OK", "#16803c");
  await setStatus(
    "success",
    `${task.serviceLabel} Token 已使用当前 Chrome 自动更新。`,
    { serviceId: task.serviceId }
  );
}

async function submitCapturedToken(site, token) {
  const config = await loadConfig();
  if (!config.enabled || submittingServices.has(site.serviceId)) return;
  const task = await activeTask();
  const belongsToTask = task?.serviceId === site.serviceId;
  const fingerprint = await tokenFingerprint(token);
  const saved = await chrome.storage.local.get(["tokenFingerprints"]);
  const fingerprints = saved.tokenFingerprints || {};
  if (!belongsToTask && fingerprints[site.serviceId] === fingerprint) return;

  submittingServices.add(site.serviceId);
  try {
    await setBadge("...", "#2864d8");
    await setStatus("syncing", `已捕获${site.label} Token，正在交给本地服务验证。`);
    const result = await localRequest("/api/extension/token", {
      token,
      service_id: site.serviceId,
      job_id: belongsToTask ? String(task.jobId || "") : ""
    });
    fingerprints[site.serviceId] = fingerprint;
    await chrome.storage.local.set({ tokenFingerprints: fingerprints });
    if (belongsToTask) {
      await finishTaskSuccess(task);
    } else {
      await setBadge("OK", "#16803c");
      await setStatus(
        "success",
        `${site.label} Token 已从当前 Chrome 自动捕获；读取到 ${result.group_count || 0} 个可见分组。`,
        { serviceId: site.serviceId }
      );
    }
  } catch (error) {
    await setBadge("!", "#c63f46");
    await setStatus("error", error.message || "Token 无法发送到本地服务。");
  } finally {
    submittingServices.delete(site.serviceId);
  }
}

chrome.webRequest.onBeforeSendHeaders.addListener(
  (details) => {
    const site = siteForRequest(details.url);
    const token = authorizationHeader(details.requestHeaders);
    if (site && token) void submitCapturedToken(site, token);
  },
  { urls: MESSAGE_SITES.map((site) => `${site.apiPrefix}*`) },
  ["requestHeaders", "extraHeaders"]
);

async function reportTaskFailure(task, detail) {
  try {
    await localRequest("/api/extension/maintenance/failure", {
      service_id: task.serviceId,
      job_id: String(task.jobId || ""),
      detail
    });
  } catch {
    // The local service may be offline; the next poll will reclaim the task.
  }
}

async function startTask(task) {
  if (!task?.service_id || !task?.job_id || await activeTask()) return;
  const site = MESSAGE_SITES.find((item) => item.serviceId === task.service_id);
  if (!site) throw new Error("本地服务返回了未知站点任务");
  const tab = await chrome.tabs.create({ url: "about:blank", active: false });
  const stored = {
    jobId: String(task.job_id),
    serviceId: site.serviceId,
    serviceLabel: site.label,
    tabId: tab.id,
    startedAt: Date.now()
  };
  await chrome.storage.session.set({ maintenanceTask: stored });
  await chrome.alarms.create(TASK_TIMEOUT_ALARM, { delayInMinutes: 1 });
  await setBadge("...", "#2864d8");
  await setStatus(
    "refreshing",
    `正在使用当前 Chrome 后台刷新${site.label} Token；不会切换当前页面。`,
    { serviceId: site.serviceId }
  );
  await chrome.tabs.update(tab.id, { url: task.page_url || `${site.pageOrigin}/`, active: false });
}

async function pollForTask({ force = false } = {}) {
  const config = await loadConfig();
  if (!config.enabled || await activeTask()) return null;
  const session = await chrome.storage.session.get(["lastPollAt"]);
  if (!force && Date.now() - Number(session.lastPollAt || 0) < 20000) return null;
  await chrome.storage.session.set({ lastPollAt: Date.now() });
  try {
    const response = await localRequest("/api/extension/maintenance/poll", {
      browser_session_id: await browserSessionId()
    });
    if (response.task) await startTask(response.task);
    return response;
  } catch (error) {
    await setBadge("!", "#c63f46");
    await setStatus("error", error.message || "无法连接本地 sakamichimsg 服务。");
    return null;
  }
}

async function ensureMaintenanceAlarm() {
  const alarm = await chrome.alarms.get(MAINTENANCE_ALARM);
  if (!alarm) {
    await chrome.alarms.create(MAINTENANCE_ALARM, { periodInMinutes: 1 });
  }
}

async function initialize({ force = false } = {}) {
  await ensureMaintenanceAlarm();
  const config = await loadConfig();
  if (config.enabled) await pollForTask({ force });
}

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === MAINTENANCE_ALARM) {
    void pollForTask({ force: true });
  } else if (alarm.name === TASK_TIMEOUT_ALARM) {
    void (async () => {
      const task = await activeTask();
      if (!task) return;
      await reportTaskFailure(task, "当前 Chrome 在一分钟内没有生成 Message Token；登录可能已失效");
      await clearTask({ closeTab: true });
      await setBadge("!", "#c63f46");
      await setStatus("error", `${task.serviceLabel} 自动刷新失败，请确认 Message 官网仍已登录。`);
    })();
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  void (async () => {
    const task = await activeTask();
    if (!task || task.tabId !== tabId) return;
    await clearTask();
    await reportTaskFailure(task, "Token 自动维护标签页在完成前被关闭");
  })();
});

chrome.runtime.onStartup.addListener(() => {
  void initialize({ force: true });
});

chrome.runtime.onInstalled.addListener(() => {
  void initialize({ force: true });
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.action === "configureAutoMaintenance") {
    void (async () => {
      try {
        const pairingCode = normalizePairingCode(message.pairingCode);
        const serverUrl = normalizeServerUrl(message.serverUrl);
        await chrome.storage.local.set({
          pairingCode,
          serverUrl,
          autoMaintenanceEnabled: true
        });
        await setStatus("connecting", "正在验证持久配对并检查 Token 任务...");
        const result = await pollForTask({ force: true });
        if (!result) throw new Error("无法连接本地服务或配对失败");
        if (!result.task) {
          await setBadge("ON", "#16803c");
          await setStatus("success", "当前 Chrome 自动维护已启用；启动和到期前都会自动检查。");
        }
        sendResponse({ ok: true });
      } catch (error) {
        await setBadge("!", "#c63f46");
        await setStatus("error", error.message || "无法启用自动维护。");
        sendResponse({ ok: false, error: error.message || "无法启用自动维护。" });
      }
    })();
    return true;
  }

  if (message?.action === "stopAutoMaintenance") {
    void (async () => {
      await chrome.storage.local.set({ autoMaintenanceEnabled: false });
      await clearTask({ closeTab: true });
      await setStatus("paused", "当前 Chrome 自动维护已暂停。");
      await chrome.action.setBadgeText({ text: "" });
      sendResponse({ ok: true });
    })();
    return true;
  }

  if (message?.action === "checkNow") {
    void (async () => {
      const result = await pollForTask({ force: true });
      sendResponse({ ok: Boolean(result) });
    })();
    return true;
  }

  return false;
});

void initialize();
