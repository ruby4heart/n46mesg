const DEFAULT_SERVER_URL = "http://127.0.0.1:5173";

const pairingCode = document.querySelector("#pairingCode");
const serverUrl = document.querySelector("#serverUrl");
const startBtn = document.querySelector("#startBtn");
const checkBtn = document.querySelector("#checkBtn");
const stopBtn = document.querySelector("#stopBtn");
const statusBox = document.querySelector("#status");

function showStatus(status = {}) {
  statusBox.className = `status ${status.state || ""}`.trim();
  statusBox.textContent = status.message || "等待操作。";
}

async function loadSettings() {
  const saved = await chrome.storage.local.get([
    "pairingCode",
    "serverUrl",
    "autoMaintenanceEnabled"
  ]);
  pairingCode.value = saved.pairingCode || "";
  serverUrl.value = saved.serverUrl || DEFAULT_SERVER_URL;
  const session = await chrome.storage.session.get(["captureStatus"]);
  if (session.captureStatus) {
    showStatus(session.captureStatus);
  } else if (saved.autoMaintenanceEnabled && saved.pairingCode) {
    showStatus({ state: "success", message: "当前 Chrome 自动维护已启用。" });
  }
}

async function send(action, extra = {}) {
  return chrome.runtime.sendMessage({ action, ...extra });
}

startBtn.addEventListener("click", async () => {
  startBtn.disabled = true;
  try {
    const result = await send("configureAutoMaintenance", {
      pairingCode: pairingCode.value.trim(),
      serverUrl: serverUrl.value.trim() || DEFAULT_SERVER_URL
    });
    if (!result?.ok) {
      showStatus({ state: "error", message: result?.error || "无法启用自动维护。" });
    }
  } finally {
    startBtn.disabled = false;
  }
});

checkBtn.addEventListener("click", async () => {
  checkBtn.disabled = true;
  try {
    const result = await send("checkNow");
    if (!result?.ok) {
      showStatus({ state: "error", message: "本地服务未连接，或当前没有可执行任务。" });
    }
  } finally {
    checkBtn.disabled = false;
  }
});

stopBtn.addEventListener("click", async () => {
  stopBtn.disabled = true;
  try {
    await send("stopAutoMaintenance");
  } finally {
    stopBtn.disabled = false;
  }
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName === "session" && changes.captureStatus?.newValue) {
    showStatus(changes.captureStatus.newValue);
  }
});

void loadSettings();
