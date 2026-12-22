/* The program's own pages: navigation, home, messages, album, blog and the
   window frame.  tools.js, loaded before this file, holds the picture studio
   and the Telegram and account settings. */

const WORLDS = {
  nogizaka: { name: "乃木坂46", other: "hinatazaka" },
  hinatazaka: { name: "日向坂46", other: "nogizaka" }
};
const WORLD_STORAGE = "sakamichimsg-world";
const TEXT_MODE_STORAGE = "sakamichimsg-text-mode";
const NICKNAME_STORAGE = "sakamichimsg-nickname";
const TIMELINE_PAGE = 40;
const ALBUM_PAGE = 90;
const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

const $ = (id) => document.getElementById(id);

const app = {
  world: "nogizaka",
  page: "home",
  members: [],
  connected: [],
  loaded: false,
  watch: null,
  blog: [],
  chat: null,
  textMode: "both",
  nickname: "",
  picking: false,
  picked: new Map(),
  album: null,
  viewer: null
};

/* ---------- small helpers ---------- */

function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name === "class") element.className = value;
    else if (name in element && name !== "list") element[name] = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

function monogram(name) {
  const letter = [...String(name || "坂").trim()][0] || "坂";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="#cdbbd3"/><text x="40" y="53" text-anchor="middle" font-family="sans-serif" font-size="36" font-weight="600" fill="#fff">${letter.replace(/[<&]/g, "")}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

function avatar(url, name) {
  const image = h("img", { class: "avatar", alt: "", loading: "lazy" });
  image.addEventListener("error", () => { image.src = monogram(name); }, { once: true });
  image.src = url || monogram(name);
  return image;
}

/* Everything the members publish is dated in Japan. */
const tokyoFormat = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23"
});

function tokyo(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  const parts = Object.fromEntries(tokyoFormat.formatToParts(date).map((part) => [part.type, part.value]));
  const day = `${parts.year}-${parts.month}-${parts.day}`;
  return {
    day,
    month: `${parts.year}年${Number(parts.month)}月`,
    time: `${parts.hour}:${parts.minute}`,
    hour: Number(parts.hour),
    label: `${Number(parts.month)}月${Number(parts.day)}日 ${WEEKDAYS[new Date(`${day}T00:00:00Z`).getUTCDay()]}`,
    year: parts.year
  };
}

function shortTime(value) {
  const then = tokyo(value);
  if (!then) return "";
  const now = tokyo(Date.now());
  if (then.day === now.day) return then.time;
  if (then.day === tokyo(Date.now() - 86400000).day) return `昨天 ${then.time}`;
  const [, month, day] = then.day.split("-").map(Number);
  return then.year === now.year ? `${month}/${day}` : `${then.year}/${month}/${day}`;
}

function dayLabel(value) {
  const then = tokyo(value);
  if (!then) return "";
  return then.year === tokyo(Date.now()).year ? then.label : `${then.year}年${then.label}`;
}

function clock(seconds) {
  if (!Number.isFinite(seconds)) return "--:--";
  const total = Math.max(0, Math.floor(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function personalText(text) {
  return app.nickname ? String(text).replaceAll("%%%", app.nickname) : String(text);
}

function peekText(message) {
  if (!message) return "还没有本地消息";
  const text = personalText(
    app.textMode === "original" ? message.text : message.translation_zh || message.text
  ).trim();
  if (text) return text;
  return { photo: "[照片]", video: "[视频]", audio: "[语音]" }[message.type] || "";
}

function toast(text, tone = "") {
  const note = h("div", { class: `toast ${tone}` }, text);
  $("toasts").append(note);
  window.setTimeout(() => note.remove(), tone === "error" ? 6000 : 3200);
}

function askDialog({ title, body, ok = "确定" }) {
  const dialog = $("dialog");
  $("dialogTitle").textContent = title;
  $("dialogBody").replaceChildren(...[body].flat());
  $("dialogOk").textContent = ok;
  return new Promise((resolve) => {
    dialog.returnValue = "cancel";
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
    dialog.showModal();
  });
}

function appConfirm(text) {
  return askDialog({ title: "请确认", body: text, ok: "继续" });
}

function post(path, body = {}) {
  return localApi(path, { method: "POST", body: JSON.stringify(body) });
}

function press(container, attribute, value) {
  container.querySelectorAll("button").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset[attribute] === value));
  });
}

/* ---------- navigation ---------- */

function showTab(group, name) {
  document.querySelectorAll(`[data-tabs="${group}"] button`).forEach((button) => {
    button.setAttribute("aria-current", String(button.dataset.tab === name));
  });
  document.querySelectorAll(`[data-tab-of="${group}"]`).forEach((panel) => {
    panel.hidden = panel.dataset.tab !== name;
  });
  if (group === "blog" && name === "layout" && !$("blogStudioFrame").src) {
    $("blogStudioFrame").src = $("blogStudioFrame").dataset.src;
  }
}

