/* What earlier versions have saved in their own folders, and bringing it here.
   Uses the cover of the guide. */

const old = { open: false, state: null, chosen: new Set(), known: new Set(), timer: 0 };

const oldWork = () => old.state?.work;

async function askOldData(path = "", body = {}) {
  old.state = path ? await post(`/api/old-data/${path}`, body) : await localApi("/api/old-data");
  return old.state;
}

/* Where the data is now, in words: "C 盘的用户文件夹". */
const dataPlace = () => `${/^([A-Z]):/i.exec(old.state.root)?.[1].toUpperCase().concat(" 盘的") || "你的"}用户文件夹`;

/* At the start, before anything else is shown.  Most places are known at once. */
async function meetOldData() {
  await askOldData();
  $("dataFolder").textContent = `都在这台电脑上：${old.state.root}`;
  const { news } = old.state;
  for (let turn = 0; turn < 5 && old.state.searching && !old.state.offered; turn += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 300));
    await askOldData();
  }
  if (news) {
    const facts = [`以前的数据带过来了，一共 ${news.messages.toLocaleString()} 条消息`, news.missed ? `${news.missed} 个文件读不出来` : "", news.locked ? "登录或 API Key 要重新填一次" : ""];
    toast(facts.filter(Boolean).join("；"));
  }
  if (old.state.offered || oldWork()?.state === "busy") openOldData();
  else if (old.state.searching) void waitForOldData();
  return old.open;
}

/* The disks take longer.  Whoever is reading by then is not interrupted. */
async function waitForOldData() {
  while (old.state.searching && !old.state.offered && !old.open) {
    await new Promise((resolve) => window.setTimeout(resolve, 2000));
    await askOldData().catch(() => {});
  }
  if (old.open || !old.state.offered) return;
  if (guide.open) openOldData();
  else toast("找到了以前版本的消息", "", { label: "看看", run: openOldData });
}

function openOldData() {
  guide.open = false;
  Object.assign(old, { open: true, chosen: new Set(), known: new Set() });
  $("guide").hidden = false;
  $("guide").dataset.step = "";
  drawOldData();
  followOldData();
}

function closeOldData() {
  old.open = false;
  window.clearTimeout(old.timer);
  $("guide").hidden = true;
  void askOldData("leave").catch(() => {});
  if (needsGuide()) openGuide();
  else shadeButtons();
}

/* Goes on for as long as something is happening. */
function followOldData() {
  window.clearTimeout(old.timer);
  if (!old.open || !(old.state.searching || oldWork()?.state === "busy")) return;
  old.timer = window.setTimeout(async () => {
    await askOldData().catch(() => {});
    drawOldData();
    followOldData();
  }, 500);
}

async function changeOldData(path, body) {
  try {
    await askOldData(path, body);
  } catch (error) {
    toast(error.message, "error");
  }
  drawOldData();
  followOldData();
}

async function searchOldData() {
  await askOldData("search").catch((error) => toast(error.message, "error"));
  if (old.state) openOldData();
}

async function chooseOldFolder() {
  const folder = await window.pywebview.api.choose_folder();
  if (folder) await changeOldData("search", { folder });
}

function oldPlace(place) {
  const { members } = place;
  const from = members.length > 3 ? `${members.slice(0, 3).join("、")}等 ${members.length} 位` : members.join("、");
  const facts = [from, place.newest ? `最新 ${place.newest.replaceAll("-", "/")}` : "", place.version ? `旧版 ${place.version}` : ""];
  return h("label", { class: `guide-row old-place ${place.brought ? "on" : ""}` },
    place.brought ? icon("check") : h("input", {
      type: "checkbox", checked: old.chosen.has(place.id),
      onchange: (event) => { old.chosen[event.target.checked ? "add" : "delete"](place.id); drawOldData(); }
    }),
    h("span", {},
      h("b", {}, place.messages ? `${place.messages.toLocaleString()} 条消息` : "登录和设置", place.deleted ? h("em", {}, "在回收站里") : null),
      h("small", {}, [place.brought ? "已经带过来了" : "", ...facts].filter(Boolean).join(" · ")),
      h("small", { class: "old-path", title: place.shown }, place.shown)));
}

function oldDataView() {
  const { places, searching, gone } = old.state;
  const work = oldWork();
  const button = (label, run, plain = true) => h("button", { type: "button", class: `btn ${plain ? "plain" : ""}`, onclick: run }, label);
  const close = button(old.state.offered ? "先不用" : "关闭", closeOldData);
  const choose = window.pywebview?.api?.choose_folder ? button("自己选文件夹", () => void chooseOldFolder()) : null;
  if (work?.state === "busy" || work?.state === "done") {
    const done = work.state === "done";
    return [
      done ? "都带过来了" : "正在带过来…",
      done ? `一共 ${work.messages.toLocaleString()} 条消息。${work.again ? "正在重新打开窗口…" : "请重新打开程序。"}` : "以前的文件夹会原样保留。做好后，窗口会自己重新打开。",
      [h("progress", { max: work.total || 1, value: done ? work.total || 1 : work.done }),
        done ? null : h("p", { class: "old-count" }, work.total ? `${work.done.toLocaleString()} / ${work.total.toLocaleString()} 个文件` : "正在清点文件…")].filter(Boolean),
      []
    ];
  }
  if (work?.state === "failed") {
    return ["没有全部带过来", `${work.error}。以前的文件夹没有动，已经带过来的也会留着。`, [],
      [close, button("再试一次", () => void changeOldData("bring", { places: [...old.chosen] }), false)]];
  }
  if (places.length) {
    const wanted = button("带过来", () => void changeOldData("bring", { places: [...old.chosen] }), false);
    wanted.disabled = !old.chosen.size;
    return [
      "找到了以前的数据",
      `消息和设置现在统一存在 ${dataPlace()}里，以后换新版本、换位置都能接着用。以前的文件夹会原样保留。`,
      [h("div", { class: "guide-accounts old-places" }, places.map(oldPlace)),
        searching ? h("p", { class: "old-count" }, "还在继续找…") : null].filter(Boolean),
      [close, choose, wanted]
    ];
  }
  if (searching) {
    return ["正在找以前的数据…", "在这台电脑的各个磁盘里找旧版留下的消息，最多一分钟。", [h("progress", {})], [close, choose]];
  }
  return [
    "没有找到以前的数据",
    gone.length ? "Windows 记得程序在下面这些位置打开过，但那里的文件夹已经不在了。如果移到了别处，可以自己选。" : "如果旧版在移动硬盘或很深的文件夹里，可以自己选旧版 sakamichimsg.exe 所在的文件夹。",
    gone.length ? [h("ul", { class: "old-gone" }, gone.slice(0, 5).map((folder) => h("li", {}, folder)))] : [],
    [close, choose, button("再找一次", () => void changeOldData("search"), false)]
  ];
}

function drawOldData() {
  if (!old.open) return;
  for (const { id, wanted } of old.state.places) {
    /* Chosen when it is first seen; after that the user decides. */
    if (wanted && !old.known.has(id)) old.chosen.add(id);
    old.known.add(id);
  }
  const [title, words, content, buttons] = oldDataView();
  const fresh = $("guide").dataset.step !== title;
  $("guide").dataset.step = title;
  $("guide").replaceChildren(slopeArt(), h("div", { class: "sun" }),
    h("div", { class: `guide-card ${fresh ? "fresh" : ""}` },
      h("h1", {}, title), h("p", {}, words), ...content,
      buttons.length ? h("div", { class: "guide-foot" }, buttons.filter(Boolean)) : null));
  shadeButtons();
}
