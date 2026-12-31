/* The word lists.  Everybody can look things up; behind the password they can be changed as well. */

const owner = document.documentElement.hasAttribute("data-owner");
const $ = (id) => document.getElementById(id);
const AT_ONCE = 80;
const TEAMS = { nogizaka: "乃木坂46", hinatazaka: "日向坂46" };
const STATES = { new: "自己加的", changed: "改过" };
const HINTS = {
  member: "成员的中文名和叫法，译文里的“xx酱”跟着中文名走",
  term: "这些词固定这样译",
  show: "节目名照抄日文；写了中文的就译成那样",
  song: "歌名照抄日文；写了中文的就译成那样",
  proper: "译文里出现左边的说法时，自动改成右边的"
};
const shown = { list: null, kind: "member", most: AT_ONCE };

function h(tag, attributes = {}, ...children) {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) made.addEventListener(name.slice(2), value);
    else if (name in made && name !== "list") made[name] = value;
    else made.setAttribute(name, value === true ? "" : value);
  }
  made.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return made;
}

function icon(name) {
  const drawn = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  drawn.append(use);
  return drawn;
}

async function ask(path, body) {
  let answer;
  try {
    answer = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  } catch {
    throw new Error("连不上服务器，过一会儿再试");
  }
  const said = await answer.json().catch(() => ({}));
  if (answer.status === 401 && path !== "/api/enter") showDoor();
  if (!answer.ok) throw new Error(said.error || `出了问题（${answer.status}）`);
  return said;
}

