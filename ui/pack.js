/* Many pictures in one ZIP: the messages of a period, one picture for each day in the
   way the app of the site shows them, or all photos of the blogs.  The messages are drawn
   here, day by day; the photos of the blogs are fetched by the program itself.
   Uses the helpers of app.js, tools.js and site.js. */

const pack = {
  kind: "messages", service: "", who: "", span: "month", plan: null, asked: 0,
  status: null, run: null, following: false, form: false, savesItself: "", saving: "", stoppedByHand: "", trouble: "", timer: 0,
  qqTrouble: "", posting: false
};
const TALLEST = 6000; /* of one picture, before scaling: what every phone and messenger still opens */
const MOST_DOTS = 16e6;
const TRANSLATED_AT_ONCE = 8;
const GIVES_UP = 5; /* translations in a row that did not work */
const isHosted = () => document.documentElement.hasAttribute("data-hosted");

/* ---------- what to pack ---------- */

async function openPack({ kind = pack.kind, member = null, name = "", range = null } = {}) {
  Object.assign(pack, { kind, service: member?.service_id || app.world, plan: null });
  const own = member || (name && memberCalled(name, pack.service));
  pack.who = own ? `g:${own.group_id}` : name ? `n:${name}` : "g:0";
  if (range) Object.assign(pack, { span: "own" });
  drawPackPeople();
  drawPackMonths();
  if (range) [$("packFirst").value, $("packLast").value] = range;
  $("packText").value = app.textMode === "original" ? "both" : app.textMode;
  try { pack.status = await localApi("/api/pack"); } catch (error) { toast(error.message, "error"); return; }
  pack.form = !pack.status.job && !pack.run && (!pack.status.ready || (Boolean(pack.status.ready.saved) && !isPosting()));
  pack.qqTrouble = "";
  if (!$("pack").open) $("pack").showModal();
  $("pack").focus();
  drawPack();
  if (pack.status.job && !pack.run) void followPack();
  void followPost();
  if (pack.form) await planPack(true);
}

const packMembers = () => app.members.filter((member) => member.service_id === pack.service);

function drawPackPeople() {
  const own = packMembers();
  const others = pack.kind === "blogs" && pack.service === app.world
    ? (site.overview?.authors || []).map((author) => author.name).filter((name) => !own.some((member) => plainName(member.name) === plainName(name))) : [];
  const chosen = pack.who.slice(2);
  if (pack.who.startsWith("n:") && !others.includes(chosen)) others.unshift(chosen);
  if (pack.who.startsWith("n:") && pack.kind === "messages") pack.who = "g:0";
  const options = own.map((member) => h("option", { value: `g:${member.group_id}` }, member.name));
  $("packWho").replaceChildren(...[
    own.length > 1 || !others.length ? h("option", { value: "g:0" }, own.length ? `我的全部成员（${own.length} 位）` : "还没有成员") : null,
    others.length && options.length ? h("optgroup", { label: "我的成员" }, options) : options,
    others.length ? h("optgroup", { label: "其他成员" }, others.map((name) => h("option", { value: `n:${name}` }, name))) : null
  ].flat().filter(Boolean));
  $("packWho").value = pack.who;
  if ($("packWho").selectedIndex < 0) { $("packWho").selectedIndex = 0; pack.who = $("packWho").value; }
}

/* From this month back to the first one with something in it. */
function drawPackMonths() {
  const now = today().slice(0, 7);
  const known = pack.plan?.months || [];
  const oldest = known.at(-1) || now;
  /* Blogs are read from the site, however many are here already. */
  const start = [oldest, pack.kind === "blogs" ? `${Number(now.slice(0, 4)) - 5}-01` : now].sort()[0];
  const months = [];
  for (let [year, month] = now.split("-").map(Number); `${year}-${pad(month)}` >= start; [year, month] = month > 1 ? [year, month - 1] : [year - 1, 12]) {
    months.push(`${year}-${pad(month)}`);
  }
  const years = [...new Set(months.map((month) => month.slice(0, 4)))];
  const fill = (select, values, words) => {
    if (select.dataset.values === values.join()) return;
    const before = select.value;
    select.dataset.values = values.join();
    select.replaceChildren(...values.map((value) => h("option", { value }, words(value))));
    select.value = values.includes(before) ? before : values[0];
  };
  fill($("packMonth"), months, (month) => `${Number(month.slice(0, 4))}年${Number(month.slice(5))}月`);
  fill($("packYear"), years, (year) => `${year}年`);
}

