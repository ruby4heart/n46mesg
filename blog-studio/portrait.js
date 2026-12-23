/* The official photo (公式照) beside a post: the one from the time of the post
   is taken by itself, and another one can be chosen.  Uses state, els and the
   drawing helpers of app.js. */

const portraits = {
  of: new Map(), // entry id → { found, choice, own, loading }
  row: document.querySelector("#portraitRow"),
  note: document.querySelector("#portraitNote"),
  choices: document.querySelector("#portraitChoices"),
  file: document.querySelector("#portraitFile")
};

const portraitUrl = (found, id) => `/api/blog/portrait?${new URLSearchParams({ service: found.service, id })}`;
const portraitDay = (day) => day.replaceAll("-", ".");

function groupOf(entry) {
  return /hinatazaka46\.com/.test(entry.link || "") ? "hinatazaka" : "nogizaka";
}

function hinatazakaProfile(member) {
  const key = normalizeMemberName(member);
  const known = Object.entries(state.hinatazaka.names).find(([name]) => normalizeMemberName(name) === key);
  return { name: member, key, roman: known?.[1] || "Hinatazaka46", colors: state.hinatazaka.colors };
}

/* Asks once for a post; the web archive only if nothing at hand is from that time. */
function findPortrait(entry) {
  const known = portraits.of.get(entry.id);
  if (known) return known.loading;
  const record = { found: null, choice: "auto", own: "", searching: true };
  portraits.of.set(entry.id, record);
  const ask = async (search) => {
    const query = new URLSearchParams({
      member: entry.member || "", published: entry.published || "", link: entry.link || "", ...(search ? { search: "1" } : {})
    });
    record.found = (await request(`/api/blog/portraits?${query}`)).found;
    showPortrait(entry);
  };
  record.loading = (async () => {
    try {
      await ask(false);
      if (record.found && !record.found.exact) await ask(true);
    } catch {
      portraits.of.delete(entry.id); // the next look at this post asks again
    }
    record.searching = false;
    showPortrait(entry);
  })();
  return record.loading;
}

function portraitSource(entry) {
  const record = portraits.of.get(entry?.id);
  if (!record || record.choice === "none") return "";
  if (record.choice === "own") return record.own;
  if (!record.found) return "";
  return portraitUrl(record.found, record.choice === "auto" ? record.found.chosen : record.choice);
}

function portraitNote(record) {
  if (record.choice === "none") return "用名字代替照片";
  if (record.choice === "own") return "自己选的照片";
  const since = (id) => portraitDay(record.found.photos.find((photo) => photo.id === id)?.since || "");
  if (record.found && record.choice !== "auto") return `${since(record.choice)} 换上的`;
  if (record.found?.exact) return `发这篇时用的，${since(record.found.chosen)} 换上`;
  if (record.searching) return "正在找当时的…";
  if (record.found) return `没找到当时的，先用时间最近的一张（${since(record.found.chosen)} 换上）`;
  return "官网上没有，可以自己选一张";
}

/* Only the photo is changed: somebody may just be writing in the text beside it. */
function showPortrait(entry = selectedEntry()) {
  if (entry?.id !== state.selectedId) return;
  const official = Boolean(entry) && els.theme.value === "official";
  portraits.row.hidden = !official;
  if (!official) return;
  void findPortrait(entry);
  const record = portraits.of.get(entry.id);
  if (!record) return;
  portraits.note.textContent = portraitNote(record);
  const choose = (choice) => () => {
    record.choice = choice;
    showPortrait(entry);
  };
  const chosen = record.choice === "auto" ? record.found?.chosen : record.choice;
  const photos = (record.found?.photos || []).map((photo) => {
    const button = document.createElement("button");
    const picture = new Image();
    button.type = "button";
    button.className = "portrait-choice";
    button.setAttribute("aria-pressed", String(photo.id === chosen));
    button.dataset.hint = `${portraitDay(photo.since)} 换上`;
    picture.src = portraitUrl(record.found, photo.id);
    picture.alt = "";
    picture.addEventListener("error", () => button.remove());
    button.append(picture, portraitDay(photo.since).slice(2, 7));
    button.addEventListener("click", choose(photo.id === record.found.chosen ? "auto" : photo.id));
    return button;
  });
  const word = (label, choice, run) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "portrait-choice word";
    button.textContent = label;
    button.setAttribute("aria-pressed", String(record.choice === choice));
    button.addEventListener("click", run);
    return button;
  };
  portraits.choices.replaceChildren(
    ...photos, word("自己选", "own", () => portraits.file.click()), word("不放", "none", choose("none")));

  const card = els.previewCard.querySelector(".blog-profile");
  if (!card) return;
  const source = portraitSource(entry);
  card.classList.toggle("empty", !source);
  const picture = card.querySelector("img");
  if (source && picture.getAttribute("src") !== source) picture.src = source;
  card.querySelector("i").textContent = memberInitials(viewModel(entry).member);
  card.querySelector("b").textContent = record.found?.name || viewModel(entry).member;
  card.querySelector("small").textContent = record.found?.kana || viewModel(entry).roman;
}

portraits.file.addEventListener("change", async () => {
  const [file] = portraits.file.files;
  const entry = selectedEntry();
  portraits.file.value = "";
  if (!file || !entry) return;
  const address = await new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => resolve("");
    reader.readAsDataURL(file);
  });
  const usable = address && await loadCanvasImage({ url: address });
  if (!usable) {
    setStatus("这个文件打不开，请换一张 JPG 或 PNG 图片", true);
    return;
  }
  const record = portraits.of.get(entry.id) || { found: null, searching: false };
  Object.assign(record, { choice: "own", own: address });
  portraits.of.set(entry.id, record);
  showPortrait(entry);
});

/* What the drawing needs: the picture, the name as the site writes it, and its reading. */
async function portraitForCanvas(post) {
  const entry = state.entries.find((item) => item.id === post.id);
  if (!entry) return { name: post.member, kana: "", element: null };
  if (!portraits.of.get(entry.id)?.found) setStatus("正在找当时的公式照…");
  await findPortrait(entry);
  const source = portraitSource(entry);
  const loaded = source ? await loadCanvasImage({ url: source }) : null;
  const found = portraits.of.get(entry.id)?.found;
  return { name: found?.name || post.member, kana: found?.kana || "", element: loaded?.element || null };
}

/* Fills the frame from the top, where the face is, as both sites do. */
function drawPortrait(ctx, element, x, y, width, height, round) {
  const scale = Math.max(width / element.naturalWidth, height / element.naturalHeight);
  const [cutWidth, cutHeight] = [width / scale, height / scale];
  ctx.save();
  ctx.globalAlpha = 1;
  roundRect(ctx, x, y, width, height, round);
  ctx.clip();
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(element, (element.naturalWidth - cutWidth) / 2, 0, cutWidth, cutHeight, x, y, width, height);
  ctx.restore();
}
