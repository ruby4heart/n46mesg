/* The program's own pages: navigation, home, messages, album and the
   window frame.  Loaded before this file: widgets.js with menus and other small
   parts, and tools.js with the picture studio and the Telegram and account
   settings. */

const WORLDS = {
  nogizaka: { name: "乃木坂46", other: "hinatazaka" },
  hinatazaka: { name: "日向坂46", other: "nogizaka" }
};
const TEXT_MODE_STORAGE = "sakamichimsg-text-mode";
const NICKNAME_STORAGE = "sakamichimsg-nickname";
const TIMELINE_PAGE = 40;
const ALBUM_PAGE = 90;
const COVER_PICTURES = 5;
const LAST_MEMBER_STORAGE = "sakamichimsg-last-member";
const PAGE_KEYS = ["home", "messages", "blog", "news", "memories", "studio", "settings"];
/* These two are tabs of the memories, next to the ones in memories.js. */
const INSIDE = { album: "memories", days: "memories" };
const MANY_MEMBERS = 8;
const SLIDE_SECONDS = 4.5;
const TOOLS_HIDE_AFTER = 2200;
const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

const $ = (id) => document.getElementById(id);

const app = {
  world: "nogizaka",
  page: "home",
  members: [],
  connected: [],
  loaded: false,
  day: "",
  watch: null,
  chat: null,
  textMode: "both",
  nickname: "",
  picking: false,
  picked: new Map(),
  album: null,
  photos: [],
  viewer: null,
  wallpaper: { supported: false, can_restore: false }
};

/* ---------- small helpers ---------- */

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

/* The site puts the subscriber's nickname at this mark; without one it reads like the notifications. */
function personalText(text) {
  const written = String(text);
  return written.replaceAll("%%%", app.nickname || (/[ぁ-ヶ]/.test(written) ? "あなた" : "你"));
}

function peekText(message) {
  if (!message) return "还没有本地消息";
  const text = personalText(
    app.textMode === "original" ? message.text : message.translation_zh || message.text
  ).trim();
  if (text) return text;
  const said = message.spoken?.length && message.type === "audio" ? message.spoken.map((line) => wordsOf(line).at(-1)).join(" ") : "";
  if (said) return `[语音] ${said}`;
  return { photo: "[照片]", video: "[视频]", audio: "[语音]" }[message.type] || "";
}

/* Whatever lies outside of an open dialog is behind it, so the notes go along with it. */
function placeToasts() {
  const box = $("toasts");
  const dialogs = [...document.querySelectorAll("dialog:modal")];
  const top = dialogs.find((dialog) => dialog.id === "dialog") || dialogs.at(-1) || document.body;
  if (box.parentElement !== top) {
    top.append(box);
    if (top === document.body) box.removeAttribute("popover"); else box.popover = "manual";
  }
  if (box.popover && !box.matches(":popover-open")) box.showPopover();
}

/* What only the machine says about a mistake is for its log. */
function plainWords(text) {
  if (/[\u3040-\u30ff\u4e00-\u9fff]/.test(text)) return text.length > 160 ? `${text.slice(0, 160)}…` : text;
  console.error(text);
  return "没有成功，请再试一次";
}

function toast(words, tone = "", action = null) {
  placeToasts();
  const text = tone === "error" ? plainWords(String(words)) : words;
  const note = h("div", { class: `toast ${tone}` }, text,
    action ? h("button", { type: "button", onclick: action.run }, action.label) : null);
  /* News replaces older news; only problems stay for their full time. */
  $("toasts").querySelectorAll(".toast:not(.error)").forEach((old) => old.remove());
  $("toasts").append(note);
  window.setTimeout(() => {
    note.classList.add("leaving");
    window.setTimeout(() => note.remove(), calm() ? 0 : 180);
  }, tone === "error" || action || text.length > 30 ? 6000 : 3200);
}

