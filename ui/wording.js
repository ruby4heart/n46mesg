/* What the translations say: correcting one by hand, and words that are always put
   the same way.  Uses the helpers of app.js. */

const wording = { kinds: {}, entries: [], members: [], hidden: 0 };

async function changeWords(values) {
  Object.assign(wording, await post("/api/wording", values));
  drawWordCount();
}

/* おすみん → 小澄, with a button. */
function wordFields(label, done) {
  const field = (placeholder, lang) => h("input", { maxLength: 60, placeholder, lang, "aria-label": placeholder, autocomplete: "off" });
  const ja = field("日文", "ja"), zh = field("译成", "zh-CN");
  const add = h("button", { type: "button", class: "btn secondary" }, label);
  const run = () => void busy(add, async () => {
    await changeWords({ ja: ja.value, zh: zh.value });
    toast(`记住了：${ja.value.trim()} → ${zh.value.trim()}`);
    ja.value = zh.value = "";
    done?.();
    ja.focus();
  });
  add.addEventListener("click", run);
  for (const input of [ja, zh]) {
    input.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault(); /* and does not close the dialog */
      if (input === ja && !zh.value.trim()) zh.focus();
      else run();
    });
  }
  return { ja, zh, row: h("div", { class: "word-add" }, ja, icon("next"), zh, add) };
}

/* How many of each kind, in the settings. */
function drawWordCount() {
  const count = (kind) => wording.entries.filter((entry) => entry.kind === kind).length;
  const kinds = Object.entries(wording.kinds);
  $("callCount").textContent = kinds.filter(([kind]) => OF_MEMBERS.includes(kind)).map(([kind, name]) => `${name} ${count(kind)}`).join(" · ");
  $("wordCount").textContent = kinds.filter(([kind]) => !OF_MEMBERS.includes(kind)).map(([kind, name]) => `${name} ${count(kind)}`).join(" · ");
}

async function refreshWords() {
  Object.assign(wording, await localApi("/api/wording"));
  drawWordCount();
}

async function correctTranslation(message) {
  const original = String(message.text || "");
  const written = h("textarea", { rows: 6, lang: "zh-CN", placeholder: "写下译文", "aria-label": "译文" });
  written.value = personalText(message.translation_zh || "").trim();
  const ready = app.watch?.settings?.translation?.api_key_configured;
  const again = h("button", { type: "button", class: "btn secondary" }, icon("translate"), "重新翻译");
  const word = wordFields("记住");
  const source = h("p", { class: "correct-source", lang: "ja" }, personalText(original).trim());
  source.addEventListener("pointerup", () => {
    const chosen = String(window.getSelection()).trim();
    if (chosen && chosen.length <= 30 && !chosen.includes("\n")) word.ja.value = chosen;
  });
  again.addEventListener("click", () => void busy(again, async () => {
    const done = await post("/api/library/translate", { service_id: message.service_id, group_id: message.group_id, message_id: message.id });
    message.translation_zh = done.translation_zh;
    written.value = personalText(done.translation_zh).trim();
    redrawLetters();
    enable();
  }));
  const enable = () => { $("dialogOk").disabled = !written.value.trim(); };
  written.addEventListener("input", enable);
  const asked = askDialog({
    title: message.translation_zh ? "改译文" : "写译文", ok: "保存",
    body: [source, written, ready ? h("div", { class: "letter-turn" }, again) : null,
      h("div", { class: "word-later" }, h("small", {}, "有个词以后都这样译（在原文里划选可以直接填上）"), word.row)].filter(Boolean)
  });
  enable();
  written.focus();
  const keep = await asked;
  $("dialogOk").disabled = false;
  if (!keep) return;
  try {
    /* The mark for the nickname stays one, so that a new nickname is used as well. */
    const marked = app.nickname && original.includes("%%%") ? written.value.replaceAll(app.nickname, "%%%") : written.value;
    message.translation_zh = (await post("/api/library/translation", {
      service_id: message.service_id, group_id: message.group_id, message_id: message.id, text: marked
    })).translation_zh;
    redrawLetters();
    toast("译文改好了");
  } catch (error) {
    toast(error.message, "error");
  }
}