function packRange() {
  const month = $("packMonth").value;
  const year = $("packYear").value;
  if (pack.span === "month") return [`${month}-01`, `${month}-31`];
  if (pack.span === "year") return [`${year}-01-01`, `${year}-12-31`];
  if (pack.span === "all") return ["", ""];
  if (pack.span === "own") return [$("packFirst").value, $("packLast").value].sort();
  const count = Math.min(3650, Math.max(1, Math.round(Number($("packDays").value)) || 1));
  return [new Date(Date.parse(`${today()}T00:00Z`) - (count - 1) * 864e5).toISOString().slice(0, 10), today()];
}

function packWish() {
  const [first, last] = packRange();
  const wish = { kind: pack.kind, service: pack.service, group: 0, first, last };
  if (pack.who.startsWith("n:")) wish.name = pack.who.slice(2);
  else wish.group = Number(pack.who.slice(2));
  return wish;
}

/* "first" is for a window just opened: if nothing has come this month yet, the last month with something. */
async function planPack(first = false) {
  const asked = ++pack.asked;
  Object.assign(pack, { plan: null, trouble: "" });
  drawPack();
  try {
    const plan = await localApi(`/api/pack/plan?${new URLSearchParams(packWish())}`);
    if (asked !== pack.asked) return;
    pack.plan = plan;
    drawPackMonths();
    if (first && pack.span === "month" && !(plan.messages || plan.articles) && plan.months.length && $("packMonth").value !== plan.months[0]) {
      $("packMonth").value = plan.months[0];
      $("packYear").value = plan.months[0].slice(0, 4);
      return planPack();
    }
    drawPack();
  } catch (error) {
    if (asked === pack.asked) $("packHint").textContent = error.message;
  }
}

/* ---------- the window ---------- */

function packPlanWords() {
  const { plan } = pack;
  if (!plan) return "正在统计…";
  if (pack.kind === "blogs") {
    const known = plan.articles ? `电脑上知道的有 ${number(plan.articles)} 篇、${number(plan.pictures)} 张照片。` : "";
    return `${known}会先到官网核对有没有漏的，再取原图。`;
  }
  const reads = plan.missing.length ? "会先到官网补齐还没收到的消息。" : "";
  if (!plan.messages) return reads || (plan.signed_in ? "这段时间没有消息。" : `这段时间在电脑上没有消息，登录${WORLDS[pack.service].name}后可以去官网取。`);
  const away = plan.away ? plan.signed_in ? `其中 ${number(plan.away)} 张照片要从官网读取。` : `有 ${number(plan.away)} 张照片不在电脑上，登录后才能放进图片。` : "";
  const pictures = pack.who === "g:0" ? `每位成员一天一张，大约 ${number(plan.days)} 张图` : `一天一张，大约 ${number(plan.days)} 张图`;
  return `${number(plan.messages)} 条消息，${pictures}，很长的一天会分成几张。${reads}${away}`;
}