function askDialog({ title, body, ok = "确定", cancel = true }) {
  const dialog = $("dialog");
  $("dialogTitle").textContent = title;
  $("dialogBody").replaceChildren(...[body].flat());
  $("dialogOk").textContent = ok;
  $("dialogCancel").hidden = !cancel;
  $("dialogCancel").textContent = cancel === true ? "取消" : cancel;
  return new Promise((resolve) => {
    dialog.returnValue = "cancel";
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
    dialog.showModal();
    if (document.activeElement === $("dialogBody")) $("dialogOk").focus(); /* a long text takes the focus itself */
    $("dialogBody").scrollTop = 0; /* the first field or button may be far down */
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
  if (group === "studio") lookAtStudio();
}

/* The page for long pictures is loaded when it is first looked at, and later asks what has changed. */
function lookAtStudio() {
  const frame = $("blogStudioFrame");
  if (frame.closest("[data-tab-of]").hidden) return;
  if (!frame.src) frame.src = frame.dataset.src;
  else void frame.contentWindow.openWanted?.();
}

function goTo(wanted, tab = "") {
  const place = wanted === "memories" ? tab || memories.place : wanted;
  const page = INSIDE[place] ? place : wanted;
  const shown = INSIDE[page] || page;
  if (app.viewer) closeViewer();
  stopMedia();
  app.page = page;
  noteWay();
  document.querySelectorAll(".page").forEach((section) => {
    section.hidden = section.dataset.page !== shown;
  });
  document.querySelectorAll(".dock [data-goto]").forEach((button) => {
    if (button.dataset.goto === shown) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  if (shown === "memories") {
    memories.place = place;
    drawMemberChoice();
    showTab("memories", place);
  } else if (tab) showTab(page, tab);
  else if (page === "studio") lookAtStudio();
  shadeButtons();
  showPart(Boolean(INSIDE[wanted] || (tab && page === "settings"))); /* any other page begins with its list */
  if (page === "home") void renderHome();
  if (page === "album") void openAlbum();
  if (page === "days") void openDays();
  if (page === "memories") void (place === "meets" ? openMeets() : openMemories(place));
  if (page === "blog" || page === "news") void openSitePage(page);
  if (page === "settings") void refreshSettings().catch((error) => toast(error.message, "error"));
  if (page === "messages") {
    if (app.chat) markChatRead();
    else openLastChat();
  }
}

/* The member read last, so that the page never starts empty. */
function openLastChat() {
  if (!$("chatBlank").checkVisibility()) return; /* a telephone shows the members instead */
  const members = worldMembers().filter((member) => member.count);
  const last = localStorage.getItem(`${LAST_MEMBER_STORAGE}-${app.world}`);
  const member = members.find(({ group_id: id }) => String(id) === last) || members[0];
  if (member) void openChat(member);
}

function setWorld(world) {
  if (!WORLDS[world]) return;
  const changed = app.world !== world;
  app.world = world;
  localStorage.setItem(WORLD_STORAGE, world);
  document.body.dataset.world = world;
  tellGround();
  dressStudio($("blogStudioFrame").contentDocument);
  document.querySelectorAll("[data-world-choice]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.worldChoice === world));
  });
  $("worldName").textContent = WORLDS[world].name;
  drawOfficialButton();
  if (!changed) return;
  closeChat();
  resetDays();
  resetMemories();
  resetSite();
  app.album = null;
  if (els.messageService.value !== world) {
    els.messageService.value = world;
    els.messageService.dispatchEvent(new Event("change"));
  }
  renderMembers();
  if (!app.loaded) return;
  goTo(app.page, app.page === "memories" ? memories.place : "");
  if (app.page !== "blog" && app.page !== "news") void refreshSite(true).catch(() => {});
}

/* The window buttons float on whatever is below them. */
function shadeButtons() {
  const art = $("home").querySelector(".cover, .welcome");
  const onArt = app.page === "home" && Boolean(art) && $("homeScroll").scrollTop < art.offsetHeight - 34;
  document.body.classList.toggle("on-dark", onArt || Boolean(app.viewer) || guide.open || story.open);
}

const membersOf = (world) => app.members
  .filter((member) => member.service_id === world)
  .sort((a, b) => Number(b.pinned) - Number(a.pinned));
const worldMembers = () => membersOf(app.world);

/* ---------- library state ---------- */

async function refreshLibrary() {
  const [data, watch] = await Promise.all([localApi("/api/library"), localApi("/api/watch/status")]);
  app.watch = watch;
  renderReceiving();
  const before = JSON.stringify([app.members, app.connected, app.day]);
  const nextDay = Boolean(app.day) && app.day !== today();
  app.day = today();
  app.members = data.members;
  app.connected = data.connected;
  app.birthdays = data.birthdays || {};
  app.loaded = true;
  $("notifySwitch").checked = data.notifications;
  if (!$("quietHours").contains(document.activeElement)) showQuietHours(data.quiet_hours);
  if (before === JSON.stringify([app.members, app.connected, app.day])) return;
  renderMembers();
  if (app.page === "home") await renderHome();
  if (app.chat && !app.chat.query && !app.chat.hasNewer) await loadNewer();
  if (app.page === "days" && days.day === app.day && !days.query) await refreshDay();
  if (nextDay) await turnDay();
}

/* The window may stay open over midnight: whatever says "today" has to move on. */
async function turnDay() {
  for (const shelf of [site.blog, site.news]) {
    if (shelf.items?.length) drawArticles(shelf);
  }
  if (app.page === "days") drawMonth();
  if (app.page === "news" && site.view === "schedule") await loadPlan();
  if (app.page === "memories" && memories.place === "then") await openMemories();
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
  const [short, long] = !enabled
    ? ["未接收", "自动接收已关闭"]
    : failing.length
      ? ["有问题", "接收遇到问题，点这里查看"]
      : listening
        ? ["接收中", "正在接收新消息"]
        : app.connected.length ? ["准备中", "准备接收"] : ["未登录", "登录后开始接收"];
  chip.lastElementChild.textContent = short;
  chip.dataset.hint = long;
  chip.hidden = chip.classList.contains("on"); /* nothing to say while all is well */
  const toggle = $("receiveSwitch");
  if (!toggle.disabled) toggle.checked = enabled;
  $("receiveState").textContent = receivingState();
}

function showQuietHours(quiet) {
  $("quietSwitch").checked = quiet.enabled;
  $("quietHours").hidden = !quiet.enabled;
  for (const [id, time] of [["quietFrom", quiet.from], ["quietUntil", quiet.until]]) $(id).value = time;
}

async function setQuietHours() {
  try {
    const { quiet_hours: quiet } = await post("/api/library/notifications", {
      quiet_hours: { enabled: $("quietSwitch").checked, from: $("quietFrom").value, until: $("quietUntil").value }
    });
    showQuietHours(quiet);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* "pinned" keeps a member at the top, "muted" receives without a notification. */
async function flagMember(member, flag) {
  const wanted = !member[flag];
  try {
    await post("/api/library/member", { service_id: member.service_id, group_id: member.group_id, [flag]: wanted });
    await refreshLibrary();
    if (flag === "muted") toast(wanted ? `${member.name}的新消息照常接收，不再弹出通知` : `${member.name}的新消息会重新弹出通知`);
  } catch (error) {
    toast(error.message, "error");
  }
}

function renderStartup(startup) {
  $("startupSetting").hidden = !startup.supported;
  $("startupSwitch").checked = startup.enabled;
}

async function setStartup(enabled) {
  try {
    renderStartup(await post("/api/app/startup", { enabled }));
    toast(enabled ? "以后登录 Windows 后会自动在后台接收" : "不再随 Windows 启动");
  } catch (error) {
    $("startupSwitch").checked = !enabled;
    toast(error.message, "error");
  }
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
  const art = icon("slope");
  art.setAttribute("class", "slope");
  return art;
}

/* The newest pictures as slanted panels, with the greeting next to them. */
function cover(title, words, action, pictures, festive = false) {
  return h("header", { class: "cover", "data-drag": true },
    slopeArt(),
    festive ? h("div", { class: "confetti", "aria-hidden": "true" }, Array.from({ length: 16 }, () => h("i"))) : null,
    h("div", { class: "strips" }, pictures.map((message, index) => {
      const name = memberName(message)?.name || "";
      return Object.assign(h("button", { type: "button", class: "strip", "aria-label": `${name} ${shortTime(message.published_at)}`, onclick: () => openViewer(pictures, index) },
        h("img", { src: previewOf(message), alt: "" }),
        h("span", {}, h("b", { lang: "ja" }, name), shortTime(message.published_at))), { shown: message });
    })),
    h("div", { class: "cover-words" }, h("h1", {}, title), h("p", {}, words), action));
}

function renderWelcome() {
  const world = WORLDS[app.world];
  const connected = app.connected.includes(app.world);
  const receiving = Boolean(app.watch?.settings?.enabled);
  const button = connected
    ? h("button", { type: "button", class: "btn", onclick: () => void setReceiving(true) }, "开始接收消息")
    : h("button", { type: "button", class: "btn", onclick: () => openGuide(2) }, `登录${world.name} Message`);
  const waiting = connected && receiving;
  const more = site.overview?.blogs.length || site.overview?.news.length;
  return h("section", { class: `welcome ${more ? "with-more" : worldMembers().length ? "with-faces" : ""}`, "data-drag": true },
    h("div", { class: "sun" }),
    slopeArt(),
    h("h1", {}, waiting ? "一切就绪，等第一条消息到来" : connected ? "登录好了" : "把每一条消息，留在自己身边"),
    h("p", {}, waiting
      ? "新消息会自动出现在这里。想看以前的，可以打开成员，在右上角的菜单里补抓。"
      : connected
        ? "打开自动接收后，已订阅成员的文字、照片、视频和语音会保存到这台电脑，随时可以翻看。"
        : `用你自己的${world.name} Message 账号登录，已订阅的成员就会出现在这里。登录一次就好。`),
    waiting ? null : button
  );
}

function previewOf(message) {
  if (message.type !== "photo" && message.type !== "video") return "";
  return message.thumbnail_url || (message.type === "photo" ? message.file_url : "");
}

function messageNote(message) {
  const member = memberName(message);
  const media = previewOf(message);
  return h("button", { type: "button", class: "note", "data-message": message.id, onclick: () => void openChat(member, message.id) },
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
    const blocks = [blogBlock(), newsBlock(), upcomingBlock()].filter(Boolean);
    home.replaceChildren(renderWelcome(), ...(members.length || blocks.length ? [h("div", { class: "home" },
      members.length ? faces(members) : null,
      blocks.length ? h("div", { class: "home-columns" }, h("div", {}, blocks.slice(0, -1)), h("div", {}, blocks.at(-1))) : null)] : []));
    shadeButtons();
    return;
  }
  const [recent, photos, then] = await Promise.all([
    localApi(`/api/library/messages?service=${world}&limit=5`),
    localApi(`/api/library/messages?service=${world}&kind=photo,video&limit=${COVER_PICTURES}`),
    thenBlock()
  ]);
  if (world !== app.world) return;
  const unread = members.reduce((sum, member) => sum + member.unread - member.later, 0);
  const photoCount = members.reduce((sum, member) => sum + member.counts.photo, 0);
  const today = tokyo(Date.now());
  const pictures = photos.messages.reverse().filter(previewOf);
  app.photos = pictures;
  const fresh = members.filter((member) => member.unread > member.later);
  const receiving = Boolean(app.watch?.settings?.enabled);
  const button = (label, run) => h("button", { type: "button", class: "btn", onclick: run }, label);
  const born = birthdaysWithin(0, 0);
  home.replaceChildren(
    cover(
      born.length ? `今天是${born.map(birthdayName).join("、")}的生日`
        : unread ? `${greetingText()}，有 ${unread} 条新消息` : greetingText(),
      `东京时间 ${today.label} ${today.time}\n收着 ${archived} 条消息、${photoCount} 张照片`,
      app.watch && !receiving
        ? button("开始自动接收", () => void setReceiving(true))
        : fresh.length ? button("看新消息", () => void openChat(fresh[0])) : null,
      pictures,
      born.length > 0
    ),
    h("div", { class: "home" },
    faces(members),
    farewellBlock(),
    subscriptionBlock(members),
    h("div", { class: "home-columns" },
      h("div", {},
        h("section", { class: "home-block" },
          h("header", {}, h("h2", {}, "最新消息"), h("button", { type: "button", class: "link", onclick: () => goTo("messages") }, "全部消息")),
          h("div", { class: "lines" }, recent.messages.reverse().map(messageNote))
        ),
        blogBlock()
      ),
      h("div", {}, reviewBlock(members), upcomingBlock(), then)
    ))
  );
  shadeButtons();
}

function faces(members) {
  return h("div", { class: "faces" }, members.map((member) =>
    h("button", { type: "button", class: `face ${member.unread ? "fresh" : ""}`, "data-member": member.group_id, onclick: () => void openChat(member) },
      h("span", { class: "ring" }, avatar(member.avatar_url, member.name),
        member.unread ? h("b", { class: "badge" }, member.unread > 99 ? "99+" : String(member.unread)) : null),
      h("span", { lang: "ja" }, member.name)
    )
  ));
}

/* ---------- members ---------- */

function renderMembers() {
  const typed = $("memberFilter").value;
  const members = worldMembers();
  const shown = members.filter((member) => nameMatches(member, typed));
  $("memberSearchBox").hidden = members.length < MANY_MEMBERS;
  $("memberList").replaceChildren(...shown.map((member) =>
    h("button", {
      type: "button", class: "member", role: "option", "data-member": member.group_id,
      "aria-selected": String(app.chat?.member.group_id === member.group_id),
      onclick: () => void openChat(member)
    },
      avatar(member.avatar_url, member.name),
      h("b", { lang: "ja" }, member.name),
      h("time", {}, member.muted ? icon("quiet") : null, member.pinned ? icon("pin") : null,
        member.latest ? shortTime(member.latest.published_at) : ""),
      h("span", { class: "peek" }, peekText(member.latest)),
      member.unread ? h("b", { class: "badge" }, member.unread > 99 ? "99+" : String(member.unread)) : null
    )
  ));
  if (!shown.length) {
    $("memberList").append(h("p", { class: "timeline-note" }, members.length ? "没有这个名字" : "成员会出现在这里"));
  }
  drawChatBlank(members.length > 0);
  const unread = members.reduce((sum, member) => sum + member.unread, 0);
  $("unreadBadge").hidden = !unread;
  $("unreadBadge").textContent = unread > 99 ? "99+" : String(unread);
  offerNext();
}

/* ---------- timeline ---------- */

function closeChat() {
  stopPicking();
  closeBackdrop();
  app.chat = null;
  $("chatHead").hidden = true;
  $("selectBar").hidden = true;
  $("findBar").hidden = true;
  $("toLatest").hidden = $("toUnread").hidden = $("timeRuler").hidden = $("fetchStrip").hidden = true;
  $("chatBlank").hidden = false;
  $("timeline").replaceChildren();
}

/* `goingOn`: one member after the other, each from the first unread message. */
/* What the page says while no chat is open. */
function drawChatBlank(anybody) {
  const connected = app.connected.includes(app.world);
  const receiving = Boolean(app.watch?.settings?.enabled);
  const [words, label, run] = anybody ? ["选一位成员，看看发来的消息"]
    : !connected ? ["登录以后，已订阅的成员会出现在这里", `登录${WORLDS[app.world].name} Message`, () => openGuide(2)]
      : !receiving ? ["打开自动接收，成员的消息就会存到这里", "开始接收消息", () => void setReceiving(true)]
        : ["一切就绪，等第一条消息到来"];
  $("chatBlank").replaceChildren(icon("chat"), h("p", {}, words),
    ...(label ? [h("button", { type: "button", class: "btn", onclick: run }, label)] : []));
}

async function openChat(chosen, messageId = 0, goingOn = false) {
  if (!chosen) return;
  const member = app.members.find((one) => sameMember(one, chosen)) || chosen; /* it may have been read since */
  if (app.viewer) closeViewer();
  stopPicking();
  localStorage.setItem(`${LAST_MEMBER_STORAGE}-${member.service_id}`, String(member.group_id));
  app.chat = {
    member, query: "", messages: [], senders: {}, hasOlder: false, hasNewer: false,
    loading: false, found: messageId, unread: member.unread, fresh: member.unread - member.later, firstUnread: member.first_unread, goingOn
  };
  noteWay();
  closeBackdrop();
  dressChat();
  $("chatSearch").value = "";
  $("findBar").hidden = true;
  $("chatFind").setAttribute("aria-pressed", "false");
  if (app.page === "messages") stopMedia();
  else goTo("messages");
  showPart();
  $("chatBlank").hidden = true;
  $("chatHead").hidden = false;
  $("chatName").textContent = member.name;
  $("chatAvatar").src = member.avatar_url || monogram(member.name);
  $("chatAvatar").onerror = () => { $("chatAvatar").onerror = null; $("chatAvatar").src = monogram(member.name); };
  renderChatCount();
  renderMembers();
  drawFetching();
  void drawRuler();
  void readMail(app.chat);
  const from = messageId || (goingOn && member.first_unread);
  await loadTimeline(from ? { around: from } : {});
  if (goingOn) showLetter(letterOf(from), "start");
  offerUnread();
  tourOfChat();
}

function findInChat(open) {
  if (!app.chat || open !== $("findBar").hidden) {
    if (open) $("chatSearch").focus();
    return;
  }
  $("findBar").hidden = !open;
  $("chatFind").setAttribute("aria-pressed", String(open));
  if (open) {
    $("chatSearch").focus();
  } else if (app.chat.query) {
    $("chatSearch").value = app.chat.query = "";
    void loadTimeline();
  }
}

function renderChatCount() {
  const { member } = app.chat;
  const parts = [
    `${member.count} 条消息`,
    member.counts.photo && `${member.counts.photo} 张照片`,
    member.subscribed === false && "现在没有订阅"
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
    $("toLatest").hidden = true;
    $("timeline").replaceChildren(h("div", { class: "empty-note" }, isFetching(chat.member)
      ? h("p", {}, "正在补抓，文字收好以后就会出现在这里。")
      : h("p", {}, "这位成员的消息还没有保存到本机。"),
    isFetching(chat.member) ? null : h("button", { type: "button", class: "btn", onclick: () => void fetchHistory(chat.member) }, "补抓以前的消息")));
    return;
  }
  const turn = chat.turn = (chat.turn || 0) + 1; /* only the answer to the last question counts */
  chat.loading = true;
  try {
    const data = await localApi(timelineQuery(chat, options));
    if (chat !== app.chat || turn !== chat.turn) return;
    chat.messages = data.messages;
    chat.senders = { [chat.member.group_id]: data.members || {} };
    chat.hasOlder = data.has_older;
    chat.hasNewer = data.has_newer;
    drawTimeline();
    const timeline = $("timeline");
    const found = timeline.querySelector(".found");
    if (found) showLetter(found);
    else timeline.scrollTop = timeline.scrollHeight;
    markChatRead();
  } catch (error) {
    if (turn === chat.turn) toast(error.message, "error");
  } finally {
    if (turn === chat.turn) chat.loading = false;
  }
}

/* Moves the messages and nothing else.  One that is higher than the window begins at its top. */
function showLetter(letter, block = "center", behavior = "auto") {
  if (!letter) return;
  const timeline = $("timeline");
  const [own, all] = [letter.getBoundingClientRect(), timeline.getBoundingClientRect()];
  const room = all.height - own.height;
  timeline.scrollTo({ top: timeline.scrollTop + own.top - all.top - (block === "start" || room < 40 ? 16 : room / 2), behavior });
}

async function loadOlder() {
  const chat = app.chat;
  if (!chat || chat.loading || !chat.hasOlder || !chat.messages.length) return;
  const { turn } = chat;
  chat.loading = true;
  try {
    const data = await localApi(timelineQuery(chat, { before: chat.messages[0].id }));
    if (chat !== app.chat || turn !== chat.turn) return;
    chat.messages = [...data.messages, ...chat.messages];
    chat.hasOlder = data.has_older;
    const timeline = $("timeline");
    const fromBottom = timeline.scrollHeight - timeline.scrollTop;
    drawTimeline();
    timeline.scrollTop = timeline.scrollHeight - fromBottom;
  } catch (error) {
    if (turn === chat.turn) toast(error.message, "error");
  } finally {
    if (turn === chat.turn) chat.loading = false;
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
    /* Half of what is being fetched would look like all there is. */
    if (current?.count && !(isFetching(current) && past.job.stage === "messages")) await loadTimeline();
    return;
  }
  const { turn } = chat;
  chat.loading = true;
  try {
    const data = await localApi(timelineQuery(chat, { after: last.id }));
    if (chat !== app.chat || turn !== chat.turn) return;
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
    if (turn === chat.turn) chat.loading = false;
  }
}

function markChatRead() {
  const chat = app.chat;
  if (!chat || !$("timeline").checkVisibility() || chat.hasNewer || document.hidden) return;
  markRead(app.members.find(
    (item) => item.service_id === chat.member.service_id && item.group_id === chat.member.group_id
  ));
}

/* What the user marked to come back to stays, unless everything is meant. */
function markRead(member, everything = false) {
  if (!member || member.unread <= (everything ? 0 : member.later)) return;
  if (everything) member.later = member.first_later = 0;
  member.unread = member.later;
  member.first_unread = member.first_later;
  renderMembers();
  void post("/api/library/read", { service_id: member.service_id, group_id: member.group_id, everything }).catch(() => {});
  if (everything && sameMember(member, app.chat?.member)) {
    for (const message of app.chat.messages) message.later = false;
    $("timeline").querySelectorAll(".later-mark").forEach((mark) => mark.remove());
  }
}

async function setLater(message, later) {
  const show = (value) => {
    for (const copy of [message, ...copiesOf(message.id)]) copy.later = value;
    document.querySelectorAll(`.letter[data-message="${message.id}"] .msg-meta`).forEach((place) => {
      place.querySelector(".later-mark")?.remove();
      if (value) place.append(laterMark(message));
    });
  };
  show(later);
  try {
    await post("/api/library/later", { service_id: message.service_id, group_id: message.group_id, message_id: message.id, later });
    await refreshLibrary();
  } catch (error) {
    show(!later);
    toast(error.message, "error");
  }
}

const laterMark = (message) => h("button", {
  type: "button", class: "later-mark", title: "标为已读", onclick: (event) => { event.stopPropagation(); void setLater(message, false); }
}, "未读");
/* Heard or seen now, which is what it was marked for. */
const laterDone = (message) => { if (message?.later) void setLater(message, false); };

function drawTimeline() {
  const chat = app.chat;
  const timeline = $("timeline");
  const nodes = [];
  if (!chat.messages.length) {
    nodes.push(h("p", { class: "timeline-note" }, chat.query ? `没有找到“${chat.query}”` : "还没有消息"));
  } else if (!chat.hasOlder) {
    nodes.push(h("p", { class: "timeline-note" }, chat.query ? "以上是全部结果" : "本机保存的最早一条"));
  }
  nodes.push(...withMail(chat, (message) => letterNode(message, chat)));
  timeline.replaceChildren(...nodes);
  quietIfGone();
  $("toLatest").hidden = !chat.hasNewer;
  offerNext();
}

/* Who sent it: in a group chat that is one of several people. */
function senderOf(message, view) {
  const member = view.member || memberName(message) || {};
  const sender = view.senders[message.group_id]?.[message.member_id] || {};
  return { name: sender.name || member.name || "", avatar_url: sender.avatar_url || member.avatar_url || "" };
}

/* Photos that are still on the site: the small picture at once, the real one
   as soon as somebody stops to look at it. */
const letterPicture = (message) => (message.cached ? message.file_url : message.thumbnail_url || message.file_url);
const lookedAt = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) {
    window.clearTimeout(target.waiting);
    if (isIntersecting) target.waiting = window.setTimeout(() => void sharpen(target), 500);
  }
});

function fitLikeOriginal(image, url) {
  const scale = Math.min(268 / image.naturalWidth, 360 / image.naturalHeight);
  image.style.width = `${Math.round(image.naturalWidth * scale)}px`;
  image.dataset.original = url;
  lookedAt.observe(image);
}

async function sharpen(image) {
  lookedAt.unobserve(image);
  const original = h("img", { class: "media-img", alt: "", src: image.dataset.original });
  try {
    await original.decode();
    image.replaceWith(original);
  } catch { /* the small one stays */ }
}

/* The letters on the page that is open. */
const openLetters = () => ({ messages: app.chat, days: days.view, memories: memories.view })[app.page];

function redrawLetters() {
  const box = { favorites: $("favoriteScroll"), then: $("thenScroll") }[memories.tab];
  for (const [scroll, view, draw] of [
    [$("timeline"), app.chat, drawTimeline], [$("dayLetters"), days.view, drawDay], [box, memories.view, drawMemories]
  ]) {
    if (!view?.messages?.length) continue; /* what is written there instead stays */
    const position = scroll.scrollTop;
    draw();
    scroll.scrollTop = position;
  }
}

/* The same message may have been read into several pages. */
const loadedMessages = () => [
  openLetters()?.messages, app.viewer?.items, app.album?.items, app.photos,
  app.chat?.messages, days.view?.messages, memories.view?.messages
].flatMap((list) => list || []);
const messageOf = (id) => loadedMessages().find((message) => message.id === Number(id));
const copiesOf = (id) => loadedMessages().filter((message) => message.id === id);

/* The Message site's own layout, the same one that the studio exports.
   `view` is the open chat, or a day with the messages of several members. */
function letterNode(message, view) {
  const { name, avatar_url: face } = senderOf(message, view);
  const kind = message.type === "text" ? "text" : message.type === "audio" ? "audio" : "media";
  const bubble = h("div", { class: `bubble ${kind} selectable` });
  if (message.type === "photo") {
    bubble.append(mediaButton(message, "放大照片", letterPicture(message)));
  } else if (message.type === "video") {
    bubble.append(h("div", { class: "video-wrap" },
      mediaButton(message, "播放视频", message.thumbnail_url),
      h("span", { class: "play-mark" }),
      message.silent ? h("span", { class: "no-audio" }, "↘ 此视频无音频") : null));
  } else if (message.type === "audio") {
    bubble.append(...messageAudio(message, view));
  }
  const paragraphs = textParagraphs(message);
  if (kind === "text") bubble.append(...paragraphs);
  else if (paragraphs.length) bubble.append(h("div", { class: "media-caption" }, paragraphs));
  const dots = h("button", {
    type: "button", class: "dots", "aria-label": "更多操作", "aria-haspopup": "menu",
    onclick: (event) => {
      event.stopPropagation();
      menuBelow(dots, letterMenu(message));
    }
  }, "...");
  const heart = h("button", {
    type: "button", class: "heart", "aria-label": "收藏",
    onclick: (event) => { event.stopPropagation(); void toggleFavorite(message); }
  }, icon("heart"));
  drawHeart(heart, message.favorite);
  const picture = avatar(face, name);
  picture.className = "msg-avatar";
  const node = h("article", { "data-message": message.id, class: `msg letter ${view.found === message.id ? "found" : ""} ${app.picked.has(message.id) ? "picked" : ""}` },
    picture,
    h("div", {},
      h("div", { class: "msg-head" },
        h("div", { class: "msg-meta" },
          h("span", { class: "msg-name", lang: "ja" }, name),
          h("time", { class: "msg-time" }, messageTime(message.published_at)),
          message.later ? laterMark(message) : null),
        heart, dots),
      bubble.childNodes.length ? bubble : null));
  node.addEventListener("click", () => { if (app.picking) pick(message, node); });
  return node;
}

function mediaButton(message, label, preview) {
  const button = h("button", { type: "button", class: `media-open ${preview ? "" : "blank"}`, "aria-label": label, onclick: () => openChatMedia(message) });
  if (!preview) return button;
  const image = h("img", { class: "media-img", alt: "" });
  if (!message.cached) image.loading = "lazy";
  image.addEventListener("error", () => {
    button.classList.add("blank");
    button.replaceChildren(h("span", {}, message.cached ? "无法显示" : "没有缓存，登录后联网查看"));
  }, { once: true });
  if (message.type === "photo" && preview !== message.file_url) {
    image.addEventListener("load", () => fitLikeOriginal(image, message.file_url), { once: true });
  }
  image.src = preview;
  button.append(image);
  return button;
}

/* "5/26 18:03" as on the Message site; older years are named. */
function messageTime(value) {
  const then = tokyo(value);
  if (!then) return "";
  const [, month, day] = then.day.split("-").map(Number);
  return `${then.year === tokyo(Date.now()).year ? "" : `${then.year}/`}${month}/${day} ${then.time}`;
}

function textParagraphs(message, mode = app.textMode) {
  const original = personalText(message.text).trim();
  const translation = personalText(message.translation_zh).trim();
  const showOriginal = original && (mode !== "translation" || !translation);
  const showTranslation = translation && mode !== "original";
  return [
    showOriginal ? h("p", { class: "ja", lang: "ja" }, original) : null,
    showTranslation ? h("p", { class: "zh" }, translation) : null,
    ...(message.type === "video" ? saidInVideo(message, mode) : [])
  ].filter(Boolean);
}

const plainText = (message, mode) => textParagraphs(message, mode).map((paragraph) => paragraph.textContent).join("\n\n");

async function copyText(text) {
  try {
    await writeClipboard(text);
    toast("已复制");
  } catch { toast("没有复制成功，请再试一次", "error"); }
}

async function translateMessage(message, button = null) {
  if (button) button.disabled = true;
  else toast("正在翻译…");
  try {
    const data = await post("/api/library/translate", {
      service_id: message.service_id, group_id: message.group_id, message_id: message.id
    });
    message.translation_zh = data.translation_zh;
    redrawLetters();
  } catch (error) {
    toast(error.message, "error");
    if (button) button.disabled = false;
  }
}

/* ---------- choosing messages for a picture ---------- */

function stopPicking() {
  app.picking = false;
  app.picked.clear();
  $("timeline").classList.remove("picking");
  $("selectBar").hidden = true;
  $("timeline").querySelectorAll(".picked").forEach((node) => node.classList.remove("picked"));
}

function startPicking() {
  app.picking = true;
  $("timeline").classList.add("picking");
  $("selectBar").hidden = false;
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
  const ordered = [...messages].sort((a, b) => a.published_at.localeCompare(b.published_at) || a.id - b.id);
  const converted = ordered.map((message) => convertImportedMessage(message, plainText(message))).filter(Boolean);
  if (!converted.length) {
    toast("选中的消息没有可以放进图片的内容", "error");
    return;
  }
  const sender = senderOf(ordered[0], openLetters());
  state.memberName = els.memberName.value = sender.name;
  state.avatarDataUrl = els.avatarPreview.src = sender.avatar_url;
  state.messages = converted;
  resetEditor();
  renderAll();
  stopPicking();
  goTo("studio", "compose");
}

/* ---------- media ---------- */

let playing = null;

/* Except the voices that go on playing at the bottom. */
function stopMedia() {
  if (playing === player.audio) return;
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
    button.classList.add("playing");
    button.replaceChildren(icon("pause"));
    button.setAttribute("aria-label", "暂停");
  });
  media.addEventListener("pause", () => {
    button.classList.remove("playing");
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

/* The voice played last inside a message.  It goes on, with the same bar, when the page is drawn again. */
let heard = null;

/* The player of the Message site: a line to drag on, and a triangle below it. */
function messageAudio(message, view) {
  const same = heard && heard.id === message.id && heard.audio === playing && heard.page === app.page && view === openLetters();
  const { audio, bar } = same ? heard : newVoice(message);
  const lines = spokenLines(message, audio);
  return lines ? [bar, lines] : [bar];
}

/* Its message is not on the page any more, so nobody could stop it there. */
function quietIfGone() {
  if (heard && heard.audio === playing && heard.page === app.page && !heard.bar.isConnected) stopMedia();
}

function newVoice(message) {
  const audio = h("audio", { src: message.file_url, preload: message.cached ? "metadata" : "none" });
  const { button, seek, time } = transport(audio);
  button.className = "audio-play";
  time.className = "audio-time";
  const bar = h("div", { class: "audio-player" }, seek, button, time);
  audio.addEventListener("play", () => {
    heard = { id: message.id, page: app.page, audio, bar };
    laterDone(message);
  });
  return { audio, bar };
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
    const current = player.queue[player.index]?.id === message.id;
    return h("button", { type: "button", class: `tile sound ${current ? "playing" : ""}`, "data-message": message.id, "data-hint": "从这条开始连播", onclick: open },
      icon("sound"), h("span", { lang: "ja" }, memberName(message)?.name || ""), h("time", {}, shortTime(message.published_at)));
  }
  const preview = previewOf(message);
  return h("button", { type: "button", class: "tile", "data-message": message.id, onclick: open, "aria-label": `${memberName(message)?.name || ""} ${shortTime(message.published_at)}` },
    preview ? sitePicture(preview, FOR_LIST) : null,
    message.type === "video" ? h("span", { class: "mark" }, icon("play")) : null,
    message.favorite ? lovedMark() : null);
}

function openChatMedia(message) {
  if (app.picking) return;
  const media = (openLetters()?.messages || []).filter((item) => item.type === "photo" || item.type === "video");
  const items = media.includes(message) ? media : [message]; /* the page is being read again, so it lists others */
  openViewer(items, items.indexOf(message));
}

/* Where the pointer went down last: a picture grows out of that place. */
let touched = null;

const previewOnPage = (message) => (message.id && document.querySelector(`.page:not([hidden]) [data-message="${message.id}"] img:not(.avatar, .msg-avatar)`)) || touched;

/* From the small picture on the page to the large one, or the other way. */
function flight(node, small) {
  const from = small?.isConnected ? small.getBoundingClientRect() : null;
  const to = node.getBoundingClientRect();
  if (calm() || !from?.width || !to.width || from.bottom < 0 || from.top > innerHeight) return null;
  const scale = Math.max(from.width / to.width, from.height / to.height);
  const cut = [(to.height - from.height / scale) / 2, (to.width - from.width / scale) / 2].map((value) => `${Math.max(0, value)}px`).join(" ");
  const middle = (box) => [box.left + box.width / 2, box.top + box.height / 2];
  const [[x, y], [endX, endY]] = [middle(from), middle(to)];
  return [
    { transform: `translate(${x - endX}px, ${y - endY}px) scale(${scale})`, clipPath: `inset(${cut} round ${8 / scale}px)` },
    { transform: "none", clipPath: "inset(0px 0px round 8px)" }
  ];
}

const FLIGHT = { duration: 240, easing: "cubic-bezier(.2, .8, .25, 1)" };

async function growFrom(node, message) {
  const image = node.matches("img") ? node : null;
  if (image) await image.decode().catch(() => {});
  if (app.viewer?.items[app.viewer.index] !== message) return;
  const frames = flight(node, touched);
  if (frames) node.animate(frames, FLIGHT);
}

/* Back to where it came from. */
function leaveViewer() {
  const { items, index, slides } = app.viewer;
  const node = $("viewerStage").querySelector("img, .film");
  const frames = node && !slides ? flight(node, previewOnPage(items[index])) : null;
  if (!frames) { closeViewer(); return; }
  $("viewer").classList.add("closing");
  node.animate(frames.reverse(), { ...FLIGHT, duration: 190, fill: "forwards" }).onfinish = () => {
    if ($("viewer").classList.contains("closing")) closeViewer(); /* nothing else was opened meanwhile */
  };
}

function openViewer(items, index) {
  const opening = $("viewer").hidden;
  $("viewer").classList.remove("closing");
  stopMedia();
  window.clearTimeout(app.viewer?.timer);
  app.viewer = { items, index, focus: app.viewer?.focus || document.activeElement, slides: app.viewer?.slides || false, timer: 0 };
  const message = items[index];
  laterDone(message);
  const member = memberName(message);
  const node = message.type === "photo" ? h("img", { src: message.file_url, alt: "" })
    : message.type === "video" ? film(message) : soundBar(message.file_url);
  showInStage(node);
  drawHeart($("viewerHeart"), message.favorite);
  $("viewerHeart").hidden = Boolean(message.sent);
  $("viewerWallpaper").hidden = message.type !== "photo" || Boolean(message.sent);
  $("viewerSlides").disabled = items.length < 2;
  $("viewerLocate").hidden = Boolean(message.article);
  $("viewerCaption").replaceChildren(
    h("small", { lang: "ja" }, `${member?.name || message.author || ""}　${dayLabel(message.published_at)} ${tokyo(message.published_at)?.time || ""}`),
    peekText({ ...message, type: "" }));
  if (message.type === "video") drawFilmLines(message);
  $("viewerPrev").hidden = index <= 0;
  $("viewerNext").hidden = index >= items.length - 1;
  if ($("viewer").hidden) {
    $("viewer").hidden = false;
    $("viewer").focus();
  }
  shadeButtons();
  if (opening) void growFrom(node, message);
  if (app.viewer.slides) timeSlide(node);
}

/* While the slides run, one picture melts into the next. */
function showInStage(node) {
  const stage = $("viewerStage");
  if (!app.viewer.slides || !stage.children.length) {
    stage.replaceChildren(node);
    return;
  }
  const before = [...stage.children];
  stage.append(node);
  node.classList.add("appearing");
  before.forEach((old) => old.classList.add("leaving"));
  window.setTimeout(() => before.forEach((old) => old.remove()), 900);
}

/* The next one follows when this picture has been looked at, or has ended. */
async function timeSlide(node) {
  const viewer = app.viewer;
  const { items, index } = viewer;
  const proceed = () => {
    if (app.viewer !== viewer || !viewer.slides) return;
    if (items[index + 1]) stepViewer(1);
    else setSlides(false);
  };
  if (items[index].type === "video") {
    for (const end of ["ended", "error"]) node.querySelector("video").addEventListener(end, proceed, { once: true });
    return;
  }
  const next = items[index + 1];
  if (next?.type === "photo") new Image().src = next.file_url;
  await node.decode().catch(() => {});
  if (app.viewer === viewer && viewer.slides) viewer.timer = window.setTimeout(proceed, SLIDE_SECONDS * 1000);
}

function setSlides(on) {
  const { viewer } = app;
  if (!viewer || viewer.slides === on) return;
  viewer.slides = on;
  $("viewer").classList.toggle("slides", on);
  $("viewerSlides").setAttribute("aria-pressed", String(on));
  $("viewerSlides").dataset.hint = on ? "停止幻灯片（空格）" : "幻灯片（空格）";
  if (!on) {
    window.clearTimeout(viewer.timer);
    wakeViewer();
  } else if (viewer.items[viewer.index + 1]) {
    wakeViewer();
    void timeSlide($("viewerStage").lastElementChild);
  } else openViewer(viewer.items, 0);
}

/* The buttons step aside during the slides until the mouse moves again. */
let idle = 0;
function wakeViewer() {
  window.clearTimeout(idle);
  $("viewer").classList.remove("idle");
  if (app.viewer?.slides) idle = window.setTimeout(() => $("viewer").classList.toggle("idle", Boolean(app.viewer?.slides)), TOOLS_HIDE_AFTER);
}

async function setWallpaper(values) {
  const button = $("viewerWallpaper");
  button.disabled = true;
  if (!values.restore) toast("正在换壁纸…");
  try {
    app.wallpaper = await post("/api/app/wallpaper", values);
    if (values.restore) toast("已换回原来的壁纸");
    else toast("已设为桌面壁纸", "", { label: "换回原来的", run: () => void setWallpaper({ restore: true }) });
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

const mediaPlace = (message) => (message.article ? { article: message.article, number: message.number } : {
  service_id: message.service_id, group_id: message.group_id, message_id: message.id
});
const wallpaperOf = (message) => () => void setWallpaper(mediaPlace(message));

const MEDIA_NAMES = { photo: "照片", video: "视频", audio: "语音" };
const mediaName = (message) => `${memberName(message)?.name || message.author || "message"}-${tokyo(message.published_at)?.day || ""}-${message.number || message.id}`;

const originalUrl = (message) => message.article ? siteUrl("picture", { id: message.article, n: message.number, original: 1 })
  : message.original_url ? `${message.original_url}?original=1` : message.file_url;

/* A server's own clipboard is of no use; there the browser takes a photo, as the one kind that it knows. */
const canCopy = (message) => app.wallpaper.supported || (message.type === "photo" && Boolean(window.ClipboardItem && navigator.clipboard?.write));

async function asPng(url) {
  const reply = await fetch(url);
  if (!reply.ok) throw new Error("没有取到原图，请再试一次");
  const image = await createImageBitmap(await reply.blob());
  const canvas = h("canvas", { width: image.width, height: image.height });
  canvas.getContext("2d").drawImage(image, 0, 0);
  return new Promise((resolve) => { canvas.toBlob(resolve, "image/png"); });
}

/* As a file, so that a messenger or a folder takes it as well. */
let copying = null;

/* One after the other: what was asked for last is what can be pasted. */
async function copyMedia(message) {
  if (copying?.message === message) return;
  const before = copying?.done;
  const mine = copying = { message };
  mine.done = Promise.resolve(before).then(() => copyNow(message)).finally(() => { if (copying === mine) copying = null; });
  await mine.done;
}

async function copyNow(message) {
  const slow = window.setTimeout(() => toast("正在从官网取原文件…"), 500);
  try {
    if (app.wallpaper.supported) await post("/api/app/copy", { ...mediaPlace(message), name: mediaName(message) });
    else await navigator.clipboard.write([new ClipboardItem({ "image/png": asPng(originalUrl(message)) })]);
    toast(app.wallpaper.supported ? `已复制${MEDIA_NAMES[message.type]}，可以粘贴到聊天窗口或文件夹里` : "已复制照片，可以粘贴到聊天窗口里");
  } catch (error) {
    toast(error.name === "NotAllowedError" ? "浏览器没有允许复制，请再点一次，或用“保存照片”" : error.message, "error");
  } finally {
    window.clearTimeout(slow);
  }
}

function saveMedia(message) {
  if (message.sent) return saveMail(message.sent);
  const kind = message.article ? ".jpg" : /\.\w+$/.exec(message.original_url || message.file_url)?.[0] || "";
  saveFile(originalUrl(message), mediaName(message) + kind);
}

function closeViewer() {
  setSlides(false);
  stopMedia();
  $("viewer").hidden = true;
  $("viewer").classList.remove("closing");
  $("viewerStage").replaceChildren();
  app.viewer?.focus?.focus?.();
  app.viewer = null;
  shadeButtons();
}

function stepViewer(direction) {
  wakeViewer();
  const next = app.viewer.index + direction;
  if (app.viewer.items[next]) openViewer(app.viewer.items, next);
}

/* ---------- album ---------- */

async function openAlbum() {
  await loadAlbum(app.album?.kind || "photo,video");
}

async function loadAlbum(kind) {
  const album = { kind, group: memories.group, items: [], hasOlder: false, loading: false };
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
    $("album").replaceChildren(h("div", { class: "memory-empty" }, icon("photo"), h("h2", {}, "这里还是空的"),
      h("p", {}, "收到的照片、视频和语音会按月份排在这里。")));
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
    grid.append(mediaTile(message, () => {
      if (message.type === "audio") void playVoices(message, { group: album.group, newestFirst: true });
      else openViewer(album.items, index);
    }));
  });
  $("album").replaceChildren(...nodes);
}

/* ---------- menus ---------- */

function mediaMenu(message) {
  const name = MEDIA_NAMES[message.type];
  if (!name || !message.file_url) return [];
  return [
    canCopy(message) && { label: `复制${name}`, key: app.viewer ? "Ctrl+C" : "", run: () => void copyMedia(message) },
    { label: `保存${name}…`, run: () => saveMedia(message) }
  ];
}

const chatOf = (message) => ({ label: "在消息里查看", run: () => void openChat(memberName(message), message.id) });

/* A photo of a blog, or one on the first page. */
function photoMenu(message) {
  const article = message.article && Object.values(site).find((shelf) => shelf?.article?.entry_id === message.article)?.article;
  return [
    ...mediaMenu(message), "-",
    message.type === "photo" && { label: "做壁纸…", run: () => void openPoster({ message }) },
    !message.article && chatOf(message),
    "-", article && { label: "更多", more: articleMenu(article).flatMap((item) => item?.more || [item]) }
  ];
}

/* First what is likely to be wanted with the thing below the pointer, so that the menu stays
   small enough to see it; everything else is one step further. */
function letterMenu(message, onMedia = false) {
  const original = personalText(message.text).trim();
  const translation = personalText(message.translation_zh).trim();
  const media = mediaMenu(message);
  const words = [
    original && { label: "复制原文", run: () => void copyText(original) },
    translation && { label: "复制译文", run: () => void copyText(translation) },
    original && !translation && { label: "翻译这条", run: () => void translateMessage(message) },
    original && (translation || !app.watch?.settings?.translation?.api_key_configured)
      && { label: translation ? "改译文…" : "自己写译文…", run: () => void correctTranslation(message) }
  ];
  const marks = [favoriteMenu(message), { label: message.later ? "标为已读" : "标为未读", run: () => void setLater(message, !message.later) }];
  const backdrop = message.type === "photo" && { label: "做聊天背景…", run: () => void openBackdrop(memberName(message), message) };
  const uses = [
    { label: "做成图片", run: () => sendToStudio([message]) },
    app.page !== "messages" ? chatOf(message)
      : { label: "挑几条做成图片", run: () => { startPicking(); app.picked.set(message.id, message); drawTimeline(); renderPicked(); } }
  ];
  if (!media.length) return [...marks, "-", ...words, "-", ...uses];
  const listening = [message.type === "audio" && { label: "从这条开始连播", run: () => void playVoices(message) }, ...subtitleMenu(message)];
  if (onMedia) return [...media, "-", ...listening, backdrop, "-", marks[0], { label: "更多", more: [marks[1], ...keepMenu(message), "-", ...words, "-", ...uses] }];
  return [...marks, "-", ...words, "-", uses[0], { label: "更多", more: [...media, ...keepMenu(message), "-", ...listening, backdrop, "-", uses[1]] }];
}

function memberMenu(member) {
  return [
    { label: "标为已读", disabled: !member.unread, run: () => { markRead(member, true); if (app.page === "home") void renderHome(); } },
    "-",
    { label: "置顶", checked: member.pinned, run: () => void flagMember(member, "pinned") },
    { label: "不弹出通知", checked: member.muted, run: () => void flagMember(member, "muted") },
    "-",
    { label: "名片和叫法", run: () => openCard(member) },
    { label: "补抓以前的消息和博客…", run: () => void openGather(member) },
    { label: "在官网打开这个聊天", run: () => void openOfficialChat(member) }
  ];
}

function chatMenu() {
  const { member, messages } = app.chat;
  return [
    { label: "按日期查找", run: () => openDaysOf(member, tokyo(messages.at(-1)?.published_at || Date.now()).day) },
    { label: "挑几条做成图片", checked: app.picking, run: () => (app.picking ? stopPicking() : startPicking()) },
    { label: "按日期打包成图片…", run: () => void openPack({ kind: "messages", member }) },
    { label: "写信草稿…", run: () => void writeLetter(member) },
    ...mailChoice(),
    { label: "聊天背景…", run: () => void openBackdrop(member) },
    "-",
    ...memberMenu(member).slice(2)
  ];
}

/* What the right mouse button offers for the thing below the pointer. */
function describeTarget(target) {
  if (app.viewer) {
    const message = app.viewer.items[app.viewer.index];
    const { supported, can_restore: changed } = app.wallpaper;
    if (message.sent) return [{ label: "保存图片", run: () => saveMail(message.sent) }, "-", { label: "关闭", key: "Esc", run: leaveViewer }];
    const more = [
      message.type === "photo" && !message.article && { label: "做聊天背景…", run: () => void openBackdrop(memberName(message), message) },
      supported && message.type === "photo" && { label: "直接设为桌面壁纸", run: wallpaperOf(message) },
      changed && { label: "换回原来的壁纸", run: () => void setWallpaper({ restore: true }) },
      ...(message.article ? [] : keepMenu(message)),
      "-", ...subtitleMenu(message), "-",
      app.viewer.items.length > 1 && { label: "幻灯片", key: "空格", checked: app.viewer.slides, run: () => setSlides(!app.viewer.slides) },
      !message.article && { label: "在消息里查看", run: locateViewed }
    ];
    return [
      ...mediaMenu(message), "-", { ...favoriteMenu(message), key: "F" },
      message.type === "photo" && { label: "做壁纸…", run: () => void openPoster({ message }) },
      more.some((item) => item && item !== "-") && { label: "更多", more },
      "-", { label: "关闭", key: "Esc", run: leaveViewer }
    ];
  }
  const world = target.closest("[data-world-choice]")?.dataset.worldChoice;
  if (world) return officialMenu(world);
  const { shown } = target.closest(".strip, .blog-photo") || {};
  if (shown) return photoMenu(shown);
  const written = target.closest(".talk-line");
  if (written) return lineMenu(meets.open, meets.open.lines[Number(written.dataset.line)]);
  const member = target.closest("[data-member]");
  if (member) return memberMenu(worldMembers().find((item) => String(item.group_id) === member.dataset.member));
  const listed = target.closest("[data-entry]");
  if (listed) {
    const article = articleOf(listed.dataset.entry);
    return article ? articleMenu(article) : [];
  }
  const shelf = target.closest(".page-blog, .page-news")?.dataset.page;
  if (shelf) {
    if (writing.shelf === site[shelf] && target.closest(".reader")) return [];
    return target.closest(".reader.open") ? articleMenu(site[shelf].article, target.closest("[data-row]")?.dataset.row) : shelfMenu(site[shelf]);
  }
  /* While a page is being read, what it showed before may still be seen there: that has no menu any more. */
  const sent = target.closest("[data-mail]");
  if (sent && !app.picking) return app.chat?.mail?.some((mail) => String(mail.id) === sent.dataset.mail) ? mailMenu(sent.dataset.mail) : [];
  const listedMessage = target.closest(".letter[data-message], .tile[data-message]");
  const message = listedMessage && messageOf(listedMessage.dataset.message);
  if (listedMessage && !message) return [];
  const letter = target.closest(".letter[data-message]");
  if (letter && !app.picking) return letterMenu(message, Boolean(target.closest(".media-open, .video-wrap, .bubble.audio")));
  const tile = target.closest(".tile[data-message]");
  if (tile) {
    return [
      { label: message.type === "audio" ? "从这条开始连播" : "打开", run: () => tile.click() },
      favoriteMenu(message),
      chatOf(message),
      "-", ...mediaMenu(message), ...keepMenu(message)
    ];
  }
  if (target.closest("#dayLetters, #thenScroll, #favoriteScroll")) {
    return [["both", "双语"], ["translation", "只看译文"], ["original", "只看原文"]]
      .map(([mode, label]) => ({ label, checked: app.textMode === mode, run: () => setTextMode(mode) }));
  }
  if (target.closest("#textMode, #chatHead, #timeline") && app.chat) {
    return [
      ...[["both", "双语"], ["translation", "只看译文"], ["original", "只看原文"]]
        .map(([mode, label]) => ({ label, checked: app.textMode === mode, run: () => setTextMode(mode) })),
      "-", { label: "搜索消息", key: "Ctrl+F", run: () => findInChat(true) }
    ];
  }
  return [];
}

/* ---------- window frame ---------- */

function setMaximized(maximized) {
  document.body.classList.toggle("maximized", maximized);
  $("maximizeIcon").setAttribute("href", maximized ? "#i-restore" : "#i-max");
}

async function initializeDesktop() {
  const api = window.pywebview?.api;
  if (!api?.frame) return;
  $("folderGroup").hidden = false;
  $("autoBackupRows").hidden = false;
  tellGround();
  const frame = await api.frame();
  if (!frame) return;
  setMaximized(frame.maximized);
  document.body.classList.add("framed");
  $("windowButtons").hidden = false;
  $("windowButtons").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) void api[button.dataset.window]();
  });
  $("topEdge").addEventListener("mousedown", (event) => { if (event.button === 0) void api.start_move(true); });
  document.addEventListener("mousedown", (event) => {
    if (event.button !== 0 || !movesWindow(event)) return;
    if (event.detail === 2) void api.toggle_maximize();
    else void api.start_move(false);
  });
}

