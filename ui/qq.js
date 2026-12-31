/* Settings, forwarding to QQ: chats that may receive messages, and what was sent. */

const QQ_STATUS = {
  waiting: ["等待发送", "warn"],
  sending: ["正在发送", "warn"],
  sent: ["已发送", "ok"],
  failed: ["发送失败", "error"],
  uncertain: ["状态不明", "warn"],
  skipped: ["没有发送", ""]
};
const QQ_KINDS = { text: "文字", photo: "照片", video: "视频", audio: "语音", file: "ZIP" };
let qqShown = "";

async function changeQq(body, done = "") {
  try {
    renderQq(await post("/api/qq", body));
    drawSettingsList();
    if (done) toast(done);
  } catch (error) {
    toast(error.message, "error");
    if (!set.qq) return;
    /* Nothing has changed, so no switch may look as if it had.  An address stays to be corrected. */
    const typed = $("qqAddress").value;
    qqShown = "";
    renderQq(set.qq);
    if ("address" in body) $("qqAddress").value = typed;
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
  if (chat.state === "pending") return ["等待你允许", "warn"];
  if (chat.state === "off") return ["已暂停", ""];
  if (chat.problem) return [chat.problem, "error"];
  if (!data.connected) return ["等 AstrBot 连上以后继续", ""];
  const robot = chat.umo.split(":")[0];
  if (!(data.plugin.robots || []).some((item) => item.id === robot)) return ["这个机器人不在线", "warn"];
  return ["新消息会自动发过去", "ok"];
}

/* A chat may only want to hear of some members.  With nobody chosen it gets everything. */
async function chooseQqMembers({ umo, label, only }) {
  const chosen = new Map(only.map((name) => [plainName(name), name]));
  const mine = app.members.filter((member) => member.count).map((member) => member.name);
  const known = new Set(mine.map(plainName));
  const all = [...mine, ...only.filter((name) => !known.has(plainName(name)))];
  const said = h("p", { class: "hint", "aria-live": "polite" });
  const count = () => { said.textContent = chosen.size ? `只发这 ${chosen.size} 位的消息和博客，还有提到名字的新闻` : "没有选人，所有成员的都会发"; };
  const chips = h("div", { class: "chips choose-members" }, all.map((name) => h("button", {
    type: "button", "data-name": name, "aria-pressed": String(chosen.has(plainName(name))),
    onclick: ({ currentTarget }) => {
      if (!chosen.delete(plainName(name))) chosen.set(plainName(name), name);
      currentTarget.setAttribute("aria-pressed", String(chosen.has(plainName(name))));
      count();
    }
  }, name)));
  count();
  const also = h("p", { class: "hint" }, `也可以在 QQ 里发送“${set.qq.command} 只看”加上名字，没有订阅的成员也能写。`);
  if (await askDialog({ title: `“${label}”只收这些成员`, body: [chips, said, also], ok: "保存" })) {
    await changeQq({ umo, only: [...chosen.values()] }, chosen.size ? `以后只发 ${chosen.size} 位成员的` : "以后所有成员的都会发");
  }
}

const qqOnly = ({ only }) => only.length ? `只收 ${only.slice(0, 3).join("、")}${only.length > 3 ? ` 等 ${only.length} 位` : ""} · ` : "";

function qqChat(chat, data) {
  const { umo, label } = chat;
  const [text, tone] = qqChatState(chat, data);
  const name = h("span", { class: "setting-name" }, label,
    h("small", { "data-tone": tone }, `${umo.includes(":FriendMessage:") ? "私聊" : "群聊"} · ${qqOnly(chat)}${text}`));
  if (chat.state === "pending") {
    return h("div", { class: "setting" }, name, h("span", { class: "with-unit" },
      qqButton("拒绝", { umo, action: "remove" }),
      qqButton("允许", { umo, action: "on" }, { tone: "", done: `以后的新消息会发到“${label}”` })));
  }
  const menu = () => [
    { label: "只收这些成员…", run: () => void chooseQqMembers(chat) },
    { label: "发送测试", run: () => changeQq({ umo, action: "test" }, data.connected ? "已交给 AstrBot 发送" : "AstrBot 连上后会发送") },
    "-",
    { label: "移除", run: async () => {
      if (await askDialog({ title: `移除“${label}”`, body: "它不会再收到消息，需要时可以在 QQ 里重新订阅。", ok: "移除" })) await changeQq({ umo, action: "remove" });
    } }
  ];
  return h("div", { class: "setting" }, name, h("span", { class: "with-unit" },
    h("button", { type: "button", class: "icon-button", "aria-label": `${label}的更多操作`, "aria-haspopup": "menu", onclick: (event) => menuBelow(event.currentTarget, menu()) }, icon("more")),
    h("label", { class: "switch" }, h("input", {
      type: "checkbox", role: "switch", checked: chat.state === "on", "aria-label": `发到${label}`,
      onchange: (event) => void changeQq({ umo, action: event.target.checked ? "on" : "off" })
    }), h("i"))));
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
    /* A ZIP is not kept here once it has been sent or given up; the window that made it can send it again. */
    record.kind !== "file" && ["failed", "uncertain", "skipped"].includes(record.status)
      ? h("div", { class: "actions" }, qqButton(again, { retry: record.id }, { done: "已重新加入发送队列" }))
      : null);
}

