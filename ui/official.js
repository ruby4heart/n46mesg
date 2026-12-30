/* The official Message site, for whatever this program does not do itself: its
   pages open in a window of their own.  And what the site says about the
   subscriptions, where something has to be done.  Uses the helpers of app.js. */

async function openMessageSite(world = app.world, page = "", member = null) {
  const { name } = WORLDS[world];
  const where = { chat: `官网里和${member?.name}的聊天`, letter: "官网的写信页", subscriptions: `${name}的订阅管理` }[page] || `${name} Message 官网`;
  try {
    set.accounts = await post("/api/message-site", { service_id: world, page, group_id: member?.group_id || 0, ...screenPlace() });
    if (hosted) void showScreen(`${name} Message 官网`);
    else toast(accountState(world).on ? `正在打开${where}…` : `正在打开${name}官网，请先在那个窗口里登录`);
    drawAccounts();
    void followSignIn();
  } catch (error) {
    toast(error.message, "error");
  }
}

const openOfficialChat = (member) => openMessageSite(member.service_id, "chat", member);

/* A dot on the button while a window is open, as the sign-in cannot be renewed meanwhile. */
function drawOfficialButton() {
  const open = Object.values(set.accounts?.services || {}).some((item) => item.state === "visiting");
  const button = $("openMessageSite");
  button.classList.toggle("open", open);
  button.title = open ? "官网窗口开着。看完关掉它，登录才会继续自动续期" : `在一个小窗口里打开${WORLDS[app.world].name}的官网 Message，已经登录好`;
}

function officialMenu(world) {
  const { name } = WORLDS[world];
  return [
    { label: `打开${name}的官网 Message`, run: () => void openMessageSite(world) },
    { label: "管理订阅…", run: () => void openMessageSite(world, "subscriptions") }
  ];
}

/* ---------- subscriptions ---------- */

/* Paid for on the telephone: the site cannot change anything about those. */
const PHONE_STORES = { app_store: "在 iPhone 的 App Store 里处理", google_play: "在手机的 Google Play 里处理" };

function subscriptionWords({ kind, until, left }) {
  const day = until ? plainDay(until) : "";
  const rest = left === null || left < 0 ? "" : left === 0 ? "就是今天" : left === 1 ? "明天" : `还有 ${left} 天`;
  return {
    unpaid: { title: "订阅扣款没有成功", note: "现在还能收到消息，一直没付成就会停" },
    held: { title: "订阅停了", note: "扣款没有成功，现在收不到新消息" },
    paused: { title: "订阅暂停中", note: "恢复之前收不到新消息" },
    ends: { title: day ? `订阅到 ${day} 为止` : "订阅已经取消", note: rest || "到期以后收不到新消息" },
    trial: { title: `试用到 ${day} 为止`, note: rest },
    over: { title: "订阅已经结束", note: "收不到新消息" }
  }[kind];
}

/* What helps: to pay where it was paid, or to go on with it. */
function subscriptionWay(member, label) {
  const phone = PHONE_STORES[member.subscription?.store];
  if (phone) return h("small", { class: "elsewhere" }, phone);
  return h("button", { type: "button", class: "btn", onclick: () => void openMessageSite(member.service_id, "subscriptions") }, label);
}

/* On the first page, only while something should be done. */
function subscriptionBlock(members) {
  const urgent = members.filter(({ subscription: found }) => found?.urgent && !found.hidden);
  return urgent.length ? h("div", { class: "farewells" }, urgent.map((member) => {
    const { subscription: found } = member;
    const { title, note } = subscriptionWords(found);
    const over = found.kind === "ends" || found.kind === "trial";
    return h("section", { class: "farewell" },
      avatar(member.avatar_url, member.name),
      h("div", {}, h("b", {}, h("span", { lang: "ja" }, member.name), ` 的${title}`),
        h("p", {}, over ? `${note}。之后收不到新消息，以前的可以先收齐` : note)),
      over ? h("button", { type: "button", class: "btn secondary", onclick: () => void openGather(member) }, "收齐") : null,
      subscriptionWay(member, over ? "去官网续订" : "去官网处理"),
      h("button", {
        type: "button", class: "icon-button", title: "不再提醒", "aria-label": "不再提醒",
        onclick: (event) => void hideSubscription(member, event.currentTarget.closest(".farewell"))
      }, icon("close")));
  })) : null;
}

async function hideSubscription(member, node) {
  try {
    await post("/api/site/farewell", { hides: member.subscription.hides });
    member.subscription.hidden = true;
    node.remove();
  } catch (error) {
    toast(error.message, "error");
  }
}

function connectOfficial() {
  $("openMessageSite").addEventListener("click", () => void openMessageSite());
  document.querySelectorAll("[data-subscriptions]").forEach((button) => {
    button.addEventListener("click", () => void openMessageSite(button.dataset.subscriptions, "subscriptions"));
  });
}
