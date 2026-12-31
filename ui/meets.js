/* Meet-and-greets: a report is written like a chat, kept at once and made into a
   picture.  Uses the helpers of app.js, days.js, memories.js, review.js and pictures.js. */

const meets = { world: "", list: [], events: {}, people: [], signups: [], tell: true, fresh: null, open: null, choosing: false, who: "", saving: Promise.resolve(), timer: 0 };

const SPEAKERS = { me: "我", member: "成员", staff: "工作人员", thought: "心里话" };
const MOST_PARTS = 8;
const JUST_NOW = 6; /* days after an event in which a new report is most likely about it */

const samePerson = (one, other) => plainName(one) === plainName(other);
const withoutSpace = (name) => name.replace(/\s/g, "");
const isPlanned = (meet) => meet.day > today();
/* Neither what is still to come nor what came to nothing. */
const hasHappened = (meet) => !isPlanned(meet) && meet.stage !== "lost" && (meet.stage !== "applied" || meet.lines.length > 0);
const STAGES = { applied: "已申请", won: "当选", lost: "落选" };
const latestFirst = (a, b) => b.day.localeCompare(a.day) || b.part - a.part || String(b.created).localeCompare(String(a.created));
const partWords = (meet) => (meet.part ? `第${meet.part}部` : "");
const meetsWith = (name, year = "") => meets.list.filter((meet) => samePerson(meet.member, name) && meet.day.startsWith(year) && hasHappened(meet));

function resetMeets() {
  window.clearTimeout(meets.wait);
  Object.assign(meets, { world: "", list: [], events: {}, people: [], signups: [], fresh: null, open: null, choosing: false, who: "" });
}

/* For the home page, which may be drawn before the reports were read. */
const comingMeets = () => (meets.world !== app.world ? site.overview?.meets || []
  : meets.list.filter(({ day, stage }) => stage !== "lost" && daysUntil(day) >= 0 && daysUntil(day) <= 45).sort((a, b) => latestFirst(b, a)));

/* Read again whenever the page is opened; what is being written stays. */
async function loadMeets() {
  const world = app.world;
  await meets.saving;
  const data = await localApi(`/api/meets?${new URLSearchParams({ service: world })}`);
  if (world !== app.world) return;
  const { open } = meets;
  meets.list = data.meets.map((meet) => (open && meet.id === open.id ? open : meet));
  Object.assign(meets, { events: data.events, signups: data.signups, tell: data.tell, world });
  window.clearTimeout(meets.wait);
  /* The shop is being read; once it has answered, its rounds are shown. */
  if (data.checking) meets.wait = window.setTimeout(() => void loadMeets().then(showNews).catch(() => {}), SHOP_LOOK_AGAIN);
}

function showNews() {
  if (app.page === "memories" && memories.place === "meets" && !meets.open && !meets.choosing) drawMeetPane();
}

const meetsLoaded = async () => { if (meets.world !== app.world) await loadMeets(); };

async function openMeets() {
  try {
    await loadMeets();
    drawMeets();
    if (!meets.people.length) await loadPeople();
  } catch (error) {
    toast(error.message, "error");
  }
}

async function loadPeople() {
  const world = app.world;
  const { people } = await localApi(`/api/meets/people?${new URLSearchParams({ service: world })}`);
  if (world !== app.world || !people.length) return;
  meets.people = people;
  if (app.page === "memories" && memories.place === "meets") {
    drawMeetList();
    if (meets.choosing) drawPeople(); else if (!meets.open) drawMeetPane();
  }
}

/* ---------- faces ---------- */

/* The avatar of the messages where it is small, the official photo of that day where it is large. */
function faceUrl(name, day = "") {
  const own = memberCalled(name)?.avatar_url;
  return (!day && own) || `/api/blog/portrait?${new URLSearchParams({ member: name, day: `${day || today()}T12:00:00+09:00` })}`;
}

function meetFace(name, day = "") {
  const face = avatar(faceUrl(name, day), name);
  /* Not everybody has an official photo. */
  const own = day && memberCalled(name)?.avatar_url;
  if (own) face.addEventListener("error", () => { face.src = own; }, { once: true });
  return face;
}

/* In a report the photo the user chose comes first. */
const photoOf = (meet) => (meet.photo ? pictureUrl(meet.photo) : faceUrl(meet.member));
const largePhotoOf = (meet) => loadImage(meet.photo ? pictureUrl(meet.photo) : faceUrl(meet.member, meet.day)).catch(() => loadImage(photoOf(meet))).catch(() => null);
const faceOf = (meet) => avatar(photoOf(meet), meet.member);

/* Without what was left out and the pictures. */
const wordsIn = (meet) => meet.lines.filter((line) => line.who !== "cut" && line.who !== "picture");

/* The own members first, then those met before, then everybody else. */
function peopleToMeet(others = []) {
  const found = new Map();
  const add = (name, near) => {
    const plain = plainName(name);
    if (!found.has(plain)) found.set(plain, { name, near });
    else if (/\s/.test(name) && !/\s/.test(found.get(plain).name)) found.get(plain).name = name;
  };
  worldMembers().forEach(({ name }) => add(name, true));
  meets.list.forEach(({ member }) => add(member, true));
  others.forEach((name) => add(name, false));
  meets.people.filter(({ active }) => active).forEach(({ name }) => add(name, false));
  (app.birthdays?.[app.world] || []).forEach(({ name }) => add(name, false));
  meets.people.filter(({ active }) => !active).forEach(({ name }) => add(name, null));
  return [...found.values()];
}

/* ---------- the page ---------- */

function drawMeets() {
  drawMeetList();
  if (meets.choosing) drawPeople(); else drawMeetPane();
}

