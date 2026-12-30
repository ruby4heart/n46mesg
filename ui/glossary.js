/* The dictionary for translations in a window of its own: nicknames, songs,
   programmes and what fans say.  Uses the helpers of app.js and wording.js. */

const GLOSSARY_STEP = 120; /* rows at a time, there are more than a thousand */
const glossary = { kind: "", open: null, shown: GLOSSARY_STEP };

const isMine = (entry) => entry.own;
const glossaryKinds = () => [["", "全部"], ...Object.entries(wording.kinds), ["own", "我改过的"]];
const ofKind = (kind) => wording.entries.filter((entry) => !kind || (kind === "own" ? isMine(entry) : entry.kind === kind));

function foundEntries() {
  const needle = plainWord($("glossaryFind").value);
  const entries = ofKind(glossary.kind);
  return needle ? entries.filter(({ ja, zh, who, note }) => [ja, zh, note, ...who].some((text) => plainWord(text).includes(needle))) : entries;
}

async function openGlossary(kind = "") {
  await refreshWords();
  Object.assign(glossary, { kind, open: null, shown: GLOSSARY_STEP });
  $("glossaryFind").value = "";
  drawGlossary();
  $("glossary").showModal();
  $("glossaryList").scrollTop = 0;
  $("glossaryFind").focus();
}

/* The list again, where it was. */
function drawGlossary() {
  const entries = foundEntries();
  const list = $("glossaryList");
  const top = list.scrollTop;
  $("glossaryKind").replaceChildren(...glossaryKinds().filter(([kind]) => kind !== "own" || kind === glossary.kind || wording.entries.some(isMine)).map(([kind, name]) =>
    h("button", { type: "button", "data-kind": kind, "aria-pressed": String(kind === glossary.kind) }, name)));
  const rows = entries.slice(0, glossary.shown).map((entry) => glossary.open === entry.ja ? entryForm(entry) : entryRow(entry));
  if (glossary.open === "") rows.unshift(entryForm(null));
  list.replaceChildren(...rows, rows.length ? "" : h("p", { class: "glossary-none" }, $("glossaryFind").value.trim() ? "没有找到，可以点“添加”写一条。" : "这里还没有内容。"));
  list.scrollTop = top;
  $("glossaryCount").textContent = `${entries.length.toLocaleString()} 条`;
  $("glossaryBack").hidden = !wording.hidden;
  $("glossaryBack").textContent = `恢复删掉的 ${wording.hidden} 条内置词条`;
}

function entryNote({ kind, who, note, own, changed }) {
  const mine = changed ? "我改过" : own ? "我加的" : "";
  return [who.join("、") || note || (glossary.kind === kind ? "" : wording.kinds[kind]), mine].filter(Boolean).join(" · ");
}

function entryRow(entry) {
  const { ja, zh } = entry;
  const edit = () => { glossary.open = ja; drawGlossary(); };
  return h("div", { class: "entry", ondblclick: edit },
    h("b", { lang: "ja" }, ja),
    zh ? h("span", { class: "entry-zh" }, zh) : h("span", { class: "entry-zh same" }, "保留原文"),
    h("small", { lang: "ja" }, entryNote(entry)),
    h("span", { class: "entry-tools" },
      h("button", { type: "button", class: "icon-button", title: "修改", "aria-label": `修改“${ja}”`, onclick: edit }, icon("pen")),
      h("button", { type: "button", class: "icon-button", title: "删除", "aria-label": `删除“${ja}”`, onclick: () => void removeEntry(entry) }, icon("bin"))));
}