function goTo(page, tab = "") {
  stopMedia();
  app.page = page;
  document.body.dataset.page = page;
  document.querySelectorAll(".page").forEach((section) => {
    section.hidden = section.dataset.page !== page;
  });
  document.querySelectorAll(".rail nav [data-goto]").forEach((button) => {
    if (button.dataset.goto === page) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  if (tab) showTab(page, tab);
  if (page === "home") void renderHome();
  if (page === "album") void openAlbum();
  if (page === "blog") void refreshBlogShelf();
  if (page === "messages" && app.chat) markChatRead();
}

function setWorld(world) {
  if (!WORLDS[world]) return;
  const changed = app.world !== world;
  app.world = world;
  localStorage.setItem(WORLD_STORAGE, world);
  document.body.dataset.world = world;
  document.querySelectorAll("[data-world-choice]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.worldChoice === world));
  });
  if (!changed) return;
  closeChat();
  app.album = null;
  if (els.messageService.value !== world) {
    els.messageService.value = world;
    els.messageService.dispatchEvent(new Event("change"));
  }
  renderMembers();
  if (app.page === "home") void renderHome();
  if (app.page === "album") void openAlbum();
}

const worldMembers = () => app.members.filter((member) => member.service_id === app.world);

/* ---------- library state ---------- */

async function refreshLibrary() {
  const data = await localApi("/api/library");
  const before = JSON.stringify([app.members, app.connected]);
  app.members = data.members;
  app.connected = data.connected;
  app.loaded = true;
  $("notifySwitch").checked = data.notifications;
  if (before === JSON.stringify([app.members, app.connected])) return;
  renderMembers();
  if (app.page === "home") await renderHome();
  if (app.chat && !app.chat.query && !app.chat.hasNewer) await loadNewer();
}

function renderReceiving() {
  const chip = $("receivingChip");
  const status = app.watch;
  if (!status) return;
  const enabled = Boolean(status.settings?.enabled);
  const services = Object.values(status.services || {});
  const failing = services.filter((service) => ["error", "token_expired"].includes(service.state));
  const listening = services.some((service) => service.state === "ok");
  chip.classList.toggle("on", enabled && listening && !failing.length);
  chip.classList.toggle("warn", enabled && (failing.length > 0 || !listening));
  chip.lastElementChild.textContent = !enabled
    ? "自动接收已关闭"
    : failing.length
      ? "接收遇到问题"
      : listening
        ? "正在接收新消息"
        : app.connected.length ? "准备接收" : "登录后开始接收";
  const toggle = $("receiveSwitch");
  if (!toggle.disabled) toggle.checked = enabled;
}

async function setReceiving(enabled) {
  const toggle = $("receiveSwitch");
  toggle.disabled = true;
  try {
    app.watch = await post("/api/watch/receive", { enabled });
    renderReceiving();
    toast(enabled ? "已打开，新消息会自动保存到这台电脑" : "已停止自动接收");
  } catch (error) {
    toast(error.message, "error");
  } finally {
    toggle.disabled = false;
    renderReceiving();
    if (app.page === "home") void renderHome();
  }
}

/* ---------- home ---------- */

function memberName(message) {
  return app.members.find(
    (member) => member.service_id === message.service_id && member.group_id === message.group_id
  );
}

function slopeArt() {
  const art = document.querySelector(".rail .slope").cloneNode(true);
  return art;
}

function login(world, button) {
  void requestTokenMaintenance(world, button, "login");
  toast("请在弹出的窗口里登录，完成后关闭那个窗口");
}

function renderWelcome() {
  const world = WORLDS[app.world];
  const connected = app.connected.includes(app.world);
  const receiving = Boolean(app.watch?.settings?.enabled);
  const button = connected
    ? h("button", { type: "button", class: "btn", onclick: () => void setReceiving(true) }, "开始接收消息")
    : h("button", { type: "button", class: "btn", onclick: (event) => login(app.world, event.currentTarget) }, `登录${world.name} Message`);
  const waiting = connected && receiving;
  return h("section", { class: "welcome" },
    h("div", { class: "sun" }),
    slopeArt(),
    h("h1", {}, waiting ? "一切就绪，等第一条消息到来" : connected ? "登录好了" : "把每一条消息，留在自己身边"),
    h("p", {}, waiting
      ? "新消息会自动出现在这里。想看以前的，可以打开成员，点右上角的时钟补抓。"
      : connected
        ? "打开自动接收后，已订阅成员的文字、照片、视频和语音会保存到这台电脑，随时可以翻看。"
        : `用你自己的${world.name} Message 账号登录，已订阅的成员就会出现在这里。登录一次就好。`),
    waiting ? null : button
  );
}

function messageNote(message) {
  const member = memberName(message);
  const media = message.type !== "text" && message.type !== "audio" && (message.thumbnail_url || (message.type === "photo" && message.file_url));
  return h("button", { type: "button", class: "note", onclick: () => void openChat(member, message.id) },
    avatar(member?.avatar_url, member?.name),
    h("span", {},
      h("span", { class: "who" }, h("b", { lang: "ja" }, member?.name || ""), h("time", {}, shortTime(message.published_at))),
      h("span", { class: "words" }, peekText(message))
    ),
    media ? h("img", { class: "thumb", src: media, alt: "", loading: "lazy" }) : null
  );
}

function greetingText() {
  const hour = new Date().getHours();
  const hello = hour < 5 ? "夜深了" : hour < 11 ? "早上好" : hour < 14 ? "中午好" : hour < 18 ? "下午好" : "晚上好";
  return app.nickname ? `${hello}，${app.nickname}` : hello;
}

async function renderHome() {
  const world = app.world;
  const members = worldMembers();
  if (!app.loaded) return;
  const archived = members.reduce((sum, member) => sum + member.count, 0);
  const home = $("home");
  if (!archived) {
    home.replaceChildren(renderWelcome(), ...(members.length ? [faces(members)] : []));
    return;
  }
  const [recent, photos] = await Promise.all([
    localApi(`/api/library/messages?service=${world}&limit=7`),
    localApi(`/api/library/messages?service=${world}&kind=photo,video&limit=9`)
  ]);
  if (world !== app.world) return;
  const unread = members.reduce((sum, member) => sum + member.unread, 0);
  const pictures = members.reduce((sum, member) => sum + member.counts.photo, 0);
  const today = tokyo(Date.now());
  const wall = photos.messages.reverse();
  const receiving = Boolean(app.watch?.settings?.enabled);
  home.replaceChildren(...[
    h("header", { class: "greeting" },
      h("div", {},
        h("h1", {}, unread ? `${greetingText()}，有 ${unread} 条新消息` : greetingText()),
        h("p", {}, `东京现在是${today.label} ${today.time}。这里收着 ${archived} 条消息、${pictures} 张照片。`)
      ),
      app.watch && !receiving
        ? h("button", { type: "button", class: "btn", onclick: () => void setReceiving(true) }, "开始自动接收")
        : null
    ),
    faces(members),
    h("div", { class: "home-columns" },
      h("section", { class: "home-block" },
        h("header", {}, h("h2", {}, "最新消息"), h("button", { type: "button", class: "link", onclick: () => goTo("messages") }, "全部消息")),
        h("div", {}, recent.messages.reverse().map(messageNote))
      ),
      h("div", {},
        wall.length ? h("section", { class: "home-block" },
          h("header", {}, h("h2", {}, "最近的照片"), h("button", { type: "button", class: "link", onclick: () => goTo("album") }, "打开相册")),
          h("div", { class: "photo-wall" }, wall.map((message, index) => mediaTile(message, () => openViewer(wall, index))))
        ) : null,
        world === "nogizaka" && app.blog.length ? h("section", { class: "home-block" },
          h("header", {}, h("h2", {}, "新博客"), h("button", { type: "button", class: "link", onclick: () => goTo("blog", "read") }, "全部博客")),
          h("div", {}, app.blog.slice(0, 4).map((entry) => h("button", {
            type: "button", class: "blog-line",
            onclick: () => { goTo("blog", "read"); void openArticle(entry.entry_id); }
          }, h("b", { lang: "ja" }, entry.title || "无题"), h("span", { lang: "ja" }, `${entry.member_name} · ${shortTime(entry.published) || entry.published}`))))
        ) : null
      )
    )
  ].filter(Boolean));
}

function faces(members) {
  return h("div", { class: "faces" }, members.map((member) =>
    h("button", { type: "button", class: `face ${member.unread ? "fresh" : ""}`, onclick: () => void openChat(member) },
      h("span", { class: "ring" }, avatar(member.avatar_url, member.name),
        member.unread ? h("b", { class: "badge" }, member.unread > 99 ? "99+" : String(member.unread)) : null),
      h("span", { lang: "ja" }, member.name)
    )
  ));
}

/* ---------- members ---------- */

function renderMembers() {
  const needle = $("memberFilter").value.replace(/\s/g, "").toLowerCase();
  const members = worldMembers();
  const shown = members.filter((member) => member.name.replace(/\s/g, "").toLowerCase().includes(needle));
  $("memberList").replaceChildren(...shown.map((member) =>
    h("button", {
      type: "button", class: "member", role: "option",
      "aria-selected": String(app.chat?.member.group_id === member.group_id),
      onclick: () => void openChat(member)
    },
      avatar(member.avatar_url, member.name),
      h("b", { lang: "ja" }, member.name),
      h("time", {}, member.latest ? shortTime(member.latest.published_at) : ""),
      h("span", { class: "peek" }, peekText(member.latest)),
      member.unread ? h("b", { class: "badge" }, member.unread > 99 ? "99+" : String(member.unread)) : null
    )
  ));
  if (!shown.length) {
    $("memberList").append(h("p", { class: "timeline-note" }, members.length ? "没有这个名字" : "登录并开始接收后，成员会出现在这里"));
  }
  const unread = members.reduce((sum, member) => sum + member.unread, 0);
  $("unreadBadge").hidden = !unread;
  $("unreadBadge").textContent = unread > 99 ? "99+" : String(unread);
}

/* ---------- timeline ---------- */

function closeChat() {
  stopPicking();
  app.chat = null;
  $("chatHead").hidden = true;
  $("selectBar").hidden = true;
  $("toLatest").hidden = true;
  $("chatBlank").hidden = false;
  $("timeline").replaceChildren();
}

async function openChat(member, messageId = 0) {
  if (!member) return;
  if (app.page !== "messages") goTo("messages");
  stopMedia();
  stopPicking();
  app.chat = {
    member, query: "", messages: [], senders: {}, hasOlder: false, hasNewer: false,
    loading: false, found: messageId, unreadFrom: member.unread
  };
  $("chatSearch").value = "";
  $("chatBlank").hidden = true;
  $("chatHead").hidden = false;
  $("chatName").textContent = member.name;
  $("chatAvatar").src = member.avatar_url || monogram(member.name);
  $("chatAvatar").onerror = () => { $("chatAvatar").onerror = null; $("chatAvatar").src = monogram(member.name); };
  renderChatCount();
  renderMembers();
  await loadTimeline(messageId ? { around: messageId } : {});
}

function renderChatCount() {
  const { member } = app.chat;
  const parts = [
    `${member.count} 条消息`,
    member.counts.photo && `${member.counts.photo} 张照片`
  ].filter(Boolean);
  $("chatCount").textContent = member.count ? parts.join(" · ") : "还没有本地消息";
}

function timelineQuery(chat, options) {
  const query = new URLSearchParams({
    service: chat.member.service_id, group: chat.member.group_id, limit: TIMELINE_PAGE, ...options
  });
  if (chat.query) query.set("q", chat.query);
  return `/api/library/messages?${query}`;
}

async function loadTimeline(options = {}) {
  const chat = app.chat;
  if (!chat) return;
  if (!chat.member.count) {
    $("timeline").replaceChildren(h("div", { class: "empty-note" },
      h("p", {}, "这位成员的消息还没有保存到本机。"),
      h("button", { type: "button", class: "btn", onclick: () => void fetchHistory() }, "补抓以前的消息")));
    return;
  }
  chat.loading = true;
  try {
    const data = await localApi(timelineQuery(chat, options));
    if (chat !== app.chat) return;
    chat.messages = data.messages;
    chat.senders = data.members || {};
    chat.hasOlder = data.has_older;
    chat.hasNewer = data.has_newer;
    drawTimeline();
    const timeline = $("timeline");
    const found = timeline.querySelector(".found");
    if (found) found.scrollIntoView({ block: "center" });
    else timeline.scrollTop = timeline.scrollHeight;
    markChatRead();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    chat.loading = false;
  }
}

async function loadOlder() {
  const chat = app.chat;
  if (!chat || chat.loading || !chat.hasOlder || !chat.messages.length) return;
  chat.loading = true;
  try {
    const data = await localApi(timelineQuery(chat, { before: chat.messages[0].id }));
    if (chat !== app.chat) return;
    chat.messages = [...data.messages, ...chat.messages];
    chat.hasOlder = data.has_older;
    const timeline = $("timeline");
    const fromBottom = timeline.scrollHeight - timeline.scrollTop;
    drawTimeline();
    timeline.scrollTop = timeline.scrollHeight - fromBottom;
  } finally {
    chat.loading = false;
  }
}

async function loadNewer() {
  const chat = app.chat;
  const last = chat?.messages.at(-1);
  if (!chat || chat.loading) return;
  const current = app.members.find(
    (member) => member.service_id === chat.member.service_id && member.group_id === chat.member.group_id
  );
  if (current) chat.member = current;
  if (!last) {
    if (current?.count) await loadTimeline();
    return;
  }
  chat.loading = true;
  try {
    const data = await localApi(timelineQuery(chat, { after: last.id }));
    if (chat !== app.chat) return;
    chat.hasNewer = data.has_newer;
    renderChatCount();
    if (!data.messages.length) return;
    const timeline = $("timeline");
    const atEnd = timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight < 80;
    const position = timeline.scrollTop;
    chat.messages = [...chat.messages, ...data.messages];
    drawTimeline();
    timeline.scrollTop = atEnd && !chat.hasNewer ? timeline.scrollHeight : position;
    markChatRead();
  } finally {
    chat.loading = false;
  }
}

function markChatRead() {
  const chat = app.chat;
  if (!chat || app.page !== "messages" || chat.hasNewer || document.hidden) return;
  const member = app.members.find(
    (item) => item.service_id === chat.member.service_id && item.group_id === chat.member.group_id
  );
  if (!member?.unread) return;
  member.unread = 0;
  renderMembers();
  void post("/api/library/read", { service_id: member.service_id, group_id: member.group_id }).catch(() => {});
}

function drawTimeline() {
  const chat = app.chat;
  const timeline = $("timeline");
  const nodes = [];
  if (!chat.messages.length) {
    nodes.push(h("p", { class: "timeline-note" }, chat.query ? `没有找到“${chat.query}”` : "还没有消息"));
  } else if (!chat.hasOlder) {
    nodes.push(h("p", { class: "timeline-note" }, chat.query ? "以上是全部结果" : "本机保存的最早一条"));
  }
  let day = "";
  for (const message of chat.messages) {
    const current = tokyo(message.published_at)?.day || "";
    if (current !== day) {
      day = current;
      nodes.push(h("div", { class: "day" }, h("span", {}, dayLabel(message.published_at))));
    }
    nodes.push(letterNode(message));
  }
  timeline.replaceChildren(...nodes);
  $("toLatest").hidden = !chat.hasNewer;
}

function letterNode(message) {
  const chat = app.chat;
  const sender = chat.senders[message.member_id] || {};
  const name = sender.name || chat.member.name;
  const body = h("div", { class: "letter-body selectable" });
  if (message.type === "photo" || message.type === "video") {
    const preview = message.type === "photo" ? message.file_url : message.thumbnail_url;
    body.append(h("button", {
      type: "button", class: `media ${preview ? "" : "blank"}`,
      "aria-label": message.type === "photo" ? "放大照片" : "播放视频",
      onclick: () => openChatMedia(message)
    },
      preview ? h("img", { src: preview, alt: "", loading: "lazy" }) : null,
      message.type === "video" ? h("span", { class: "mark" }, icon("play")) : null
    ));
  } else if (message.type === "audio") {
    body.append(soundBar(message.file_url));
  }
  body.append(...textParagraphs(message));
  const node = h("article", { class: `letter ${chat.found === message.id ? "found" : ""} ${app.picked.has(message.id) ? "picked" : ""}` },
    avatar(sender.avatar_url || chat.member.avatar_url, name),
    h("div", { class: "who" }, h("b", { lang: "ja" }, name), h("time", {}, tokyo(message.published_at)?.time || "")),
    body.childNodes.length ? body : null,
    h("div", { class: "letter-tools" },
      message.text ? toolButton("copy", "复制文字", () => void copyMessage(message)) : null,
      message.text && !message.translation_zh ? toolButton("translate", "翻译这条", (button) => void translateMessage(message, button)) : null,
      toolButton("studio", "做成图片", () => sendToStudio([message]))
    )
  );
  node.addEventListener("click", () => { if (app.picking) pick(message, node); });
  return node;
}

function toolButton(name, label, action) {
  return h("button", {
    type: "button", class: "icon-button", title: label, "aria-label": label,
    onclick: (event) => { event.stopPropagation(); action(event.currentTarget); }
  }, icon(name));
}

function textParagraphs(message) {
  const original = personalText(message.text).trim();
  const translation = personalText(message.translation_zh).trim();
  const showOriginal = original && (app.textMode !== "translation" || !translation);
  const showTranslation = translation && app.textMode !== "original";
  return [
    showOriginal ? h("p", { class: "ja", lang: "ja" }, original) : null,
    showTranslation ? h("p", { class: "zh" }, translation) : null
  ].filter(Boolean);
}

async function copyMessage(message) {
  const parts = textParagraphs(message).map((paragraph) => paragraph.textContent);
  await navigator.clipboard.writeText(parts.join("\n\n"));
  toast("已复制");
}

async function translateMessage(message, button) {
  button.disabled = true;
  try {
    const data = await post("/api/library/translate", {
      service_id: message.service_id, group_id: message.group_id, message_id: message.id
    });
    message.translation_zh = data.translation_zh;
    const position = $("timeline").scrollTop;
    drawTimeline();
    $("timeline").scrollTop = position;
  } catch (error) {
    toast(error.message, "error");
    button.disabled = false;
  }
}

/* ---------- fetching older messages ---------- */

async function fetchHistory() {
  const chat = app.chat;
  if (!chat) return;
  const range = h("select", { "aria-label": "补抓范围" },
    h("option", { value: "7" }, "最近 7 天"),
    h("option", { value: "30", selected: true }, "最近 30 天"),
    h("option", { value: "90" }, "最近 90 天"),
    h("option", { value: "365" }, "最近一年"),
    h("option", { value: "3650" }, "全部"));
  const confirmed = await askDialog({
    title: "补抓以前的消息",
    body: [h("span", {}, `从${WORLDS[chat.member.service_id].name} Message 重新获取${chat.member.name}的消息、照片和视频，保存到这台电脑。范围越大，需要的时间越长。`), range],
    ok: "开始补抓"
  });
  if (!confirmed) return;
  const button = $("chatHistory");
  button.disabled = true;
  let from = new Date(Date.now() - Number(range.value) * 86400000).toISOString();
  let total = 0;
  let failures = 0;
  try {
    toast(`正在补抓${chat.member.name}的消息…`);
    while (from) {
      const data = await post("/api/library/history", {
        service_id: chat.member.service_id, group_id: chat.member.group_id, updated_from: from
      });
      total += data.count;
      failures += data.media_failures;
      from = data.next_from;
      if (from) toast(`已保存 ${total} 条，继续补抓…`);
      await refreshLibrary();
    }
    toast(`补抓完成，共 ${total} 条${failures ? `，${failures} 个媒体文件没有下载成功` : ""}`);
    if (chat === app.chat) {
      chat.member = app.members.find(
        (member) => member.service_id === chat.member.service_id && member.group_id === chat.member.group_id
      ) || chat.member;
      renderChatCount();
      await loadTimeline();
    }
  } catch (error) {
    toast(`补抓中断：${error.message}`, "error");
  } finally {
    button.disabled = false;
  }
}

/* ---------- choosing messages for a picture ---------- */

function stopPicking() {
  app.picking = false;
  app.picked.clear();
  $("timeline").classList.remove("picking");
  $("selectBar").hidden = true;
  $("chatSelect").setAttribute("aria-pressed", "false");
  $("timeline").querySelectorAll(".picked").forEach((node) => node.classList.remove("picked"));
}

function startPicking() {
  app.picking = true;
  $("timeline").classList.add("picking");
  $("selectBar").hidden = false;
  $("chatSelect").setAttribute("aria-pressed", "true");
  renderPicked();
}

function renderPicked() {
  $("selectCount").textContent = app.picked.size ? `已选 ${app.picked.size} 条` : "点选要做成图片的消息";
  $("selectUse").disabled = !app.picked.size;
}

function pick(message, node) {
  if (app.picked.delete(message.id)) node.classList.remove("picked");
  else {
    app.picked.set(message.id, message);
    node.classList.add("picked");
  }
  renderPicked();
}

function sendToStudio(messages) {
  const chat = app.chat;
  const ordered = [...messages].sort((a, b) => a.published_at.localeCompare(b.published_at) || a.id - b.id);
  const converted = ordered.map((message) => convertImportedMessage(
    message, textParagraphs(message).map((paragraph) => paragraph.textContent).join("\n\n")
  )).filter(Boolean);
  if (!converted.length) {
    toast("选中的消息没有可以放进图片的内容", "error");
    return;
  }
  const sender = chat.senders[ordered[0].member_id] || {};
  state.memberName = els.memberName.value = sender.name || chat.member.name;
  state.avatarDataUrl = els.avatarPreview.src = sender.avatar_url || chat.member.avatar_url;
  state.messages = converted;
  resetEditor();
  renderAll();
  stopPicking();
  goTo("studio", "compose");
}

/* ---------- media ---------- */

let playing = null;

function stopMedia() {
  playing?.pause();
  playing = null;
}

/* Play button, position and time for one <audio> or <video>. */
function transport(media) {
  const button = h("button", { type: "button", "aria-label": "播放" }, icon("play"));
  const seek = h("input", { type: "range", class: "seek", min: 0, max: 1000, value: 0, "aria-label": "播放位置" });
  const time = h("time", {}, "0:00");
  const draw = () => {
    const share = media.duration ? media.currentTime / media.duration : 0;
    seek.value = String(share * 1000);
    seek.style.setProperty("--played", `${share * 100}%`);
    time.textContent = media.currentTime ? `${clock(media.currentTime)} / ${clock(media.duration)}` : clock(media.duration);
  };
  const toggle = () => (media.paused ? media.play().catch(() => toast("无法播放这个文件", "error")) : media.pause());
  button.addEventListener("click", (event) => { event.stopPropagation(); void toggle(); });
  seek.addEventListener("input", () => {
    if (media.duration) media.currentTime = (Number(seek.value) / 1000) * media.duration;
  });
  media.addEventListener("play", () => {
    if (playing && playing !== media) playing.pause();
    playing = media;
    button.replaceChildren(icon("pause"));
    button.setAttribute("aria-label", "暂停");
  });
  media.addEventListener("pause", () => {
    button.replaceChildren(icon("play"));
    button.setAttribute("aria-label", "播放");
  });
  for (const name of ["loadedmetadata", "timeupdate", "ended"]) media.addEventListener(name, draw);
  return { button, seek, time, toggle };
}

function soundBar(url) {
  const audio = h("audio", { src: url, preload: "metadata" });
  const { button, seek, time } = transport(audio);
  return h("div", { class: "sound-bar" }, button, seek, time);
}

function film(message) {
  const video = h("video", { src: message.file_url, poster: message.thumbnail_url, preload: "metadata", playsInline: true });
  const { button, seek, time, toggle } = transport(video);
  button.className = "icon-button";
  const mute = h("button", { type: "button", class: "icon-button", "aria-label": "静音" }, icon("sound"));
  mute.addEventListener("click", () => {
    video.muted = !video.muted;
    mute.replaceChildren(icon(video.muted ? "mute" : "sound"));
  });
  const box = h("div", { class: "film paused" }, video,
    h("div", { class: "film-bar" }, button, seek, time, mute,
      h("button", {
        type: "button", class: "icon-button", "aria-label": "全屏",
        onclick: () => void (document.fullscreenElement ? document.exitFullscreen() : box.requestFullscreen())
      }, icon("expand"))));
  video.addEventListener("click", () => void toggle());
  video.addEventListener("play", () => box.classList.remove("paused"));
  video.addEventListener("pause", () => box.classList.add("paused"));
  void video.play().catch(() => {});
  return box;
}

function mediaTile(message, open) {
  if (message.type === "audio") {
    return h("button", { type: "button", class: "tile sound", onclick: open },
      icon("sound"), h("span", { lang: "ja" }, memberName(message)?.name || ""), h("time", {}, shortTime(message.published_at)));
  }
  const preview = message.thumbnail_url || (message.type === "photo" ? message.file_url : "");
  return h("button", { type: "button", class: "tile", onclick: open, "aria-label": `${memberName(message)?.name || ""} ${shortTime(message.published_at)}` },
    preview ? h("img", { src: preview, alt: "", loading: "lazy" }) : null,
    message.type === "video" ? h("span", { class: "mark" }, icon("play")) : null);
}

function openChatMedia(message) {
  if (app.picking) return;
  const items = app.chat.messages.filter((item) => item.type === "photo" || item.type === "video");
  openViewer(items, items.indexOf(message));
}

function openViewer(items, index) {
  stopMedia();
  app.viewer = { items, index, focus: app.viewer?.focus || document.activeElement };
  const message = items[index];
  const member = memberName(message);
  const stage = $("viewerStage");
  if (message.type === "photo") stage.replaceChildren(h("img", { src: message.file_url, alt: "" }));
  else if (message.type === "video") stage.replaceChildren(film(message));
  else stage.replaceChildren(soundBar(message.file_url));
  $("viewerCaption").replaceChildren(
    h("small", { lang: "ja" }, `${member?.name || ""}　${dayLabel(message.published_at)} ${tokyo(message.published_at)?.time || ""}`),
    peekText({ ...message, type: "" }));
  $("viewerSave").href = message.file_url;
  $("viewerSave").download = `${member?.name || "message"}-${tokyo(message.published_at)?.day || ""}-${message.id}${/\.\w+$/.exec(message.file_url)?.[0] || ""}`;
  $("viewerPrev").hidden = index <= 0;
  $("viewerNext").hidden = index >= items.length - 1;
  if ($("viewer").hidden) {
    $("viewer").hidden = false;
    $("viewerClose").focus();
  }
}

function closeViewer() {
  stopMedia();
  $("viewer").hidden = true;
  $("viewerStage").replaceChildren();
  app.viewer?.focus?.focus?.();
  app.viewer = null;
}

function stepViewer(direction) {
  const next = app.viewer.index + direction;
  if (app.viewer.items[next]) openViewer(app.viewer.items, next);
}

/* ---------- album ---------- */

async function openAlbum() {
  const members = worldMembers().filter((member) => member.count);
  const select = $("albumMember");
  const keep = app.album?.group || "";
  select.replaceChildren(h("option", { value: "" }, "所有成员"), ...members.map((member) =>
    h("option", { value: String(member.group_id) }, member.name)));
  select.value = keep;
  await loadAlbum(app.album?.kind || "photo,video", keep);
}

async function loadAlbum(kind, group) {
  const album = { kind, group, items: [], hasOlder: false, loading: false };
  app.album = album;
  press($("albumKind"), "kind", kind);
  $("album").replaceChildren();
  $("albumScroll").scrollTop = 0;
  await moreAlbum(album);
}

async function moreAlbum(album = app.album) {
  if (!album || album.loading) return;
  album.loading = true;
  try {
    const query = new URLSearchParams({ service: app.world, kind: album.kind, limit: ALBUM_PAGE });
    if (album.group) query.set("group", album.group);
    if (album.items.length) query.set("before", album.items.at(-1).id);
    const data = await localApi(`/api/library/messages?${query}`);
    if (album !== app.album) return;
    album.items.push(...data.messages.reverse());
    album.hasOlder = data.has_older;
    drawAlbum(album);
  } catch (error) {
    if (album === app.album) toast(error.message, "error");
  } finally {
    album.loading = false;
  }
}

function drawAlbum(album) {
  if (!album.items.length) {
    $("album").replaceChildren(h("div", { class: "empty-note" }, "收到的照片、视频和语音会按月份排在这里"));
    return;
  }
  const nodes = [];
  let month = "";
  let grid = null;
  album.items.forEach((message, index) => {
    const current = tokyo(message.published_at)?.month || "日期未知";
    if (current !== month) {
      month = current;
      grid = h("div", { class: "album-grid" });
      nodes.push(h("h2", {}, month), grid);
    }
    grid.append(mediaTile(message, () => openViewer(album.items, index)));
  });
  $("album").replaceChildren(...nodes);
}

/* ---------- blog ---------- */

async function refreshBlogShelf() {
  try {
    const data = await localApi("/api/blog/status");
    app.blog = (data.entries || []).slice().sort((a, b) => new Date(b.published) - new Date(a.published));
    if (!$("blogShelf").querySelector(".article")) drawShelf(Boolean(data.settings?.enabled));
  } catch (error) {
    toast(error.message, "error");
  }
}

function drawShelf(monitoring) {
  $("blogShelf").replaceChildren(...(app.blog.length
    ? app.blog.map((entry) => h("button", { type: "button", class: "post", onclick: () => void openArticle(entry.entry_id) },
      h("span", { class: "by", lang: "ja" }, entry.member_name || "乃木坂46"),
      h("b", { lang: "ja" }, entry.title || "无题"),
      h("span", {}, dayLabel(entry.published) || entry.published)))
    : [h("div", { class: "empty-note" },
      h("p", {}, monitoring ? "正在留意新博客，抓到后会放在这里。" : "打开自动抓取后，乃木坂46 成员的新博客会翻译好放在这里。"),
      monitoring ? null : h("button", { type: "button", class: "btn", onclick: () => showTab("blog", "monitor") }, "去打开"))]));
}

async function openArticle(entryId) {
  let entry;
  try {
    entry = await localApi(`/api/blog/entry?id=${encodeURIComponent(entryId)}`);
  } catch (error) {
    toast(error.message, "error");
    return;
  }
  const mode = h("div", { class: "segmented", role: "group", "aria-label": "显示的语言" },
    h("button", { type: "button", "data-mode": "translation" }, "译文"),
    h("button", { type: "button", "data-mode": "original" }, "原文"));
  const content = h("div");
  const show = (name) => {
    press(mode, "mode", name);
    const japanese = name === "original";
    const text = japanese ? entry.body : entry.translation;
    content.replaceChildren(...text.split(/\[IMAGE_(\d+)\]/).map((part, index) => {
      if (index % 2) return entry.images[part] ? h("img", { src: entry.images[part], alt: "", loading: "lazy" }) : null;
      return part.trim() ? h("p", { class: japanese ? "ja" : "", lang: japanese ? "ja" : "zh-CN" }, part.trim()) : null;
    }).filter(Boolean));
  };
  $("blogShelf").replaceChildren(h("article", { class: "article" },
    h("header", {},
      h("div", { class: "toolbar" },
        h("button", { type: "button", class: "btn secondary", onclick: () => { $("blogShelf").replaceChildren(); void refreshBlogShelf(); } }, icon("back"), "返回"),
        entry.translation && entry.body ? mode : null,
        entry.link ? h("a", { href: entry.link, target: "_blank", rel: "noopener" }, "官网原文") : null),
      h("h2", { lang: "ja" }, entry.title || "无题"),
      entry.title_zh ? h("p", { style: "margin:0" }, entry.title_zh) : null,
      h("span", { class: "hint", lang: "ja" }, `${entry.member_name}　${dayLabel(entry.published) || entry.published}`)),
    entry.body || entry.translation ? content : h("div", { class: "empty-note" }, "这篇博客还没有抓取到本机，可以先看官网原文。")));
  if (entry.body || entry.translation) show(entry.translation ? "translation" : "original");
}

/* ---------- window frame ---------- */

function setMaximized(maximized) {
  document.body.classList.toggle("maximized", maximized);
  $("maximizeIcon").setAttribute("href", maximized ? "#i-restore" : "#i-max");
}

async function initializeDesktop() {
  const api = window.pywebview?.api;
  if (!api?.frame) return;
  $("openDataFolder").hidden = false;
  $("openDataFolder").addEventListener("click", () => void api.open_data_folder());
  const frame = await api.frame();
  if (!frame) return;
  setMaximized(frame.maximized);
  document.body.classList.add("framed");
  $("windowButtons").hidden = false;
  $("windowButtons").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) void api[button.dataset.window]();
  });
  $("titlebar").addEventListener("mousedown", (event) => {
    if (event.button !== 0 || event.target.closest("button")) return;
    const resizing = event.clientY < 5 && !document.body.classList.contains("maximized");
    if (event.detail === 2 && !resizing) void api.toggle_maximize();
    else void api.start_move(resizing);
  });
}