function drawMeetList() {
  const names = [...new Map(meets.list.map(({ member }) => [plainName(member), member])).values()];
  if (!names.some((name) => name === meets.who)) meets.who = "";
  const select = $("meetsWho");
  select.replaceChildren(h("option", { value: "" }, "所有成员"), ...names.map((name) => h("option", { value: name }, name)));
  select.value = meets.who;
  select.hidden = names.length < 2;
  const shown = meets.list.filter((meet) => !meets.who || samePerson(meet.member, meets.who)).sort(latestFirst);
  const groups = new Map();
  const group = (name, meet) => groups.set(name, [...(groups.get(name) || []), meet]);
  shown.filter(isPlanned).reverse().forEach((meet) => group("接下来", meet));
  shown.filter((meet) => !isPlanned(meet)).forEach((meet) => group(`${meet.day.slice(0, 4)}年${Number(meet.day.slice(5, 7))}月`, meet));
  $("meetSide").hidden = !meets.list.length && !meets.open;
  $("meetList").replaceChildren(...[...groups].flatMap(([name, list]) => [h("h3", { class: "list-month" }, name), ...list.map(meetNode)]));
}

function meetNode(meet) {
  const words = wordsIn(meet);
  const first = words.find((line) => line.who === "member") || words[0];
  return h("button", {
    type: "button", class: "post meet-post", role: "option", "data-meet": meet.id, "aria-selected": String(meet === meets.open),
    onclick: () => openMeet(meet)
  },
    faceOf(meet),
    h("div", {},
      h("div", { class: "post-top" }, h("span", {}, [plainDay(meet.day), partWords(meet)].filter(Boolean).join(" · ")),
        h("time", { class: waitsForPayment(meet) ? "due" : "" }, waitsForPayment(meet) ? "待付款" : meet.stage === "lost" ? STAGES.lost
          : isPlanned(meet) ? (meet.stage === "applied" ? STAGES.applied : `${daysUntil(meet.day)} 天后`) : `${meet.tickets} 张`)),
      h("b", { lang: "ja" }, meet.member),
      h("small", { lang: "ja" }, first ? first.text.replace(/\s+/g, " ") : meet.event || "还没有写")));
}

/* Times of the ticket site are those of Japan, wherever this computer is. */
const japanNow = () => { const { day, time } = tokyo(Date.now()); return `${day}T${time}`; };
const waitsForPayment = (meet) => meet.stage === "won" && !meet.paid && meet.pay_by > japanNow();

/* "还有 1 天 5 小时" */
function momentLeft(moment) {
  const minutes = Math.round((new Date(`${moment}Z`) - new Date(`${japanNow()}Z`)) / 60000);
  if (minutes <= 0) return "";
  const [days, hours] = [Math.floor(minutes / 1440), Math.floor((minutes % 1440) / 60)];
  return `还有 ${days ? `${days} 天${hours ? ` ${hours} 小时` : ""}` : hours ? `${hours} 小时` : `${minutes} 分钟`}`;
}

function openMeet(meet) {
  Object.assign(meets, { open: meet, choosing: false });
  showPart(Boolean(meet));
  drawMeets();
}

/* From anywhere in the program. */
async function visitMeet(id) {
  await meetsLoaded();
  const meet = meets.list.find((item) => item.id === id);
  if (meet) Object.assign(meets, { open: meet, choosing: false, who: "" });
  goTo("memories", "meets");
  showPart(Boolean(meet));
}

const meetLine = (meet, note = "") => h("button", { type: "button", class: "blog-line meet-line", onclick: () => void visitMeet(meet.id) },
  faceOf(meet),
  h("div", {}, h("b", { lang: "ja" }, meet.member),
    h("span", { lang: "ja" }, [note, meet.event || "见面会", partWords(meet)].filter(Boolean).join(" · "))));

/* ---------- a new one: first whom, then what ---------- */

function newMeet() {
  if (meets.open) meets.fresh = null;
  if (!meets.open || meets.open.id) meets.open = null;
  meets.choosing = true;
  showPart();
  drawMeets();
}

function likelyDay() {
  const now = today();
  const recent = Object.keys(meets.events).filter((day) => day <= now && -daysUntil(day) <= JUST_NOW).sort();
  return recent.at(-1) || now;
}

function drawPeople() {
  const list = h("div", { class: "face-grid" });
  const choose = (name) => {
    meets.choosing = false;
    if (meets.open) {
      meets.open.member = name;
      void saveMeet(meets.open);
    } else {
      const day = likelyDay();
      meets.open = {
        id: "", service: app.world, member: name, day, photo: "", event: eventOf(day), part: 0, tickets: 1, cost: 0, lines: [], note: "", created: "", ...meets.fresh
      };
      if (meets.fresh) { meets.open.touched = true; void saveMeet(meets.open); }
      meets.fresh = null;
    }
    drawMeets();
    $("meetPane").querySelector(".say-bar textarea").focus();
  };
  const field = h("input", {
    type: "search", placeholder: "找名字，或写一个名单里没有的名字", "aria-label": "找名字",
    oninput: () => draw(field.value.trim()),
    onkeydown: (event) => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      list.querySelector("button")?.click();
    }
  });
  /* Only who can be met there, unless somebody else is looked for. */
  const there = meets.fresh && meets.signups.find((event) => event.id === meets.fresh.signup)?.members || [];
  const all = there.length ? peopleToMeet(there).map((person) => (there.some((name) => samePerson(name, person.name)) ? person : { ...person, near: null })) : peopleToMeet();
  const draw = (text) => {
    const needle = plainName(text);
    const read = (name) => `${memberCalled(name)?.roman || ""} ${meets.people.find((person) => samePerson(person.name, name))?.kana || ""}`;
    const found = all.filter(({ name, near }) => (needle ? plainName(`${name} ${read(name)}`).includes(needle) || calledSo(name, text) : near !== null));
    const own = text && !found.length ? [{ name: text, near: false, typed: true }] : [];
    list.replaceChildren(...[...found, ...own].map(({ name, near, typed }) => h("button", { type: "button", class: near ? "near" : "", onclick: () => choose(name) },
      meetFace(name, typed ? "" : today()), h("span", { lang: "ja" }, typed ? `用“${name}”` : name))));
  };
  draw("");
  $("meetPane").replaceChildren(
    h("header", { class: "meet-head" }, h("h2", {}, meets.open ? "改成哪位成员？" : meets.fresh ? "申请了哪位成员？" : "和谁见面了？"),
      h("label", { class: "search" }, icon("search"), field),
      h("button", { type: "button", class: "icon-button", title: "取消", "aria-label": "取消", onclick: () => { Object.assign(meets, { choosing: false, fresh: null }); drawMeets(); } }, icon("close"))),
    h("div", { class: "scroll" }, list));
  field.focus();
}

