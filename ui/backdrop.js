/* A picture of the user's own choice behind the messages, for one member or for all.
   It is seen in the chat itself while it is being chosen.  Without one a chat looks as
   on the Message site.  Uses the helpers of app.js and pictures.js. */

const BACKDROP_EDGE = 1920;
const BACKDROP_USUAL = { veil: 25, bubbles: 88, place: 35 };
/* How light the page itself is, which lies over the picture like a veil. */
const PAPER = { light: 100, dark: 10 };

const backdrop = { member: null, look: null, file: null, asked: 0 };

const lookOf = (member) => app.members.find((item) => sameMember(item, member))?.backdrop || null;
const backdropUrl = (look) => look.url || `/api/library/backdrop?id=${look.picture}`;

function dressChat(look = backdrop.member ? backdrop.look : app.chat && lookOf(app.chat.member)) {
  const reading = $("reading");
  reading.classList.toggle("pictured", Boolean(look));
  if (!look) { reading.removeAttribute("style"); reading.classList.remove("on-light"); return; }
  const paper = PAPER[document.documentElement.dataset.look];
  const lightness = look.light + (paper - look.light) * look.veil / 100;
  reading.classList.toggle("on-light", lightness > 57);
  for (const [name, value] of Object.entries({
    "--backdrop": `url("${backdropUrl(look)}")`, "--veil": `${look.veil}%`, "--bubbles": `${look.bubbles}%`, "--place": `${look.place}%`
  })) reading.style.setProperty(name, value);
}

/* 0 is black and 100 is white, on the whole. */
function lightnessOf(image) {
  const canvas = drawnOn(24, 24, (context) => context.drawImage(image, 0, 0, 24, 24));
  const { data } = canvas.getContext("2d").getImageData(0, 0, 24, 24);
  let sum = 0;
  for (let at = 0; at < data.length; at += 4) sum += .2126 * data[at] + .7152 * data[at + 1] + .0722 * data[at + 2];
  return Math.round(sum / (data.length / 4) / 2.55);
}

async function openBackdrop(member, message = null) {
  if (app.viewer) closeViewer();
  if (app.page !== "messages" || !sameMember(app.chat?.member, member)) await openChat(member);
  const look = lookOf(member);
  Object.assign(backdrop, { member, look: look && { ...look }, file: null });
  $("backdropAll").checked = Boolean(look?.everybody);
  $("backdropName").textContent = member.name;
  $("backdrop").hidden = false;
  $("backdrop").focus();
  void offerPictures(member);
  if (message) await useBackdrop(() => loadImage(message.file_url));
}

function closeBackdrop() {
  if (!backdrop.member) return;
  forgetFile();
  Object.assign(backdrop, { member: null, look: null, asked: backdrop.asked + 1 });
  $("backdrop").hidden = true;
  $("backdrop").classList.remove("busy");
  dressChat();
}

function forgetFile() {
  if (backdrop.file) URL.revokeObjectURL(backdrop.file.url);
  backdrop.file = null;
}

function drawBackdrop() {
  const { look } = backdrop;
  dressChat();
  $("backdropNone").setAttribute("aria-pressed", String(!look));
  for (const tile of $("backdropPictures").querySelectorAll("[data-from]")) tile.setAttribute("aria-pressed", String(Boolean(look) && tile.dataset.from === look.from));
  $("backdropSliders").disabled = !look;
  for (const name of Object.keys(BACKDROP_USUAL)) {
    const input = $("backdropSliders").elements[name];
    /* The user makes the bubbles more transparent, not less solid. */
    input.value = name === "bubbles" ? 100 - (look || BACKDROP_USUAL).bubbles : (look || BACKDROP_USUAL)[name];
  }
}

