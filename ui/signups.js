/* When one can apply for the next meet-and-greets, as the ticket shop says, and
   noting that one has.  Uses the helpers of app.js, site.js, schedule.js and meets.js. */

const SHOP = "forTUNE music";
const SHOP_LOOK_AGAIN = 2500;

const shortMoment = (moment) => `${Number(moment.slice(5, 7))}月${Number(moment.slice(8, 10))}日 ${moment.slice(11)}`;
const roundState = (round, now = japanNow()) => (now < round.start ? "before" : now < round.end ? "open" : "over");
const roundName = (round) => round.name || "报名";
const appliedIn = (event, round) => meets.list.filter((meet) => meet.signup === event.id && (meet.round || "") === round.name);

/* The event a report belongs to: the one that was applied for, or what there is on that day. */
const eventOfMeet = (meet) => meets.signups.find((event) => event.id === meet.signup)
  || (meet.signup ? null : meets.signups.find((event) => event.days.includes(meet.day) && (!meet.event || meet.event === event.title)));

/* The one that can be applied for, or else the last one that could. */
function roundNow(event) {
  const now = japanNow();
  return event.rounds.find((round) => roundState(round, now) === "open") || event.rounds.filter((round) => round.start <= now).at(-1) || event.rounds[0];
}

/* Both dates come from the shop, so there is nothing to copy. */
const joinRound = (meet, event, round) => Object.assign(meet, {
  signup: event.id, round: round.name, result_at: round.result || meet.result_at || "", pay_by: round.pay_by || meet.pay_by || ""
});

/* ---------- on the page, while nothing is open ---------- */

function signUpCard() {
  const events = meets.signups.map((event) => ({ event, rounds: event.rounds.filter((round) => (round.pay_by || round.end) > japanNow()) }))
    .filter(({ rounds }) => rounds.length);
  if (!events.length) return null;
  return h("section", { class: "signups" },
    h("header", {}, h("h3", {}, "报名"), h("p", {}, `${SHOP}，日本时间`),
      h("button", {
        type: "button", class: `icon-button bell ${meets.tell ? "on" : ""}`, "aria-label": meets.tell ? "报名提醒，已打开" : "报名提醒，已关闭",
        title: meets.tell ? "每一轮开始时和截止前 3 小时会提醒，点一下关掉" : "提醒已关，点一下打开", onclick: () => void tellSignUps(!meets.tell)
      }, icon("bell"))),
    events.map(signUpEvent));
}

function signUpEvent({ event, rounds }) {
  const own = event.own.map((name) => memberCalled(name)).filter(Boolean);
  const days = event.days.filter((day) => day >= today());
  return h("article", { class: "signup" },
    h("div", { class: "signup-head" },
      h("div", {}, h("b", { lang: "ja" }, event.title), h("small", {}, days.length ? `见面日：${days.map(plainDay).join("、")}` : "")),
      own.length ? h("span", { class: "signup-own", title: `参加：${own.map((member) => member.name).join("、")}` }, own.slice(0, 4).map((member) => avatar(member.avatar_url, member.name))) : null,
      h("a", { class: "btn secondary", href: event.page, target: "_blank", rel: "noopener", title: `用浏览器打开 ${SHOP}` }, "去报名")),
    rounds.map((round) => signUpRow(event, round)));
}

function signUpRow(event, round) {
  const state = roundState(round);
  const mine = appliedIn(event, round);
  const [label, words] = {
    open: ["正在报名", [`${shortMoment(round.end)} 截止`, momentLeft(round.end)]],
    before: ["还没开始", [`${shortMoment(round.start)} 开始，${shortMoment(round.end)} 截止`]],
    over: ["已截止", [round.result && round.result > japanNow() ? `${shortMoment(round.result)} 出结果` : "结果已公布", round.pay_by ? `中了的话 ${shortMoment(round.pay_by)} 前付款` : ""]]
  }[state];
  return h("div", { class: `signup-row ${state}` },
    h("b", {}, roundName(round)), h("i", {}, label), h("span", {}, words.filter(Boolean).join(" · ")),
    mine.length ? h("button", { type: "button", class: "link", onclick: () => openMeet(mine[0]) }, `已申请 ${mine.length} 位`) : null,
    state === "before" ? null : h("button", { type: "button", class: "btn secondary", title: "记下申请了谁，出结果和付款前会提醒", onclick: () => noteApplication(event, round) }, mine.length ? "再记一位" : "我申请了"));
}

async function tellSignUps(tell) {
  try {
    await post("/api/meets/signups", { tell });
    meets.tell = tell;
    drawMeetPane();
    toast(tell ? "每一轮开始时和截止前 3 小时会用桌面通知提醒" : "不再提醒报名时间");
  } catch (error) {
    toast(error.message, "error");
  }
}

/* First with whom; everything else is known already. */
function noteApplication(event, round) {
  meets.fresh = joinRound({ stage: "applied", event: event.title, day: event.days.find((day) => day >= today()) || today() }, event, round);
  newMeet();
}

/* From the home page and from a notification. */
async function showSignUps() {
  await meetsLoaded();
  Object.assign(meets, { open: null, choosing: false, who: "" });
  goTo("memories", "meets");
}

/* ---------- in a report ---------- */

function roundChoice(meet, event, changed) {
  return h("select", { "aria-label": "第几次报名", onchange: (happened) => { joinRound(meet, event, event.rounds[Number(happened.target.value)]); changed(); } },
    event.rounds.map((round, index) => h("option", { value: String(index), selected: round.name === (meet.round || "") }, roundName(round))));
}

/* The days of the event instead of a whole calendar. */
function eventDayChoice(meet, event, changed) {
  const days = [...new Set([...event.days.filter((day) => day >= today()), meet.day])].sort();
  return h("select", { class: "meet-days", "aria-label": "哪一天", onchange: (happened) => { meet.day = happened.target.value; changed(); } },
    days.map((day) => h("option", { value: day, selected: day === meet.day }, niceDay(day))));
}