/* ---------- nothing open: what it all adds up to ---------- */

function drawMeetPane() {
  if (meets.open) { drawMeetEditor(meets.open); return; }
  const past = meets.list.filter((meet) => hasHappened(meet) && (!meets.who || samePerson(meet.member, meets.who)));
  const signUps = meets.who ? null : signUpCard();
  if (!past.length) {
    $("meetPane").replaceChildren(h("div", { class: "scroll" }, signUps ? h("div", { class: "footprint meet-front" }, signUps) : "", h("div", { class: "memory-empty" }, icon("chat"),
      h("h2", {}, "记下每一次见面"),
      h("p", {}, "和谁见了面、说了什么，像聊天一样一句句写下来，可以做成图片发给朋友。只保存在这台电脑上。"),
      h("button", { type: "button", class: "btn", onclick: newMeet }, "写第一篇 repo"))));
    return;
  }
  const sum = (list, name) => list.reduce((total, meet) => total + meet[name], 0);
  const days = past.map(({ day }) => day).sort();
  const cost = sum(past, "cost");
  const ago = -daysUntil(days.at(-1));
  const people = new Map();
  for (const meet of past) {
    const row = people.get(plainName(meet.member)) || { name: meet.member, times: 0, tickets: 0 };
    row.times += 1;
    row.tickets += meet.tickets;
    people.set(plainName(meet.member), row);
  }
  const ranking = [...people.values()].sort((a, b) => b.tickets - a.tickets || b.times - a.times);
  const tile = (label, value, unit, note = "") => h("div", { class: "stat" }, h("small", {}, label), h("b", {}, value, h("i", {}, unit)), h("span", {}, note));
  const tiles = [
    tile("张数", number(sum(past, "tickets")), "张", `平均每次 ${(sum(past, "tickets") / past.length).toFixed(1).replace(".0", "")} 张`),
    meets.who ? null : tile("见过的成员", String(ranking.length), "位", ranking.length > 1 ? `见 ${withoutSpace(ranking[0].name)} 最多` : ""),
    tile("最近一次", ago ? String(ago) : "今天", ago ? "天前" : "", plainDay(days.at(-1))),
    tile("记下的话", number(past.reduce((total, meet) => total + wordsIn(meet).length, 0)), "句"),
    cost ? tile("花费", number(cost), "日元", `平均每次 ${number(Math.round(cost / past.length))}`) : null
  ].filter(Boolean);
  $("meetPane").replaceChildren(h("div", { class: "scroll" }, h("div", { class: "footprint meet-front" }, signUps,
    h("header", { class: "foot-hero" }, slopeArt(),
      meets.who ? meetFace(meets.who, today()) : null,
      h("div", {},
        h("h2", { lang: meets.who ? "ja" : null }, meets.who || `${WORLDS[app.world].name}的见面会`),
        h("p", {}, `从 ${Number(days[0].slice(0, 4))}年${plainDay(days[0])}起`),
        h("p", { class: "hero-number" }, h("b", {}, number(past.length)), "次见面"))),
    h("div", { class: "stats", style: `--tiles: ${tiles.length}` }, tiles),
    !meets.who && ranking.length > 1 ? h("section", { class: "foot-card" },
      h("header", {}, h("h3", {}, "每位成员"), h("p", {}, "按张数排，点名字只看这位成员")),
      h("div", { class: "member-bars" }, ranking.map(({ name, times, tickets }) => h("button", {
        type: "button", onclick: () => { meets.who = name; drawMeets(); }
      }, meetFace(name), h("span", { lang: "ja" }, name),
        h("i", {}, h("em", { style: `width:${(tickets / ranking[0].tickets) * 100}%` })), h("small", {}, `${tickets} 张 · ${times} 次`))))) : null)));
}

/* ---------- writing ---------- */

/* Kept as soon as there is something to keep; one after the other. */
function saveMeet(meet) {
  window.clearTimeout(meets.timer);
  if (!(meet.id || meet.lines.length || meet.note || meet.touched)) return meets.saving;
  const world = meet.service; /* the page may show the other group by now */
  meets.saving = meets.saving.then(async () => {
    const { meet: saved } = await post("/api/meets/save", { ...meet, service: world });
    Object.assign(meet, { id: saved.id, created: saved.created, changed: saved.changed });
    if (world !== app.world || meet.gone) return;
    if (!meets.list.includes(meet)) meets.list.push(meet);
    drawMeetList();
  }).catch((error) => toast(`没有保存成功：${error.message}`, "error"));
  return meets.saving;
}

function saveSoon(meet) {
  window.clearTimeout(meets.timer);
  meets.timer = window.setTimeout(() => void saveMeet(meet), 700);
}

