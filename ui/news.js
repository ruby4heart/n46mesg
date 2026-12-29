/* After an update, once: whether anybody has to sign in again, and what is new. */

const NEWS = [
  ["translate", "译文更自然，名字照抄原文", "成员、节目和歌的名字保留日文，译完再核对一遍；其余的译得像平时说话。旧的译文可以点“重新翻译”"],
  ["share", "电脑关着也能翻译", "VPS 上的 AstrBot 先译好新博客再发到 QQ。在“设置 → 转发 → QQ”打开“关机时也翻译”，再重新安装一次插件"],
  ["chat", "QQ 指令改成 /46，照片一次发完", "以前的“/坂道”照样能用。博客照片多时按顺序拼成几张图，没发全会说明。装好新插件后，把 QQ 里的菜单更新一次"]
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
