/* The schedule of the official site: programmes, concerts and magazines day by
   day, together with the deadlines that only the news mention and the birthdays.
   Uses the helpers of app.js and site.js. */

const PLAN_KINDS = {
  live: ["演出", "live"], event: ["活动", "event"], stage: ["舞台", "stage"], tv: ["电视", "tv"], radio: ["电台", "radio"],
  web: ["网络", "web"], book: ["杂志", "blog"], release: ["发售", "disc"], ticket: ["票务", "ticket"],
  deadline: ["截止", "history"], news: ["新闻里的日期", "news"], birthday: ["生日", "cake"], other: ["其他", "calendar"]
};
const PLAN_WHO_STORAGE = "sakamichimsg-plan-who";
const PLAN_LOOK_AGAIN = 1500;

const plan = { data: null, kind: "", who: "", from: "", month: "", open: "", wait: 0 };

function resetPlan() {
  window.clearTimeout(plan.timer);
  Object.assign(plan, { data: null, kind: "", from: "", month: "", open: "", wait: 0, who: localStorage.getItem(`${PLAN_WHO_STORAGE}-${app.world}`) || "" });
  $("planList").replaceChildren();
}

async function loadPlan() {
  const world = app.world;
  window.clearTimeout(plan.timer);
  if (!plan.data) drawPlanWaiting();
  const data = await localApi(siteUrl("schedule", { service: world }));
  if (world !== app.world || site.view !== "schedule") return;
  const isNew = JSON.stringify(plan.data) !== JSON.stringify(data);
  const first = !plan.data;
  /* A new day has begun; the list starts with that one, unless somebody went to another day. */
  if (!first && plan.data.today !== data.today && plan.from === plan.data.today) plan.from = plan.month = "";
  plan.data = data;
  if (isNew) drawPlan();
  if (first && plan.goal) showPlanDay(plan.goal);
  plan.goal = "";
  if (data.checking) plan.timer = window.setTimeout(() => { if (app.page === "news") void loadPlan().catch(() => {}); }, PLAN_LOOK_AGAIN);
}

/* ---------- everything as one list ---------- */

function planItems() {
  const { data } = plan;
  const official = data.official.map((item) => ({
    ...item, key: `${item.id}|${item.day}|${item.time}`, entry: item.id, people: item.members,
    remind: [item.where, item.title, item.members.length ? `（${item.members.slice(0, 4).join("、")}）` : ""].filter(Boolean).join(" ")
  }));
  const told = data.items.map((item) => ({
    ...item, kind: item.deadline ? "deadline" : "news", key: `${item.article.entry_id}|${item.day}|${item.time}`,
    entry: item.article.entry_id, title: articleTitle(item.article), where: "", until: "", people: [], members: [],
    groups: item.article.members, about: dateText(item, item.article), remind: item.text
  }));
  const birthdays = (app.birthdays?.[app.world] || []).filter(({ day }) => day <= (data.official.at(-1)?.day || "9999") || !data.official.length)
    .map((item) => ({ kind: "birthday", key: `birthday|${item.name}`, day: item.day, time: "", title: birthdayName(item), people: [birthdayName(item)], groups: item.group_id ? [item.group_id] : [], birthday: item }));
  return [...official, ...told, ...birthdays];
}

const isReminded = (item) => plan.data.reminders.find((reminder) => reminder.id === item.key);
const wantedByKind = (item) => !plan.kind || (plan.kind === "reminded" ? isReminded(item) : item.kind === plan.kind);
const wantedByWho = (item) => !plan.who
  || (plan.who === MINE ? item.groups.length > 0 : item.people.some((name) => plainName(name) === plainName(plan.who)));

/* ---------- drawing ---------- */

function drawPlan() {
  const items = planItems();
  plan.from ||= plan.data.today;
  plan.month ||= plan.from.slice(0, 7);
  drawPlanWho(items);
  const own = items.filter(wantedByWho);
  drawPlanKinds(own.filter((item) => item.day >= plan.data.today));
  const shown = own.filter(wantedByKind);
  drawPlanMonth(shown);
  drawPlanDays(shown.filter((item) => item.day >= plan.from));
  const now = own.filter((item) => item.day === plan.data.today && (!item.time || isComing(item)));
  const mine = now.filter((item) => item.groups.length).length;
  $("planSummary").textContent = plan.data.checked
    ? `今天${now.length ? `还有 ${now.length} 项${mine && plan.who !== MINE ? `，${mine} 项有我的成员` : ""}` : "没有别的安排了"}` : "";
}