const eventOf = (day) => meets.events[day]?.[0] || meets.list.find((meet) => meet.day === day && meet.event)?.event || "";

/* What it may have been: of that day, then what comes and was around it, then what was written before. */
function eventMenu(meet, set) {
  const near = Object.keys(meets.events).filter((day) => day !== meet.day).sort((a, b) => Math.abs(daysUntil(a)) - Math.abs(daysUntil(b))).slice(0, 6).sort();
  const used = [...new Set(meets.list.map(({ event }) => event).filter(Boolean))].slice(0, 6);
  const entries = [
    ...(meets.events[meet.day] || []).map((name) => ({ label: name, run: () => set(name) })), "-",
    ...near.flatMap((day) => meets.events[day].map((name) => ({ label: `${plainDay(day)}  ${name}`, run: () => set(name, day) }))), "-",
    ...used.filter((name) => !(meets.events[meet.day] || []).includes(name)).map((name) => ({ label: name, run: () => set(name) }))
  ];
  return entries.some((item) => item !== "-") ? entries : [{ label: "官网日程里最近没有见面会", disabled: true }];
}

function meetFacts(meet) {
  const changed = () => { meet.touched = true; void saveMeet(meet); };
  const day = h("input", { type: "hidden", value: meet.day, "data-day": true, onchange: () => {
    if (!meet.event || meet.event === eventOf(meet.day)) event.value = meet.event = eventOf(day.value);
    meet.day = day.value;
    changed();
  } });
  const amount = (name, label, unit, longest) => h("label", { class: `amount ${name}` },
    h("input", {
      inputMode: "numeric", maxLength: longest, value: meet[name] || "", placeholder: name === "cost" ? "花费" : "1", "aria-label": label,
      onfocus: (happened) => happened.target.select(),
      onchange: (happened) => {
        meet[name] = Math.max(0, Math.floor(Number(happened.target.value.replace(/[０-９]/g, (digit) => String.fromCharCode(digit.charCodeAt(0) - 65248)).replace(/[,，\s]/g, "")) || 0));
        if (name === "tickets") meet[name] = Math.max(1, meet[name]);
        happened.target.value = meet[name] || "";
        changed();
      }
    }), h("span", {}, unit));
  const event = h("input", {
    lang: "ja", value: meet.event, maxLength: 160, placeholder: "哪一场？", "aria-label": "活动",
    onchange: () => { meet.event = event.value.trim(); changed(); }
  });
  const setEvent = (name, when = "") => {
    event.value = meet.event = name;
    if (when) { meet.day = when; day.value = when; }
    changed();
  };
  const known = isPlanned(meet) ? eventOfMeet(meet) : null;
  const starts = known?.parts || {};
  const parts = Math.max(meet.part, Object.keys(starts).length || MOST_PARTS);
  const setPart = (part) => {
    /* The time goes along, unless the user has written another one. */
    if (starts[part] && (!meet.time || Object.values(starts).includes(meet.time))) meet.time = starts[part];
    meet.part = part;
    changed();
    $("meetPane").querySelector(".meet-plan")?.replaceWith(meetPlan(meet));
  };
  const facts = h("div", { class: "meet-facts" },
    known?.days.length && known.id === meet.signup ? eventDayChoice(meet, known, changed) : h("div", { class: "meet-day" }, day),
    h("select", { class: known ? "meet-parts" : null, "aria-label": "第几部", onchange: (happened) => setPart(Number(happened.target.value)) },
      h("option", { value: "0" }, "第几部"), Array.from({ length: parts }, (_, index) => h("option", { value: String(index + 1), selected: meet.part === index + 1 },
        `第${index + 1}部${starts[index + 1] ? ` ${starts[index + 1]}` : ""}`))),
    amount("tickets", "张数", "张", 3), amount("cost", "花费", "日元", 8),
    h("div", { class: "meet-event" }, event,
      h("button", { type: "button", class: "icon-button", title: "从官网日程里选", "aria-label": "从官网日程里选", onclick: (happened) => menuBelow(happened.currentTarget, eventMenu(meet, setEvent)) }, icon("calendar"))));
  if (facts.contains(day)) momentField(day);
  return facts;
}

/* Before the day: did it work out, and until when is it to be paid? */
function meetPlan(meet) {
  if (daysUntil(meet.day) < 0) return null;
  const box = h("div", { class: "meet-plan" });
  const changed = () => { meet.touched = true; void saveMeet(meet); };
  const moment = (name, empty, usual) => {
    const input = h("input", { type: "hidden", value: meet[name] || "", "data-optional": true, "data-empty": empty, "data-usual": usual, onchange: () => { meet[name] = input.value; changed(); draw(); } });
    return h("div", { class: "meet-moment" }, input);
  };
  const event = eventOfMeet(meet);
  const setStage = (stage) => {
    meet.stage = stage;
    if (stage === "applied" && event && !meet.signup) joinRound(meet, event, roundNow(event));
    changed();
    draw();
  };
  const draw = () => {
    const late = meet.stage === "won" && !meet.paid && meet.pay_by && !waitsForPayment(meet);
    box.classList.toggle("due", waitsForPayment(meet) || Boolean(late));
    box.replaceChildren(...[
      h("select", { "aria-label": "状态", onchange: (happened) => setStage(happened.target.value) },
        h("option", { value: "" }, "还没申请"), Object.entries(STAGES).map(([value, label]) => h("option", { value, selected: meet.stage === value }, label))),
      ...(meet.stage === "applied" ? [event && meet.signup ? roundChoice(meet, event, () => { changed(); draw(); }) : null, h("span", {}, "结果"), moment("result_at", "什么时候公布", "18:00")] : []),
      ...(meet.stage === "won" ? [
        h("label", { class: "choice" }, h("input", { type: "checkbox", checked: Boolean(meet.paid), onchange: (event) => { meet.paid = event.target.checked; changed(); draw(); } }), "已付款"),
        ...(meet.paid ? [] : [h("span", {}, "付款截止"), moment("pay_by", "填一下，会提醒你", "23:00")]),
        meet.paid || !meet.pay_by ? null : h("em", {}, late ? "已经过了截止时间" : momentLeft(meet.pay_by))
      ] : []),
      meet.stage === "lost" ? null : h("label", { class: "meet-time" }, h("span", {}, "日本时间"), h("input", {
        value: meet.time || "", maxLength: 5, placeholder: "11:00", inputMode: "numeric", "aria-label": "几点开始，日本时间",
        onfocus: (event) => event.target.select(),
        onchange: (event) => {
          const [, hours, minutes] = /^\s*(\d{1,2})\D?(\d{2})?\s*$/.exec(event.target.value) || [];
          meet.time = hours && Number(hours) < 24 && Number(minutes || 0) < 60 ? `${hours.padStart(2, "0")}:${minutes || "00"}` : "";
          event.target.value = meet.time;
          changed();
        }
      }))
    ].filter(Boolean));
    box.querySelectorAll('input[type="hidden"]').forEach(momentField);
  };
  draw();
  return box;
}