/* Free space in the heads of the pages moves the window, like a title bar. */
function movesWindow(event) {
  if (document.querySelector("dialog[open]")) return false;
  const area = event.target.closest?.("[data-drag]") || (event.clientY < 40 && document.body);
  if (!area || event.target.closest(".top-edge, button, a, input, select, textarea, label, summary, video, img:not(.avatar), .rows, .selectable, .ai-status, .operation-list, .sound-bar, .film")) return false;
  /* Beside a scrollbar's thumb the press belongs to the scrollbar. */
  return event.clientX < area.getBoundingClientRect().left + area.clientLeft + area.clientWidth;
}

/* Called by the program when its window comes back after a click on a
   notification; it has kept what that was about. */
async function followNotice() {
  if (!app.loaded) return false; /* asked again at the end of the start */
  const { place } = await localApi("/api/app/place").catch(() => ({}));
  if (!place) return false;
  if (story.open) closeStory();
  if (place.page) { goTo(place.page, place.tab); return true; }
  if (place.pack) { void openPack(); return true; }
  if (place.service !== app.world) setWorld(place.service);
  if (place.meet) void visitMeet(place.meet);
  else if (place.signups) void showSignUps();
  else if (place.article) visitArticle({ service: place.service, kind: place.kind, entry_id: place.article });
  else if (place.kind) {
    if (place.kind === "news") site.view = "list";
    goTo(place.kind);
  } else if (place.day) openPlan(place.day, place.entry);
  else {
    await refreshLibrary().catch(() => {});
    await openChat(worldMembers().find((member) => member.group_id === place.group), place.message);
  }
  return true;
}

