/* Settings page "QQ 机器人": chats that may receive messages, and what was sent. */

const QQ_STATUS = {
  waiting: ["等待发送", "warn"],
  sending: ["正在发送", "warn"],
  sent: ["已发送", "ok"],
  failed: ["发送失败", "error"],
  uncertain: ["状态不明", "warn"],
  skipped: ["没有发送", ""]
};
const QQ_KINDS = { text: "文字", photo: "照片", video: "视频", audio: "语音" };
let qqShown = "";

async function refreshQq() {
  const data = await localApi("/api/qq");
  renderQq(data);
}

async function changeQq(body, done = "") {
  try {
    renderQq(await post("/api/qq", body));
    if (done) toast(done);
  } catch (error) {
    toast(error.message, "error");
  }
}

function qqButton(label, body, { tone = "secondary", done = "", ask = "" } = {}) {
  return h("button", {
    class: `btn ${tone}`.trim(),
    type: "button",
    onclick: async () => {
      if (ask && !(await askDialog({ title: label, body: ask, ok: label }))) return;
      await changeQq(body, done);
    }
  }, label);
}

function qqChatState(chat, data) {
  if (chat.state === "pending") return ["等待允许", "warn"];
  if (chat.state === "off") return ["已暂停", ""];
  if (!data.connected) return ["AstrBot 没有连接", "warn"];
  const robot = chat.umo.split(":")[0];
  if (!(data.plugin.robots || []).some((item) => item.id === robot)) return ["机器人不在线", "warn"];
  return chat.problem ? ["有问题", "error"] : ["正在推送", "ok"];
}

function qqChat(chat, data) {
  const { umo } = chat;
  const [label, tone] = qqChatState(chat, data);
  const test = qqButton("发送测试", { umo, action: "test" }, { done: data.connected ? "已交给 AstrBot 发送" : "AstrBot 连上后会发送" });
  const remove = qqButton("移除", { umo, action: "remove" }, { tone: "danger", ask: `“${chat.label}”不会再收到消息，需要时可以在 QQ 里重新订阅。` });
  const buttons = {
    pending: [qqButton("允许", { umo, action: "on" }, { tone: "", done: `以后的新消息会发到“${chat.label}”` }), qqButton("拒绝", { umo, action: "remove" }, { tone: "danger" })],
    on: [test, qqButton("暂停", { umo, action: "off" }), remove],
    off: [qqButton("继续推送", { umo, action: "on" }, { tone: "" }), remove]
  }[chat.state];
  return h("article", { class: "operation-card" },
    h("div", { class: "operation-card-head" },
      h("h3", { class: "operation-card-title" }, chat.label),
      h("span", { class: `operation-badge ${tone}` }, label)),
    h("div", { class: "operation-meta" },
      h("span", {}, umo.includes(":FriendMessage:") ? "私聊" : "群聊"),
      h("span", {}, chat.platform.startsWith("qq_official") ? "QQ 官方机器人" : chat.platform)),
    chat.problem ? h("p", { class: "operation-copy error" }, chat.problem) : null,
    h("div", { class: "actions" }, ...buttons));
}

function qqRecord(record) {
  const [label, tone] = QQ_STATUS[record.status] || [record.status, ""];
  const again = record.status === "uncertain" ? "重新发送（可能重复）" : "重新发送";
  return h("article", { class: "operation-card" },
    h("div", { class: "operation-card-head" },
      h("h3", { class: "operation-card-title" }, `${record.member} · ${QQ_KINDS[record.kind] || "消息"} → ${record.label}`),
      h("span", { class: `operation-badge ${tone}` }, label)),
    h("div", { class: "operation-meta" }, h("span", {}, operationTime(record.updated * 1000))),
    record.text ? h("p", { class: "operation-copy" }, record.text) : null,
    record.error ? h("p", { class: "operation-copy error" }, record.error) : null,
    ["failed", "uncertain", "skipped"].includes(record.status)
      ? h("div", { class: "actions" }, qqButton(again, { retry: record.id }, { done: "已重新加入发送队列" }))
      : null);
}

function renderQq(data) {
  /* Drawing again would take the focus away from a button for nothing. */
  const now = JSON.stringify(data);
  if (now === qqShown) return;
  qqShown = now;
  const robots = (data.plugin.robots || []).map((robot) => robot.id);
  const [text, tone] = !data.connected
    ? ["AstrBot 没有连接。请先打开 AstrBot，并确认“坂道消息”插件已启用。", ""]
    : robots.length
      ? [`已连接 AstrBot，在线的机器人：${robots.join("、")}`, "ok"]
      : ["已连接 AstrBot，但是还没有机器人登录。请在 AstrBot 的“机器人”页面里创建或启用。", "error"];
  $("qqState").textContent = text;
  $("qqState").className = `ai-status ${tone}`.trim();
  if (!data.chats.length && !$("qqGuide").dataset.seen) $("qqGuide").open = true;
  $("qqGuide").dataset.seen = "1";
  $("qqMediaSwitch").checked = data.send_media;
  $("qqChats").replaceChildren(...(data.chats.length
    ? data.chats.map((chat) => qqChat(chat, data))
    : [operationEmpty("还没有会话订阅。在 QQ 里给机器人发送“/坂道 订阅”，这里就会出现。")]));
  const waiting = data.counts.waiting || 0;
  $("qqCount").textContent = waiting ? `还有 ${waiting} 条等待发送` : "";
  $("qqRecords").replaceChildren(...(data.records.length
    ? data.records.map(qqRecord)
    : [operationEmpty("还没有发送过消息。")]));
}

function connectQq() {
  $("qqPlugin").addEventListener("click", () => saveFile("/api/qq/plugin.zip", "astrbot_plugin_sakamichimsg.zip"));
  $("qqMediaSwitch").addEventListener("change", (event) => void changeQq({ send_media: event.target.checked }));
  document.querySelector('[data-tab="qq"]').addEventListener("click", () => void refreshQq().catch(() => {}));
}