function drawMeetEditor(meet) {
  const talk = h("div", { class: "talk" });
  const note = h("textarea", {
    class: "short", value: meet.note, maxLength: 5000, placeholder: "整体感想，可以不写", "aria-label": "整体感想",
    oninput: () => { meet.note = note.value; saveSoon(meet); }, onblur: () => void saveMeet(meet)
  });
  $("meetPane").replaceChildren(
    h("header", { class: "meet-head" },
      h("button", { type: "button", class: "meet-photo", title: "换照片", "aria-label": "换照片", onclick: () => void changePhoto(meet) }, faceOf(meet), icon("photo")),
      h("button", { type: "button", class: "meet-who", title: "换一位成员", onclick: () => { meets.choosing = true; drawPeople(); } },
        h("b", { lang: "ja" }, meet.member)),
      daysUntil(meet.day) >= 0
        ? h("button", { type: "button", class: "btn", title: "当天看着说的大字卡，也可以倒计时练习", onclick: () => void openCue(meet) }, "提词卡")
        : h("button", { type: "button", class: "btn", onclick: () => void shareMeet(meet) }, "做成图片"),
      h("button", { type: "button", class: "icon-button", title: "更多", "aria-label": "更多", "aria-haspopup": "menu", onclick: (event) => menuBelow(event.currentTarget, meetMenu(meet)) }, icon("more")),
      h("button", { type: "button", class: "icon-button", title: "关闭", "aria-label": "关闭", onclick: () => openMeet(null) }, icon("close"))),
    ...[meetFacts(meet), meetPlan(meet)].filter(Boolean),
    h("div", { class: "scroll" }, talk, h("div", { class: "meet-note" }, note)),
    sayBar(meet));
  drawTalk(meet);
}

function drawTalk(meet, down = false) {
  const box = $("meetPane").querySelector(".talk");
  if (!box) return;
  box.replaceChildren(...(meet.lines.length ? meet.lines.map((line, index) => talkLine(meet, line, meet.lines[index - 1]))
    : [h("p", { class: "talk-hint" }, isPlanned(meet) ? "先写好想说的话。写中文也可以，打开“提词卡”能换成日语，并标上读音" : "从第一句开始写；已经写好的整段对话，直接粘贴进来就会自动分开")]));
  if (down) box.parentElement.scrollTop = box.offsetHeight;
}

const isJapanese = (text) => /[ぁ-ヶ]/.test(text);

function talkLine(meet, line, before) {
  const words = (name, label) => {
    const node = h("div", {
      class: name, contentEditable: "plaintext-only", spellcheck: false, role: "textbox", "aria-label": label, lang: name === "zh" || !isJapanese(line.text) ? "zh-CN" : "ja",
      oninput: () => {
        line[name] = node.innerText.trim();
        if (name === "text") delete line.kana; /* it was how the former words are read */
        saveSoon(meet);
      },
      onkeydown: (event) => {
        if (event.key === "Escape" || (event.key === "Enter" && !event.shiftKey && !event.isComposing)) { event.preventDefault(); event.stopPropagation(); node.blur(); }
      },
      onblur: () => {
        if (name === "text" && !line.text && !line.gone) removeLine(meet, line);
        else if (!line.gone) void saveMeet(meet);
      }
    }, line[name]);
    return node;
  };
  return h("div", { class: `talk-line ${line.who} ${before?.who === line.who ? "again" : ""}`, "data-line": meet.lines.indexOf(line) },
    line.who === "member" ? faceOf(meet) : null,
    line.who === "picture" ? h("img", { class: "talk-picture", src: pictureUrl(line.text), alt: "图片" }) : line.who === "cut" ? h("div", { class: "talk-words", "aria-label": "省略" }, h("i"), h("i"), h("i")) : h("div", { class: "talk-words" },
      line.who === "staff" ? h("small", {}, SPEAKERS.staff) : null,
      words("text", SPEAKERS[line.who]), line.kana && daysUntil(meet.day) >= 0 ? words("kana", "读音") : null, line.zh ? words("zh", "译文") : null),
    h("button", { type: "button", class: "icon-button", title: "这一句", "aria-label": "这一句的更多操作", "aria-haspopup": "menu", onclick: (event) => menuBelow(event.currentTarget, lineMenu(meet, line)) }, icon("more")));
}