/* Called by the program once a download has been written. */
function fileSaved(name) {
  void packWasSaved();
  toast(`已保存 ${name}`, "", { label: "打开所在文件夹", run: () => void window.pywebview.api.show_saved_file() });
}

/* ---------- start ---------- */

function setTextMode(mode) {
  app.textMode = mode;
  localStorage.setItem(TEXT_MODE_STORAGE, mode);
  press($("textMode"), "mode", mode);
  renderMembers();
  redrawLetters();
}

function locateViewed() {
  const message = app.viewer.items[app.viewer.index];
  closeViewer();
  void openChat(memberName(message), message.id);
}

function connectKeys() {
  document.addEventListener("keydown", (event) => {
    if (document.querySelector("dialog[open]")) return;
    if (story.open) { storyKey(event); return; }
    if (event.key === "Escape") {
      if (app.viewer) leaveViewer();
      else if (app.picking) stopPicking();
      else if (site[app.page]?.kind && !$(`${app.page}SearchBox`).hidden) findInShelf(site[app.page], false);
      else if (site[app.page]?.article) closeArticle(site[app.page]);
      else if (!$("findBar").hidden) findInChat(false);
      return;
    }
    if (app.viewer && !event.ctrlKey) {
      if (event.target.matches?.("input")) return;
      if (event.key === "ArrowLeft") stepViewer(-1);
      else if (event.key === "ArrowRight") stepViewer(1);
      else if (event.key.toLowerCase() === "f" && !$("viewerHeart").hidden) void toggleFavorite(app.viewer.items[app.viewer.index]);
      else if (event.key === " " && !event.target.closest?.("button")) setSlides(!app.viewer.slides);
      else return;
      event.preventDefault();
      return;
    }
    if (!event.ctrlKey || event.altKey || event.shiftKey) return;
    const page = PAGE_KEYS[Number(event.key) - 1];
    if (page) goTo(page);
    else if (event.key === "ArrowDown" && !event.target.matches?.("input, textarea")) void readNext();
    else if (event.key.toLowerCase() === "c" && app.viewer && canCopy(app.viewer.items[app.viewer.index]) && !String(window.getSelection())) void copyMedia(app.viewer.items[app.viewer.index]);
    else if (event.key === ",") goTo("settings");
    else if (event.key.toLowerCase() === "k") openFinder();
    else if (event.key.toLowerCase() === "f" && !app.viewer) {
      if (app.page === "messages" && app.chat) findInChat(true);
      else if (app.page === "days") $("daysSearch").focus();
      else if (app.page === "blog" || app.page === "news") findInShelf(site[app.page], true);
      else openFinder();
    } else return;
    event.preventDefault();
  });
}

