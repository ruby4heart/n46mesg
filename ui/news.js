/* After an update, once: whether anybody has to sign in again, and what is new. */

const NEWS = [
  ["slope", "界面换了新样子", "页面像卡片一样浮在团体的颜色上，圆角、间距和阴影都统一了。消息和博客的正文还是官方的样子"],
  ["translate", "翻译词典", "成员爱称、歌曲、节目和用语，已经放好一千多条，都能改、能加、能删。在“设置 → 翻译 → 词典”"],
  ["chat", "QQ 里能查以前的博客", "写上名字和年月就行，名字可以写爱称。照片默认一张一张发原图，每个聊天还能只收几位成员的"],
  ["share", "请把 AstrBot 的插件重新装一次", "新功能要插件 2.0。在 AstrBot 的插件设置里填自己的 API Key，电脑关着也能翻译博客"]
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
