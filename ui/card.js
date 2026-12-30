/* Who a member is, at a glance: the official photo, how long it has been with the user,
   what comes next, and the ways to everything else. */

const card = { member: null, asked: 0 };

const fullDay = (day) => day.split("-").map(Number).reduce((words, number, index) => `${words}${number}${"年月日"[index]}`, "");
const inDays = (days) => (days ? (days === 1 ? "明天" : `还有 ${days} 天`) : "今天");

function openCard(member) {
  if (!member) return;
  card.member = member;
  card.asked += 1;
  $("cardName").textContent = member.name;
  $("cardGroup").textContent = WORLDS[member.service_id].name;
  $("cardKana").textContent = "";
  $("cardProfile").hidden = true;
  $("card").dataset.world = member.service_id;
  const face = h("img", { src: member.avatar_url || monogram(member.name), alt: "", class: "card-face" });
  face.addEventListener("error", () => { face.src = monogram(member.name); }, { once: true });
  $("cardPhoto").replaceChildren(face);
  $("cardRows").replaceChildren();
  drawTogether(member);
  drawCardPens(member);
  drawCardRows(member, {});
  drawCardWays(member);
  if (!$("card").open) $("card").showModal();
  $("card").focus(); /* and not the first button in it */
  const asked = card.asked;
  const mine = () => asked === card.asked && $("card").open;
  void showProfile(member, mine).catch(() => {});
  void showNewest(member, mine);
}

/* ---------- from the official site ---------- */

async function showProfile(member, mine) {
  const { found } = await localApi(`/api/blog/portraits?${new URLSearchParams({ member: member.name })}`);
  if (!found || !mine()) return;
  $("cardKana").textContent = found.kana;
  $("cardGroup").textContent = [WORLDS[member.service_id].name, found.generation].filter(Boolean).join(" · ");
  $("cardProfile").hidden = !found.profile;
  $("cardProfile").onclick = () => openOutside(found.profile);
  const photo = await loadImage(`/api/blog/portrait?${new URLSearchParams({ service: found.service, id: found.photos.at(-1).id })}`);
  if (!mine()) return;
  photo.className = "card-portrait";
  photo.alt = "";
  $("cardPhoto").append(photo, h("button", { type: "button", class: "card-looks", onclick: () => void openLooks(member.name) },
    icon("history"), found.photos.length > 1 ? `历代公式照 ${found.photos.length} 张` : "历代公式照"));
}

async function showNewest(member, mine) {
  const service = member.service_id;
  const [blogs, plans] = await Promise.allSettled([
    localApi(siteUrl("articles", { source: `${service}:blog`, member: member.name, limit: 1 })),
    localApi(siteUrl("schedule", { service }))
  ]);
  if (!mine()) return;
  const plan = plans.value?.official.find((item) => item.day >= plans.value.today && item.kind !== "birthday"
    && item.members.some((name) => plainName(name) === plainName(member.name)));
  drawCardRows(member, { blog: blogs.value?.articles[0], plan });
}

/* ---------- how long it has been ---------- */

function drawTogether(member) {
  const box = $("cardTogether");
  const { together: whole } = member;
  const day = h("input", { type: "hidden", id: "cardSince", value: whole?.since || "", "data-day": true, onchange: () => void chooseBeginning(member, day.value) });
  const since = h("div", { class: "card-since" }, day);
  if (!whole) {
    box.replaceChildren(h("p", { class: "card-begin" }, "从哪天开始喜欢的？选一个日子，这里会数一起走过的天数。"), since);
  } else {
    const { next } = whole;
    box.classList.toggle("festive", !next.in_days);
    box.replaceChildren(
      h("p", { class: "card-days" }, h("span", {}, "一起走过的第"), h("b", {}, number(whole.days)), h("span", {}, "天")),
      h("div", { class: "card-road", role: "img", "aria-label": `离${next.words}${inDays(next.in_days)}` },
        h("i", { style: `width:${Math.max(2, next.share * 100)}%` })),
      h("p", { class: "card-next" }, next.in_days
        ? [h("span", {}, next.in_days === 1 ? "明天就是" : `再过 ${next.in_days} 天是`, h("b", {}, next.words)), h("time", {}, plainDay(next.day))]
        : h("span", {}, "今天正好是", h("b", {}, next.words))),
      since);
  }
  momentField(day);
  if (whole) {
    since.prepend("从");
    since.append(member.chosen_day ? "开始" : "的第一条消息算起",
      ...(member.chosen_day && member.first_day ? [h("button", { type: "button", class: "link", onclick: () => void chooseBeginning(member, "") }, "改回第一条消息")] : []));
  }
}