function connectEvents() {
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-goto]");
    if (target) {
      /* Once more on the page that is shown: back to its front. */
      const shelf = target.closest(".dock") && app.page === target.dataset.goto && site[app.page];
      if (shelf?.article) closeArticle(shelf);
      goTo(target.dataset.goto, target.dataset.gotoTab);
    }
    const world = event.target.closest("[data-world-choice]");
    if (world) setWorld(world.dataset.worldChoice);
    const tab = event.target.closest("[data-tabs] button");
    if (tab?.closest(".page-memories")) goTo("memories", tab.dataset.tab);
    else if (tab) showTab(tab.closest("[data-tabs]").dataset.tabs, tab.dataset.tab);
  });
  $("memberFilter").addEventListener("input", renderMembers);
  $("textMode").addEventListener("click", (event) => {
    if (event.target.dataset.mode) setTextMode(event.target.dataset.mode);
  });
  $("chatFind").addEventListener("click", () => findInChat($("findBar").hidden));
  $("findClose").addEventListener("click", () => findInChat(false));
  let searchTimer = 0;
  $("chatSearch").addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      const query = $("chatSearch").value.trim();
      if (!app.chat || app.chat.query === query) return;
      app.chat.query = query;
      app.chat.found = 0;
      void loadTimeline();
    }, 250);
  });
  $("timeline").addEventListener("scroll", () => {
    const timeline = $("timeline");
    if (timeline.scrollTop < 400) void loadOlder();
    if (app.chat?.hasNewer && timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight < 400) void loadNewer();
    followReading();
  }, { passive: true });
  connectTimeline();
  connectOfficial();
  connectHosted();
  connectAtlas();
  $("toLatest").addEventListener("click", () => { app.chat.found = 0; void loadTimeline(); });
  $("chatMore").addEventListener("click", (event) => menuBelow(event.currentTarget, chatMenu()));
  $("selectCancel").addEventListener("click", stopPicking);
  $("selectUse").addEventListener("click", () => sendToStudio([...app.picked.values()]));

  $("albumKind").addEventListener("click", (event) => {
    if (event.target.dataset.kind) void loadAlbum(event.target.dataset.kind);
  });
  $("albumScroll").addEventListener("scroll", () => {
    const box = $("albumScroll");
    if (app.album?.hasOlder && box.scrollHeight - box.scrollTop - box.clientHeight < 600) void moreAlbum();
  }, { passive: true });

  $("viewerClose").addEventListener("click", leaveViewer);
  document.addEventListener("pointerdown", (event) => { touched = event.target.closest("button")?.querySelector("img:not(.avatar)") || null; }, true);
  $("viewerPrev").addEventListener("click", () => stepViewer(-1));
  $("viewerNext").addEventListener("click", () => stepViewer(1));
  $("viewerStage").addEventListener("click", (event) => { if (event.target === $("viewerStage") && event.clientY > 40) leaveViewer(); });
  $("viewerLocate").addEventListener("click", locateViewed);
  $("viewerSave").addEventListener("click", () => saveMedia(app.viewer.items[app.viewer.index]));
  $("viewerHeart").addEventListener("click", () => void toggleFavorite(app.viewer.items[app.viewer.index]));
  $("viewerSlides").addEventListener("click", () => setSlides(!app.viewer.slides));
  $("viewerWallpaper").addEventListener("click", () => void openPoster({ message: app.viewer.items[app.viewer.index] }));
  $("viewer").addEventListener("mousemove", wakeViewer);
  $("homeScroll").addEventListener("scroll", shadeButtons, { passive: true });

  $("receiveSwitch").addEventListener("change", (event) => void setReceiving(event.target.checked));
  $("notifySwitch").addEventListener("change", (event) => {
    void post("/api/library/notifications", { enabled: event.target.checked })
      .catch((error) => toast(error.message, "error"));
  });
  $("startupSwitch").addEventListener("change", (event) => void setStartup(event.target.checked));
  for (const id of ["quietFrom", "quietUntil"]) {
    $(id).replaceChildren(...Array.from({ length: 48 }, (_, half) => `${pad(half >> 1)}:${half % 2 ? "30" : "00"}`)
      .map((time) => h("option", { value: time }, time)));
    $(id).addEventListener("change", () => void setQuietHours());
  }
  $("quietSwitch").addEventListener("change", () => void setQuietHours());
  connectQq();
  connectDays();
  connectMemories();
  connectPlayer();
  connectStory();
  document.addEventListener("close", placeToasts, true);
  connectMeets();
  connectCue();
  connectLight();
  connectBackdrop();
  connectWay();
  connectSubtitles();
  connectFinder();
  connectSite();
  connectSettings();
  connectPlaces();
  connectBackup();
  connectCard();
  connectLooks();
  connectCollect();
  connectPack();
  connectPoster();
  connectGlossary();
  connectTour();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) markChatRead(); });
}