/* Smaller, and in a form that can be kept. */
async function useBackdrop(take, from = "") {
  const asked = ++backdrop.asked;
  $("backdrop").classList.add("busy");
  try {
    const image = await take();
    const scale = Math.min(1, BACKDROP_EDGE / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = drawnOn(image.naturalWidth * scale, image.naturalHeight * scale, (context, { width, height }) => context.drawImage(image, 0, 0, width, height));
    const data = jpegOf(canvas);
    const url = URL.createObjectURL(await (await fetch(data)).blob());
    if (asked !== backdrop.asked) { URL.revokeObjectURL(url); return; }
    forgetFile();
    backdrop.file = { url, data };
    const { veil, bubbles, place } = backdrop.look || BACKDROP_USUAL;
    backdrop.look = { veil, bubbles, place, light: lightnessOf(image), url, from };
    drawBackdrop();
  } catch (error) {
    if (asked === backdrop.asked) toast(error.message?.startsWith("“") ? error.message : "这张照片现在取不到", "error");
  } finally {
    if (asked === backdrop.asked) $("backdrop").classList.remove("busy");
  }
}

async function offerPictures(member) {
  const list = $("backdropPictures");
  const own = h("button", { type: "button", class: "photo-own", onclick: async () => { const [file] = await chooseFiles(); if (file) void useBackdrop(() => readPicture(file)); } }, icon("photo"), "从电脑里选");
  const none = h("button", { type: "button", class: "photo-own", id: "backdropNone", onclick: () => { backdrop.asked += 1; forgetFile(); backdrop.look = null; $("backdrop").classList.remove("busy"); drawBackdrop(); } }, icon("close"), "不用背景");
  const tile = (url, small, note) => {
    const button = h("button", { type: "button", "data-from": url, title: note, "aria-label": note, "aria-pressed": "false", onclick: () => void useBackdrop(() => loadImage(url), url) }, h("img", { src: small, alt: "", loading: "lazy" }));
    button.firstChild.addEventListener("error", () => button.remove());
    return button;
  };
  list.replaceChildren(own, none);
  drawBackdrop();
  const [sent, portraits] = await Promise.allSettled([
    localApi(`/api/library/messages?${new URLSearchParams({ service: member.service_id, group: member.group_id, kind: "photo", limit: 40 })}`),
    localApi(`/api/blog/portraits?${new URLSearchParams({ member: member.name })}`)
  ]);
  if (!sameMember(member, backdrop.member) || none !== $("backdropNone")) return;
  const found = portraits.value?.found;
  list.append(
    ...(sent.value?.messages || []).reverse().filter(previewOf).map((message) => tile(message.file_url, previewOf(message), dayLabel(message.published_at))),
    ...(found?.photos || []).slice().reverse().map(({ id }) => `/api/blog/portrait?${new URLSearchParams({ service: found.service, id })}`).map((url) => tile(url, url, "公式照")));
  drawBackdrop();
}

async function keepBackdrop() {
  const { member, look, file } = backdrop;
  const everybody = $("backdropAll").checked;
  const button = $("backdropKeep");
  button.disabled = true;
  try {
    await post("/api/library/backdrop", {
      service_id: member.service_id, group_id: member.group_id, everybody, ...look, url: undefined, from: undefined,
      picture: look ? file?.data || look.picture : ""
    });
    const { members } = await localApi("/api/library");
    for (const item of app.members) item.backdrop = members.find((other) => sameMember(other, item))?.backdrop || null;
    if (!sameMember(member, backdrop.member)) return;
    closeBackdrop();
    toast(!look ? "聊天恢复成原来的样子" : everybody ? "所有成员的聊天都换上了这张背景" : `${member.name}的聊天换上了新背景`);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

function connectBackdrop() {
  const panel = $("backdrop");
  $("backdropClose").addEventListener("click", closeBackdrop);
  $("backdropCancel").addEventListener("click", closeBackdrop);
  $("backdropKeep").addEventListener("click", () => void keepBackdrop());
  $("backdropSliders").addEventListener("input", ({ target }) => {
    if (!backdrop.look) return;
    backdrop.look[target.name] = target.name === "bubbles" ? 100 - Number(target.value) : Number(target.value);
    dressChat();
  });
  panel.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    closeBackdrop();
  });
  new MutationObserver(() => dressChat()).observe(document.documentElement, { attributeFilter: ["data-look"] });
}