function drawPack() {
  drawPackChip();
  if (!$("pack").open) return;
  const { status, run, plan } = pack;
  const job = run || status?.job;
  const ready = !job && !pack.form && status?.ready;
  const asking = !job && !ready;
  const title = job?.title || ready?.title;
  const own = packMembers().find((member) => `g:${member.group_id}` === pack.who);
  $("pack").dataset.world = pack.service;
  $("packTitle").textContent = job || ready ? `${(job || ready).who} ${title}` : pack.kind === "blogs" ? "博客照片" : "消息做成图片";
  $("packFace").replaceChildren(asking && own ? avatar(own.avatar_url, own.name) : h("span", { class: "pack-mark" }, icon(pack.kind === "blogs" ? "blog" : "photo")));
  $("packAsk").hidden = !asking;
  $("packWork").hidden = !job;
  $("packNotes").hidden = !ready;
  $("packStop").hidden = !job;
  $("packAgain").hidden = !ready && !(asking && status?.ready);
  $("packAgain").textContent = ready ? "打包别的" : "回到上一份";
  $("packQq").hidden = !ready || !status.qq;
  $("packStart").hidden = Boolean(job);
  if (asking) {
    press($("packKind"), "kind", pack.kind);
    press($("packSpan"), "span", pack.span);
    for (const [id, span] of [["packMonth", "month"], ["packYear", "year"], ["packDaysBox", "days"], ["packOwn", "own"]]) $(id).hidden = pack.span !== span;
    $("packWhen").hidden = pack.span === "all";
    const messages = pack.kind === "messages";
    $("packText").hidden = $("packTextName").hidden = !messages;
    const bare = messages && $("packText").value !== "original" ? plan?.untranslated || 0 : 0;
    $("packTranslateRow").hidden = !bare && !(messages && plan?.missing.length && plan.translates && $("packText").value !== "original");
    $("packTranslate").disabled = plan?.translates === false;
    $("packTranslateWords").replaceChildren(...plan?.translates === false
      ? [`有 ${number(bare)} 条还没有译文，会放日文原文。`, h("button", { type: "button", class: "link", onclick: () => { $("pack").close(); goTo("settings", "translate"); } }, "填写 API Key")]
      : [bare ? `先翻译还没有译文的 ${number(bare)} 条` : "先翻译还没有译文的"]);
    $("packHint").textContent = pack.trouble || packPlanWords();
    $("packStart").textContent = "开始打包";
    $("packStart").disabled = !plan || !(plan.messages || plan.missing?.length || pack.kind === "blogs");
  } else if (job) {
    $("packPreview").hidden = !run?.drawn;
    $("packWords").textContent = packWords(job);
    $("packCount").textContent = [job.count ? `做好 ${number(job.count)} 张` : "", job.failed ? `${number(job.failed)} 张没有取到` : ""].filter(Boolean).join("，");
    $("packMeter").style.width = job.total ? `${Math.max(2, (job.done / job.total) * 100)}%` : "2%";
    $("packHint").textContent = isHosted() && run ? "做的时候请让这一页开着。" : "可以关掉这个小窗做别的事，会在后台继续。";
  } else {
    $("packNotes").replaceChildren(
      h("li", { class: "whole" }, icon("check"), h("b", {}, `打包好了：${number(ready.count)} 张图片，${fileSize(ready.size)}`)),
      ...ready.notes.map((note) => h("li", {}, icon("more"), h("span", {}, note))));
    $("packHint").replaceChildren(...packPostWords(status.qq?.sent) || [ready.saved ? "已经保存过，这里还会留一会儿。" : ""]);
    $("packStart").textContent = ready.saved ? "再保存一次" : "保存 ZIP";
    $("packStart").disabled = false;
    $("packQq").textContent = isPosting() ? "正在发…" : status.qq?.sent ? "再发到 QQ" : "发到 QQ";
    $("packQq").disabled = isPosting();
  }
}

function packWords(job) {
  if (job.stage === "missing") return `正在到官网补齐${job.words ? ` ${job.words} 的` : ""}消息…`;
  if (job.stage === "list") return `正在官网上找${job.words ? ` ${job.words} 的` : ""}博客…${job.done ? ` 看了 ${number(job.done)} 篇` : ""}`;
  if (job.stage === "translate") return `正在翻译${job.words ? ` ${job.words}` : ""}…`;
  if (job.kind === "blogs") return `正在取原图 ${number(job.done)} / ${number(job.total)}`;
  return `${job.words ? `${job.words} · ` : ""}${number(job.done)} / ${number(job.total)} 天`;
}

/* On the left, while the window is closed. */
function drawPackChip() {
  const job = pack.run || pack.status?.job;
  const ready = !job && pack.status?.ready && !pack.status.ready.saved;
  const chip = $("packChip");
  chip.hidden = !job && !ready;
  if (chip.hidden) return;
  const share = job?.total && !["list", "missing"].includes(job.stage) ? `${Math.floor((job.done / job.total) * 100)}%` : "打包中";
  chip.classList.toggle("on", Boolean(ready));
  chip.lastElementChild.textContent = ready ? "已打包" : share;
  chip.dataset.hint = ready ? "打包好了，点这里保存" : "正在打包，点这里查看";
}