function removeLine(meet, line) {
  const at = meet.lines.indexOf(line);
  if (at < 0) return;
  line.gone = true;
  meet.lines.splice(at, 1);
  drawTalk(meet);
  void saveMeet(meet);
}

function lineMenu(meet, line) {
  const at = meet.lines.indexOf(line);
  const change = (run) => () => { run(); drawTalk(meet); void saveMeet(meet); };
  const move = (step) => change(() => { meet.lines.splice(at, 1); meet.lines.splice(at + step, 0, line); });
  const spoken = line.who !== "cut" && line.who !== "picture";
  return [
    ...(spoken ? Object.entries(SPEAKERS).map(([who, label]) => ({ label: who === "member" ? withoutSpace(meet.member) : label, checked: line.who === who, run: change(() => { line.who = who; }) })) : []), "-",
    { label: "上移", disabled: !at, run: move(-1) },
    { label: "下移", disabled: at === meet.lines.length - 1, run: move(1) },
    spoken && { label: "在后面加省略号", run: change(() => meet.lines.splice(at + 1, 0, { who: "cut", text: "" })) },
    { label: "在后面加图片", run: () => void chooseFiles(true).then((files) => addPictures(meet, files, at + 1)) },
    line.zh && { label: "重新翻译这一句", run: () => { delete line.zh; void translateMeet(meet); } },
    "-", { label: "删除", danger: true, run: () => removeLine(meet, line) }
  ];
}

async function addPictures(meet, files, at = meet.lines.length) {
  try {
    const lines = [];
    for (const file of files) lines.push({ who: "picture", text: await keepFile(file) });
    if (!lines.length) return;
    meet.lines.splice(at, 0, ...lines);
    if (meets.open === meet) drawTalk(meet, at + lines.length === meet.lines.length);
    void saveMeet(meet);
  } catch (error) {
    toast(error.message, "error");
  }
}

async function changePhoto(meet) {
  const used = meets.list.filter((other) => samePerson(other.member, meet.member)).sort(latestFirst).map(({ photo }) => photo).filter(Boolean);
  try {
    const photo = await choosePortrait({ member: meet.member, day: meet.day, photo: meet.photo, used: [...new Set(used)] });
    if (photo === null) return;
    meet.photo = photo;
    meet.touched = true;
    void saveMeet(meet);
    if (meets.open === meet) drawMeets();
  } catch (error) {
    toast(error.message, "error");
  }
}

/* Below the chat: who speaks, and the next words.  The two take turns by themselves. */
function sayBar(meet) {
  /* Beforehand the user writes down what to say, later the two take turns. */
  const ahead = isPlanned(meet);
  if (ahead) meet.turn ||= "me";
  meet.turn ||= meet.lines.findLast((line) => line.who === "me" || line.who === "member")?.who === "me" ? "member" : "me";
  const who = h("div", { class: "segmented", role: "group", "aria-label": "谁说的" }, Object.entries(SPEAKERS).map(([name, label]) =>
    h("button", { type: "button", "data-who": name, onclick: () => { turn(name); field.focus(); } }, label)));
  const field = h("textarea", { class: "short", rows: 1, value: meet.typing || "", maxLength: 1000, "aria-label": "说了什么" });
  const turn = (name) => {
    meet.turn = name;
    press(who, "who", name);
    field.placeholder = `${{ me: "我说…", member: `${withoutSpace(meet.member)}说…`, staff: "工作人员说…", thought: "当时心里想…" }[name]}　Enter 记下，Tab 换人`;
  };
  const add = (lines) => {
    meet.lines.push(...lines);
    const last = lines.findLast((line) => line.who === "me" || line.who === "member");
    if (ahead) turn("me");
    else if (last) turn(last.who === "me" ? "member" : "me");
    else turn(meet.lines.findLast((line) => line.who === "me" || line.who === "member")?.who === "me" ? "member" : "me");
    drawTalk(meet, true);
    void saveMeet(meet);
  };
  const say = () => {
    const text = field.value.trim();
    if (!text) return;
    field.value = meet.typing = "";
    add([/^(?:[.…・]{2,}|…)$/.test(text) ? { who: "cut", text: "" } : { who: meet.turn, text }]);
  };
  meet.paste = async (text) => {
    try {
      const { lines } = await post("/api/meets/split", { text, member: meet.member, first: meet.turn === "member" ? "member" : "me" });
      if (!lines.length) { toast("剪贴板里没有文字"); return; }
      add(lines);
      toast(`放进了 ${lines.length} 句`, "", { label: "撤销", run: () => {
        lines.forEach((line) => { line.gone = true; });
        meet.lines = meet.lines.filter((line) => !lines.includes(line));
        drawTalk(meet);
        void saveMeet(meet);
      } });
    } catch (error) {
      toast(error.message, "error");
    }
  };
  field.addEventListener("input", () => { meet.typing = field.value; });
  field.addEventListener("keydown", (event) => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); say(); }
    if (event.key === "Tab" && !event.shiftKey) { event.preventDefault(); turn(meet.turn === "me" ? "member" : "me"); }
  });
  field.addEventListener("paste", (event) => {
    const pictures = pictureFiles(event.clipboardData);
    if (pictures.length) { event.preventDefault(); void addPictures(meet, pictures); return; }
    const text = event.clipboardData.getData("text/plain");
    if (!text.trim().includes("\n") && !/[^「]」\s*[^「\n]{1,12}「/.test(text)) return;
    event.preventDefault();
    void meet.paste(text);
  });
  turn(meet.turn);
  return h("footer", { class: "say-bar" }, who, field,
    h("button", { type: "button", class: "icon-button plain", title: "放一张图片", "aria-label": "放一张图片", onclick: () => void chooseFiles(true).then((files) => addPictures(meet, files)) }, icon("photo")),
    h("button", { type: "button", class: "icon-button", title: "记下（Enter）", "aria-label": "记下", onclick: () => { say(); field.focus(); } }, icon("up")));
}