let toastTimer = 0;
function toast(text) {
  $("toast").textContent = text;
  $("toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("on"), 2600);
}

/* -- the list ------------------------------------------------------------- */

const plain = (text) => String(text).normalize("NFKC").toLowerCase().replace(/\s+/g, "");
const listed = (kind) => kind === "member" ? shown.list.members : kind === "proper" ? shown.list.proper : shown.list.words.filter((word) => word.kind === kind);

function matches(row, wanted) {
  if (!wanted) return true;
  const words = row.name ? [row.name, row.cn, row.kana, row.latin, ...row.initials, ...row.nicknames, ...row.called] : [row.ja, row.zh, row.note, row.wrong, row.right];
  return words.some((word) => word && plain(word).includes(wanted));
}

function day(moment) {
  const date = new Date(moment);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("zh-CN", { month: "long", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const generation = (row) => `${TEAMS[row.service]} ${row.generation ? `${row.generation}期` : ""}${row.graduated ? " · 已毕业" : ""}`;

function rowOf(row) {
  let inside, open;
  if (row.name) {
    inside = [h("span", { class: "ja", lang: "ja" }, row.name), h("span", { class: "zh" }, row.cn), h("small", {}, generation(row)),
      row.called.length + row.nicknames.length ? h("span", { class: "calls" }, row.called.map((word) => h("span", { class: "cn" }, word)), row.nicknames.map((word) => h("span", { lang: "ja" }, word))) : null];
    open = () => memberCard(row);
  } else if (row.wrong) {
    inside = [h("span", { class: "ja" }, row.wrong), h("span", { class: "zh" }, `→ ${row.right}`)];
    open = () => properCard(row);
  } else {
    inside = [h("span", { class: "ja", lang: "ja" }, row.ja), h("span", { class: `zh${row.zh ? "" : " same"}` }, row.zh || "照抄日文"), row.note ? h("small", { class: "note" }, row.note) : null];
    open = () => wordCard(row);
  }
  const team = row.name ? h("span", { class: `team ${row.service}` }) : null;
  const state = row.state ? h("span", { class: "state" }, STATES[row.state]) : null;
  if (!owner) return h("li", {}, team, h("span", { class: "open" }, inside));
  return h("li", { class: "can", onclick: open }, team, h("button", { type: "button", class: "open", onclick: (event) => { event.stopPropagation(); open(); } }, inside), state);
}

function draw() {
  const { list } = shown, wanted = plain($("find").value);
  if (!list) return;
  const kinds = { member: "成员", ...list.kinds, proper: "改正说法" };
  const found = Object.fromEntries(Object.keys(kinds).map((kind) => [kind, listed(kind).filter((row) => matches(row, wanted))]));
  if (wanted && !found[shown.kind].length) shown.kind = Object.keys(kinds).find((kind) => found[kind].length) || shown.kind;
  $("kinds").replaceChildren(...Object.entries(kinds).map(([kind, name]) => h("button", {
    type: "button", "aria-pressed": String(kind === shown.kind), onclick: () => { shown.kind = kind; shown.most = AT_ONCE; draw(); }
  }, name, h("small", {}, String(found[kind].length)))));
  const rows = found[shown.kind];
  $("hint").textContent = rows.length ? HINTS[shown.kind] : "没有找到";
  $("list").replaceChildren(...rows.slice(0, shown.most).map(rowOf));
  $("more").hidden = rows.length <= shown.most;
  $("more").textContent = `再显示 ${Math.min(AT_ONCE * 3, rows.length - shown.most)} 条（还有 ${rows.length - shown.most} 条）`;
  $("add").lastElementChild.textContent = shown.kind === "member" ? "加成员" : "添加";
}

function take(list) {
  shown.list = list;
  $("state").textContent = `第 ${list.version} 版 · ${day(list.updated)}更新${list.asked === undefined ? "" : ` · 今天被查询 ${list.asked} 次`}`;
  const address = owner ? `http://${location.hostname}:${list.port}` : location.origin;
  $("how").replaceChildren("在软件的“设置 → 翻译 → 联网词库”里填 ", h("b", {}, address), owner ? "，就会自动用这里的词库。这里改了什么，软件一小时内自动跟上。" : "，就会一直用最新的词库。");
  for (const [id, there] of [["door", false], ["main", true], ["tools", owner], ["add", owner]]) $(id).hidden = !there;
  draw();
}

/* -- changing it ------------------------------------------------------------ */

function openCard(title, body, buttons = [], ready = null) {
  $("cardTitle").textContent = title;
  $("cardBody").replaceChildren(...[body].flat());
  $("cardFoot").replaceChildren(...buttons.filter(Boolean));
  $("cardSaid").textContent = "";
  $("cardForm").onsubmit = (event) => { event.preventDefault(); ready?.(); };
  if (!$("card").open) $("card").showModal();
}

async function change(what, said, again = null) {
  const buttons = [...$("cardForm").querySelectorAll("button")];
  buttons.forEach((button) => { button.disabled = true; });
  try {
    take(await ask("/api/change", what));
    if (again) again();
    else $("card").close();
    toast(said);
    return true;
  } catch (error) {
    $("cardSaid").textContent = error.message;
    return false;
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

const field = (label, value = "", more = {}) => {
  const input = h("input", { value, autocomplete: "off", maxLength: 60, ...more });
  return { input, row: h("label", { class: more.whole ? "all" : "" }, label, input) };
};
const choice = (label, options, value) => {
  const input = h("select", {}, Object.entries(options).map(([key, name]) => h("option", { value: key, selected: key === String(value) }, name)));
  return { input, row: h("label", {}, label, input) };
};
const button = (text, onclick, danger = false) => h("button", { type: "button", class: `soft${danger ? " danger" : ""}`, onclick }, text);
const save = (text = "保存") => h("button", { class: "main" }, text);

function wordCard(row = null) {
  const ja = field("日文", row?.ja, { lang: "ja" }), zh = field("译成", row?.zh, { placeholder: "节目和歌名留空就是照抄日文" });
  const kind = choice("分类", shown.list.kinds, row?.kind || (shown.kind in shown.list.kinds ? shown.kind : "term")), note = field("说明（可以不写）", row?.note, { maxLength: 120 });
  openCard(row ? "改一个词" : "加一个词", h("div", { class: "fields" }, ja.row, zh.row, kind.row, note.row), [
    save(),
    row?.state === "changed" ? button("恢复内置的", () => void change({ do: "back", section: "words", key: row.ja }, "恢复了")) : null,
    row ? button("拿掉", () => void change({ do: "word", ja: row.ja, remove: true }, `拿掉了 ${row.ja}`), true) : null
  ], () => void change({ do: "word", old: row?.ja, ja: ja.input.value, zh: zh.input.value, kind: kind.input.value, note: note.input.value }, "保存好了，已经发布"));
  if (!row) ja.input.focus();
}

function properCard(row = null) {
  const wrong = field("译文里写成", row?.wrong), right = field("改成", row?.right);
  openCard(row ? "改正说法" : "加一个要改正的说法", h("div", { class: "fields" }, wrong.row, right.row), [
    save(),
    row?.state === "changed" ? button("恢复内置的", () => void change({ do: "back", section: "proper", key: row.wrong }, "恢复了")) : null,
    row ? button("拿掉", () => void change({ do: "proper", wrong: row.wrong, remove: true }, `不再改 ${row.wrong}`), true) : null
  ], () => void change({ do: "proper", old: row?.wrong, wrong: wrong.input.value, right: right.input.value }, "保存好了，已经发布"));
  if (!row) wrong.input.focus();
}

function memberFields(row) {
  const fields = {
    member: row ? null : field("日文名（姓和名之间空一格）", "", { lang: "ja", whole: true, placeholder: "井上 和" }),
    cn: field("中文名", row?.cn), kana: field("读音", row?.kana, { lang: "ja", placeholder: "いのうえ なぎ" }),
    service: choice("团体", TEAMS, row?.service || "nogizaka"), generation: field("期数", row?.generation ?? "", { type: "number", min: 0, max: 99 }),
    latin: field("罗马字（可以不写）", row?.latin, { placeholder: "inoue nagi" }), initials: field("拼音缩写（可以不写）", row?.initials.join(", "), { placeholder: "jsh" })
  };
  const graduated = h("input", { type: "checkbox", checked: Boolean(row?.graduated) });
  const values = () => ({
    ...Object.fromEntries(Object.entries(fields).filter(([, one]) => one).map(([name, one]) => [name, name === "generation" ? Math.round(Number(one.input.value)) : one.input.value])),
    graduated: graduated.checked
  });
  return { values, box: h("div", { class: "fields two" }, Object.values(fields).filter(Boolean).map((one) => one.row), h("label", { class: "check all" }, graduated, "已毕业")) };
}

function newMemberCard() {
  const fields = memberFields(null);
  openCard("加成员", fields.box, [save("加上")], () => void change({ do: "member", new: true, ...fields.values() }, "加上了，已经发布"));
}

function memberCard(row) {
  const fresh = () => shown.list.members.find((one) => one.key === row.key);
  const again = () => (fresh() ? memberCard(fresh()) : $("card").close());
  const fields = memberFields(row);
  const word = h("input", { placeholder: "加一个叫法，如 小和", maxLength: 60, "aria-label": "叫法", autocomplete: "off" });
  const letters = h("input", { class: "short", placeholder: "缩写，如 xh", maxLength: 60, "aria-label": "叫法的拼音缩写，可以不写", autocomplete: "off" });
  const add = () => void change({ do: "call", member: row.key, word: word.value, letters: letters.value }, "加上了", again);
  for (const input of [word, letters]) {
    input.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      add();
    });
  }
  const tag = (called, chinese) => h("button", {
    type: "button", class: chinese ? "cn" : "", lang: chinese ? null : "ja", title: `拿掉 ${called}`,
    onclick: () => void change({ do: "call", member: row.key, word: called, there: false }, `拿掉了 ${called}`, again)
  }, called, icon("close"));
  openCard(row.name, [
    h("p", { class: "sub" }, "叫法"), h("div", { class: "tags" }, row.called.map((one) => tag(one, true)), row.nicknames.map((one) => tag(one, false))),
    h("div", { class: "line" }, word, letters, button("加上", add)), h("p", { class: "sub" }, "资料"), fields.box
  ], [
    save("保存资料"),
    row.state === "changed" ? button("全部恢复内置的", () => void change({ do: "back", section: "people", key: row.key }, "恢复了")) : null,
    row.state === "new" ? button("拿掉", () => void change({ do: "member", member: row.key, remove: true }, `拿掉了 ${row.name}`), true) : null
  ], () => void change({ do: "member", member: row.key, ...fields.values() }, "保存好了，已经发布"));
}

function historyCard() {
  const { history, gone } = shown.list;
  openCard("改动记录", [
    gone.length ? h("p", { class: "text" }, "拿掉的内置词，点一下放回来：") : null,
    gone.length ? h("div", { class: "tags" }, gone.map((one) => h("button", {
      type: "button", title: `放回 ${one.key}`, onclick: () => void change({ do: "back", section: one.section, key: one.key }, `放回来了：${one.key}`, historyCard)
    }, one.key, icon("plus")))) : null,
    h("ul", { class: "past" }, history.map((one) => h("li", {}, h("div", {}, one.what, h("br"), h("small", {}, `第 ${one.version} 版 · ${day(one.at)}`)),
      one.undo ? h("button", { type: "button", onclick: () => void change({ do: "undo", version: one.version }, "撤销了", historyCard) }, "撤销") : null)))
  ].filter(Boolean));
}

function importCard() {
  const file = h("input", { type: "file", accept: ".json,application/json", hidden: true });
  file.addEventListener("change", async () => {
    try {
      const read = JSON.parse(await file.files[0].text());
      await change({ do: "import", file: read }, "导入好了，已经发布");
    } catch {
      $("cardSaid").textContent = "这不是软件的词典文件（dictionary.json）";
    }
  });
  openCard("导入软件里改过的词典", [
    h("p", { class: "text" }, "在电脑上的软件里加的词、改的译名和叫法，可以一次放到这里给大家用。"),
    h("p", { class: "text" }, "选这个文件：", h("code", {}, "%LOCALAPPDATA%\\sakamichimsg\\state\\dictionary.json"), "。软件的数据换过位置的，在那个文件夹的 state 里。"), file
  ], [h("button", { type: "button", class: "main", onclick: () => file.click() }, "选文件")]);
}

function doorCard() {
  const old = field("现在的密码", "", { type: "password", autocomplete: "current-password" }), fresh = field("新密码（至少 8 位）", "", { type: "password", autocomplete: "new-password" });
  openCard("密码", h("div", { class: "fields" }, old.row, fresh.row), [
    save("换密码"), button("退出登录", async () => { await ask("/api/leave", {}).catch(() => {}); location.reload(); })
  ], async () => {
    try {
      await ask("/api/password", { old: old.input.value, password: fresh.input.value });
      $("card").close();
      toast("密码换好了");
    } catch (error) {
      $("cardSaid").textContent = error.message;
    }
  });
}

/* -- coming in ---------------------------------------------------------------- */

function showDoor() {
  if ($("card").open) $("card").close();
  for (const [id, there] of [["door", true], ["main", false], ["tools", false]]) $(id).hidden = !there;
  $("state").textContent = "修改词库要先登录";
  $("password").focus();
}

$("door").addEventListener("submit", async (event) => {
  event.preventDefault();
  const enter = $("door").querySelector("button");
  enter.disabled = true;
  $("said").textContent = "";
  try {
    take(await ask("/api/enter", { password: $("password").value }));
    $("password").value = "";
  } catch (error) {
    $("said").textContent = error.message;
    $("password").select();
  }
  enter.disabled = false;
});
$("find").addEventListener("input", () => { shown.most = AT_ONCE; draw(); });
$("more").addEventListener("click", () => { shown.most += AT_ONCE * 3; draw(); });
$("add").addEventListener("click", () => (shown.kind === "member" ? newMemberCard() : shown.kind === "proper" ? properCard() : wordCard()));
$("cardClose").addEventListener("click", () => $("card").close());
$("showHistory").addEventListener("click", historyCard);
$("showImport").addEventListener("click", importCard);
$("showDoor").addEventListener("click", doorCard);

ask(owner ? "/api/list" : "/list.json").then(take).catch((error) => {
  if ($("door").hidden) $("state").textContent = error.message;
});