/* ---------- start ---------- */

function prepareFilePickers() {
  document.querySelectorAll('input[type="file"]').forEach((input) => {
    const name = h("span", {}, "还没有选择");
    const box = h("div", { class: "file-pick" });
    input.replaceWith(box);
    box.append(input, h("button", { type: "button", class: "btn secondary", onclick: () => input.click() }, "选择文件"), name);
    const draw = () => { name.textContent = input.files?.[0]?.name || "还没有选择"; };
    input.addEventListener("change", draw);
    /* The studio clears the field from code, which fires no event. */
    document.addEventListener("click", () => window.setTimeout(draw), { passive: true });
  });
}

function connectEvents() {
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-goto]");
    if (target) goTo(target.dataset.goto, target.dataset.gotoTab);
    const world = event.target.closest("[data-world-choice]");
    if (world) setWorld(world.dataset.worldChoice);
    const tab = event.target.closest("[data-tabs] button");
    if (tab) showTab(tab.parentElement.dataset.tabs, tab.dataset.tab);
  });
  document.addEventListener("keydown", (event) => {
    if (!app.viewer) {
      if (event.key === "Escape" && app.picking) stopPicking();
      return;
    }
    if (event.key === "Escape") closeViewer();
    if (event.target.matches?.("input")) return;
    if (event.key === "ArrowLeft") stepViewer(-1);
    if (event.key === "ArrowRight") stepViewer(1);
  });
  /* Pinch or Ctrl+wheel zooming belongs to a browser, not to this window. */
  document.addEventListener("wheel", (event) => { if (event.ctrlKey) event.preventDefault(); }, { passive: false });
  document.addEventListener("dragstart", (event) => event.preventDefault());

  $("memberFilter").addEventListener("input", renderMembers);
  $("textMode").addEventListener("click", (event) => {
    const mode = event.target.dataset.mode;
    if (!mode) return;
    app.textMode = mode;
    localStorage.setItem(TEXT_MODE_STORAGE, mode);
    press($("textMode"), "mode", mode);
    renderMembers();
    if (app.chat) drawTimeline();
  });
  let searchTimer = 0;
  $("chatSearch").addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      if (!app.chat) return;
      app.chat.query = $("chatSearch").value.trim();
      app.chat.found = 0;
      void loadTimeline();
    }, 250);
  });
  $("timeline").addEventListener("scroll", () => {
    const timeline = $("timeline");
    if (timeline.scrollTop < 400) void loadOlder();
    if (app.chat?.hasNewer && timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight < 400) void loadNewer();
  }, { passive: true });
  $("toLatest").addEventListener("click", () => { app.chat.found = 0; void loadTimeline(); });
  $("chatHistory").addEventListener("click", () => void fetchHistory());
  $("chatSelect").addEventListener("click", () => (app.picking ? stopPicking() : startPicking()));
  $("selectCancel").addEventListener("click", stopPicking);
  $("selectUse").addEventListener("click", () => sendToStudio([...app.picked.values()]));

  $("albumKind").addEventListener("click", (event) => {
    if (event.target.dataset.kind) void loadAlbum(event.target.dataset.kind, app.album?.group || "");
  });
  $("albumMember").addEventListener("change", () => void loadAlbum(app.album.kind, $("albumMember").value));
  $("albumScroll").addEventListener("scroll", () => {
    const box = $("albumScroll");
    if (app.album?.hasOlder && box.scrollHeight - box.scrollTop - box.clientHeight < 600) void moreAlbum();
  }, { passive: true });

  $("viewerClose").addEventListener("click", closeViewer);
  $("viewerPrev").addEventListener("click", () => stepViewer(-1));
  $("viewerNext").addEventListener("click", () => stepViewer(1));
  $("viewerStage").addEventListener("click", (event) => { if (event.target === $("viewerStage")) closeViewer(); });
  $("viewerLocate").addEventListener("click", () => {
    const message = app.viewer.items[app.viewer.index];
    closeViewer();
    void openChat(memberName(message), message.id);
  });

  $("receiveSwitch").addEventListener("change", (event) => void setReceiving(event.target.checked));
  $("notifySwitch").addEventListener("change", (event) => {
    void post("/api/library/notifications", { enabled: event.target.checked })
      .catch((error) => toast(error.message, "error"));
  });
  $("nickname").addEventListener("input", () => {
    app.nickname = $("nickname").value.trim();
    localStorage.setItem(NICKNAME_STORAGE, app.nickname);
    renderMembers();
    if (app.chat) drawTimeline();
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) markChatRead(); });
}

