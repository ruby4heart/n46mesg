/* Getting everything a member has on the official site: all blogs of one member, or of all
   the user follows.  It goes on in the background, whatever page is open.
   Uses the helpers of app.js and site.js. */

const BLOG_PICTURES = {
  small: ["照片存成小图", "先收文字，马上就能看，再收照片。每张约 0.1–0.2 MB。"],
  original: ["照片存原图", "先收文字，马上就能看，再收照片。原图占地方，一位成员可能有几百 MB。"],
  none: ["只收文字", "照片在看的时候再从官网读取。成员毕业、博客关闭以后就看不到了。"]
};
const collecting = { status: null, following: false };

const collectKey = (service, name) => `${service}:${plainName(name)}`;
const blogsKept = (service, name) => collecting.status?.members[collectKey(service, name)] || null;

async function askCollecting() {
  try { collecting.status = await localApi("/api/site/collecting"); } catch { return; }
  drawCollecting();
  if (collecting.status.job || collecting.status.waiting) void followCollecting();
}

async function collectBlogs(names) {
  const words = h("p", { class: "hint" }, BLOG_PICTURES.small[1]);
  const keep = h("select", { "aria-label": "照片", onchange: () => { words.textContent = BLOG_PICTURES[keep.value][1]; } },
    Object.entries(BLOG_PICTURES).map(([value, [label]]) => h("option", { value }, label)));
  const one = names.length === 1;
  const confirmed = await askDialog({
    title: one ? `收齐${names[0]}的全部博客` : `收齐 ${names.length} 位成员的全部博客`, ok: "开始",
    body: [h("p", {}, "直接从官网读，从第一篇到最新一篇。"), h("div", { class: "choices" }, keep), words]
  });
  if (confirmed) await startCollecting(app.world, names, keep.value === "none" ? "" : keep.value);
}

async function startCollecting(service, names, pictures) {
  try {
    collecting.status = await post("/api/site/collect", { service, names, pictures });
    drawCollecting();
    void followCollecting();
    return true;
  } catch (error) {
    toast(error.message, "error");
    return false;
  }
}

async function followCollecting() {
  if (collecting.following) return;
  collecting.following = true;
  let before = collecting.status.job;
  let added = 0;
  const problems = [];
  try {
    while (collecting.status.job || collecting.status.waiting) {
      await pause(900);
      const status = await localApi("/api/site/collecting");
      const { job } = status;
      const changed = before && (!job || job.name !== before.name || job.service !== before.service);
      if (changed) {
        const kept = status.members[collectKey(before.service, before.name)];
        added += kept?.added || 0;
        if (kept?.trouble) problems.push(kept.trouble);
        else if (kept?.failed) problems.push(`${before.name}有 ${kept.failed} 篇的照片没有存好`);
      }
      /* The words are here, or this was the last of it: the list shows them. */
      if (changed || (job?.stage === "pictures" && before?.stage === "text")) await showCollected();
      collecting.status = status;
      before = job;
      drawCollecting();
    }
    if (problems.length) toast(problems.join("；"), "error");
    else toast(added ? `博客收齐了，新收 ${number(added)} 篇` : "博客都收齐了，没有新的");
  } catch (error) {
    toast(error.message, "error");
  } finally {
    collecting.following = false;
    drawCollecting();
  }
}

async function showCollected() {
  await refreshSite(true);
  if (site.blog?.items && !site.blog.article) await loadShelf(site.blog, true);
}

async function stopCollecting() {
  try {
    collecting.status = await post("/api/site/collect", { stop: true });
    toast("已停止，收到的都留着");
  } catch (error) {
    toast(error.message, "error");
  }
}

function collectWords({ job, waiting }) {
  if (!job) return "马上开始收博客";
  const more = waiting ? `，后面还有 ${waiting} 位` : "";
  const count = job.total ? ` ${number(job.done)} / ${number(job.total)}` : job.done ? ` ${number(job.done)}` : "";
  return job.stage === "pictures" ? `${job.name}：文字收好了，正在存照片${count} 篇${more}` : `正在收${job.name}的博客${count}${count ? " 篇" : ""}${more}`;
}

function drawCollecting() {
  const strip = $("collectStrip");
  const { status } = collecting;
  strip.hidden = !status?.job && !status?.waiting;
  if (strip.hidden) return;
  if (!strip.firstChild) {
    strip.append(h("span"), h("button", { type: "button", class: "link", onclick: () => void stopCollecting() }, "停止"), h("div", { class: "meter" }, h("i")));
  }
  const { job } = status;
  strip.querySelector("span").textContent = collectWords(status);
  strip.classList.toggle("counting", job?.total > 0);
  strip.querySelector("i").style.width = job?.total ? `${Math.max(2, (job.done / job.total) * 100)}%` : "";
}

