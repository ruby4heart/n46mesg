/* The letters the user has sent, between the messages of the member at the time they were
   sent.  On the right, so that they are never taken for something the member wrote.
   Uses the helpers of app.js. */

const MAIL_STORAGE = "sakamichimsg-sent-letters";
const mail = { shown: localStorage.getItem(MAIL_STORAGE) !== "hidden" };

const mailQuery = ({ service_id, group_id }, values = {}) => `/api/library/letter${values.id ? "" : "s"}?${new URLSearchParams({ service: service_id, group: group_id, ...values })}`;

/* What is kept at once, and then what the site has got since. */
async function readMail(chat) {
  for (const values of [{}, { fresh: 1 }]) {
    try {
      const { letters } = await localApi(mailQuery(chat.member, values));
      if (chat !== app.chat) return;
      const before = chat.mail?.length || 0;
      chat.mail = letters;
      if (mail.shown && letters.length !== before) redrawMail();
    } catch { return; /* the messages do not depend on it */ }
  }
}

function redrawMail() {
  const box = $("timeline");
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  const first = atEnd ? null : [...box.querySelectorAll("[data-message]")].find((node) => node.getBoundingClientRect().bottom > box.getBoundingClientRect().top);
  const top = first?.getBoundingClientRect().top;
  drawTimeline();
  if (atEnd) box.scrollTop = box.scrollHeight;
  else if (first) box.scrollTop += letterOf(first.dataset.message).getBoundingClientRect().top - top;
}

/* Those of the time that is on the page, and with the words somebody looks for. */
function mailOnPage(chat) {
  if (!mail.shown || !chat.mail) return [];
  const { messages, query } = chat;
  const needle = query.toLowerCase();
  const from = chat.hasOlder ? messages[0].published_at : "";
  const until = chat.hasNewer ? messages.at(-1).published_at : "9999";
  return chat.mail.filter(({ sent_at, text }) => sent_at >= from && sent_at <= until && (!needle || text.toLowerCase().includes(needle)));
}

/* Both kinds by time, as nodes. */
function withMail(chat, draw) {
  const waiting = mailOnPage(chat);
  const nodes = [];
  for (const message of chat.messages) {
    while (waiting.length && waiting[0].sent_at < message.published_at) nodes.push(mailNode(waiting.shift(), chat));
    nodes.push(draw(message));
  }
  return [...nodes, ...waiting.map((letter) => mailNode(letter, chat))];
}

function mailNode(letter, { member }) {
  const url = letter.picture && mailQuery(member, { id: letter.id });
  return h("article", { class: "mail", "data-mail": letter.id },
    h("div", { class: "mail-head" }, h("span", {}, "寄出的信"), h("time", {}, messageTime(letter.sent_at))),
    h("div", { class: `mail-sheet selectable ${url ? "" : "plain"}` },
      url ? h("button", { type: "button", "aria-label": "放大看", onclick: () => lookAtMail(letter, member) }, h("img", { src: url, alt: "", loading: "lazy" })) : null,
      letter.text ? h("p", { lang: "ja" }, letter.text) : null));
}

function lookAtMail(letter, member) {
  if (app.picking) return;
  const items = app.chat.mail.filter(({ picture }) => picture).map((item) => ({
    article: `mail-${item.id}`, type: "photo", cached: true, author: `写给 ${member.name}`, published_at: item.sent_at, text: item.text,
    translation_zh: "", file_url: mailQuery(member, { id: item.id }), sent: item
  }));
  openViewer(items, items.findIndex(({ sent }) => sent.id === letter.id));
}

function mailMenu(id) {
  const letter = app.chat.mail.find((item) => item.id === Number(id));
  return [
    letter.picture && { label: "放大看", run: () => lookAtMail(letter, app.chat.member) },
    letter.text && { label: "复制文字", run: () => void copyText(letter.text) },
    letter.picture && { label: "保存图片", run: () => saveMail(letter) },
    "-", ...mailChoice()
  ];
}

function saveMail(letter) {
  const { member } = app.chat;
  saveFile(mailQuery(member, { id: letter.id }), `写给${member.name.replace(/\s/g, "")}-${tokyo(letter.sent_at).day}.jpg`);
}

function mailChoice() {
  const { mail: letters } = app.chat;
  return letters?.length ? [{ label: `显示寄出的信（${letters.length} 封）`, checked: mail.shown, run: () => showMail(!mail.shown) }] : [];
}

function showMail(shown) {
  mail.shown = shown;
  localStorage.setItem(MAIL_STORAGE, shown ? "shown" : "hidden");
  redrawMail();
}