function drawPlanWho(items) {
  const names = [...new Map(items.flatMap((item) => item.people).map((name) => [plainName(name), name])).values()]
    .sort((one, other) => one.localeCompare(other, "ja"));
  const mine = app.members.some((member) => member.service_id === app.world);
  if (plan.who && plan.who !== MINE && !names.some((name) => plainName(name) === plainName(plan.who))) names.unshift(plan.who);
  $("planWho").replaceChildren(h("option", { value: "" }, "所有成员"), ...(mine ? [h("option", { value: MINE }, "我的成员")] : []),
    ...names.map((name) => h("option", { value: name }, name)));
  $("planWho").value = plan.who;
}

function drawPlanKinds(items) {
  const counts = {};
  for (const item of items) counts[item.kind] = (counts[item.kind] || 0) + 1;
  const reminded = items.filter(isReminded).length;
  const row = (kind, label, mark, count) => h("button", {
    type: "button", "aria-pressed": String(plan.kind === kind),
    onclick: () => { plan.kind = plan.kind === kind ? "" : kind; stayAtDay(drawPlan); }
  }, icon(mark), h("span", {}, label), h("small", {}, String(count)));
  $("planKinds").replaceChildren(
    row("", "全部", "calendar", items.length),
    ...Object.entries(PLAN_KINDS).filter(([kind]) => counts[kind] || plan.kind === kind).map(([kind, [label, mark]]) => row(kind, label, mark, counts[kind] || 0)),
    ...(reminded || plan.kind === "reminded" ? [row("reminded", "已设提醒", "bell", reminded)] : []));
}

function drawPlanMonth(items) {
  const [year, month] = plan.month.split("-").map(Number);
  const first = new Date(Date.UTC(year, month - 1, 1));
  const length = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const { today: now } = plan.data;
  const last = plan.data.official.at(-1)?.day.slice(0, 7) || now.slice(0, 7);
  const counts = {};
  const own = new Set();
  for (const item of items) {
    counts[item.day] = (counts[item.day] || 0) + 1;
    if (item.groups.length) own.add(item.day);
  }
  $("planMonth").textContent = `${year}年${month}月`;
  $("planBack").disabled = plan.month <= now.slice(0, 7);
  $("planNext").disabled = plan.month >= last;
  $("planGrid").replaceChildren(...[..."一二三四五六日"].map((name) => h("i", {}, name)),
    ...Array.from({ length: (first.getUTCDay() + 6) % 7 }, () => h("span")),
    ...Array.from({ length }, (_, index) => {
      const day = `${plan.month}-${pad(index + 1)}`;
      const count = counts[day] || 0;
      return h("button", {
        type: "button", "data-day": day, disabled: !count,
        class: `${count ? "some" : ""} ${own.has(day) ? "own" : ""} ${day === now ? "today" : ""} ${day < now ? "past" : ""}`,
        "data-hint": count ? `${count} 项` : null, "aria-label": `${month}月${index + 1}日，${count} 项日程`,
        onclick: () => showPlanDay(day)
      }, String(index + 1));
    }));
  markPlanDay();
}

function drawPlanDays(items) {
  const list = $("planList");
  const place = list.scrollTop;
  const byDay = Map.groupBy(items, (item) => item.day);
  /* The whole day first, then by the clock. */
  const order = (item) => (item.birthday ? "0" : item.time ? `2${item.time}` : "1");
  list.replaceChildren(...[...byDay.keys()].sort().map((day) => {
    const [, month, number] = day.split("-").map(Number);
    const distance = daysUntil(day);
    return h("section", { class: `plan-day ${distance ? "" : "now"}`, "data-day": day },
      h("header", {}, h("b", {}, String(number)), h("span", {}, `${month}月 · ${niceDay(day).split(" ").at(-1)}`),
        h("em", {}, distance >= 0 && distance < 3 ? ["今天", "明天", "后天"][distance] : "")),
      h("div", {}, byDay.get(day).sort((one, other) => order(one).localeCompare(order(other))).map(planRow)));
  }));
  if (!items.length) {
    list.append(h("div", { class: "empty-note" }, plan.data.checking && !plan.data.checked ? "正在从官网读取日程…"
      : plan.data.checked ? "没有符合的日程" : "官网暂时连不上，过一会儿再看。"));
  }
  list.append(h("p", { class: "plan-note" }, `日期和时间是日本时间${localDiffers() ? "，下面的小字是当地时间" : ""}。临时改动以官网为准。`));
  list.scrollTop = place;
  markPlanDay();
}