/* Below the last article that is shown. */
function endOfShelf(shelf) {
  const end = (...content) => [h("div", { class: "shelf-end", role: "status" }, content)];
  const go = (label) => h("button", { type: "button", class: "link", onclick: () => { shelf.trouble = ""; void moreArticles(shelf, true); } }, label);
  if (shelf.kind !== "blog") return [];
  if (shelf.busy && !shelf.next) {
    return end(h("span", { class: "reading-on" }, shelf.rounds && shelf.since ? `正在往前找，已经看到 ${niceMonth(shelf.since)}…` : "正在从官网读更早的…"));
  }
  if (shelf.trouble) return end(h("span", {}, shelf.trouble), go("再试一次"));
  if (shelf.older) return shelf.rounds >= MOST_ROUNDS ? end(h("span", {}, `${niceMonth(shelf.since)}以来没有`), go("继续往前找")) : [];
  if (!shelf.whole || !shelf.items.length) return [];
  const { choice } = shelf;
  if (!choice || choice === MINE) return end(h("span", {}, "已经是最早的一篇了"));
  const kept = blogsKept(app.world, choice);
  const { job } = collecting.status || {};
  const busy = job && job.service === app.world && plainName(job.name) === plainName(choice);
  return end(h("p", {}, `官网上的 ${number(shelf.items.length)} 篇都在这里了`),
    busy ? null : h("button", { type: "button", class: "link", onclick: () => void collectBlogs([choice]) }, kept?.pictures && !kept.failed ? "再检查一次" : "照片也存下来"),
    h("button", { type: "button", class: "link", onclick: () => void openPack({ kind: "blogs", name: choice }) }, "照片打包成 ZIP"));
}

const niceMonth = (day) => (day ? `${Number(day.slice(0, 4))} 年 ${Number(day.slice(5, 7))} 月` : "最近");

const collectMine = () => void collectBlogs(app.members.filter((member) => member.service_id === app.world).map((member) => member.name));

/* ---------- everything of one member ---------- */

const gather = { member: null, data: null, asked: 0, timer: 0, running: false };

async function openGather(member) {
  if (!member) return;
  const asked = ++gather.asked;
  Object.assign(gather, { member, data: null, running: false });
  $("gather").dataset.world = member.service_id;
  $("gatherName").textContent = member.name;
  $("gatherFace").replaceChildren(avatar(member.avatar_url, member.name));
  $("gatherNote").textContent = "";
  $("gatherRows").replaceChildren();
  $("gatherStart").disabled = true;
  if (!$("gather").open) $("gather").showModal();
  $("gather").focus();
  await readGather(asked);
}

async function readGather(asked) {
  window.clearTimeout(gather.timer);
  const { service_id, group_id } = gather.member;
  try {
    const [data, organizer, blogs] = await Promise.all([
      localApi(`/api/library/everything?${new URLSearchParams({ service: service_id, group: group_id })}`),
      localApi("/api/organizer"), localApi("/api/site/collecting")
    ]);
    if (asked !== gather.asked || !$("gather").open) return;
    collecting.status = blogs;
    const history = organizer.job?.kind === "history" && sameMember(organizer.job, gather.member) ? organizer.job : null;
    const job = blogs.job && collectKey(blogs.job.service, blogs.job.name) === collectKey(service_id, gather.member.name) ? blogs.job : null;
    const before = gather.running;
    gather.running = Boolean(history || job || organizer.waiting || blogs.waiting);
    gather.data = data;
    drawGather(history, job);
    if (before && !gather.running) void refreshLibrary().catch(() => {});
    if (gather.running) gather.timer = window.setTimeout(() => void readGather(asked), 1500);
  } catch (error) {
    if (asked === gather.asked) toast(error.message, "error");
  }
}

/* "9月30日 12:00 关闭，还有 5 天" */
function farewellWords({ dates, until }) {
  const words = ({ day, time }) => `${plainDay(day)}${time ? ` ${time}` : ""}`;
  const left = until && daysUntil(until);
  return [
    dates.last && `${words(dates.last)} 毕业`,
    dates.message && dates.message.day >= today() && `${words(dates.message)} 停止新订阅`,
    dates.blog && `博客 ${words(dates.blog)} 关闭${left > 0 ? `，还有 ${left} 天` : left === 0 ? "，就是今天" : ""}`
  ].filter(Boolean).join(" · ") || "日期还没有公布。毕业以后，官网会关掉博客和资料页";
}