/* ---------- messages, drawn here ---------- */

/* What has not come yet, up to the last day that is wanted. */
async function fetchMissing(run, missing) {
  let waits = false;
  for (const { group, first } of missing) {
    if (run.stopped) return;
    run.words = packMembers().find((member) => member.group_id === group)?.name || "";
    drawPack();
    try {
      let status = await post("/api/library/history", { service_id: run.service, group_id: group, first, photo: "", audio: false, video: false });
      waits = true;
      while (!run.stopped && (status.waiting || status.job?.kind === "history")) {
        await pause(900);
        status = await localApi("/api/organizer");
      }
      const { last } = status;
      if (!run.stopped && ["failed", "partly"].includes(last.history?.state)) run.notes.add(`${run.words}有的消息没有从官网补齐：${last.history.problems[0]}`);
    } catch (error) {
      run.notes.add(`${run.words}的消息没有从官网补齐：${error.message}`);
    }
  }
  if (run.stopped && waits) void changeOrganizer({ cancel: true });
}

async function translateMissing(run, messages) {
  const waiting = messages.filter((message) => message.text.trim() && !message.translation_zh);
  const { words } = run;
  while (waiting.length && !run.stopped && run.failures < GIVES_UP) {
    Object.assign(run, { stage: "translate", words: `${words}（还有 ${number(waiting.length)} 条）` });
    drawPack();
    const some = waiting.splice(0, TRANSLATED_AT_ONCE);
    try {
      const { translations, trouble } = await post("/api/library/translate-many", {
        service_id: some[0].service_id, group_id: some[0].group_id, ids: some.map((message) => message.id)
      });
      for (const message of some) message.translation_zh = translations[message.id] || "";
      run.failures = Object.keys(translations).length ? 0 : run.failures + some.length;
      run.reason = trouble || run.reason;
    } catch (error) {
      run.failures = GIVES_UP;
      run.reason = error.message;
    }
  }
  Object.assign(run, { stage: "", words });
}

const loadTwice = (address) => loadImage(address).catch(() => loadImage(`${address}${address.includes("?") ? "&" : "?"}again=1`));

async function packPicture(run, message, msg) {
  if (msg.type !== "photo" && msg.type !== "video") return null;
  const address = msg.type === "video" ? message.thumbnail_url : msg.mediaUrl;
  if (address) {
    try { return await loadTwice(address); } catch { run.lost += 1; }
  }
  return loadImage(placeholderMedia(msg.type));
}

async function packFace(run, address) {
  if (!run.faces.has(address)) run.faces.set(address, loadImage(address || defaultAvatarUrl).catch(() => loadImage(defaultAvatarUrl)));
  return run.faces.get(address);
}

/* One day as one picture, or as several if there was a lot to say. */
async function drawPackDay(run, part, day, messages, senders) {
  const measure = run.canvas.getContext("2d");
  const items = (await Promise.all(messages.map(async (message) => {
    const msg = convertImportedMessage(message, plainText(message, run.text));
    if (!msg) return null;
    const { name, avatar_url } = senderOf(message, { senders: { [part.group]: senders }, member: run.members.get(part.group) });
    return { msg, media: await packPicture(run, message, msg), name: name || part.name, avatar: await packFace(run, avatar_url) };
  }))).filter(Boolean);
  const pages = [];
  let height = Infinity;
  for (const item of items) {
    item.height = measureMessage(measure, item.msg, item.media);
    height += item.height + PICTURE_SPACE.gap;
    if (height > TALLEST) {
      pages.push([]);
      height = item.height;
    }
    pages.at(-1).push(item);
  }
  for (const [index, page] of pages.entries()) {
    if (run.stopped) return;
    const { width, top, bottom, gap } = PICTURE_SPACE;
    const tall = top + bottom + page.reduce((sum, item) => sum + item.height + gap, 0);
    drawMessages(run.canvas, page, Math.min(2, Math.sqrt(MOST_DOTS / (width * tall))));
    /* Letters stay sharp in a PNG; with photos it would be ten times as large for nothing. */
    const type = page.some((item) => item.media) ? "image/jpeg" : "image/png";
    const blob = await new Promise((done) => run.canvas.toBlob(done, type, 0.92));
    if (!blob) throw new Error("这台设备的内存不够，请选短一点的时间再试");
    showPackPreview(run);
    const query = new URLSearchParams({ id: run.id, member: part.name, day, part: index + 1, parts: pages.length });
    const response = await fetch(`/api/pack/picture?${query}`, { method: "POST", headers: { "Content-Type": type }, body: blob });
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "图片没有存下来");
    run.count += 1;
  }
}