/* Grey lines in the shape of what is coming, the first time only. */
function drawPlanWaiting() {
  $("planGrid").replaceChildren();
  $("planKinds").replaceChildren();
  $("planList").replaceChildren(...[3, 4, 2].map((rows) => h("section", { class: "plan-day waiting" }, h("header", {}, h("b")),
    h("div", {}, Array.from({ length: rows }, () => h("div", { class: "plan-row" }, h("i"), h("i"), h("i")))))));
}

const daysUntil = (day) => Math.round((new Date(`${day}T00:00:00Z`) - new Date(`${today()}T00:00:00Z`)) / 86400000);
const localDiffers = () => new Date().getTimezoneOffset() !== -540;

/* 0:15 in Japan is still the evening before in China. */
function hereTime(item) {
  if (!item.time || !localDiffers()) return "";
  const moment = eventMoment(item);
  const day = `${moment.getFullYear()}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())}`;
  return `${day < item.day ? "前日 " : day > item.day ? "次日 " : ""}${pad(moment.getHours())}:${pad(moment.getMinutes())}`;
}

function planPeople(item) {
  if (item.birthday) return null;
  const own = item.groups.map(siteMember).filter(Boolean);
  const names = item.members.length > 6 ? [...item.members.slice(0, 5), `等 ${item.members.length} 人`] : item.members;
  if (!own.length && !names.length) return null;
  return h("span", { class: "plan-people" }, own.slice(0, 5).map((member) => avatar(member.avatar_url, member.name)),
    h("span", { lang: "ja" }, (names.length ? names : own.map((member) => member.name)).join("、")));
}

function planRow(item) {
  const reminder = isReminded(item);
  const over = item.time && item.day === plan.data.today && !isComing({ day: item.day, time: item.until > item.time ? item.until : item.time });
  const visit = item.birthday && visitBirthday(item.birthday);
  const details = !item.birthday && plan.open === item.key;
  const [label, mark] = PLAN_KINDS[item.kind];
  return h("article", { class: `plan-row ${item.kind} ${over ? "over" : ""} ${item.groups.length ? "own" : ""} ${details ? "open" : ""}`, "data-key": item.key },
    h("button", {
      type: "button", class: "plan-main", "aria-expanded": item.birthday ? null : String(details), disabled: Boolean(item.birthday) && !visit,
      onclick: (event) => {
        if (item.birthday) return visit();
        plan.open = details ? "" : item.key;
        const row = event.currentTarget.closest(".plan-row");
        const other = $("planList").querySelector(".plan-row.open");
        if (other && other !== row) closePlanRow(other);
        const next = planRow(item);
        row.replaceWith(next);
        next.querySelector(".plan-main").focus({ preventScroll: true });
      }
    },
    h("span", { class: "plan-time" }, h("b", {}, item.time), h("small", {}, hereTime(item))),
    h("span", { class: "plan-kind", title: label }, icon(mark)),
    h("span", { class: "plan-words" },
      h("span", { class: "plan-where" }, item.birthday ? "生日" : item.kind === "deadline" ? h("em", {}, "截止") : item.where || label),
      h("b", { lang: item.article?.title_zh ? "zh-CN" : "ja" }, item.title), planPeople(item))),
    item.birthday || !isComing(item) && !reminder ? null : h("button", {
      type: "button", class: `icon-button bell ${reminder ? "on" : ""}`, "aria-label": "提醒我",
      title: reminder ? `会在 ${localTime(new Date(reminder.at * 1000))} 提醒` : "提醒我",
      onclick: (event) => menuBelow(event.currentTarget, reminderMenu({ day: item.day, time: item.time, text: item.remind }, { entry_id: item.entry }, reminder))
    }, icon("bell")),
    details ? planDetails(item) : null);
}

function closePlanRow(row) {
  row.classList.remove("open");
  row.querySelector(".plan-main").setAttribute("aria-expanded", "false");
  row.querySelector(".plan-details")?.remove();
}

function planDetails(item) {
  const link = (address, label) => h("a", { class: "btn secondary icon", href: address, target: "_blank", rel: "noopener" }, label);
  const time = item.time && item.until ? `${item.time}–${item.until}` : "";
  return h("div", { class: "plan-details selectable" },
    time ? h("p", {}, `日本时间 ${time}`) : null,
    item.members?.length > 6 ? h("p", { lang: "ja" }, item.members.join("、")) : null,
    item.about ? h("p", { lang: "ja" }, item.about) : null,
    h("div", { class: "actions" },
      item.article ? h("button", { type: "button", class: "btn secondary", onclick: () => openFromPlan(item.article) }, "看这条新闻") : link(item.page, item.signup ? `打开 ${SHOP}` : "官网说明"),
      (item.links || []).slice(0, 2).map((address) => link(address, new URL(address).hostname.replace(/^www\./, "")))));
}