/* The fields of one entry, in the place of its row or on top for a new one. */
function entryForm(entry) {
  const typed = $("glossaryFind").value.trim();
  const field = (label, input) => h("label", {}, h("small", {}, label), input);
  const ja = h("input", { maxLength: 60, lang: "ja", autocomplete: "off", value: entry ? entry.ja : typed });
  const zh = h("input", { maxLength: 60, lang: "zh-CN", autocomplete: "off", placeholder: "空着就保留原文", value: entry ? entry.zh : "" });
  const kind = h("select", {}, ...Object.entries(wording.kinds).map(([value, name]) => h("option", { value }, name)));
  kind.value = entry ? entry.kind : wording.kinds[glossary.kind] ? glossary.kind : "nickname";
  const who = h("input", { maxLength: 60, lang: "ja", autocomplete: "off", placeholder: "名字，几位用顿号隔开", value: entry ? entry.who.join("、") : "" });
  const whose = field("是谁的爱称", who);
  const fit = () => { whose.hidden = kind.value !== "nickname"; };
  kind.addEventListener("change", fit);
  fit();
  const close = () => { glossary.open = null; drawGlossary(); };
  const save = h("button", { type: "submit", class: "btn" }, "保存");
  const form = h("form", { class: "entry-form", onsubmit: (event) => {
    event.preventDefault();
    void busy(save, async () => {
      await changeWords({ ja: ja.value, zh: zh.value, kind: kind.value, who: kind.value === "nickname" ? who.value : "", old: entry?.ja || "" });
      if (!entry && glossary.kind !== kind.value && glossary.kind) glossary.kind = kind.value;
      if (!entry) $("glossaryFind").value = "";
      await learnNicknames();
      close();
      toast(`记住了：${ja.value.trim()}${zh.value.trim() ? ` → ${zh.value.trim()}` : "，保留原文"}`);
    });
  }, onkeydown: (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault(); /* only the fields, not the whole window */
    event.stopPropagation();
    close();
  } },
  field("日文", ja), field("译成", zh), field("分类", kind), whose,
  h("div", { class: "actions" },
    entry?.changed ? h("button", { type: "button", class: "link", onclick: () => void changeWords({ ja: entry.ja, restore: true }).then(close).catch((error) => toast(error.message, "error")) }, "改回内置的") : null,
    h("button", { type: "button", class: "btn secondary", onclick: close }, "取消"), save));
  requestAnimationFrame(() => (entry || typed ? zh : ja).focus());
  return form;
}

async function removeEntry(entry) {
  const { ja, zh, kind, who, own } = entry;
  const again = own ? { ja, zh, kind, who: who.join("、") } : { ja, restore: true };
  const change = async (values) => { await changeWords(values); await learnNicknames(); drawGlossary(); };
  try {
    await change({ ja, remove: true });
    toast(`删掉了“${ja}”`, "", { label: "撤销", run: () => void change(again).catch((error) => toast(error.message, "error")) });
  } catch (error) {
    toast(error.message, "error");
  }
}

function connectGlossary() {
  const again = () => { Object.assign(glossary, { open: null, shown: GLOSSARY_STEP }); drawGlossary(); $("glossaryList").scrollTop = 0; };
  $("glossaryFind").addEventListener("input", again);
  $("glossaryKind").addEventListener("click", (event) => {
    const { kind } = event.target.dataset;
    if (kind === undefined) return;
    glossary.kind = kind;
    again();
  });
  $("glossaryAdd").addEventListener("click", () => { glossary.open = ""; drawGlossary(); $("glossaryList").scrollTop = 0; });
  $("glossaryList").addEventListener("scroll", () => {
    const { scrollTop, clientHeight, scrollHeight } = $("glossaryList");
    if (glossary.open !== null || scrollTop + clientHeight < scrollHeight - 600 || glossary.shown >= foundEntries().length) return;
    glossary.shown += GLOSSARY_STEP;
    drawGlossary();
  }, { passive: true });
  $("glossaryBack").addEventListener("click", () => void changeWords({ restore_all: true }).then(learnNicknames).then(drawGlossary).catch((error) => toast(error.message, "error")));
  $("glossaryClose").addEventListener("click", () => $("glossary").close());
}