/* What to say about the connection, and how. */
function qqConnection(data) {
  const known = data.chats.length > 0;
  if (data.remote && !data.connected) {
    if (!data.address) return ["填上服务器地址，把插件文件装到那边的 AstrBot，就会自动连上。", ""];
    if (data.link_problem) return [`${data.link_problem}。`, "error"];
    return [data.reached ? "已连上服务器，正在等机器人回应…" : "正在连接服务器…", ""];
  }
  if (data.near && !data.connected) {
    if (data.link_problem) return [`${data.link_problem}。`, known ? "error" : ""];
    return [data.reached ? "已经找到 AstrBot，正在等机器人回应…" : "正在这台服务器上找 AstrBot…", ""];
  }
  if (!data.connected) return [known ? "AstrBot 没有连接。请先打开 AstrBot，并确认“坂道消息”插件已启用。" : "还没有连接。", known ? "error" : ""];
  const robots = (data.plugin.robots || []).map((robot) => robot.id);
  if (robots.length && data.old_plugin) return [`已连接，但是 AstrBot 里的插件是旧版 ${data.plugin.version}。重新保存、安装一次插件文件，新功能才会有`, "warn"];
  return robots.length ? [`已连接${data.remote ? `服务器 ${data.address} 上的` : ""} AstrBot，在线的机器人：${robots.join("、")}`, "ok"]
    : ["已连接 AstrBot，但是还没有机器人登录。请在 AstrBot 的“机器人”页面里创建或启用。", "error"];
}

function drawQqPlace(data) {
  const at = data.remote ? "remote" : "here";
  document.querySelectorAll("[data-qq-at]").forEach((node) => { node.hidden = node.dataset.qqAt !== at; });
  $("qqWhere").querySelectorAll("button").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.where === at)));
  if (document.activeElement !== $("qqAddress")) $("qqAddress").value = data.address;
  const port = /:(\d+)$/.exec(data.address.replace(/\[.*\]/, ""))?.[1] || "6190";
  document.querySelectorAll("[data-qq-port]").forEach((node) => { node.textContent = port; });
}

/* Soon after a change there is more to say; the page itself looks less often. */
async function followQq(settled = () => false) {
  for (const wait of [700, 1500, 3000, 5000, 3000]) {
    await new Promise((resolve) => { window.setTimeout(resolve, wait); });
    if (app.page !== "settings" || !(set.qq.remote || set.qq.near) || set.qq.connected) return;
    await localApi("/api/qq").then((data) => { renderQq(data); drawSettingsList(); }).catch(() => {});
    if (settled()) return;
  }
}

/* ---------- what the server keeps for the time this computer is off ---------- */

