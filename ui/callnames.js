/* What the members are called: the name in Chinese, which can be written differently,
   and the nicknames, each of which can be taken away and others added.  On the card
   of a member, and for everybody in the window of the dictionary.  Uses the helpers
   of app.js, card.js, wording.js and glossary.js. */

const callnames = { adding: "", naming: "" }; /* the member who is getting a nickname, or a name */

const flatName = (name) => name.replace(/\s/g, "");
/* What is typed most often comes first, and before that what the user has added. */
const callsOf = (name) => wording.entries.filter((entry) => entry.who.some((who) => flatName(who) === flatName(name)))
  .sort((a, b) => Number(b.own) - Number(a.own) || Number(b.kind === "called") - Number(a.kind === "called"));

/* First those whose messages are here, then the ones of today, then those who have left. */
function membersInOrder() {
  const here = new Set(app.members.map(({ name }) => flatName(name)));
  const rank = ({ name, service, left }) => (here.has(flatName(name)) ? 0 : left ? 2 : 1) * 2 + Number(service !== app.world);
  return [...wording.members].sort((a, b) => rank(a) - rank(b));
}

function heading({ name, service, generation, left }) {
  if (app.members.some((member) => flatName(member.name) === flatName(name))) return "我在看的成员";
  return `${WORLDS[service].name}${left ? " · 已毕业" : ` · ${"零一二三四五六七八九"[generation] || generation}期生`}`;
}

function membersCalled(typed) {
  const needle = plainWord(typed);
  const members = membersInOrder();
  return needle ? members.filter(({ name, zh, short, latin }) =>
    [name, zh, short, latin, ...callsOf(name).map(({ ja }) => ja)].some((text) => plainWord(text).includes(needle)) || calledSo(name, typed)) : members;
}

/* Where they are shown: on the card of a member, or in the list of everybody. */
const drawCalls = () => ($("card").open ? drawCardCalls(card.member) : drawGlossary());

async function changeCall(values) {
  await changeWords(values);
  await learnNicknames();
  drawCalls();
}

async function takeCall(member, entry) {
  /* A translation somebody has written comes back as well. */
  const { ja, zh, kind, who, own } = entry;
  const again = own ? { ja, zh, kind, who: who.join("、") } : { ja, member: member.name };
  try {
    await changeCall({ ja, member: member.name, remove: true });
    toast(`删掉了${member.zh}的“${ja}”`, "", { label: "撤销", run: () => void changeCall(again).catch((error) => toast(error.message, "error")) });
  } catch (error) {
    toast(error.message, "error");
  }
}

async function renameMember(member, chinese) {
  callnames.naming = "";
  const before = member.zh === member.usual ? "" : member.zh;
  if (chinese === member.zh) { drawCalls(); return; }
  try {
    await changeCall({ member: member.name, chinese });
    toast(`${member.name}的中文名：${chinese || member.usual}`, "", { label: "撤销", run: () => void changeCall({ member: member.name, chinese: before }).catch((error) => toast(error.message, "error")) });
  } catch (error) {
    drawCalls();
    toast(error.message, "error");
  }
}

/* A field in the place of what it is about; it goes away again when it is left as it was. */
function callField({ said, value = "", hint, close, done, more = null }) {
  const input = h("input", { maxLength: 60, lang: "zh-CN", autocomplete: "off", value, placeholder: hint, "aria-label": said });
  const form = h("form", { class: "call-add", onsubmit: (event) => {
    event.preventDefault();
    done(input.value.trim());
  }, onkeydown: (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault(); /* only the field, not the whole window */
    event.stopPropagation();
    close();
  }, onfocusout: () => {
    if (input.value.trim() === value) window.setTimeout(() => { if (form.isConnected && !form.contains(document.activeElement)) close(); }, 120);
  } }, input, h("button", { type: "submit", class: "call-keep", title: "保存（回车）", "aria-label": "保存" }, icon("check")), more);
  requestAnimationFrame(() => { input.focus(); input.select(); });
  return form;
}

