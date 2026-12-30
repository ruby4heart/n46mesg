/* Three steps for the first time: which group, sign in, what to do by itself. */

const GUIDE_STORAGE = "sakamichimsg-guide";
const guide = { open: false, step: 1, wants: { messages: true, site: true, startup: true } };

/* Only for somebody who starts from nothing. */
function needsGuide() {
  return !localStorage.getItem(GUIDE_STORAGE) && !app.connected.length && !app.members.length && !app.watch?.settings?.enabled;
}

/* The first time: the three steps, and then what is where. */
function welcome() {
  localStorage.setItem(TOUR_STORAGE, "due");
  openGuide();
}

function openGuide(step = 1) {
  Object.assign(guide, { open: true, step });
  $("guide").hidden = false;
  drawGuide();
  void refreshAccounts().then(drawGuide).catch(() => {});
}

function closeGuide() {
  guide.open = false;
  $("guide").hidden = true;
  localStorage.setItem(GUIDE_STORAGE, "done");
  shadeButtons();
}

function stepTo(step) {
  guide.step = step;
  drawGuide();
}

async function finishGuide(button) {
  const { wants } = guide;
  button.disabled = true;
  try {
    app.watch = await post("/api/watch/receive", { enabled: wants.messages });
    site.settings = await post("/api/site/settings", { enabled: wants.site });
    if (!$("startupSetting").hidden) renderStartup(await post("/api/app/startup", { enabled: wants.startup }));
  } catch (error) {
    toast(error.message, "error");
  }
  closeGuide();
  renderReceiving();
  goTo("home");
  await refreshSite(true).catch(() => {});
  if (app.page === "home") await renderHome();
  tourIfDue();
}

function guideWorlds() {
  return h("div", { class: "guide-worlds" }, Object.entries(WORLDS).map(([world, { name }]) =>
    h("button", { type: "button", "data-world": world, "aria-pressed": String(app.world === world), onclick: () => { setWorld(world); stepTo(2); } },
      slopeArt(), h("span", { class: "tile-mark" }, worldMark(world)), h("b", {}, name))));
}

function guideAccounts() {
  const worlds = [app.world, ...Object.keys(WORLDS).filter((world) => world !== app.world)];
  return h("div", { class: "guide-accounts" }, worlds.map((world) => {
    const state = accountState(world);
    return h("div", { class: `guide-row ${state.on ? "on" : ""} ${state.bad ? "bad" : ""}`, "data-world": world },
      state.on ? icon("check") : icon("person"),
      h("span", {}, h("b", {}, WORLDS[world].name), h("small", {}, world !== app.world && !state.on && !state.waiting ? "也有账号的话，可以一起登录" : state.text)),
      state.on ? null : h("button", { type: "button", class: `btn ${world === app.world ? "" : "secondary"}`, disabled: state.waiting, onclick: () => void signIn(world) }, state.waiting ? "正在登录" : "登录"));
  }));
}

function guideWants() {
  const choice = (name, title, small) => h("label", { class: "guide-row" },
    h("span", {}, h("b", {}, title), h("small", {}, small)),
    h("span", { class: "switch" }, h("input", { type: "checkbox", role: "switch", checked: guide.wants[name], onchange: (event) => { guide.wants[name] = event.target.checked; } }), h("i")));
  const nickname = h("input", { maxlength: 20, placeholder: "可以不填", value: app.nickname, "aria-label": "你的昵称", oninput: (event) => setNickname(event.target.value) });
  return h("div", { class: "guide-accounts" },
    choice("messages", "自动保存新消息", "文字、照片、视频和语音都留在这台电脑上"),
    choice("site", "也收博客和官方新闻", "两个团体的都有，还能提醒重要日期"),
    $("startupSetting").hidden ? null : choice("startup", "开机后在后台接收", "只有一个托盘图标，不影响用电脑"),
    h("label", { class: "guide-row" }, h("span", {}, h("b", {}, "成员怎么称呼你"), h("small", {}, "消息里叫你名字的地方会显示成它")), nickname));
}

function drawGuide() {
  if (!guide.open) return;
  const { step } = guide;
  const signedIn = Object.keys(WORLDS).some((world) => accountState(world).on);
  const [title, words, content, next] = {
    1: ["把每一条消息，留在自己身边", "先选你支持的团体，两边都看也没关系，之后随时可以切换。", guideWorlds, null],
    2: ["登录 Message 账号", "用你自己订阅成员的账号，登录一次就会一直保持。没有账号也能看博客和新闻。", guideAccounts,
      h("button", { type: "button", class: `btn ${signedIn ? "" : "plain"}`, onclick: () => stepTo(3) }, signedIn ? "下一步" : "先跳过")],
    3: ["剩下的交给它", "都可以在“设置”里随时更改。", guideWants,
      h("button", { type: "button", class: "btn", onclick: (event) => void finishGuide(event.currentTarget) }, "开始使用")]
  }[step];
  /* Typing must go on while the state of the login is drawn again. */
  if ($("guide").contains(document.activeElement) && document.activeElement.matches("input")) return;
  const fresh = $("guide").dataset.step !== String(step);
  $("guide").dataset.step = step;
  $("guide").replaceChildren(slopeArt(), h("div", { class: "sun" }),
    h("div", { class: `guide-card ${fresh ? "fresh" : ""}` },
      h("div", { class: "guide-dots", "aria-label": `第 ${step} 步，共 3 步` }, [1, 2, 3].map((number) => h("i", { class: number === step ? "now" : "" }))),
      h("h1", {}, title), h("p", {}, words), content(),
      h("div", { class: "guide-foot" }, step > 1 ? h("button", { type: "button", class: "btn plain", onclick: () => stepTo(step - 1) }, "上一步") : null, next)));
  shadeButtons();
}