function showPackPreview(run) {
  run.drawn = true;
  if (!$("pack").open) return;
  const preview = $("packPreview");
  const scale = preview.width / run.canvas.width;
  const pen = preview.getContext("2d");
  pen.fillStyle = "#ffffff";
  pen.fillRect(0, 0, preview.width, preview.height);
  pen.drawImage(run.canvas, 0, 0, run.canvas.width * scale, run.canvas.height * scale);
}

async function packMessages() {
  const wish = packWish();
  const translating = $("packText").value !== "original" && $("packTranslate").checked && pack.plan.translates;
  pack.trouble = "";
  const run = pack.run = {
    kind: "messages", title: "消息图片", who: $("packWho").selectedOptions[0].textContent, service: wish.service,
    stage: "missing", words: "", done: 0, total: 0, count: 0, stopped: false, drawn: false, lost: 0, bare: 0,
    failures: 0, reason: "", text: $("packText").value, notes: new Set(), faces: new Map(),
    members: new Map(packMembers().map((member) => [member.group_id, member])), canvas: document.createElement("canvas")
  };
  /* A window that is closed in the meantime stays until this is done. */
  work.running += 1;
  tellWork();
  drawPack();
  let beat = 0;
  try {
    if (pack.plan.missing.length) await fetchMissing(run, pack.plan.missing);
    if (run.stopped) return;
    const { id, who, title, total, parts } = await post("/api/pack", { action: "begin", ...wish });
    Object.assign(run, { id, who, title, total, stage: "" });
    if (run.stopped) return void post("/api/pack", { action: "cancel" }).catch(() => {}); /* just while it began */
    beat = window.setInterval(() => void post("/api/pack", { action: "step", id, done: run.done, words: run.words }).catch(() => {}), 20000);
    await loadMessageFonts();
    for (const part of parts) {
      const [first, last] = [[wish.first, `${part.month}-01`].sort()[1], [wish.last || "9999-12-31", `${part.month}-31`].sort()[0]];
      const { days: found, senders } = await localApi(`/api/pack/messages?${new URLSearchParams({ service: wish.service, group: part.group, first, last })}`);
      for (const { day, messages } of found) {
        if (run.stopped) return;
        run.words = `${parts.some((other) => other.group !== part.group) ? `${part.name} ` : ""}${plainDay(day)}`;
        drawPack();
        if (translating) await translateMissing(run, messages);
        if (run.text !== "original") run.bare += messages.filter((message) => message.text.trim() && !message.translation_zh).length;
        await drawPackDay(run, part, day, messages, senders);
        run.done += 1;
      }
    }
    if (run.stopped) return;
    if (run.bare) run.notes.add(`有 ${number(run.bare)} 条没有译文，放的是日文原文${run.reason ? `（${run.reason}）` : ""}`);
    if (run.lost) run.notes.add(`有 ${number(run.lost)} 张照片没有取到，图片里那一处是灰色的`);
    const ready = await post("/api/pack", { action: "finish", id, notes: [...run.notes], unseen: document.hidden });
    pack.run = null;
    packIsReady(ready);
  } catch (error) {
    if (!run.stopped) {
      if (run.id) void post("/api/pack", { action: "cancel" }).catch(() => {});
      packFailed(error.message);
    }
  } finally {
    window.clearInterval(beat);
    if (pack.run === run) pack.run = null;
    run.canvas.width = run.canvas.height = 0; /* gives the memory back at once */
    work.running -= 1;
    tellWork();
    drawPack();
    if (translating) void refreshLibrary().catch(() => {});
  }
}