function newCall(member) {
  if (callnames.adding !== member.name) {
    return h("button", { type: "button", class: "call-new", "aria-label": `给${member.name}加一个叫法`, onclick: () => { callnames.adding = member.name; callnames.naming = ""; drawCalls(); } }, icon("plus"), "加叫法");
  }
  const close = () => { callnames.adding = ""; drawCalls(); };
  return callField({ said: `${member.name}还叫什么`, hint: "比如 小和", close, done: (word) => {
    if (!word) { close(); return; }
    /* The field stays, because there is often more than one. */
    void changeCall({ ja: word, member: member.name }).catch((error) => { toast(error.message, "error"); document.querySelector("dialog[open] .call-add input")?.focus(); });
  } });
}

/* The name in Chinese, which is the official one until the user writes it differently. */
function chineseName(member) {
  if (callnames.naming !== member.name) {
    return h("button", { type: "button", class: "call-name", title: "改中文名", "aria-label": `改${member.name}的中文名`, onclick: () => { callnames.naming = member.name; callnames.adding = ""; drawCalls(); } }, member.zh, icon("pen"));
  }
  return callField({ said: `${member.name}的中文名`, value: member.zh, hint: member.usual, close: () => { callnames.naming = ""; drawCalls(); },
    done: (written) => void renameMember(member, written),
    more: member.zh === member.usual ? null : h("button", { type: "button", class: "link", onclick: () => void renameMember(member, "") }, `改回“${member.usual}”`) });
}

/* Every nickname with a cross, and a way to add one. */
function callsWithTools(member, edit) {
  const call = (entry) => h("span", { class: entry.own ? "call mine" : "call" },
    h("button", { type: "button", class: "call-word", lang: entry.kind === "called" ? "zh-CN" : "ja", title: entry.zh ? `译成“${entry.zh}”，点一下修改` : "点一下修改", onclick: () => edit(entry) },
      entry.ja, entry.kind === "called" && entry.note ? h("small", {}, entry.note) : null),
    h("button", { type: "button", class: "call-away", title: "删掉", "aria-label": `删掉“${entry.ja}”`, onclick: () => void takeCall(member, entry) }, icon("close")));
  return h("div", { class: "calls" }, ...callsOf(member.name).map(call), newCall(member));
}

function memberCalls(member) {
  const edit = ({ ja }) => { glossary.open = ja; glossary.openFor = member.name; drawGlossary(); };
  const open = glossary.openFor === member.name && callsOf(member.name).find(({ ja }) => ja === glossary.open);
  return [h("div", { class: "member-calls" },
    h("div", { class: "member-name" }, h("b", { lang: "ja" }, member.name), chineseName(member), h("small", {}, [member.short, member.latin].filter(Boolean).join(" · "))),
    callsWithTools(member, edit)), open ? entryForm(open) : null].filter(Boolean);
}

/* On the card of a member. */
function drawCardCalls({ name }) {
  const member = wording.members.find((other) => flatName(other.name) === flatName(name));
  $("cardCalls").hidden = !member;
  if (!member) return;
  const edit = ({ ja }) => {
    $("card").close();
    void openCallsOf(member.name).then(() => { glossary.open = ja; glossary.openFor = member.name; drawGlossary(); }).catch((error) => toast(error.message, "error"));
  };
  $("cardCalls").replaceChildren(
    h("div", { class: "card-chinese" }, h("small", {}, "中文名"), chineseName(member)),
    callsWithTools(member, edit));
}

/* The whole list; there are not many members. */
function callRows() {
  let last = "";
  return membersCalled($("glossaryFind").value).flatMap((member) => {
    const said = heading(member);
    const rows = memberCalls(member);
    if (said !== last) rows.unshift(h("h3", { class: "calls-head" }, said));
    last = said;
    return rows;
  });
}

const openCallsOf = (name) => openGlossary("names", { find: name });
