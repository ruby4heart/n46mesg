/* Shows somebody who is new around: one part of the program after the other is lit up,
   on its own page, with a few words beside it.  Uses the helpers of app.js. */

const TOUR_STORAGE = "sakamichimsg-tour"; /* "due", then "chat" until there is a chat to explain, then "done" */
const tour = { steps: [], at: 0, wanted: 0, asked: 0, target: null, timer: 0 };

const inPage = (tab, id) => () => { goTo("settings", tab); $(id).closest(".group, .about").scrollIntoView({ block: "start" }); };

/* A message that can be seen as a whole, the newest one if possible. */
function clearBubble() {
  const { top, bottom } = $("timeline").getBoundingClientRect();
  const all = [...$("timeline").querySelectorAll(".bubble")].reverse();
  return all.find((bubble) => { const box = bubble.getBoundingClientRect(); return box.top >= top && box.bottom <= bottom; }) || all[0];
}

function chatSteps() {
  return [
    { icon: "chat", at: clearBubble, title: "在一条消息上点右键", text: "翻译、复制、收藏、做成图片都在里面。照片点一下就放大，语音点一下就播放。" },
    { icon: "translate", at: () => $("chatHead"), title: "看双语、译文还是原文，在上面换", text: ["放大镜用来搜索消息，", icon("more"), "里有写信、按日期查找和聊天背景。点成员的头像，会打开成员名片。"] }
  ];
}

function tourSteps() {
  const chats = worldMembers().some((member) => member.count);
  const translates = app.watch?.settings?.translation?.api_key_configured;
  return [
    { icon: "home", go: () => goTo("home"), at: () => document.querySelector(".dock nav"), title: "左边这一排，就是全部页面",
      text: "消息、博客、新闻各有一页。“回忆”里是相册、日历和见面会，“制图”能把消息做成图片。出现的数字，是还没看的条数。" },
    { icon: "slope", at: () => document.querySelector(".worlds"), title: "点标志，换一个团体", text: "颜色和内容会一起换。没有选中的那个团体，也照样在接收。" },
    { icon: "chat", go: () => goTo("messages"), at: () => document.querySelector(".page-messages .side"), title: "每位成员，一个聊天",
      text: chats ? "点名字就能看。在名字上点右键，可以置顶、不弹出通知，也可以把以前的消息补抓回来。"
        : "登录以后，订阅的成员会出现在这里，新消息自动保存。在名字上点右键，还能把以前的消息补抓回来。" },
    ...(chats ? chatSteps() : []),
    { icon: "blog", go: () => goTo("blog"), at: () => document.querySelector(".page-blog .side"), title: "博客和新闻，不登录也能看",
      text: "打开一篇，可以翻译成中日对照、改译文，也能做成长图。演出和电视的日程，在“新闻”最上面。" },
    { icon: "search", at: () => $("openFinder"), keys: ["Ctrl", "K"], title: "想找什么，都从这里找",
      text: "成员、日期、消息里的话、每个功能和设置都能找到。名字写中文、拼音或叫法都行，比如“小和”“xxy”“城主”。" },
    translates ? { icon: "translate", go: inPage("translate", "callOpen"), at: () => $("callOpen").closest(".group"), title: "译文里的叫法，可以自己定",
      text: "“成员叫法”和“翻译词典”随时能改、能加，之后的翻译就照你习惯的说法来。" }
      : { icon: "translate", go: inPage("translate", "openaiKey"), at: () => $("openaiKey").closest(".group"), title: "想看中文，在这里填 API Key",
        text: "选一个翻译服务，填上它给你的 API Key，之后就能翻译。不填也能用，只是都看原文。下面的“成员叫法”和“翻译词典”可以自己改。" },
    !$("startupSetting").hidden && { icon: "inbox", go: inPage("receive", "startupSetting"), at: () => $("startupSetting"), title: "关掉窗口，也在继续接收",
      text: "程序会留在屏幕右下角的托盘里，不影响用电脑。想完全退出，在托盘图标上点右键。" },
    { icon: "check", go: inPage("app", "openAtlas"), at: () => $("openAtlas").closest(".about"), title: "想再看一遍，就到这里",
      text: "“全部功能”写着每个功能在哪里，点一下就过去。祝你和喜欢的成员天天开心。" }
  ].filter(Boolean);
}

function openTour(steps = tourSteps()) {
  Object.assign(tour, { steps, at: 0, target: null });
  if (!$("tour").open) $("tour").showModal();
  window.clearInterval(tour.timer);
  tour.timer = window.setInterval(placeTour, 200); /* pages go on being drawn below it */
  void tourTo(0, 1);
}

/* What there was no room for, or nothing to show of, is left out. */
const tourOn = (way) => void tourTo(tour.wanted + way, way);

