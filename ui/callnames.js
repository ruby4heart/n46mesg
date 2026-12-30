/* What the members are called, one member after the other, in the window of the
   dictionary: every nickname can be taken away or added there.  Uses the helpers
   of app.js, wording.js and glossary.js. */

const callnames = { adding: "" }; /* the member who is getting one */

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
  return `${WORLDS[service].name}${left ? " · 已毕业" : ` · ${"零一二三四五六七八九"[generation]}期生`}`;
}

function membersCalled(typed) {
  const needle = plainWord(typed);
  const members = membersInOrder();
  return needle ? members.filter(({ name, zh, short, latin }) =>
    [name, zh, short, latin, ...callsOf(name).map(({ ja }) => ja)].some((text) => plainWord(text).includes(needle)) || calledSo(name, typed)) : members;
}

async function changeCall(values) {
  await changeWords(values);
  await learnNicknames();
  drawGlossary();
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

function callField(member) {
  const input = h("input", { maxLength: 60, lang: "zh-CN", autocomplete: "off", placeholder: "写好按回车", "aria-label": `${member.name}还叫什么` });
  const close = () => { callnames.adding = ""; drawGlossary(); };
  const form = h("form", { class: "call-add", onsubmit: (event) => {
    event.preventDefault();
    const word = input.value.trim();
    if (!word) { close(); return; }
    /* The field stays, because there is often more than one. */
    void changeCall({ ja: word, member: member.name }).catch((error) => { toast(error.message, "error"); $("glossaryList").querySelector(".call-add input")?.focus(); });
  }, onkeydown: (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault(); /* only the field, not the whole window */
    event.stopPropagation();
    close();
  }, onfocusout: () => { if (!input.value.trim()) window.setTimeout(() => { if (form.isConnected && !form.contains(document.activeElement)) close(); }, 120); } }, input);
  requestAnimationFrame(() => input.focus());
  return form;
}

function memberCalls(member) {
  const call = (entry) => h("span", { class: entry.own ? "call mine" : "call" },
    h("button", { type: "button", class: "call-word", lang: entry.kind === "called" ? "zh-CN" : "ja", title: entry.zh ? `译成“${entry.zh}”，点一下修改` : "点一下修改", onclick: () => { glossary.open = entry.ja; glossary.openFor = member.name; drawGlossary(); } },
      entry.ja, entry.kind === "called" && entry.note ? h("small", {}, entry.note) : null),
    h("button", { type: "button", class: "call-away", title: "删掉", "aria-label": `删掉“${entry.ja}”`, onclick: () => void takeCall(member, entry) }, icon("close")));
  const add = callnames.adding === member.name ? callField(member)
    : h("button", { type: "button", class: "call-new", title: "加一个叫法", "aria-label": `给${member.name}加一个叫法`, onclick: () => { callnames.adding = member.name; drawGlossary(); } }, icon("plus"));
  const calls = callsOf(member.name);
  const open = glossary.openFor === member.name && calls.find(({ ja }) => ja === glossary.open);
  return [h("div", { class: "member-calls" },
    h("div", { class: "member-name" }, h("b", { lang: "ja" }, member.name), h("small", {}, [member.zh, member.short, member.latin].join(" · "))),
    h("div", { class: "calls" }, ...calls.map(call), add)), open ? entryForm(open) : null].filter(Boolean);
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

/* From the card of a member. */
const openCallsOf = (name) => openGlossary("names", { find: name });