function qqCopyState({ copy, connected, reached }) {
  if (copy.outdated_plugin && copy.mode !== "off") return ["AstrBot 里的插件是旧版。重新保存、安装一次插件文件就能用", "warn"];
  if (copy.mode === "off") return ["电脑没开时，机器人查不到消息和博客", ""];
  if (!connected) return [reached ? "正在等机器人回应…" : "连上服务器以后，会自动存一份压缩的过去", ""];
  if (copy.problem) return [copy.problem, "warn"];
  if (!copy.ready) return ["正在把消息和博客存到服务器…", ""];
  const size = `占 ${fileSize(copy.bytes)}`;
  const { reads, problem } = copy.feeds || {};
  if (problem) return [`已存到服务器，${size}。但服务器读不到博客和新闻：${problem}`, "warn"];
  const feeds = !copy.feeds ? "。重新保存、安装一次插件文件，关机后也能收到新博客" : reads ? "。新博客和新闻由服务器自己从 RSS 读" : copy.feeds_stay_here ? "。RSS 服务器在这台电脑上，关机后读不到新博客" : "";
  if (copy.has !== copy.mode) return ["正在更新服务器上的那一份…", ""];
  if (copy.left) return [`文字存好了，照片和语音还差 ${copy.left.toLocaleString()} 个 · ${size}`, ""];
  if (copy.full) return [`已存到服务器，${size}。照片和语音只留较新的${feeds}`, "ok"];
  return [`已存到服务器，${size}${copy.mode === "all" ? "。照片和语音是电脑上已有的，视频不存" : ""}${feeds}`, "ok"];
}

function drawQqCopy(data) {
  const [text, tone] = qqCopyState(data);
  $("qqCopyState").textContent = text;
  $("qqCopyState").dataset.tone = tone;
  $("qqCopy").querySelectorAll("button").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.copy === data.copy.mode)));
}

/* The key of the translation service leaves this computer only when somebody switches this on.
   A key that was filled in on the plugin's own page comes first; there is nothing to switch then. */
function qqTranslateState({ copy, connected, model, translate, translates }) {
  if (model) {
    const { untranslated } = copy.feeds || {};
    return untranslated ? [`没能翻译：${untranslated}。请检查 AstrBot 里这个插件的设置`, "warn"] : ["用你在 AstrBot 插件设置里选的模型，电脑开着或关着都会翻译", "ok"];
  }
  if (!app.watch?.settings?.translation?.api_key_configured) return ["在 AstrBot 的插件设置里填 API Key，或者先在“设置 → 翻译”里填好再打开这里", ""];
  if (!translate) return ["服务器读到的新博客和新闻，先译成中文再发。打开后，翻译用的 API Key 会加密发到你的服务器，存在那里", ""];
  if (connected && !translates) return ["AstrBot 里的插件是旧版。重新保存、安装一次插件文件就能用", "warn"];
  if (!connected) return ["连上服务器以后生效", ""];
  const { reads, translates: ready, untranslated } = copy.feeds || {};
  if (copy.feeds && !reads) return ["服务器现在不读 RSS，暂时用不上", ""];
  if (untranslated) return [`服务器没能翻译：${untranslated}。译不出来的会发日文原文`, "warn"];
  return ready ? ["服务器会先译好再发。API Key 存在你的服务器上，关掉这里就会从那里删掉", "ok"] : ["正在告诉服务器…", ""];
}

function drawQqTranslate(data) {
  const [text, tone] = qqTranslateState(data);
  $("qqTranslateRow").hidden = !data.model && (!data.remote || data.copy.mode === "off");
  $("qqTranslateName").textContent = data.model ? "翻译博客" : "关机时也翻译";
  $("qqTranslate").parentElement.hidden = data.model;
  $("qqTranslateState").textContent = text;
  $("qqTranslateState").dataset.tone = tone;
  $("qqTranslate").checked = data.translate;
  $("qqTranslate").disabled = !data.translate && !app.watch?.settings?.translation?.api_key_configured;
}

