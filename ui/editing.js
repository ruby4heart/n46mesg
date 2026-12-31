/* Writing in an open article: every line of the original has its translation below it, and
   that can be changed or written by hand.  It is kept without a button, and is then used
   wherever the article is shown or sent.  Uses the helpers of app.js and site.js. */

const WRITING_PAUSE = 900;
const writing = { shelf: null, article: null, timer: 0, changed: false, sending: null, note: null };

function writeArticle(shelf, row = "") {
  if (!shelf.article?.body) return;
  Object.assign(writing, { shelf, article: shelf.article, changed: false });
  const reader = shelfReader(shelf);
  const box = reader.querySelector(".scroll");
  const top = box.getBoundingClientRect().top;
  const seen = row ? null : [...box.querySelectorAll("[data-row]")].find((item) => item.getBoundingClientRect().bottom > top + 8);
  const wanted = row || (box.scrollTop > 120 && seen?.dataset.row) || "";
  drawWriting(shelf);
  const field = wanted && reader.querySelector(`[data-row="${wanted}"] .write-field`);
  if (!field) { reader.querySelector(".scroll").scrollTop = 0; return; }
  field.closest("[data-row]").scrollIntoView({ block: row ? "center" : "start" });
  if (row) focusEnd(field);
}

function focusEnd(field) {
  field.focus({ preventScroll: true });
  const end = document.createRange();
  end.selectNodeContents(field);
  end.collapse(false);
  window.getSelection().removeAllRanges();
  window.getSelection().addRange(end);
}

function writeField(text, label, attributes = {}) {
  const field = h("p", {
    class: "write-field", contentEditable: "plaintext-only", role: "textbox", "aria-label": label, spellcheck: false, lang: "zh-CN",
    "data-hint": "写译文", ...attributes
  }, text);
  if (field.contentEditable !== "plaintext-only") field.contentEditable = "true"; /* an older browser on a phone */
  return field;
}

const fieldText = (field) => field.innerText.replace(/\u00a0/g, " ").replace(/\r/g, "").trim();

function drawWriting(shelf) {
  const { article } = shelf;
  const photos = articlePhotos(article);
  const reader = shelfReader(shelf);
  const title = h("div", { class: "write-title", "data-row": "title" }, h("p", { lang: "ja" }, article.title || "无题"),
    writeField(article.title_zh, "标题的译文", { "data-hint": "写标题的译文" }));
  const body = h("div", { class: "blog-body writing" }, article.rows.map((row, index) => {
    const photo = row.photo && photos.findIndex((item) => item.number === row.photo);
    const node = row.photo ? (photo < 0 ? null : blogPhoto(photos, photo))
      : h("div", { class: "blog-pair", "data-row": index }, h("p", { lang: "ja" }, row.ja), writeField(row.zh, `“${row.ja.slice(0, 20)}”的译文`));
    node?.style.setProperty("--gap", index ? row.gap : 0);
    return node;
  }).filter(Boolean));
  writing.note = h("span", { class: "write-note", role: "status" }, "点中文就能改，会自动保存");
  reader.replaceChildren(
    h("div", { class: "reader-head", "data-drag": true },
      h("button", { type: "button", class: "btn", onclick: () => void finishWriting() }, icon("check"), "完成"), writing.note),
    h("div", { class: "scroll" }, article.kind === "blog" ? blogArticle(article, title, body) : newsArticle(article, title, body)));
  const box = reader.querySelector(".scroll");
  box.querySelector(".article-steps")?.remove();
  box.addEventListener("input", (event) => {
    if (!event.target.matches(".write-field")) return;
    if (!fieldText(event.target)) event.target.replaceChildren(); /* so that the hint is there again */
    writing.changed = true;
    window.clearTimeout(writing.timer);
    writing.timer = window.setTimeout(() => void keepWriting(), WRITING_PAUSE);
  });
  box.addEventListener("focusout", () => void keepWriting());
  box.addEventListener("keydown", (event) => {
    if (!event.target.matches(".write-field") || event.isComposing) return;
    if (event.key === "Escape") { event.stopPropagation(); void finishWriting(); return; }
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    const fields = [...box.querySelectorAll(".write-field")];
    const next = fields[fields.indexOf(event.target) + 1];
    if (!next) return;
    focusEnd(next);
    next.closest("[data-row]").scrollIntoView({ block: "nearest" });
  });
}

/* Sends what has been written since the last time; one after the other. */
async function keepWriting() {
  window.clearTimeout(writing.timer);
  if (writing.sending) await writing.sending;
  if (!writing.changed || !writing.shelf) return true;
  writing.changed = false;
  const { shelf, article, note } = writing;
  const fields = [...shelfReader(shelf).querySelectorAll(".write-field")].map(fieldText);
  const [title, ...lines] = fields;
  note.textContent = "正在保存…";
  writing.sending = post("/api/site/change", { id: article.entry_id, words: { title, lines, of: article.version } });
  try {
    const changed = await writing.sending;
    if (shelf.article?.entry_id === article.entry_id) shelf.article = changed;
    keepCard(changed);
    note.textContent = "已保存";
    return true;
  } catch (error) {
    writing.changed = true;
    note.replaceChildren(h("b", {}, `没有保存：${error.message}`), h("button", { type: "button", class: "link", onclick: () => void keepWriting() }, "再试一次"));
    return false;
  } finally {
    writing.sending = null;
  }
}

/* Gives back whether everything is kept.  The article stays open for writing if not, unless the user gives up on it. */
async function finishWriting() {
  const { shelf } = writing;
  if (!shelf) return;
  if (!await keepWriting() && !await askDialog({
    title: "有几句还没有保存", body: "可能是程序正忙或者原文刚更新过。现在离开的话，刚才改的会丢掉。", ok: "不要了", cancel: "继续编辑"
  })) return;
  if (writing.shelf !== shelf) return;
  const box = shelfReader(shelf).querySelector(".scroll");
  const top = box?.getBoundingClientRect().top || 0;
  const line = box && [...box.querySelectorAll(".blog-pair")].find((item) => item.getBoundingClientRect().bottom > top + 8);
  const place = box?.scrollTop > 120 ? line?.dataset.row : "";
  Object.assign(writing, { shelf: null, article: null, changed: false, note: null });
  if (!shelf.article) return;
  shelf.language = shelf.article.translation ? (shelf.language === "original" ? "translation" : shelf.language) : "original";
  drawArticle(shelf);
  const after = place && shelfReader(shelf).querySelector(`[data-row="${place}"]`);
  if (after) after.scrollIntoView({ block: "start" });
  else shelfReader(shelf).querySelector(".scroll").scrollTop = 0;
}

async function unwriteArticle(article) {
  if (!article.had_translation && !await appConfirm("自己写的译文会删掉。")) return;
  try {
    const shelf = site[article.kind];
    const changed = await changeArticle(article, { words: "auto" });
    if (shelf.article === changed && !changed.translation) { shelf.language = "original"; drawArticle(shelf); }
    toast(article.had_translation ? "换回了自动译文" : "已删掉");
  } catch (error) {
    toast(error.message, "error");
  }
}