async function start() {
  connectEvents();
  prepareFilePickers();
  app.textMode = localStorage.getItem(TEXT_MODE_STORAGE) || "both";
  app.nickname = localStorage.getItem(NICKNAME_STORAGE) || "";
  $("nickname").value = app.nickname;
  press($("textMode"), "mode", app.textMode);
  for (const tabs of document.querySelectorAll("[data-tabs]")) {
    showTab(tabs.dataset.tabs, tabs.querySelector("button").dataset.tab);
  }
  setWorld(localStorage.getItem(WORLD_STORAGE) || "nogizaka");
  document.querySelector(`[data-world-choice="${app.world}"]`).setAttribute("aria-pressed", "true");
  if (window.pywebview?.api) void initializeDesktop();
  else window.addEventListener("pywebviewready", () => void initializeDesktop(), { once: true });
  try {
    const [watch, status] = await Promise.all([localApi("/api/watch/status"), localApi("/api/status")]);
    app.watch = watch;
    $("appVersion").textContent = status.version;
    await refreshBlogShelf();
    await refreshLibrary();
  } catch (error) {
    toast(error.message, "error");
  }
  renderReceiving();
  goTo("home");
  $("splash").classList.add("done");
  window.setInterval(() => void refreshLibrary().catch(() => {}), 5000);
}

void start();
