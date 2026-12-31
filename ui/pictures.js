/* Pictures of the user's own choice: from the computer, from the official photos or from
   what a member sent.  They are made small here and kept beside the reports. */

const PORTRAIT = { width: 640, height: 800 };
const LONGEST_EDGE = 1280;
const MOST_LETTERS = 900_000; /* of a picture on its way to the program */

const pictureUrl = (id) => `/api/meets/picture?id=${id}`;

function jpegOf(canvas) {
  let data = "";
  for (const quality of [.88, .78, .65, .5]) {
    data = canvas.toDataURL("image/jpeg", quality);
    if (data.length < MOST_LETTERS) break;
  }
  return data;
}

const keepPicture = async (canvas) => (await post("/api/meets/picture", { data: jpegOf(canvas) })).id;

function drawnOn(width, height, draw) {
  const canvas = h("canvas", { width: Math.round(width), height: Math.round(height) });
  const context = canvas.getContext("2d");
  context.imageSmoothingQuality = "high";
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  draw(context, canvas);
  return canvas;
}

function chooseFiles(multiple = false) {
  return new Promise((resolve) => {
    const input = h("input", { type: "file", accept: "image/*", multiple });
    input.addEventListener("change", () => resolve([...input.files]));
    input.addEventListener("cancel", () => resolve([]));
    input.click();
  });
}

const pictureFiles = (transfer) => [...(transfer?.files || [])].filter((file) => file.type.startsWith("image/"));

async function readPicture(file) {
  const url = URL.createObjectURL(file);
  try {
    return await loadImage(url);
  } catch {
    throw new Error(`“${file.name}”读不出来，请换成 JPG 或 PNG`);
  } finally {
    URL.revokeObjectURL(url);
  }
}

/* The whole picture, for a place between the lines. */
async function keepFile(file) {
  const image = await readPicture(file);
  const scale = Math.min(1, LONGEST_EDGE / Math.max(image.naturalWidth, image.naturalHeight));
  const [width, height] = [image.naturalWidth * scale, image.naturalHeight * scale];
  return keepPicture(drawnOn(width, height, (context, canvas) => context.drawImage(image, 0, 0, canvas.width, canvas.height)));
}

/* A frame in which a picture is moved and made larger. */
function cropper() {
  const view = h("canvas", { class: "crop", width: PORTRAIT.width, height: PORTRAIT.height, tabIndex: 0, "aria-label": "拖动调整位置，滚轮缩放" });
  const zoom = h("input", { type: "range", min: 1, max: 4, step: .01, value: 1, "aria-label": "缩放" });
  const state = { image: null, x: 0, y: 0, touched: false, view, zoom };
  const paint = (context) => {
    const { image } = state;
    const scale = Math.max(PORTRAIT.width / image.naturalWidth, PORTRAIT.height / image.naturalHeight) * zoom.value;
    const [width, height] = [image.naturalWidth * scale, image.naturalHeight * scale];
    state.x = Math.min(0, Math.max(PORTRAIT.width - width, state.x));
    state.y = Math.min(0, Math.max(PORTRAIT.height - height, state.y));
    context.fillStyle = "#fff";
    context.fillRect(0, 0, PORTRAIT.width, PORTRAIT.height);
    context.drawImage(image, state.x, state.y, width, height);
  };
  const draw = () => { if (state.image) paint(view.getContext("2d")); };
  const move = (x, y) => { state.x += x; state.y += y; state.touched = true; draw(); };
  let before = 1;
  const enlarge = () => {
    /* The middle stays where it is. */
    const change = zoom.value / before;
    before = Number(zoom.value);
    state.x = PORTRAIT.width / 2 - (PORTRAIT.width / 2 - state.x) * change;
    state.y = PORTRAIT.height / 2 - (PORTRAIT.height / 2 - state.y) * change;
    state.touched = true;
    draw();
  };
  zoom.addEventListener("input", enlarge);
  view.addEventListener("wheel", (event) => { event.preventDefault(); zoom.value = Number(zoom.value) * (event.deltaY < 0 ? 1.08 : 1 / 1.08); enlarge(); }, { passive: false });
  view.addEventListener("pointerdown", (event) => { view.setPointerCapture(event.pointerId); view.classList.add("held"); });
  view.addEventListener("pointermove", (event) => {
    if (!view.hasPointerCapture(event.pointerId)) return;
    const scale = PORTRAIT.width / view.clientWidth;
    move(event.movementX * scale, event.movementY * scale);
  });
  view.addEventListener("lostpointercapture", () => view.classList.remove("held"));
  view.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[event.key];
    if (!step) return;
    event.preventDefault();
    move(...step);
  });
  state.show = (image) => {
    zoom.value = before = 1;
    const scale = Math.max(PORTRAIT.width / image.naturalWidth, PORTRAIT.height / image.naturalHeight);
    /* Faces are rather in the upper part. */
    Object.assign(state, {
      image, touched: false, x: (PORTRAIT.width - image.naturalWidth * scale) / 2, y: (PORTRAIT.height - image.naturalHeight * scale) * .3
    });
    draw();
  };
  state.canvas = () => drawnOn(PORTRAIT.width, PORTRAIT.height, paint);
  return state;
}

