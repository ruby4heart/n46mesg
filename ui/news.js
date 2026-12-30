/* After an update, once: whether anybody has to sign in again, and what is new. */

const NEWS = [
  ["out", "有了写着字的“打开官网”按钮", "在“消息”左上角。聊天右上角的菜单里，还能直接打开这位成员在官网的聊天"],
  ["bell", "订阅快结束会提醒", "退订后快到期、扣款没成功，首页和通知都会说。“管理订阅”在“设置 → 账号”"],
  ["inbox", "退订后，到期前的消息也会收", "以前退订、试用和扣款出问题的成员收不到。漏掉的，对那位成员再补抓一次就会补上"],
  ["slope", "全部功能", "按 Ctrl+K，点“全部功能”，每个功能在哪里都列着，点一下就过去"]
];

function loginNews(world) {
  const item = set.accounts?.services?.[world] || {};
  const state = accountState(world);
  if (!item.signed_in) return null;
  const sure = ["ready", "retrying", "disabled"].includes(item.state) && item.works;
  return h("div", { class: `news-login ${state.bad ? "bad" : sure ? "sure" : ""}`, "data-world": world },
    worldMark(world),
    h("span", {}, h("b", {}, WORLDS[world].name),
      h("small", {}, state.bad ? `需要重新登录一次：${state.note || "以前的登录已经失效"}` : sure ? "登录还在，不用重新登录" : state.waiting ? state.text : "正在确认登录…")),
    state.bad ? h("button", { class: "btn", type: "button", onclick: () => void signIn(world) }, "登录") : null);
}

async function tellUpdate() {
  const { before, version, mended, lost_key: lostKey } = await localApi("/api/app/updated");
  if (old.open || guide.open) return;
  if (mended.length) {
    await askDialog({
      title: "修好了一处损坏",
      body: `${mended.join("、")}的文件坏了，多半是因为突然断电。已经换回最近一天的备份，没有备份的会重新开始；坏掉的文件也还留着。`,
      ok: "知道了", cancel: false
    });
    if (!before) void post("/api/app/updated").catch(() => {});
  }
  if (lostKey) toast("翻译的 API Key 在这台电脑上读不出来，请重新填一次", "", { label: "去填写", run: () => goTo("settings", "translate") });
  if (!before) return;
  const logins = h("div", { class: "news-logins" });
  const draw = () => logins.replaceChildren(...Object.keys(WORLDS).map(loginNews).filter(Boolean));
  draw();
  const timer = window.setInterval(() => void refreshAccounts().then(draw).catch(() => {}), 1500);
  await askDialog({
    title: `已经更新到 ${version}`,
    body: [logins, h("ul", { class: "news-list" }, ...NEWS.map(([sign, title, text]) =>
      h("li", {}, icon(sign), h("span", {}, h("b", {}, title), h("small", {}, text)))))],
    ok: "开始用", cancel: false
  });
  window.clearInterval(timer);
  void post("/api/app/updated").catch(() => {});
}