async function start() {
  connectEvents();
  connectKeys();
  connectMenus(describeTarget);
  leaveBrowserBehind();
  document.querySelectorAll('input[type="file"]:not([data-plain])').forEach(fileField);
  [els.messageFrom, els.messageUntil].forEach(momentField);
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
    renderStartup(await localApi("/api/app/startup"));
    app.wallpaper = await localApi("/api/app/wallpaper");
    await refreshSite(true);
    await refreshLibrary();
    await refreshSettings();
    void followHistory(await localApi("/api/organizer")); /* it may have gone on without a window */
    void askCollecting();
    void askPack();
  } catch (error) {
    toast(error.message, "error");
  }
  renderReceiving();
  goTo(app.page); /* the first page, or the one chosen while this was going on */
  const back = await meetOldData().catch(() => false);
  if (!back && needsGuide()) welcome();
  if (!await followNotice()) await splashSeen;
  $("splash").classList.add("done");
  tourIfDue();
  void tellMove().then(tellUpdate).catch(() => {});
  void drawSplashChoice().catch(() => {});
  window.setInterval(() => {
    void refreshLibrary().then(() => refreshSite()).catch(() => {});
    if (app.page === "settings" || guide.open) void refreshSettings().catch(() => {});
  }, 5000);
}

void start();