function meetMenu(meet) {
  const some = wordsIn(meet).length;
  return [
    daysUntil(meet.day) >= 0 && { label: "换成日语，标上读音", disabled: linesToSay(meet).every(({ kana }) => kana), run: () => void readyToSay(meet) },
    daysUntil(meet.day) >= 0 && { label: "做成图片", disabled: !some, run: () => void shareMeet(meet) },
    { label: "把日文翻译成中文", disabled: !wordsIn(meet).some((line) => !line.zh && isJapanese(line.text)), run: () => void translateMeet(meet) },
    { label: "复制文字", disabled: !some, run: () => void copyText(meetText(meet)).catch((error) => toast(error.message, "error")) },
    { label: "换照片", run: () => void changePhoto(meet) },
    { label: "粘贴整段对话", run: async () => {
      try { await meet.paste(await navigator.clipboard.readText()); } catch { toast("读不到剪贴板，请在下面的输入框里按 Ctrl+V"); }
    } },
    "-", { label: "删除这篇", danger: true, run: () => void removeMeet(meet) }
  ];
}

async function translateMeet(meet) {
  toast("正在翻译…");
  try {
    await saveMeet(meet);
    const { meet: done } = await post("/api/meets/translate", { id: meet.id });
    /* Only the translations: the user may have gone on writing. */
    for (const line of meet.lines) {
      const same = done.lines.find((other) => other.text === line.text && other.zh);
      if (same && !line.zh) line.zh = same.zh;
    }
    if (meets.open === meet) drawTalk(meet);
    void saveMeet(meet);
    toast("翻译好了");
  } catch (error) {
    if (meets.open === meet) drawTalk(meet);
    toast(error.message, "error");
  }
}

