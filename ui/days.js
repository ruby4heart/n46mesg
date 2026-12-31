/* The page that sorts every message by date: a month to choose a day from, the
   messages of that day, a search through all members, and what is kept on this
   computer.  Uses the helpers of app.js. */

const SEARCH_RESULTS = 200;
const OLDEST_YEAR = 2016;

const days = {
  get group() { return memories.group; }, /* one member for the whole page */
  set group(value) { memories.group = value; },
  month: "", day: "", counts: {}, query: "",
  view: null, searching: false, tried: new Set(), looking: "", organizer: null, storage: null
};

const KIND_NAMES = { blog: "博客", news: "新闻" };
const daysUrl = (path, values = {}) =>
  `${path}?${new URLSearchParams({ service: app.world, ...(days.group ? { group: days.group } : {}), ...values })}`;
const today = () => tokyo(Date.now()).day;
const plainMonth = (month) => `${month.replace("-", "年").replace("年0", "年")}月`;
const niceDay = (day) => dayLabel(`${day}T12:00:00+09:00`);

function fileSize(bytes) {
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} KB`;
  const megabytes = bytes / 1024 / 1024;
  return megabytes < 1024 ? `${megabytes.toFixed(megabytes < 10 ? 1 : 0)} MB` : `${(megabytes / 1024).toFixed(1)} GB`;
}

async function openDays() {
  void refreshOrganizer(true);
  try {
    await meetsLoaded();
    await loadCounts();
    const known = Object.keys(days.counts).sort();
    if (days.query) await searchDays();
    else await showDay(days.day || known.at(-1) || today());
  } catch (error) {
    toast(error.message, "error");
  }
}

/* From the message page, with the member that is open there. */
function openDaysOf(member, day) {
  Object.assign(days, { group: String(member.group_id), day, month: day.slice(0, 7), query: "" });
  $("daysSearch").value = "";
  goTo("days");
}

function resetDays() {
  Object.assign(days, { month: "", day: "", group: "", counts: {}, query: "", view: null, searching: false, looking: "", storage: null });
  $("daysSearch").value = "";
  $("dayLetters").replaceChildren();
}

async function loadCounts() {
  const world = app.world;
  const data = await localApi(daysUrl("/api/library/calendar"));
  if (world !== app.world) return;
  days.counts = data.days;
  drawMonth();
}

/* ---------- the month ---------- */

function moveMonth(step) {
  const [year, month] = days.month.split("-").map(Number);
  const next = new Date(Date.UTC(year, month - 1 + step, 1)).toISOString().slice(0, 7);
  if (next > today().slice(0, 7) || next < String(OLDEST_YEAR)) return;
  days.month = next;
  drawMonth();
}

function drawMonth() {
  days.month ||= (days.day || today()).slice(0, 7);
  const [year, month] = days.month.split("-").map(Number);
  const first = new Date(Date.UTC(year, month - 1, 1));
  const length = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const now = today();
  const years = Array.from({ length: Number(now.slice(0, 4)) - OLDEST_YEAR + 1 }, (_, index) => Number(now.slice(0, 4)) - index);
  $("daysYear").replaceChildren(...years.map((value) => h("option", { value: String(value) }, `${value}年`)));
  $("daysYear").value = String(year);
  $("daysMonth").value = pad(month);
  $("daysNext").disabled = days.month >= now.slice(0, 7);
  const cells = Array.from({ length: (first.getUTCDay() + 6) % 7 }, () => h("span"));
  let total = 0;
  for (let number = 1; number <= length; number += 1) {
    const day = `${days.month}-${pad(number)}`;
    const count = days.counts[day] || 0;
    total += count;
    cells.push(h("button", {
      type: "button", disabled: day > now, "data-day": day,
      class: `${count ? `has h${count < 5 ? 1 : count < 15 ? 2 : count < 40 ? 3 : 4}` : ""} ${day === now ? "today" : ""}`,
      "aria-pressed": String(day === days.day && !days.query),
      "data-hint": count ? `${count} 条消息` : null,
      "aria-label": `${month}月${number}日，${count} 条消息`,
      onclick: () => { days.query = $("daysSearch").value = ""; showPart(); void showDay(day); }
    }, String(number)));
  }
  $("monthGrid").replaceChildren(...[..."一二三四五六日"].map((name) => h("i", {}, name)), ...cells);
  $("monthTotal").textContent = total ? `这个月 ${total} 条` : "这个月还没有整理过的消息";
}

/* ---------- one day ---------- */

async function showDay(day, keepPlace = false) {
  const world = app.world;
  days.day = day;
  days.month = day.slice(0, 7);
  drawMonth();
  const key = `${world}/${days.group}/${day}`;
  try {
    const data = await localApi(daysUrl("/api/library/day", { day }));
    if (key !== `${app.world}/${days.group}/${days.day}` || days.query) return;
    days.view = { messages: data.messages, senders: data.senders, complete: data.complete, articles: data.articles };
    site.elsewhere = data.articles;
    const position = keepPlace ? $("dayLetters").scrollTop : 0;
    drawDay();
    $("dayLetters").scrollTop = position;
    if (!data.complete && !days.tried.has(key) && app.connected.includes(world)) await lookUpDay(false);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* A message has arrived on the day that is shown. */
async function refreshDay() {
  await loadCounts();
  await showDay(days.day, true);
}

/* Asks the site, with the account that is signed in. */
async function lookUpDay(asked) {
  const { day, group } = days;
  const world = app.world;
  const key = `${world}/${group}/${day}`;
  if (days.looking === key) return;
  days.tried.add(key);
  days.looking = key;
  drawDayHead();
  try {
    const data = await post("/api/library/look-up", { service_id: world, day, group_id: Number(group) || 0 });
    if (data.problems.length) toast(`有 ${data.problems.length} 位成员没有查到：${data.problems[0]}`, "error");
    else if (asked) toast(data.found ? `官网上这一天有 ${data.found} 条消息，已经整理好` : "官网上这一天没有消息");
    if (data.found) await refreshLibrary();
  } catch (error) {
    if (asked || !days.view?.messages.length) toast(error.message, "error");
  } finally {
    if (days.looking === key) days.looking = "";
  }
  if (key !== `${app.world}/${days.group}/${days.day}` || days.query || app.page !== "days") return;
  await loadCounts();
  await showDay(day);
}

function stepDay(direction) {
  const known = Object.keys(days.counts).sort();
  const next = direction > 0 ? known.find((day) => day > days.day) : known.findLast((day) => day < days.day);
  if (next) void showDay(next);
}

function drawDayHead() {
  const view = days.view;
  const count = view?.messages.length || 0;
  const people = new Set(view?.messages.map((message) => message.group_id)).size;
  if (days.query) {
    $("dayTitle").textContent = `“${days.query}”`;
    $("dayCount").textContent = days.searching ? "正在搜索…" : view?.total > count ? `共 ${view.total} 条，显示最新的 ${count} 条` : `共 ${count} 条`;
  } else {
    $("dayTitle").textContent = days.day ? niceDay(days.day) : "";
    $("dayCount").textContent = days.looking ? "正在从官网查找…" : count ? `${count} 条消息${days.group ? "" : ` · ${people} 位成员`}` : "没有消息";
  }
  const known = Object.keys(days.counts);
  $("dayPrevious").disabled = Boolean(days.query) || !known.some((day) => day < days.day);
  $("dayNext").disabled = Boolean(days.query) || !known.some((day) => day > days.day);
  $("dayMore").disabled = Boolean(days.query);
}

function drawDay() {
  drawDayHead();
  const view = days.view;
  const nodes = [];
  let day = "";
  if (view.articles?.length) {
    nodes.push(h("div", { class: "day-articles" }, view.articles.map((article) => articleLine(article, KIND_NAMES[article.kind]))));
  }
  const met = days.query ? [] : meets.list.filter((meet) => meet.day === days.day && (!days.group || String(memberCalled(meet.member)?.group_id) === String(days.group)));
  if (met.length) nodes.push(h("div", { class: "day-articles" }, met.map((meet) => meetLine(meet))));
  for (const message of view.messages) {
    const current = tokyo(message.published_at)?.day || "";
    if (days.query && current !== day) {
      day = current;
      nodes.push(h("button", { type: "button", class: "day-line", onclick: () => { days.query = $("daysSearch").value = ""; void showDay(current); } }, niceDay(current)));
    }
    nodes.push(letterNode(message, view));
  }
  if (!view.messages.length && !(view.articles?.length && view.complete)) {
    const connected = app.connected.includes(app.world);
    nodes.push(h("div", { class: "empty-note" },
      h("p", {}, days.query ? "没有找到。只能搜到已经整理到这台电脑的消息。"
        : view.complete ? "这一天没有消息。订阅之前发的，官网一般不给。"
          : connected ? "这一天在这台电脑上还没有消息。" : `这台电脑上没有这一天的消息，登录${WORLDS[app.world].name}后可以去官网查。`),
      !days.query && !connected ? h("button", { type: "button", class: "btn", onclick: () => void signIn(app.world) }, "登录") : null));
  }
  $("dayLetters").replaceChildren(...nodes);
  quietIfGone();
}

async function searchDays() {
  const asked = daysUrl("/api/library/messages", { q: days.query, limit: SEARCH_RESULTS });
  days.searching = asked;
  drawDayHead();
  drawMonth();
  const data = await localApi(asked).finally(() => { if (days.searching === asked) days.searching = false; });
  if (!days.query || asked !== daysUrl("/api/library/messages", { q: days.query, limit: SEARCH_RESULTS })) return;
  days.view = { messages: data.messages, senders: { [days.group]: data.members || {} }, total: data.total };
  drawDay();
  $("dayLetters").scrollTop = $("dayLetters").scrollHeight;
}

/* ---------- keeping pictures ---------- */

function orderOf(range) {
  const month = days.month;
  const [first, last] = { day: [days.day, days.day], month: [`${month}-01`, `${month}-31`], all: ["", ""] }[range];
  return { service_id: app.world, group_id: Number(days.group) || 0, first, last };
}

async function chooseMedia() {
  const words = h("p", { class: "hint" });
  const range = h("select", { "aria-label": "日期范围" },
    h("option", { value: "day" }, `${niceDay(days.day)}`),
    h("option", { value: "month" }, `${plainMonth(days.month)}整个月`),
    h("option", { value: "all" }, "全部日期"));
  const photo = h("select", { "aria-label": "照片" },
    h("option", { value: "small" }, "小图，每张约 0.1–0.2 MB"),
    h("option", { value: "original" }, "原图"),
    h("option", { value: "" }, "不缓存"));
  const box = (label) => {
    const input = h("input", { type: "checkbox", "aria-label": label });
    const text = h("span");
    return { input, text, row: h("label", { class: "choice" }, input, text) };
  };
  const audio = box("语音");
  const video = box("视频");
  let plan = null;
  const draw = () => {
    if (!plan) return;
    const { missing } = plan;
    audio.text.textContent = `语音（${missing.audio} 个）`;
    video.text.textContent = `视频（${missing.video} 个，比较大）`;
    audio.input.disabled = !missing.audio;
    video.input.disabled = !missing.video;
    const photos = photo.value === "small" ? plan.small_missing : photo.value ? missing.photo : 0;
    const files = photos + (audio.input.checked && missing.audio) + (video.input.checked && missing.video);
    words.textContent = !files ? "选中的内容都已经在这台电脑上了。"
      : photo.value === "small" && photos ? `要缓存 ${files} 个文件，其中 ${photos} 张小图约占 ${fileSize(photos * 150 * 1024)}。` : `要缓存 ${files} 个文件，大小与官网上的原文件相同。`;
    $("dialogOk").disabled = !files;
  };
  const count = async () => {
    plan = null;
    $("dialogOk").disabled = true;
    words.textContent = "正在统计…";
    try {
      const chosen = range.value;
      const data = await post("/api/organizer/media/plan", orderOf(chosen));
      if (chosen === range.value) plan = data;
      draw();
    } catch (error) {
      words.textContent = error.message;
    }
  };
  range.addEventListener("change", () => void count());
  for (const field of [photo, audio.input, video.input]) field.addEventListener("change", draw);
  void count();
  const confirmed = await askDialog({
    title: `缓存${memoriesMember()?.name || "所有成员"}的照片`,
    body: [
      h("p", {}, "没有缓存的照片平时也能看，会临时从官网读取。缓存后不联网也能看。"),
      h("div", { class: "choices" }, range, photo, audio.row, video.row), words
    ],
    ok: "开始缓存"
  });
  $("dialogOk").disabled = false;
  if (confirmed) await keepMedia({ ...orderOf(range.value), photo: photo.value, audio: audio.input.checked, video: video.input.checked });
}

async function keepMedia(order) {
  try {
    days.organizer = await post("/api/organizer/media", order);
    drawOrganizer();
    toast("开始缓存，可以继续做别的事");
  } catch (error) {
    toast(error.message, "error");
  }
}

/* For a single message, from its menu. */
function keepMenu(message) {
  if (message.type === "text" || message.cached === "original") return [];
  const day = tokyo(message.published_at)?.day || "";
  const keep = (values) => () => void keepMedia({
    service_id: message.service_id, group_id: message.group_id, first: day, last: day, ids: [message.id], ...values
  });
  if (message.type !== "photo") return [{ label: "缓存到这台电脑", run: keep({ [message.type]: true }) }];
  return [
    !message.cached && { label: "缓存小图", run: keep({ photo: "small" }) },
    { label: message.cached ? "换成原图" : "缓存原图", run: keep({ photo: "original" }) }
  ];
}

/* ---------- the organizer ---------- */

async function refreshOrganizer(withStorage = false) {
  const world = app.world;
  const before = days.organizer;
  const now = days.organizer = await localApi("/api/organizer");
  drawOrganizer();
  const finished = (kind) => before && before.last[kind]?.finished_at !== now.last[kind]?.finished_at;
  const media = finished("media") ? now.last.media : null;
  const ended = media || finished("messages");
  if (media?.problems.length) toast(media.problems[0], "error");
  else if (media?.state === "done") toast(`缓存完成，占用 ${fileSize(media.saved)}`);
  if (withStorage || ended) {
    const storage = await localApi(`/api/organizer/storage?service=${world}`);
    if (world !== app.world) return;
    days.storage = storage;
    drawOrganizer();
  }
  if (ended) await refreshLibrary();
  if (app.page !== "days" || !(ended || now.job?.kind === "messages")) return;
  await loadCounts();
  if (ended && !days.query) await showDay(days.day, true);
}

async function changeOrganizer(values) {
  try {
    days.organizer = await post("/api/organizer", values);
    drawOrganizer();
  } catch (error) {
    toast(error.message, "error");
  }
}

function organizerWords({ enabled, job, last, waiting, finished_at: finished }) {
  if (waiting && job?.kind !== "media") return ["正在缓存", "马上开始"];
  if (job?.kind === "media") return ["正在缓存", `${job.done} / ${job.total} 个文件 · ${fileSize(job.saved)}`];
  if (job?.kind === "history") return [`正在补抓${job.member || ""}`, historyWords(job)];
  if (job) {
    const now = Object.entries(job.now || {}).map(([name, month]) => `${name}${month && ` ${plainMonth(month)}`}`);
    return ["正在整理全部消息", `${now.join("\n") || "正在读取成员"}\n${job.total ? `已完成 ${job.done} / ${job.total} 位 · ` : ""}新收 ${number(job.saved)} 条`];
  }
  if (!enabled) return ["把以前的消息都整理进来", "所有成员的文字会压缩保存到这台电脑，1 万条约 2 MB。照片由你选择要不要缓存。"];
  if (!app.connected.includes(app.world)) return [`还没有登录${WORLDS[app.world].name}`, "登录后会一起整理"];
  if (last.messages?.problems.length) return ["有些消息还没有整理到", `${last.messages.problems[0]}\n稍后会自动再试`];
  if (!finished) return ["正在整理全部消息", "马上开始"];
  return ["全部消息已经整理好", finished ? `上次检查 ${shortTime(finished)}，以后会自动补上新的` : "以后会自动补上新的"];
}

function drawOrganizer() {
  const organizer = days.organizer;
  if (!organizer) return;
  const { enabled, job, waiting } = organizer;
  const keeping = waiting || ["media", "history"].includes(job?.kind);
  const [title, words] = organizerWords(organizer);
  const storage = days.storage;
  const sizes = storage && [
    storage.text && `文字 ${fileSize(storage.text)}`,
    storage.small && `小图 ${fileSize(storage.small)}`,
    storage.original && `原文件 ${fileSize(storage.original)}`
  ].filter(Boolean).join(" · ");
  const share = job?.total ? job.done / job.total : 0;
  $("organizer").replaceChildren(...[
    h("b", {}, title),
    h("p", {}, words),
    job ? h("div", { class: "meter", role: "progressbar", "aria-valuenow": String(Math.round(share * 100)) }, h("i", { style: `width:${Math.max(3, share * 100)}%` })) : null,
    sizes ? h("p", { class: "sizes" }, sizes) : null,
    h("div", { class: "actions" },
      keeping ? h("button", { type: "button", class: "btn secondary", onclick: () => void changeOrganizer({ cancel: true }) }, "停止")
        : enabled ? h("button", { type: "button", class: "btn secondary", onclick: () => void changeOrganizer({ enabled: false }) }, job ? "停止" : "不再自动整理")
          : h("button", { type: "button", class: "btn", onclick: startOrganizing }, "开始整理"),
      !job && storage?.small > storage?.small_kept ? h("button", { type: "button", class: "btn secondary", onclick: () => void clearSmall() }, "清理小图") : null)
  ].filter(Boolean));
}

function startOrganizing() {
  if (!app.connected.length) {
    toast("请先登录 Message 账号", "error", { label: "去登录", run: () => goTo("settings", "account") });
    return;
  }
  void changeOrganizer({ enabled: true });
}

async function clearSmall() {
  const confirmed = await askDialog({
    title: "清理小图",
    body: `删除${WORLDS[app.world].name}缓存的小图，腾出 ${fileSize(days.storage.small - days.storage.small_kept)}。文字、原文件和收藏的照片不受影响，以后还可以重新缓存。`,
    ok: "清理"
  });
  if (!confirmed) return;
  try {
    const { freed } = await post("/api/organizer/clear", { service_id: app.world });
    toast(`已腾出 ${fileSize(freed)}`);
    await refreshOrganizer(true);
    if (days.day && !days.query) await showDay(days.day);
  } catch (error) {
    toast(error.message, "error");
  }
}

function connectDays() {
  $("daysMonth").replaceChildren(...Array.from({ length: 12 }, (_, index) =>
    h("option", { value: pad(index + 1) }, `${index + 1}月`)));
  const jump = () => {
    const chosen = `${$("daysYear").value}-${$("daysMonth").value}`;
    days.month = chosen > today().slice(0, 7) ? today().slice(0, 7) : chosen;
    drawMonth();
  };
  $("daysYear").addEventListener("change", jump);
  $("daysMonth").addEventListener("change", jump);
  $("daysPrevious").addEventListener("click", () => moveMonth(-1));
  $("daysNext").addEventListener("click", () => moveMonth(1));
  $("dayPrevious").addEventListener("click", () => stepDay(-1));
  $("dayNext").addEventListener("click", () => stepDay(1));
  $("dayMore").addEventListener("click", (event) => menuBelow(event.currentTarget, [
    { label: "回到今天", disabled: days.day === today(), run: () => void showDay(today()) },
    { label: "去官网再查一次", disabled: Boolean(days.looking) || !app.connected.includes(app.world), run: () => void lookUpDay(true) },
    "-",
    { label: "缓存照片…", run: () => void chooseMedia() },
    { label: "按日期打包成图片…", run: () => void openPack({ kind: "messages", member: memoriesMember() }) }
  ]));
  let timer = 0;
  $("daysSearch").addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      days.query = $("daysSearch").value.trim();
      (days.query ? searchDays() : showDay(days.day || today())).catch((error) => toast(error.message, "error"));
    }, 250);
  });
  window.setInterval(() => {
    if (app.page === "days" && !document.hidden) void refreshOrganizer().catch(() => {});
  }, 2000);
}