async function chooseBeginning(member, day) {
  try {
    await post("/api/library/member", { service_id: member.service_id, group_id: member.group_id, since: day });
    await refreshLibrary();
    toast(day ? `从${fullDay(day)}开始数` : "从第一条消息开始数");
  } catch (error) {
    toast(error.message, "error");
  }
  const now = app.members.find((other) => other.service_id === member.service_id && other.group_id === member.group_id);
  if (now && card.member === member && $("card").open) {
    card.member = now;
    drawTogether(now);
  }
}

/* ---------- what is new and where to go ---------- */

function drawCardRows(member, { blog, plan }) {
  const born = (app.birthdays?.[member.service_id] || []).find((item) => item.group_id === member.group_id);
  const row = (name, title, note, run) => h(run ? "button" : "div", { ...(run ? { type: "button", onclick: run } : {}), class: "card-row" },
    icon(name), h("b", {}, title), h("span", {}, note));
  const about = member.subscription && subscriptionWords(member.subscription);
  const calls = callsOf(member.name).map(({ ja }) => ja);
  $("cardRows").replaceChildren(...[
    calls.length > 0 && row("person", calls.join("、"), "改叫法", () => { $("card").close(); void openCallsOf(member.name).catch((error) => toast(error.message, "error")); }),
    about && row("bell", about.title, PHONE_STORES[member.subscription.store] ? `在${PHONE_STORES[member.subscription.store]}里处理` : about.note,
      PHONE_STORES[member.subscription.store] ? null : leaveCard(member, () => openMessageSite(member.service_id, "subscriptions"))),
    !about && member.subscribed === false && row("bell", "现在没有订阅", "去官网看看", leaveCard(member, () => openOfficialChat(member))),
    born && row("cake", `${plainDay(born.day)}生日`, born.in_days ? inDays(born.in_days) : "今天！记得说一声生日快乐"),
    plan && row("calendar", h("span", { lang: "ja" }, plan.title), `${plainDay(plan.day)}${plan.time ? ` ${plan.time}` : ""}`,
      leaveCard(member, () => openPlan(plan.day, `${plan.id}|${plan.day}|${plan.time}`))),
    blog && row("blog", h("span", { lang: blog.title_zh ? "zh-CN" : "ja" }, articleTitle(blog)), articleShortDate(blog), leaveCard(member, () => visitArticle(blog)))
  ].filter(Boolean));
}

/* The card goes away, and the program shows the group of the member. */
const leaveCard = (member, run) => () => {
  $("card").close();
  if (member.service_id !== app.world) setWorld(member.service_id);
  void run();
};

function drawCardWays(member) {
  const reading = app.page === "messages" && app.chat?.member.service_id === member.service_id && app.chat.member.group_id === member.group_id;
  const way = (name, label, run) => h("button", { type: "button", onclick: leaveCard(member, run) }, icon(name), label);
  $("cardWays").replaceChildren(...[
    !reading && way("chat", "消息", () => openChat(member)),
    member.count > 0 && way("photo", "照片", () => { memories.group = String(member.group_id); goTo("album"); }),
    member.count > 0 && way("desktop", "壁纸", () => openPoster({ member })),
    way("blog", "博客", () => openBlogOf(member.name, member.service_id)),
    member.count > 0 && way("steps", "足迹", () => openFootprint(member))
  ].filter(Boolean));
}

function connectCard() {
  $("cardClose").addEventListener("click", () => $("card").close());
  $("card").addEventListener("click", (event) => { if (event.target === $("card")) $("card").close(); });
  $("card").addEventListener("close", () => { card.asked += 1; });
  for (const name of ["chatFace", "chatName"]) $(name).addEventListener("click", () => openCard(app.chat?.member));
}

/* ---------- on the first page ---------- */

const TOGETHER_NOTICE = 14; /* days ahead */

const togetherWithin = (days) => worldMembers().filter(({ together: whole }) => whole && whole.next.in_days <= days)
  .sort((one, other) => one.together.next.in_days - other.together.next.in_days);

function togetherRow(member) {
  const { next } = member.together;
  const [, month, day] = next.day.split("-").map(Number);
  return h("button", { type: "button", class: `coming ${next.in_days ? "" : "now"}`, onclick: () => openCard(member) },
    h("span", { class: "coming-day" }, h("b", {}, String(day)), h("small", {}, `${month}月`)),
    h("span", { class: "coming-words" }, h("b", {}, "和 ", h("span", { lang: "ja" }, member.name), /^\d/.test(next.words) ? ` 的 ${next.words}` : ` 的${next.words}`),
      h("span", {}, next.in_days ? inDays(next.in_days) : "就是今天")));
}