function drawQqPhotos({ photos }) {
  $("qqPhotosState").textContent = photos === "sheet" ? "几张照片拼在一起，占的条数少" : "每张都是原来的大小，一条消息一张";
  $("qqPhotos").querySelectorAll("button").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.photos === photos)));
}

function drawQqMorning({ morning, remote, copy }) {
  if (document.activeElement !== $("qqMorning")) $("qqMorning").value = morning;
  const alone = hosted || (remote && copy.mode !== "off") ? "电脑没开也会发" : "电脑要开着";
  $("qqMorningState").textContent = morning ? `按北京时间，每个聊天一条，${alone}。没有安排的日子不发` : "当天的节目、活动和生日，早上发一条";
}

/* While something is on its way, or a newer plugin is still missing, the open page follows it. */
let qqCopyWatch = 0;

function followQqCopy({ copy, connected, remote, translate }) {
  window.clearTimeout(qqCopyWatch);
  if (!remote || !connected || copy.mode === "off" || (copy.finished && copy.has === copy.mode && !copy.problem && (!copy.feeds?.reads || translate === copy.feeds.translates))) return;
  qqCopyWatch = window.setTimeout(async () => {
    if (app.page !== "settings") return;
    if (document.hidden) return followQqCopy(set.qq);
    await localApi("/api/qq").then(renderQq).catch(() => {});
  }, 5000);
}

async function changeQqPlace(values) {
  await changeQq(values);
  if (!set.qq.connected) $("qqGuide").open = true; // the plugin has to be installed again
  await followQq();
}

async function retryQq() {
  $("qqRetry").disabled = true;
  await changeQq({ again: true });
  if (!set.qq.connected) {
    /* The same answer may be back at once; without this a click would seem to do nothing. */
    $("qqState").textContent = "正在重新连接…";
    $("qqState").dataset.tone = "";
    qqShown = "";
    await followQq(() => Boolean(set.qq.link_problem));
  }
  $("qqRetry").disabled = false;
  if (set.qq.connected) toast("已连接服务器");
}

/* ---------- the menu in QQ ---------- */

let qqMenuOpen = "";

async function changeQqMenu(wanted) {
  const buttons = [...$("qqMenuActions").querySelectorAll("button")];
  buttons.forEach((button) => { button.disabled = true; });
  $("qqMenuState").textContent = wanted ? "正在放到 QQ 里…" : "正在从 QQ 里拿掉…";
  try {
    const data = await post("/api/qq", { menu: wanted });
    qqShown = "";
    renderQq(data);
    const kept = data.others ? `，原来的 ${data.others} 个按钮都还在` : "";
    toast(wanted ? `放好了${kept}。重新打开和机器人的聊天就能看到` : `已经拿掉${kept}`);
  } catch (error) {
    drawQqMenu(set.qq);
    toast(error.message, "error");
  }
}

function savePlugin() {
  if (set.qq?.remote && !set.qq.address) {
    toast("先填服务器地址，插件文件里要写上它的端口", "error");
    $("qqAddress").focus();
    return;
  }
  void saveFile("/api/qq/plugin.zip", "astrbot_plugin_sakamichimsg.zip");
}

/* Drawn the way it looks below a chat in QQ; a click shows what a button writes. */
function drawQqMenuButtons(buttons) {
  const open = buttons.find((button) => button.name === qqMenuOpen) || buttons[0];
  const entries = open.sub_menu_items || [open];
  $("qqMenuBelow").replaceChildren(...entries.map((entry) => h("p", {}, h("b", {}, entry.name), h("span", {}, entry.send_message.trim()))));
  $("qqMenuBar").replaceChildren(...buttons.map((button) => h("button", {
    type: "button", "aria-pressed": String(button === open),
    onclick: () => {
      qqMenuOpen = button.name;
      drawQqMenuButtons(buttons);
      $("qqMenuBar").querySelector('[aria-pressed="true"]').focus();
    }
  }, button.name)));
}