async function tourTo(at, way) {
  const step = tour.steps[at];
  if (!step) { endTour(way > 0); return; }
  tour.asked += 1;
  tour.wanted = at;
  const { asked } = tour;
  step.go?.();
  let target = null;
  for (let tries = 0; !target && tries < 15; tries += 1) {
    await new Promise((resolve) => { window.setTimeout(resolve, tries ? 60 : 0); });
    if (asked !== tour.asked || !$("tour").open) return;
    target = step.at();
    if (!target?.getClientRects().length) target = null;
  }
  if (!target) { void tourTo(at + way, way); return; }
  Object.assign(tour, { at, target });
  drawTour();
}

function drawTour() {
  const { steps, at } = tour;
  const step = steps[at];
  const last = at === steps.length - 1;
  const next = h("button", { type: "button", class: "btn", onclick: () => tourOn(1) }, last ? "知道了" : "下一步");
  const card = $("tourCard");
  card.replaceChildren(
    h("header", {}, icon(step.icon), h("span", {}, `${at + 1} / ${steps.length}`), step.keys ? h("span", { class: "tour-keys" }, step.keys.map((key) => h("kbd", {}, key))) : null),
    h("h2", { id: "tourTitle" }, step.title), h("p", { id: "tourText" }, step.text),
    h("i", { class: "tour-line", "aria-hidden": "true" }, h("i", { style: `width:${((at + 1) / steps.length) * 100}%` })),
    h("footer", {}, last ? null : h("button", { type: "button", class: "link", onclick: () => endTour(false) }, "跳过"),
      at ? h("button", { type: "button", class: "btn secondary", onclick: () => tourOn(-1) }, "上一步") : null, next));
  card.classList.remove("fresh");
  placeTour();
  void card.offsetWidth; /* so that it comes in again */
  card.classList.add("fresh");
  next.focus({ preventScroll: true });
}

/* The light lies on the part that is meant, and the words where there is room beside it. */
function placeTour() {
  const step = tour.steps[tour.at];
  if (!step || !$("tour").open) return;
  if (!tour.target?.isConnected) tour.target = step.at();
  if (!tour.target?.getClientRects().length) return; /* the next page is on its way */
  const box = tour.target.getBoundingClientRect();
  const wide = window.innerWidth, high = window.innerHeight, edge = 6, gap = 16;
  const left = Math.max(edge, box.left - edge), top = Math.max(edge, box.top - edge);
  const right = Math.min(wide - edge, box.right + edge), bottom = Math.min(high - edge, box.bottom + edge);
  Object.assign($("tourLight").style, { left: `${left}px`, top: `${top}px`, width: `${right - left}px`, height: `${bottom - top}px` });
  const card = $("tourCard");
  const { offsetWidth: width, offsetHeight: height } = card;
  const within = (value, size, whole) => Math.max(gap, Math.min(value, whole - size - gap));
  const beside = { x: right + gap, y: within(top + Math.min(24, (bottom - top - height) / 2), height, high) };
  const places = [
    right + gap + width + gap <= wide && beside,
    bottom + gap + height + gap <= high && { x: within(left, width, wide), y: bottom + gap },
    top - gap - height >= gap && { x: within(left, width, wide), y: top - gap - height },
    left - gap - width >= gap && { x: left - gap - width, y: beside.y }
  ];
  const { x, y } = places.find(Boolean) || { x: wide - width - gap, y: high - height - gap };
  Object.assign(card.style, { left: `${x}px`, top: `${y}px` });
}

function endTour(seen) {
  if (!$("tour").open) return;
  tour.asked += 1;
  window.clearInterval(tour.timer);
  const all = tour.steps.length > 2;
  const chats = tour.steps.some(({ at }) => at === clearBubble);
  localStorage.setItem(TOUR_STORAGE, seen && !chats ? "chat" : "done");
  $("tour").close();
  if (all) goTo("home");
  if (!seen) toast("想看的时候，到“设置 → 程序”最下面点“新手教程”");
}

/* The page of a server on a phone, where the places it points at are not all in sight. */
const isPhone = () => window.matchMedia("(max-width: 760px)").matches;

/* The first time, once the login is done; also after a window that was closed in between. */
function tourIfDue() {
  if (localStorage.getItem(TOUR_STORAGE) === "due" && !guide.open && !old.open && !isPhone()) openTour();
}

/* Somebody who had no messages yet is told about them when the first ones are there. */
function tourOfChat() {
  if (localStorage.getItem(TOUR_STORAGE) !== "chat" || app.page !== "messages" || !app.chat?.messages.length || isPhone()) return;
  if (!document.querySelector("dialog[open]") && !app.viewer) openTour(chatSteps());
}

function connectTour() {
  $("openTour").addEventListener("click", () => openTour());
  $("tour").addEventListener("cancel", (event) => { event.preventDefault(); endTour(false); });
  $("tour").addEventListener("keydown", (event) => {
    const way = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!way || (way < 0 && !tour.wanted)) return;
    event.preventDefault();
    tourOn(way);
  });
  window.addEventListener("resize", placeTour);
}
