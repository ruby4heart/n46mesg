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
  if (wording.online) drawOnline();
}

async function refreshWords() {
  Object.assign(wording, await localApi("/api/wording"));
  drawWordCount();
}

/* ---------- the newest words, from a server ---------- */

const WORDS_LINE = "curl -fsSL https://raw.githubusercontent.com/ruby4heart/n46mesg/claude/standalone-desktop-app/hosting/install.sh | sudo bash -s words";
const HOME_OF_WORDS = "https://github.com/ruby4heart/n46mesg/tree/claude/standalone-desktop-app/wordserver";

function onlineWords() {
  const { on, address, version, updated, trouble, words, members } = wording.online;
  if (!address) return "从服务器取最新的译名、叫法和用语。还没有填服务器";
  if (!on) return "关着，用软件自带的词库";
  const when = new Date(updated); /* here, not in Japan */
  const have = version ? `第 ${version} 版 · ${when.getMonth() + 1}月${when.getDate()}日更新 · ${words} 个词、${members} 位成员` : "";
  if (trouble) return `没有连上：${trouble}${have ? `。先用着${have}` : ""}`;
  return have || "正在取最新的词库";
}

function drawOnline() {
  const { on, address, trouble } = wording.online;
  $("onlineState").textContent = onlineWords();
  $("onlineState").dataset.tone = trouble ? "warn" : "";
  $("onlineCheck").hidden = !on || !address;
}

/* `values` may switch it on or off, or name another server. */
async function askOnline(values = {}) {
  Object.assign(wording, await post("/api/wording/online", values));
  drawWordCount();
  const { on, address, trouble, version } = wording.online;
  if (trouble) toast(`没有连上：${trouble}`, "error");
  else if (!on || !address) toast(on ? "没有填服务器，用软件自带的词库" : "改用软件自带的词库了");
  else toast(wording.fresh ? `词库更新到第 ${version} 版了` : "已经是最新的了");
}

async function chooseOnline() {
  const { on, address, own } = wording.online;
  const typed = h("input", { maxLength: 200, value: own ? address : "", placeholder: address && !own ? address : "123.45.67.89 或 https://words.example.com", "aria-label": "词库服务器的地址", autocomplete: "off", spellcheck: false });
  const wanted = h("input", { type: "checkbox", role: "switch", checked: on });
  const keep = await askDialog({
    title: "联网词库", ok: "保存",
    body: h("div", { class: "online-words" },
      h("label", { class: "setting" }, h("span", { class: "setting-name" }, "自动用最新的词库", h("small", {}, "每小时检查一次，有新的马上换上。连不上时接着用上次的")), h("span", { class: "switch" }, wanted, h("i"))),
      h("label", { class: "online-address" }, "服务器地址", typed),
      h("p", { class: "hint" }, "你自己改过的词和叫法不受影响，也不会发出去。"),
      h("details", {}, h("summary", {}, "自己办一个，给大家用"),
        h("p", {}, "在 VPS 上用 SSH 运行这一句，最后会显示地址和密码。用网页改词，大家的软件自动跟上。"),
        h("div", { class: "code-line" }, h("code", { class: "selectable" }, WORDS_LINE), h("button", { type: "button", class: "btn secondary", onclick: () => void copyText(WORDS_LINE) }, "复制")),
        h("button", { type: "button", class: "link", onclick: () => window.open(HOME_OF_WORDS) }, "看完整说明")))
  });
  if (keep) await busy($("onlineSet"), () => askOnline({ on: wanted.checked, address: typed.value }));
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
