/* A letter to a member: written in Chinese, put into Japanese, and taken along
   to the official site or app, which is where it is sent.  Uses the helpers of
   app.js. */

const LETTER_STORAGE = "sakamichimsg-letter";

async function writeLetter(member) {
  const place = `${LETTER_STORAGE}-${member.service_id}-${member.group_id}`;
  const draft = { zh: "", ja: "", back: "", ...JSON.parse(localStorage.getItem(place) || "{}") };
  const keep = () => {
    Object.assign(draft, { zh: words.value, ja: letter.value });
    if (draft.zh || draft.ja) localStorage.setItem(place, JSON.stringify(draft));
    else localStorage.removeItem(place);
    $("dialogOk").disabled = !letter.value.trim();
    count.textContent = letter.value.trim() ? `${[...letter.value.trim()].length} 字` : "";
  };
  const words = h("textarea", { rows: 4, maxLength: 2000, placeholder: "用中文写下想说的话", "aria-label": "中文", oninput: () => keep() });
  const letter = h("textarea", { rows: 4, lang: "ja", placeholder: "日语会写在这里，可以再改", "aria-label": "日语", oninput: () => { draft.back = ""; keep(); showMeaning(); } });
  const meaning = h("p", { class: "letter-meaning" });
  const count = h("small");
  const translate = h("button", { type: "button", class: "btn secondary", onclick: () => void run() }, icon("translate"), "翻译成日语");
  const showMeaning = () => {
    meaning.hidden = !draft.back;
    meaning.replaceChildren(h("b", {}, "译回中文"), draft.back);
  };
  async function run() {
    translate.disabled = true;
    translate.lastChild.textContent = "正在翻译…";
    try {
      const done = await post("/api/letter/translate", { text: words.value, name: member.name });
      letter.value = done.letter_ja;
      draft.back = done.meaning_zh;
      keep();
      showMeaning();
    } catch (error) {
      toast(error.message, "error");
    }
    translate.disabled = false;
    translate.lastChild.textContent = "翻译成日语";
  }
  Object.assign(words, { value: draft.zh });
  Object.assign(letter, { value: draft.ja });
  async function take(words) {
    try {
      await navigator.clipboard.writeText(letter.value.trim());
      if (words) toast(words);
      return true;
    } catch {
      toast("没有复制成功，请选中文字后按 Ctrl+C", "error");
      return false;
    }
  }
  const asked = askDialog({
    title: `写给${member.name}`, ok: "复制并去官网写信", cancel: "关闭",
    body: [words, h("div", { class: "letter-turn" }, translate, count), letter, meaning,
      h("p", { class: "hint" }, "草稿自动留在这台电脑上。官网的写信页会直接打开，选好信纸以后按 Ctrl+V 粘贴。想用手机寄的话，",
        h("button", { type: "button", class: "link", onclick: () => void (letter.value.trim() && take("日语已复制")) }, "只复制日语"))]
  });
  keep();
  showMeaning();
  const copy = await asked;
  $("dialogOk").disabled = false;
  if (copy && await take()) void openMessageSite(member.service_id, "letter", member);
}
