/* What the messages of one member need besides being read: fetching the older
   ones, going back to the first unread one, and getting to any time at once.
   Uses the helpers of app.js and days.js. */

const pause = (time) => new Promise((done) => window.setTimeout(done, time));
const sameMember = (one, other) => one && other && one.service_id === other.service_id && one.group_id === other.group_id;
const past = { job: null, following: false };

/* ---------- fetching older messages ---------- */

const KEEP_CHOICES = {
  small: ["照片存成小图", "文字最先收好，马上就能看。照片随后存成小图，每张约 0.1–0.2 MB。"],
  all: ["照片原图、语音和视频都存", "文字最先收好，马上就能看。原图和视频很大，会在后台花比较久。"],
  none: ["只收文字", "最快。照片、语音和视频点开时再从官网读取。"]
};

const isFetching = (member) => sameMember(past.job, member);

async function fetchHistory(member) {
  const range = h("select", { "aria-label": "时间范围" },
    [["", "从第一条开始"], ["365", "最近一年"], ["90", "最近 90 天"], ["30", "最近 30 天"], ["7", "最近 7 天"]]
      .map(([value, label]) => h("option", { value }, label)));
  const words = h("p", { class: "hint" }, KEEP_CHOICES.small[1]);
  const keep = h("select", { "aria-label": "照片和语音", onchange: () => { words.textContent = KEEP_CHOICES[keep.value][1]; } },
    Object.entries(KEEP_CHOICES).map(([value, [label]]) => h("option", { value }, label)));
  const confirmed = await askDialog({
    title: `补抓${member.name}以前的消息`, ok: "开始补抓",
    body: [h("div", { class: "choices" }, range, keep), words, h("p", { class: "hint" }, "订阅之前发的消息，官网一般只给最后一天的。")]
  });
  if (!confirmed) return;
  const first = range.value && tokyo(Date.now() - Number(range.value) * 86400000).day;
  try {
    const status = await post("/api/library/history", {
      service_id: member.service_id, group_id: member.group_id, first,
      photo: { small: "small", all: "original" }[keep.value] || "", audio: keep.value === "all", video: keep.value === "all"
    });
    if (!sameMember(app.chat?.member, member)) await openChat(member);
    void followHistory(status);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* It goes on in the background, whatever page is open. */
async function followHistory(status) {
  if (past.following) return;
  past.following = true;
  let finished = status.last.history?.finished_at;
  let shown = "";
  try {
    while (status.waiting || status.job?.kind === "history") {
      const began = !past.job;
      past.job = status.job?.kind === "history" ? status.job : null;
      drawFetching();
      if (began && isFetching(app.chat?.member) && !app.chat.member.count) void loadTimeline();
      if (past.job?.stage === "media" && shown !== past.job.member) {
        shown = past.job.member;
        await showArrived(past.job);
      }
      await pause(past.job ? 700 : 200);
      status = await localApi("/api/organizer");
      const last = status.last.history;
      if (last && last.finished_at !== finished) {
        finished = last.finished_at;
        past.job = null;
        if (shown !== last.member) await showArrived(last);
        shown = "";
        tellFetched(last);
      }
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    Object.assign(past, { job: null, following: false });
    drawFetching();
  }
}

/* The words are here; whoever is reading stays where they are. */
async function showArrived(job) {
  await refreshLibrary();
  const chat = app.chat;
  if (!sameMember(chat?.member, job)) return;
  chat.member = app.members.find((member) => sameMember(member, job)) || chat.member;
  renderChatCount();
  void drawRuler();
  if (chat.query || !chat.member.count) return;
  const box = $("timeline");
  const reading = chat.messages.length && box.scrollHeight - box.scrollTop - box.clientHeight > 80 ? readingNow() : null;
  if (!reading) return loadTimeline();
  const { message } = reading.dataset;
  const { top } = reading.getBoundingClientRect();
  await loadTimeline({ around: message });
  box.scrollTop += (letterOf(message)?.getBoundingClientRect().top ?? top) - top;
}

function tellFetched(job) {
  const again = { label: "接着补抓", run: () => void fetchAgain(job) };
  if (job.state === "failed") return toast(`补抓中断，收到的都留着：${job.problems[0]}`, "error", again);
  if (job.state === "cancelled") return toast("已停止，收到的都留着");
  if (job.problems.length) return toast(`消息新收 ${number(job.found)} 条。${job.problems[0]}`, "error", again);
  toast(fetchedWords(job));
}

/* Says from when on the messages are here, so that nobody has to scroll up to find out. */
function fetchedWords(job) {
  if (!job.count) return "官网上没有这段时间的消息。订阅之前发的，官网一般不给";
  const here = `${job.oldest.replaceAll("-", "/")} 起一共 ${number(job.count)} 条`;
  const files = job.done ? `，存好 ${number(job.done)} 个文件（${fileSize(job.saved)}）` : "";
  return job.found || files ? `补抓完成：${here}，新收 ${number(job.found)} 条${files}` : `都收好了：${here}，没有新的`;
}

async function fetchAgain({ service_id, group_id, first, photo, audio, video }) {
  try {
    void followHistory(await post("/api/library/history", { service_id, group_id, first, photo, audio, video }));
  } catch (error) {
    toast(error.message, "error");
  }
}

function timeLeft(seconds) {
  if (seconds === undefined) return "";
  return seconds < 60 ? " · 不到 1 分钟" : ` · 大约还要 ${Math.round(seconds / 60)} 分钟`;
}

function historyWords(job) {
  if (job.trouble === "sign-in") return "登录到期了，正在自动续期，好了就接着收";
  if (job.trouble) return "网络不太稳，等一下自动再试";
  if (job.stage === "media") {
    return job.total ? `文字已收好，正在存照片 ${number(job.done)} / ${number(job.total)} · ${fileSize(job.saved)}${timeLeft(job.done > 5 ? job.seconds_left : undefined)}` : "文字已收好";
  }
  const month = Object.values(job.now)[0];
  return `正在收文字${month ? `，到 ${plainMonth(month)}` : ""} · 新收 ${number(job.saved)} 条`;
}

function drawFetching() {
  const strip = $("fetchStrip");
  const { job } = past;
  strip.hidden = !job || !isFetching(app.chat?.member);
  if (strip.hidden) return;
  if (!strip.firstChild) {
    strip.append(h("span"), h("button", { type: "button", class: "link", onclick: () => void changeOrganizer({ cancel: true }) }, "停止"),
      h("div", { class: "meter" }, h("i")));
  }
  strip.querySelector("span").textContent = historyWords(job);
  strip.classList.toggle("counting", job.stage === "media" && job.total > 0);
  strip.querySelector("i").style.width = job.stage === "media" ? `${Math.max(2, (job.done / (job.total || 1)) * 100)}%` : "";
}

/* ---------- the first unread message ---------- */

const letterOf = (id) => $("timeline").querySelector(`.letter[data-message="${id}"]`);

/* The first letter that is at least partly in view. */
function readingNow() {
  const top = $("timeline").getBoundingClientRect().top + 26;
  return [...$("timeline").querySelectorAll(".letter")].find((node) => node.getBoundingClientRect().bottom > top) || null;
}

function offerUnread() {
  const { chat } = app;
  const first = chat && letterOf(chat.firstUnread);
  const above = first ? first.getBoundingClientRect().top < $("timeline").getBoundingClientRect().top : Boolean(chat?.firstUnread);
  $("toUnread").hidden = !chat || chat.found || !above;
  if (!$("toUnread").hidden) $("toUnread").replaceChildren(icon("up"), chat.fresh === chat.unread ? `${number(chat.unread)} 条新消息，从第一条看起` : chat.fresh ? `${number(chat.unread)} 条未读，从第一条看起` : `${number(chat.unread)} 条标为未读，去看看`);
}

async function readUnread() {
  const { chat } = app;
  $("toUnread").hidden = true;
  if (!letterOf(chat.firstUnread)) await loadTimeline({ around: chat.firstUnread });
  letterOf(chat.firstUnread)?.scrollIntoView({ block: "start", behavior: calm() ? "auto" : "smooth" });
}

/* ---------- the next member with something new ---------- */

/* In the order of the list, and after that in the other group. */
function nextUnread() {
  const own = worldMembers();
  const here = own.findIndex((member) => sameMember(member, app.chat?.member));
  return [...own.slice(here + 1), ...own.slice(0, Math.max(0, here)), ...membersOf(WORLDS[app.world].other)]
    .find((member) => member.unread > member.later && member.count);
}

/* Below the last message, where the reading of this member ends. */
function offerNext() {
  const { chat } = app;
  const timeline = $("timeline");
  const before = timeline.querySelector(".next-unread");
  const ended = chat?.messages.length && !chat.query && !chat.hasNewer;
  const member = ended && nextUnread();
  const wanted = member ? `${member.service_id}:${member.group_id}:${member.unread - member.later}` : ended && chat.goingOn ? "done" : "";
  if ((before?.dataset.wanted || "") === wanted) return;
  const atEnd = timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight < 80;
  before?.remove();
  if (!wanted) return;
  timeline.append(member
    ? h("button", { type: "button", class: "next-unread", "data-wanted": wanted, title: "接着看下一位（Ctrl+↓）", onclick: () => void readNext() },
      avatar(member.avatar_url, member.name),
      h("span", {}, h("b", { lang: "ja" }, member.name), h("small", {}, member.service_id === app.world ? null : `${WORLDS[member.service_id].name} · `, `${number(member.unread - member.later)} 条未读`)),
      icon("next"))
    : h("p", { class: "next-unread done", "data-wanted": wanted }, icon("check"), "未读都看完了"));
  if (atEnd) timeline.scrollTop = timeline.scrollHeight;
}

async function readNext() {
  const member = nextUnread();
  if (!member) { toast("没有未读的消息了"); return; }
  if (member.service_id !== app.world) setWorld(member.service_id);
  await openChat(member, 0, true);
}

/* ---------- the ruler of all months ---------- */

/* Every message takes the same room on it, so a busy month is longer. */
async function drawRuler() {
  const { chat } = app;
  const ruler = $("timeRuler");
  if (!chat?.member.count) { ruler.hidden = true; return; }
  const { service_id: service, group_id: group } = chat.member;
  const { days: counts } = await localApi(`/api/library/calendar?${new URLSearchParams({ service, group })}`).catch(() => ({ days: {} }));
  if (chat !== app.chat) return;
  let total = 0;
  chat.calendar = Object.keys(counts).sort().map((day) => {
    const from = total;
    total += counts[day];
    return { day, from };
  });
  chat.calendar.forEach((entry) => { entry.from /= total; });
  const months = new Set(chat.calendar.map(({ day }) => day.slice(0, 7)));
  ruler.hidden = months.size < 3;
  if (ruler.hidden) return;
  const years = [];
  for (const { day, from } of chat.calendar) {
    const year = day.slice(0, 4);
    if (years.at(-1)?.year === year) continue;
    /* A year with only a few messages would cover its neighbour. */
    if (years.length && from - years.at(-1).from < 0.05) years.pop();
    years.push({ year, from });
  }
  ruler.replaceChildren(
    ...years.map(({ year, from }) => h("span", { style: `top:${from * 100}%` }, year)),
    h("i", { class: "here" }), h("b", {}));
  followReading();
}

const dayAt = (share) => app.chat.calendar.findLast(({ from }) => from <= share) || app.chat.calendar[0];

let rulerRest = 0;
function followReading() {
  const { chat } = app;
  if (!$("toUnread").hidden) offerUnread();
  const ruler = $("timeRuler");
  if (ruler.hidden || !chat?.calendar) return;
  const message = chat.messages.find((item) => String(item.id) === readingNow()?.dataset.message);
  const day = tokyo(message?.published_at)?.day;
  const place = chat.calendar.find((entry) => entry.day >= day) || chat.calendar.at(-1);
  if (!ruler.classList.contains("dragging")) pointRuler(place);
  ruler.classList.add("awake");
  window.clearTimeout(rulerRest);
  rulerRest = window.setTimeout(() => ruler.classList.remove("awake"), 1400);
}

function pointRuler({ day, from }) {
  const ruler = $("timeRuler");
  ruler.style.setProperty("--at", `${from * 100}%`);
  ruler.querySelector("b").textContent = plainMonth(day.slice(0, 7));
  ruler.setAttribute("aria-valuetext", plainMonth(day.slice(0, 7)));
}

async function goToDay(day) {
  const { chat } = app;
  chat.found = 0;
  $("toUnread").hidden = true;
  await loadTimeline({ since: day });
  if (chat === app.chat) $("timeline").scrollTop = 1;
}

function connectTimeline() {
  const ruler = $("timeRuler");
  const under = (event) => {
    const { top, height } = ruler.getBoundingClientRect();
    return dayAt(Math.min(1, Math.max(0, (event.clientY - top) / height)));
  };
  ruler.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    ruler.setPointerCapture(event.pointerId);
    ruler.classList.add("dragging");
    pointRuler(under(event));
  });
  ruler.addEventListener("pointermove", (event) => { if (ruler.classList.contains("dragging")) pointRuler(under(event)); });
  ruler.addEventListener("pointerup", (event) => {
    if (!ruler.classList.contains("dragging")) return;
    ruler.classList.remove("dragging");
    void goToDay(under(event).day);
  });
  ruler.addEventListener("wheel", (event) => { $("timeline").scrollTop += event.deltaY; }, { passive: true });
  ruler.addEventListener("pointercancel", () => ruler.classList.remove("dragging"));
  ruler.addEventListener("keydown", (event) => {
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const months = [...new Set(app.chat.calendar.map(({ day }) => day.slice(0, 7)))];
    const now = ruler.getAttribute("aria-valuetext");
    const next = months[months.findIndex((month) => plainMonth(month) === now) + step];
    if (next) void goToDay(`${next}-01`);
  });
  $("toUnread").addEventListener("click", () => void readUnread());
}