/* ---------- photos of blogs, fetched by the program ---------- */

async function packBlogs(wish) {
  pack.trouble = "";
  try {
    const job = await post("/api/pack", { action: "begin", kind: "blogs", ...wish });
    pack.status = { job, ready: null, trouble: "" };
    drawPack();
    void followPack();
    return job;
  } catch (error) {
    packFailed(error.message);
    return null;
  }
}

/* All photos of one blog, with one click. */
async function packArticle(article) {
  const job = await packBlogs({ service: article.service, entry: article.entry_id });
  if (!job) return;
  pack.savesItself = job.id;
  toast(`正在取这篇博客的 ${article.pictures} 张原图…`);
}

async function followPack() {
  if (pack.following) return;
  pack.following = true;
  try {
    while (pack.status?.job) {
      const { id } = pack.status.job;
      drawPack();
      await pause(700);
      const status = pack.status = await localApi("/api/pack");
      if (status.job || pack.stoppedByHand === id) continue;
      if (status.ready?.id === id) packIsReady(status.ready);
      else if (status.trouble) packFailed(status.trouble);
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    pack.following = false;
    drawPack();
  }
}

/* ---------- the end of it ---------- */

function packIsReady(ready) {
  pack.status = { job: null, ready, trouble: "", qq: pack.status?.qq || null };
  Object.assign(pack, { form: false, qqTrouble: "" });
  drawPack();
  void askPack(); /* whether it can go to QQ */
  /* Nobody is asked where to put it by a window that cannot be seen; a notification leads back here. */
  if (shell() && document.hidden) return;
  if ($("pack").open || pack.savesItself === ready.id) {
    savePack();
    for (const note of $("pack").open ? [] : ready.notes) toast(note, "error");
  } else toast(`${ready.who} ${ready.title}：打包好了`, "", { label: "保存", run: savePack });
}

function packFailed(words) {
  if (!$("pack").open) return toast(words, "error");
  Object.assign(pack, { trouble: words, form: true, status: { job: null, ready: null, trouble: "" } });
  drawPack();
  return null;
}

function savePack() {
  const ready = pack.status?.ready;
  if (!ready) return;
  pack.savesItself = "";
  /* In its own window the user may still say no when asked where to put it. */
  pack.saving = shell() ? ready.id : "";
  saveFile(`/api/pack/file?${new URLSearchParams(shell() ? { id: ready.id, asks: 1 } : { id: ready.id })}`, ready.file);
  window.clearTimeout(pack.timer);
  pack.timer = window.setTimeout(() => void askPack(), 4000);
}

/* Called with every file the program has written. */
async function packWasSaved() {
  const id = pack.saving;
  pack.saving = "";
  if (!id) return;
  try { pack.status = await post("/api/pack", { action: "saved", id }); } catch { return; }
  drawPack();
}

/* Whether something is being packed, or waits to be saved since the last time. */
async function askPack() {
  if (pack.run) return;
  try { pack.status = await localApi("/api/pack"); } catch { return; }
  drawPack();
  if (pack.status.job) void followPack();
}

/* ---------- to a private chat in QQ: what the members write is paid for, so never to a group ---------- */

const isPosting = () => ["cutting", "sending"].includes(pack.status?.qq?.sent?.state);

function packPostWords(sent) {
  const settings = () => h("button", { type: "button", class: "link", onclick: () => { $("pack").close(); goTo("settings", "forward"); showForward("qq"); } }, "去设置");
  if (pack.qqTrouble) return [`${pack.qqTrouble}。`, settings()];
  if (!sent) return null;
  const { state, label, done, total, words } = sent;
  if (state === "cutting") return [`正在准备发到“${label}”…`];
  if (state === "sending" && words) return [`还没有发到“${label}”：${words}。`];
  if (state === "sending") return [`正在发到“${label}”${total > 1 ? `，第 ${done + 1} 个，共 ${total} 个` : ""}…可以关掉这个小窗，会接着发。`];
  if (state === "sent") return [`已经发到“${label}”${total > 1 ? `，分成了 ${total} 个 ZIP` : ""}。`];
  if (state === "uncertain") return [`不确定“${label}”有没有收到，请到 QQ 里看一下。`];
  return [`没有发到 QQ：${words.replace(/。$/, "")}。`];
}

function choosePostPlace() {
  const { chats } = pack.status.qq;
  if (chats.length > 1) {
    menuBelow($("packQq"), chats.map((chat) => ({ label: `发到“${chat.label}”`, run: () => void postPack(chat) })));
  } else if (chats.length) void postPack(chats[0]);
  else {
    pack.qqTrouble = "只能发到私聊。用你的 QQ 给机器人发“/46 订阅”，再到“设置 → 转发 → QQ”里允许";
    drawPack();
  }
}

async function postPack({ umo, problem }) {
  pack.qqTrouble = problem;
  if (!problem) {
    try {
      pack.status = await post("/api/pack", { action: "qq", id: pack.status.ready.id, umo });
      void followPost();
    } catch (error) { pack.qqTrouble = error.message.replace(/。$/, ""); }
  }
  drawPack();
}

/* Also while the small window is closed; then a few words say how it went. */
async function followPost() {
  if (pack.posting || !isPosting()) return;
  pack.posting = true;
  try {
    while (isPosting()) {
      await pause(document.hidden ? 10000 : $("pack").open ? 1200 : 3000);
      if (pack.run || pack.following) return; /* another one has been begun */
      pack.status = await localApi("/api/pack");
      drawPack();
    }
    const { sent } = pack.status?.qq || {};
    if (sent && !$("pack").open) toast(packPostWords(sent).join(""), sent.state === "sent" ? "" : "error");
  } catch { /* the program is gone; it goes on where it was */ } finally {
    pack.posting = false;
  }
}

async function stopPack() {
  const { run } = pack;
  if (run) run.stopped = true;
  pack.stoppedByHand = run?.id || pack.status?.job?.id || "";
  pack.run = null;
  if (!run || run.id) {
    try { pack.status = await post("/api/pack", { action: "cancel" }); } catch (error) { toast(error.message, "error"); }
  }
  pack.form = true;
  drawPack();
  await planPack();
}

function connectPack() {
  const { first, last } = { first: $("packFirst"), last: $("packLast") };
  last.value = today();
  first.value = `${today().slice(0, 8)}01`;
  for (const [field, label] of [[first, "从哪天"], [last, "到哪天"]]) {
    momentField(field);
    field.nextElementSibling.setAttribute("aria-description", label);
    field.addEventListener("change", () => void planPack());
  }
  $("packClose").addEventListener("click", () => $("pack").close());
  $("pack").addEventListener("click", (event) => { if (event.target === $("pack")) $("pack").close(); });
  $("packChip").addEventListener("click", () => void openPack());
  $("packOpen").addEventListener("click", () => void openPack({ kind: "messages", member: app.chat?.member }));
  $("packKind").addEventListener("click", (event) => {
    const { kind } = event.target.closest("button")?.dataset || {};
    if (!kind || kind === pack.kind) return;
    pack.kind = kind;
    pack.plan = null;
    drawPackPeople();
    void planPack(true);
  });
  $("packSpan").addEventListener("click", (event) => {
    const { span } = event.target.closest("button")?.dataset || {};
    if (!span) return;
    pack.span = span;
    void planPack();
  });
  $("packWho").addEventListener("change", () => { pack.who = $("packWho").value; void planPack(true); });
  for (const id of ["packMonth", "packYear"]) $(id).addEventListener("change", () => void planPack());
  let timer = 0;
  $("packDays").addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => void planPack(), 300);
  });
  $("packText").addEventListener("change", drawPack);
  $("packStart").addEventListener("click", () => {
    if (!pack.form && pack.status?.ready) savePack();
    else if (pack.kind === "blogs") void packBlogs(packWish());
    else void packMessages();
  });
  $("packStop").addEventListener("click", () => void stopPack());
  $("packQq").addEventListener("click", choosePostPlace);
  $("packAgain").addEventListener("click", () => {
    pack.form = !pack.form;
    if (pack.form) void planPack(true);
    else drawPack();
  });
}