async function removeMeet(meet) {
  window.clearTimeout(meets.timer);
  await meets.saving;
  meet.gone = true;
  meets.list = meets.list.filter((item) => item !== meet);
  openMeet(null);
  if (!meet.id) return;
  try {
    await post("/api/meets/remove", { id: meet.id });
    toast("已删除", "", { label: "撤销", run: () => { meet.gone = false; void saveMeet(meet).then(() => openMeet(meet)); } });
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- for others ---------- */

const meetTitle = (meet) => [meet.event || "见面会", partWords(meet)].filter(Boolean).join(" ");

/* The way such reports are usually posted. */
function meetText(meet) {
  const names = { me: "我", member: withoutSpace(meet.member), staff: "工作人员" };
  const said = ({ who, text, zh }) => {
    if (who === "cut") return "……";
    if (who === "picture") return "［图片］";
    const words = zh ? `${text}\n${zh}` : text;
    return who === "thought" ? `（${words}）` : `${names[who]}「${words}」`;
  };
  return [
    `${plainDay(meet.day)} ${meetTitle(meet)}`, `${meet.member} ×${meet.tickets}`, "",
    ...meet.lines.map(said), ...(meet.note ? ["", meet.note] : [])
  ].join("\n");
}

const TALK = { size: 36, line: 54, small: 28, smallLine: 42, room: 640, tall: 860, padX: 30, padY: 22, face: 84 };

/* A picture as long as the talk; the top looks like the other pictures of the program. */
async function meetSheet(meet, translated) {
  const pen = await newSheet(true, 200);
  const margin = 72;
  const { width } = pen;
  const top = 424;
  const wrap = (text, room, size, weight = 400, japanese = isJapanese(text)) => {
    pen.font(size, weight, japanese);
    return text.split("\n").flatMap((part) => (part.trim() ? pen.lines(part, room, 99) : []));
  };
  const wide = (lines) => Math.max(...lines.map((text) => pen.context.measureText(text).width));
  const pictures = new Map();
  for (const { who, text } of meet.lines) if (who === "picture") pictures.set(text, await loadImage(pictureUrl(text)).catch(() => null));
  let y = top + 60;
  const rows = meet.lines.map((line, index) => {
    const again = meet.lines[index - 1]?.who === line.who;
    y += index ? (again ? 14 : 34) : 0;
    const row = { ...line, again, y };
    if (line.who === "cut") { y += 40; return row; }
    if (line.who === "picture") {
      const image = pictures.get(line.text);
      const scale = image ? Math.min(TALK.room / image.naturalWidth, TALK.tall / image.naturalHeight) : 0;
      [row.wide, row.high] = image ? [image.naturalWidth * scale, image.naturalHeight * scale] : [0, 0];
      y += row.high;
      return row;
    }
    const spoken = line.who === "me" || line.who === "member";
    const text = line.who === "thought" ? `（${line.text}）` : line.who === "staff" ? `工作人员：${line.text}` : line.text;
    const [size, high] = spoken ? [TALK.size, TALK.line] : [30, 46];
    row.lines = wrap(text, spoken ? TALK.room : 780, size);
    row.wide = wide(row.lines);
    row.zh = translated && line.zh ? wrap(line.zh, spoken ? TALK.room : 780, TALK.small, 400, false) : [];
    if (row.zh.length) row.wide = Math.max(row.wide, wide(row.zh));
    row.high = row.lines.length * high + row.zh.length * TALK.smallLine + (row.zh.length ? 6 : 0) + (spoken ? TALK.padY * 2 : 0);
    y += row.high;
    return row;
  });
  const note = meet.note ? wrap(meet.note, width - margin * 2, 32) : [];
  const noteTop = y + 60;
  if (note.length) y = noteTop + 50 + note.length * 52;
  const height = Math.ceil(y + 130);
  if (height > 16000) throw new Error("对话太长，放不进一张图片");

  const sheet = await newSheet(true, height, top);
  const { context, colours, font, write, fit, picture } = sheet;
  const large = await largePhotoOf(meet);
  const small = await loadImage(photoOf(meet)).catch(() => null) || large || await loadImage(monogram(meet.member));
  let left = margin;
  context.fillStyle = "#fff";
  if (large) {
    context.beginPath();
    context.roundRect(margin, 72, 224, 280, 24);
    picture(large, margin, 72, 224, 280);
    left += 224 + 44;
  }
  const room = width - left - margin;
  font(30, 600);
  write([`${Number(meet.day.slice(0, 4))}年${plainDay(meet.day)}`, partWords(meet), `${meet.tickets} 张`].filter(Boolean).join("  ·  "), left, 128, 0.88);
  fit(meet.member, room, 68, 700, true);
  write(meet.member, left, 218);
  font(30, 400, true);
  sheet.lines(meet.event || "见面会", room, 2).forEach((text, index) => write(text, left, 284 + index * 44, 0.92));

  for (const row of rows) {
    if (row.who === "cut") {
      context.fillStyle = colours.muted;
      for (const step of [-1, 0, 1]) { context.beginPath(); context.arc(width / 2 + step * 26, row.y + 20, 5, 0, Math.PI * 2); context.fill(); }
      continue;
    }
    if (row.who === "picture") {
      if (!row.high) continue;
      context.beginPath();
      context.roundRect((width - row.wide) / 2, row.y, row.wide, row.high, 24);
      picture(pictures.get(row.text), (width - row.wide) / 2, row.y, row.wide, row.high);
      continue;
    }
    const spoken = row.who === "me" || row.who === "member";
    const japanese = isJapanese(row.text);
    if (!spoken) {
      context.fillStyle = row.who === "staff" ? colours.ink : colours.muted;
      font(30, 400, japanese);
      row.lines.forEach((text, index) => write(text, width / 2, row.y + 34 + index * 46, 0.9, "center"));
      font(TALK.small);
      row.zh.forEach((text, index) => write(text, width / 2, row.y + 38 + row.lines.length * 46 + index * TALK.smallLine, 0.75, "center"));
      continue;
    }
    const wideBox = row.wide + TALK.padX * 2;
    const mine = row.who === "me";
    const x = mine ? width - margin - wideBox : margin + TALK.face + 22;
    if (!mine && !row.again) {
      context.beginPath();
      context.arc(margin + TALK.face / 2, row.y + TALK.face / 2, TALK.face / 2, 0, Math.PI * 2);
      picture(small, margin, row.y, TALK.face, TALK.face);
    }
    context.fillStyle = mine ? colours.accent : colours.tint;
    context.beginPath();
    context.roundRect(x, row.y, wideBox, row.high, mine ? [30, row.again ? 30 : 8, 30, 30] : [row.again ? 30 : 8, 30, 30, 30]);
    context.fill();
    context.fillStyle = mine ? "#fff" : colours.ink;
    font(TALK.size, 400, japanese);
    row.lines.forEach((text, index) => write(text, x + TALK.padX, row.y + TALK.padY + 39 + index * TALK.line));
    font(TALK.small);
    row.zh.forEach((text, index) => write(text, x + TALK.padX, row.y + TALK.padY + 36 + row.lines.length * TALK.line + index * TALK.smallLine, 0.78));
  }
  if (note.length) {
    context.fillStyle = colours["tint-line"];
    context.fillRect(margin, noteTop, width - margin * 2, 2);
    context.fillStyle = colours.ink;
    font(32, 400, isJapanese(meet.note));
    note.forEach((text, index) => write(text, margin, noteTop + 66 + index * 52));
  }
  signSheet(sheet);
  return sheet.canvas;
}

async function shareMeet(meet) {
  if (!meet.lines.length && !meet.note) { toast("先写下几句话"); return; }
  try {
    const both = meet.lines.some((line) => line.zh);
    const view = h("div", { class: "sheet-preview" });
    let canvas = null;
    let again = false;
    const draw = async (translated) => { canvas = await meetSheet(meet, translated); view.replaceChildren(canvas); };
    await draw(both);
    const answer = askDialog({
      title: "做成图片", ok: "保存图片",
      body: [view, h("div", { class: "sheet-options" },
        both ? h("label", { class: "choice" }, h("input", { type: "checkbox", checked: true, onchange: (event) => void draw(event.target.checked) }), "带上译文") : null,
        h("button", { type: "button", class: "link", onclick: () => { again = true; $("dialog").close(); } }, "换照片"),
        h("button", { type: "button", class: "link", onclick: () => void copySheet(canvas) }, "复制图片"))]
    });
    $("dialogOk").focus();
    const wanted = await answer;
    if (again) { await changePhoto(meet); void shareMeet(meet); return; }
    if (!wanted) return;
    const url = URL.createObjectURL(await sheetBlob(canvas));
    saveFile(url, `${withoutSpace(meet.member)}_${meet.day}${meet.part ? `_${meet.part}` : ""}.png`);
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (error) {
    toast(error.message, "error");
  }
}

async function copySheet(canvas) {
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": sheetBlob(canvas) })]);
    toast("图片已复制，可以直接粘贴");
  } catch {
    toast("这里不能直接复制图片，请改用“保存图片”", "error");
  }
}

function connectMeets() {
  $("meetPane").addEventListener("drop", (event) => {
    const files = pictureFiles(event.dataTransfer);
    if (files.length && meets.open && !meets.choosing) void addPictures(meets.open, files);
  });
  $("meetNew").addEventListener("click", newMeet);
  $("meetsWho").addEventListener("change", (event) => { Object.assign(meets, { who: event.target.value, open: null, choosing: false }); drawMeets(); });
}