function drawGather(history, job) {
  const { data } = gather;
  const photo = $("gatherPhoto").value;
  const { files, blogs, messages, letters, leaving } = data;
  $("gatherLabel").textContent = leaving ? "已公布毕业" : "全部收下来";
  $("gatherNote").textContent = leaving ? farewellWords(leaving) : "从第一条到最新一条，存在这台电脑上";
  const row = (name, label, have, total, whole, note = "") => h("li", { class: whole ? "whole" : "" },
    icon(name), h("b", {}, label), h("span", {}, note || (total === null || have > total ? number(have) : `${number(have)} / ${number(total)}`)),
    whole ? icon("check") : h("i"),
    h("div", { class: "thin-bar" }, h("i", { style: `width:${whole ? 100 : total ? Math.min(100, (have / total) * 100) : 0}%` })));
  const file = (name, kind, label) => {
    const { total, original, any } = files[kind];
    const have = kind === "photo" && photo === "small" ? any : original;
    return total ? row(name, label, have, total, messages.whole && have === total) : null;
  };
  const known = Math.max(blogs.total || 0, job?.stage === "text" ? job.total : 0);
  const pictured = blogs.pictures && !blogs.failed && (photo === "small" || blogs.pictures === "original");
  const blogNote = job?.stage === "pictures" ? `${number(blogs.have)} 篇，照片 ${job.done} / ${job.total}`
    : blogs.trouble && !blogs.have ? "官网已经关闭" : blogs.total && !pictured && !job ? `${number(blogs.have)} 篇，照片还没有收` : "";
  $("gatherRows").replaceChildren(...[
    row("chat", "消息", messages.have, null, messages.whole && !(history && history.stage === "messages")),
    file("photo", "photo", photo === "small" ? "照片" : "照片原图"), file("sound", "audio", "语音"), file("play", "video", "视频"),
    letters ? row("text", "寄出的信", letters, null, true) : null,
    row("blog", "博客", blogs.have, known || null, Boolean(blogs.total) && blogs.have >= blogs.total && Boolean(pictured) && !job, blogNote)
  ].filter(Boolean));
  const done = $("gatherRows").querySelectorAll("li:not(.whole)").length === 0;
  $("gatherStart").disabled = gather.running;
  $("gatherStart").textContent = gather.running ? "正在收…" : done ? "再检查一次" : "全部收齐";
  $("gatherPhoto").disabled = gather.running;
  $("gatherStop").hidden = !gather.running;
  $("gatherPart").hidden = gather.running || !data.signed_in || isFetching(gather.member);
  $("gatherHint").textContent = gather.running ? "可以关掉这个窗口，会在后台继续"
    : !data.signed_in ? `还没有登录${WORLDS[data.service].name}，现在只能收博客` : done ? "都在这台电脑上了" : "";
}

async function startGather() {
  const { member } = gather;
  $("gatherStart").disabled = true;
  try {
    const { problems } = await post("/api/library/everything", { service: member.service_id, group: member.group_id, photo: $("gatherPhoto").value });
    if (problems.length) toast(problems[0], "error");
    void localApi("/api/organizer").then(followHistory).catch(() => {});
    void askCollecting();
  } catch (error) {
    toast(error.message, "error");
  }
  await readGather(gather.asked);
}

async function stopGather() {
  await Promise.allSettled([changeOrganizer({ cancel: true }), post("/api/site/collect", { stop: true })]);
  await readGather(gather.asked);
}

/* On the first page, for the own members only. */
function farewellBlock() {
  const members = (site.overview?.farewells || []).map((leaving) => ({ leaving, member: siteMember(leaving.group_id) })).filter(({ member }) => member);
  return members.length ? h("div", { class: "farewells" }, members.map(({ leaving, member }) => h("section", { class: "farewell" },
    avatar(member.avatar_url, member.name),
    h("div", {}, h("b", {}, h("span", { lang: "ja" }, member.name), " 已公布毕业"), h("p", {}, farewellWords(leaving))),
    h("button", { type: "button", class: "btn", onclick: () => void openGather(member) }, "收齐"),
    h("button", { type: "button", class: "icon-button", title: "不再提醒", "aria-label": "不再提醒", onclick: (event) => void hideFarewell(leaving, event.currentTarget.closest(".farewell")) }, icon("close"))))) : null;
}

async function hideFarewell(leaving, node) {
  try {
    await post("/api/site/farewell", { hides: leaving.hides });
    site.overview.farewells = site.overview.farewells.filter((other) => other !== leaving);
    node.remove();
    toast("不再提醒。以后可以在成员的菜单里点“补抓以前的消息和博客”");
  } catch (error) {
    toast(error.message, "error");
  }
}

function connectCollect() {
  $("gatherClose").addEventListener("click", () => $("gather").close());
  $("gather").addEventListener("click", (event) => { if (event.target === $("gather")) $("gather").close(); });
  $("gather").addEventListener("close", () => { gather.asked += 1; window.clearTimeout(gather.timer); });
  $("gatherPhoto").addEventListener("change", () => { if (gather.data) drawGather(null, null); });
  $("gatherStart").addEventListener("click", () => void startGather());
  $("gatherStop").addEventListener("click", () => void stopGather());
  $("gatherPart").addEventListener("click", () => { $("gather").close(); void fetchHistory(gather.member); });
}