function drawQqMenu({ menu }) {
  $("qqMenu").hidden = !menu.state;
  if (!menu.state) return;
  const [text, tone, ...actions] = menu.outdated_plugin
    ? ["AstrBot 里的插件是旧版。保存新的插件文件，重新安装一次就能用", "warn", ["保存插件文件", "secondary", savePlugin]]
    : {
        none: ["私聊窗口底部的菜单，还有私聊和群里的指令面板", "", ["放到 QQ 里", "", () => changeQqMenu(true)]],
        old: ["成员或指令有变化，更新以后 QQ 里才是新的", "warn", ["拿掉", "secondary", () => changeQqMenu(false)], ["更新", "", () => changeQqMenu(true)]],
        set: ["已经在 QQ 里了，点一下就会写好指令，再按发送", "ok", ["拿掉", "secondary", () => changeQqMenu(false)]]
      }[menu.state];
  $("qqMenuState").textContent = text;
  $("qqMenuState").dataset.tone = tone;
  $("qqMenuActions").replaceChildren(...actions.map(([label, kind, run]) => h("button", { type: "button", class: `btn ${kind}`.trim(), onclick: () => void run() }, label)));
  drawQqMenuButtons(menu.buttons);
}

function renderQq(data) {
  set.qq = data;
  followQqCopy(data);
  /* Drawing again would take the focus away from a button for nothing. */
  const now = JSON.stringify(data);
  if (now === qqShown) return;
  qqShown = now;
  const [text, tone] = qqConnection(data);
  drawQqPlace(data);
  drawQqCopy(data);
  drawQqTranslate(data);
  drawQqPhotos(data);
  drawQqMorning(data);
  document.querySelectorAll("[data-qq-command]").forEach((node) => { node.textContent = data.command; });
  $("qqState").textContent = text;
  $("qqState").dataset.tone = tone;
  $("qqRetry").hidden = data.connected || !(data.near || (data.remote && data.address));
  if ((!data.chats.length || (data.remote && !data.address)) && !$("qqGuide").dataset.seen) $("qqGuide").open = true;
  $("qqGuide").dataset.seen = "1";
  drawQqMenu(data);
  $("qqMediaSwitch").checked = data.send_media;
  $("qqChats").replaceChildren(...(data.chats.length
    ? data.chats.map((chat) => qqChat(chat, data))
    : [operationEmpty(`还没有会话订阅。在 QQ 里给机器人发送“${data.command} 订阅”，这里就会出现。`)]));
  const waiting = data.counts.waiting || 0;
  $("qqCount").textContent = waiting ? `还有 ${waiting} 条等待发送` : "";
  $("qqRecords").replaceChildren(...(data.records.length
    ? data.records.map(qqRecord)
    : [operationEmpty("还没有发送过消息。")]));
}

function connectQq() {
  $("qqPlugin").addEventListener("click", savePlugin);
  $("qqWhere").addEventListener("click", (event) => {
    const { where } = event.target.dataset;
    if (where && (where === "remote") !== set.qq?.remote) void changeQqPlace({ remote: where === "remote" });
  });
  $("qqAddress").addEventListener("change", () => void changeQqPlace({ address: $("qqAddress").value }));
  $("qqRetry").addEventListener("click", () => void retryQq());
  $("qqCopy").addEventListener("click", (event) => {
    const mode = event.target.dataset.copy;
    if (mode && mode !== set.qq?.copy.mode) void changeQq({ copy: mode });
  });
  $("qqTranslate").addEventListener("change", (event) => void changeQq({ translate: event.target.checked }));
  $("qqPhotos").addEventListener("click", (event) => {
    const { photos } = event.target.dataset;
    if (photos && photos !== set.qq?.photos) void changeQq({ photos });
  });
  $("qqMorning").addEventListener("change", () => void changeQq({ morning: $("qqMorning").value }));
  $("qqMediaSwitch").addEventListener("change", (event) => void changeQq({ send_media: event.target.checked }));
}