function openFromPlan(article) {
  site.view = "list";
  drawShelfTools(site.news);
  void loadShelf(site.news);
  void openArticle(article.entry_id, "news");
}

/* ---------- moving through it ---------- */

function showPlanDay(day, key = "") {
  if (!plan.data) {
    plan.goal = day;
    return;
  }
  plan.month = day.slice(0, 7);
  if (day < plan.from) plan.from = day;
  if (key) plan.open = key;
  drawPlan();
  const section = [...$("planList").querySelectorAll(".plan-day")].find((node) => node.dataset.day >= day);
  if (section) $("planList").scrollTo({ top: section.offsetTop - 6, behavior: calm() ? "auto" : "smooth" });
}

/* From another page, to one entry. */
function openPlan(day = "", key = "") {
  site.view = "schedule";
  plan.kind = "";
  if (key) plan.who = "";
  Object.assign(plan, { goal: plan.data ? "" : day, open: key });
  goTo("news");
  showPart();
  if (!plan.data) return; /* it goes there once it has been read */
  if (day) showPlanDay(day, key);
  else drawPlan();
}

const planDayAt = (list) =>
  [...list.querySelectorAll(".plan-day")].find((node) => node.offsetTop + node.offsetHeight > list.scrollTop + 30)?.dataset.day;

/* What is chosen beside the list must not lead somebody away from the day. */
function stayAtDay(draw) {
  const list = $("planList");
  const day = planDayAt(list);
  draw();
  const section = [...list.querySelectorAll(".plan-day")].find((node) => node.dataset.day >= day);
  list.scrollTop = section && day > plan.from ? section.offsetTop - 6 : 0;
}

function markPlanDay() {
  const list = $("planList");
  const top = planDayAt(list);
  if (!top) return;
  const next = [...list.querySelectorAll(".plan-day")].find((node) => node.dataset.day >= plan.data.today)?.dataset.day;
  $("planToday").hidden = !next || top === next;
  if (top.slice(0, 7) !== plan.month && plan.scrolling) {
    plan.month = top.slice(0, 7);
    drawPlanMonth(planItems().filter(wantedByWho).filter(wantedByKind));
    return;
  }
  for (const button of $("planGrid").querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.dataset.day === top));
}

function planMenu() {
  const save = (mine) => () => saveFile(siteUrl("schedule.ics", { service: app.world, ...(mine ? { mine: 1 } : {}) }),
    `${WORLDS[app.world].name}${mine ? "-我的成员" : ""}-日程.ics`);
  const mine = app.members.some((member) => member.service_id === app.world);
  return [
    mine && { label: "存成日历文件（我的成员和演出）", run: save(true) },
    { label: mine ? "存成日历文件（全部）" : "存成日历文件", run: save(false) },
    { label: "手机和 Outlook 都能打开 .ics 文件", disabled: true }
  ];
}

function connectPlan() {
  const list = $("planList");
  let frame = 0;
  list.addEventListener("scroll", () => {
    window.cancelAnimationFrame(frame);
    frame = window.requestAnimationFrame(() => {
      plan.scrolling = true;
      markPlanDay();
      plan.scrolling = false;
    });
  }, { passive: true });
  const step = (by) => () => {
    if (!plan.data) return;
    const [year, month] = plan.month.split("-").map(Number);
    const next = new Date(Date.UTC(year, month - 1 + by, 1)).toISOString().slice(0, 7);
    showPlanDay(next === plan.data.today.slice(0, 7) ? plan.data.today : `${next}-01`);
  };
  $("planBack").addEventListener("click", step(-1));
  $("planNext").addEventListener("click", step(1));
  $("planMonth").addEventListener("click", () => { if (plan.data) showPlanDay(plan.data.today); });
  $("planWho").addEventListener("change", (event) => {
    plan.who = event.target.value;
    localStorage.setItem(`${PLAN_WHO_STORAGE}-${app.world}`, plan.who);
    stayAtDay(drawPlan);
  });
  $("planToday").addEventListener("click", () => showPlanDay(plan.data.today));
}
