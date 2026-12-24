/* After an update, once: whether anybody has to sign in again, and what is new. */

const NEWS = [
  ["person", "登录不会再掉了", "以前每小时续期都会失败几次。现在能一直续下去，账号页会写明能保持到哪天"]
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
  const { before, version } = await localApi("/api/app/updated");
  if (!before || old.open || guide.open) return;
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