/* Gives back the id of the picture, "" for the official photo of that day, or null if nothing is to change. */
async function choosePortrait({ member, day, photo, used }) {
  const crop = cropper();
  const choices = h("div", { class: "photo-choices" });
  const chosen = { id: photo };
  let asked = 0; /* a photo that takes long does not take the place of a later one */
  const show = async (url, id, tile, quiet = false) => {
    const turn = ++asked;
    try {
      const image = await loadImage(url);
      if (turn !== asked) return;
      chosen.id = id;
      crop.show(image);
      choices.querySelectorAll("button").forEach((button) => button.setAttribute("aria-pressed", String(button === tile)));
    } catch {
      if (!quiet && turn === asked) toast("这张照片现在取不到", "error");
    }
  };
  const own = async (file) => {
    if (!file) return;
    const turn = ++asked;
    try {
      const image = await readPicture(file);
      if (turn !== asked) return;
      crop.show(image);
      chosen.id = null;
      choices.querySelectorAll("button").forEach((button) => button.setAttribute("aria-pressed", "false"));
    } catch (error) {
      toast(error.message, "error");
    }
  };
  const tile = (url, id, note, small = url) => {
    const button = h("button", { type: "button", title: note, "aria-label": note, "aria-pressed": "false", onclick: () => void show(url, id, button) }, h("img", { src: small, alt: "", loading: "lazy" }));
    button.firstChild.addEventListener("error", () => button.remove());
    return button;
  };
  const row = (name, tiles) => (tiles.length ? [h("h3", {}, name), h("div", { class: "photo-row" }, tiles)] : []);
  const official = tile(faceUrl(member, day), "", "当时的公式照");
  const current = photo ? tile(pictureUrl(photo), photo, "现在用的") : official;
  const face = memberCalled(member)?.avatar_url;
  const file = h("button", { type: "button", class: "photo-own", onclick: async () => void own((await chooseFiles())[0]) }, icon("photo"), "从电脑里选");
  const first = h("div", { class: "photo-row" }, file, photo ? current : null, official, used.filter((id) => id !== photo).map((id) => tile(pictureUrl(id), id, "以前用过的")), face ? tile(face, null, "消息里的头像") : null);
  choices.append(first);
  /* Both may take a moment; the dialog does not wait for them. */
  const from = memberCalled(member);
  const portraits = localApi(`/api/blog/portraits?${new URLSearchParams({ member, published: `${day}T12:00:00+09:00` })}`).then(({ found }) =>
    row("各个时期的公式照", (found?.photos || []).filter(({ id }) => id !== found.chosen).reverse().map(({ id, since }) =>
      tile(`/api/blog/portrait?${new URLSearchParams({ service: found.service, id })}`, null, `${since.slice(0, 4)}年${plainDay(since)}起`))));
  const sent = from ? localApi(`/api/library/messages?${new URLSearchParams({ service: from.service_id, group: from.group_id, kind: "photo", limit: 40 })}`).then(({ messages }) =>
    row("发来的照片（付费内容，做成图片后请只留给自己看）", messages.reverse().filter(previewOf).map((message) => tile(message.file_url, null, dayLabel(message.published_at), previewOf(message))))) : [];
  Promise.allSettled([portraits, sent]).then((rows) => choices.append(...rows.flatMap(({ value }) => value || [])));

  const body = h("div", { class: "photo-dialog", ondrop: (event) => void own(pictureFiles(event.dataTransfer)[0]) },
    h("div", { class: "crop-side" }, crop.view, crop.zoom, h("small", {}, "拖动调整位置")), choices);
  const pasted = (event) => { const [picture] = pictureFiles(event.clipboardData); if (picture) { event.preventDefault(); void own(picture); } };
  document.addEventListener("paste", pasted);
  $("dialog").classList.add("wide");
  const answer = askDialog({ title: "换照片", body, ok: "用这张" });
  void show(photo ? pictureUrl(photo) : faceUrl(member, day), photo, current, true);
  const wanted = await answer;
  document.removeEventListener("paste", pasted);
  $("dialog").classList.remove("wide");
  if (!wanted || !crop.image) return null;
  if (!crop.touched && chosen.id !== null) return chosen.id === photo ? null : chosen.id;
  return keepPicture(crop.canvas());
}
