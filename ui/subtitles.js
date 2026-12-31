/* What is said in voices and videos, line by line.  The sound is turned into
   text by a program on this computer that is only fetched when somebody wants
   it; see speech.py.  Uses the helpers of app.js. */

const SPEECH_RATE = 16000;
const SPOKEN_ALWAYS = "sakamichimsg-player-subtitles";

const speech = { kit: null, watching: 0, busy: new Map() };

const megabytes = (bytes) => `${Math.round(bytes / 1e6)} MB`;
const canListen = (message) => (message.type === "audio" || message.type === "video" && !message.silent) && Boolean(message.file_url) && !message.article;

/* ---------- the recognition itself ---------- */

function kitProgress() {
  const { kit } = speech;
  if (kit?.state !== "loading") return "";
  return kit.done >= kit.total || kit.unpacking ? "正在解开…" : `已下载 ${megabytes(kit.done)} / ${megabytes(kit.total)}`;
}

function drawKit() {
  const { kit } = speech;
  if (!kit) return;
  const texts = {
    ready: `可以使用，占用 ${megabytes(kit.kept)}`,
    loading: kitProgress(),
    absent: kit.problem || (kit.kept ? `已停止，下次从 ${megabytes(kit.kept)} 接着下载` : `要先下载 ${megabytes(kit.total)}，装好后占用约 700 MB`)
  };
  $("speechState").textContent = texts[kit.state];
  $("speechState").classList.toggle("error", kit.state === "absent" && Boolean(kit.problem));
  $("speechBar").hidden = kit.state !== "loading";
  $("speechBar").value = kit.unpacking ? 1 : kit.done / kit.total;
  const button = $("speechButton");
  button.textContent = { ready: "删除", loading: "停止", absent: kit.kept ? "继续下载" : "下载" }[kit.state];
  button.className = `btn ${kit.state === "ready" ? "danger" : kit.state === "loading" ? "secondary" : ""}`;
}

async function readKit() {
  const before = speech.kit?.state;
  speech.kit = await localApi("/api/speech");
  if (before === "loading" && speech.kit.state === "ready") toast("语音字幕可以用了", "", { label: "知道了", run: () => {} });
  if (before === "loading" && speech.kit.state === "absent" && speech.kit.problem) toast(speech.kit.problem, "error");
  drawKit();
  window.clearTimeout(speech.watching);
  if (speech.kit.state === "loading") speech.watching = window.setTimeout(() => void readKit().catch(() => {}), 1000);
  return speech.kit;
}

async function changeKit(action) {
  speech.kit = await post("/api/speech", { action });
  await readKit();
}

async function offerKit() {
  const { kit } = speech;
  if (kit.state === "loading") {
    toast(`语音识别还没有准备好，${kitProgress()}`);
    return;
  }
  const wanted = await askDialog({
    title: "语音字幕",
    body: [
      h("p", {}, "把语音和视频里说的话写成日文字幕，再翻译成中文，播放时逐句显示。"),
      h("p", { class: "hint" }, `第一次要下载 ${megabytes(kit.total)}，装好后占用约 700 MB，随时可以在“设置 → 翻译”里删除。听写在这台电脑上完成，声音不会上传。`)
    ],
    ok: kit.kept ? "继续下载" : "下载"
  });
  if (!wanted) return;
  await changeKit("install");
  toast("已开始下载，可以继续做别的事");
}

/* ---------- one message ---------- */

/* The window knows how to read every format; the recognition wants one plain
   channel. */
async function soundOf(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("读取不到这段声音，可能需要登录后联网");
  let sound;
  try {
    sound = await new OfflineAudioContext(1, 1, SPEECH_RATE).decodeAudioData(await response.arrayBuffer());
  } catch {
    throw new Error("这个文件里没有可以听写的声音");
  }
  const data = new DataView(new ArrayBuffer(44 + sound.length * 2));
  const word = (at, text) => [...text].forEach((letter, index) => data.setUint8(at + index, letter.charCodeAt(0)));
  word(0, "RIFF"); data.setUint32(4, 36 + sound.length * 2, true); word(8, "WAVEfmt ");
  data.setUint32(16, 16, true); data.setUint16(20, 1, true); data.setUint16(22, 1, true);
  data.setUint32(24, SPEECH_RATE, true); data.setUint32(28, SPEECH_RATE * 2, true);
  data.setUint16(32, 2, true); data.setUint16(34, 16, true); word(36, "data"); data.setUint32(40, sound.length * 2, true);
  const channels = Array.from({ length: sound.numberOfChannels }, (_, index) => sound.getChannelData(index));
  for (let index = 0; index < sound.length; index += 1) {
    const value = channels.reduce((sum, channel) => sum + channel[index], 0) / channels.length;
    data.setInt16(44 + index * 2, Math.max(-1, Math.min(1, value)) * 32767, true);
  }
  return data.buffer;
}

function keepSpoken(message, lines) {
  message.spoken = lines;
  for (const copy of [...copiesOf(message.id), ...player.queue.filter((item) => item.id === message.id)]) copy.spoken = lines;
  redrawLetters();
  if (player.queue[player.index]?.id === message.id) drawPlayerLines();
  if (app.viewer?.items[app.viewer.index]?.id === message.id) drawFilmLines(message);
}

/* Written down first and shown at once; the translation follows. */
function listenTo(message, quietly = false) {
  const running = speech.busy.get(message.id);
  if (running) return running;
  const work = (async () => {
    const kit = speech.kit?.state === "ready" ? speech.kit : await readKit();
    if (kit.state !== "ready") {
      if (!quietly) await offerKit();
      return;
    }
    if (!quietly) toast("正在听写…");
    const query = new URLSearchParams({ service: message.service_id, group: message.group_id, message: message.id });
    const answer = await fetch(`/api/library/listen?${query}`, {
      method: "POST", headers: { "Content-Type": "audio/wav" }, body: await soundOf(message.file_url)
    });
    const { spoken, error } = await answer.json();
    if (!answer.ok) throw new Error(error);
    keepSpoken(message, spoken);
    if (app.watch?.settings?.translation?.api_key_configured) await translateLines(message);
    else if (!quietly) toast("字幕写好了。填好翻译 Key 后可以再翻译成中文");
  })().finally(() => { speech.busy.delete(message.id); drawPlayerLines(); });
  speech.busy.set(message.id, work);
  drawPlayerLines();
  return work;
}

async function translateLines(message) {
  const { spoken } = await post("/api/library/subtitles", {
    service_id: message.service_id, group_id: message.group_id, message_id: message.id, action: "translate"
  });
  keepSpoken(message, spoken);
}

async function removeLines(message) {
  await post("/api/library/subtitles", {
    service_id: message.service_id, group_id: message.group_id, message_id: message.id, action: "remove"
  });
  keepSpoken(message, []);
}

function saveSubtitles(message) {
  const stamp = (seconds) => new Date(seconds * 1000).toISOString().slice(11, 23).replace(".", ",");
  const text = message.spoken
    .map((line, index) => [index + 1, `${stamp(line.start)} --> ${stamp(line.end)}`, ...wordsOf(line)].join("\n")).join("\n\n");
  const url = URL.createObjectURL(new Blob([`${text}\n`], { type: "application/x-subrip" }));
  const name = memberName(message)?.name.replace(/\s/g, "") || "字幕";
  saveFile(url, `${name}_${tokyo(message.published_at).day}_${message.id}.srt`);
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

const reported = (work) => void work.catch((error) => toast(error.message, "error"));

function subtitleMenu(message) {
  if (!canListen(message)) return [];
  const lines = message.spoken || [];
  if (hosted && !lines.length) return []; /* a small server has no room for it */
  if (!lines.length) return [{ label: "听写成字幕", disabled: speech.busy.has(message.id), run: () => reported(listenTo(message)) }];
  return [
    { label: "复制字幕", run: () => void copyText(lines.map((line) => wordsOf(line).join("\n")).join("\n")) },
    !lines.every((line) => line.zh) && { label: "翻译字幕", run: () => { toast("正在翻译…"); reported(translateLines(message)); } },
    { label: "字幕存成文件…", run: () => saveSubtitles(message) },
    { label: "删除字幕", run: () => reported(removeLines(message)) }
  ];
}

/* ---------- showing the lines ---------- */

function saidInVideo(message, mode = app.textMode) {
  const lines = message.spoken || [];
  const zh = mode === "original" ? "" : lines.map((line) => line.zh).filter(Boolean).join("\n");
  const ja = zh && mode === "translation" ? "" : lines.map((line) => line.text).join("\n");
  return [ja ? h("p", { class: "ja", lang: "ja" }, ja) : null, zh ? h("p", { class: "zh" }, zh) : null];
}

/* In the languages that are shown everywhere else. */
const wordsOf = (line) => [
  app.textMode === "translation" && line.zh ? "" : line.text, app.textMode === "original" ? "" : line.zh
].filter(Boolean);

const lineAt = (lines, seconds) => lines.findLast((line) => line.start - 0.15 <= seconds && seconds < line.end + 1.2);

/* Below a voice in its bubble: a press on a line plays from there. */
function spokenLines(message, media) {
  if (!message.spoken?.length) return null;
  const rows = message.spoken.map((line) => h("button", {
    type: "button", class: "spoken-line",
    onclick: (event) => {
      event.stopPropagation();
      media.currentTime = line.start;
      if (media.paused) media.play().catch(() => toast("无法播放这个文件", "error"));
    }
  },
  app.textMode === "translation" && line.zh ? null : h("span", { class: "ja", lang: "ja" }, line.text),
  app.textMode === "original" || !line.zh ? null : h("span", { class: "zh" }, line.zh)));
  media.addEventListener("timeupdate", () => {
    const now = media.currentTime ? lineAt(message.spoken, media.currentTime) : null;
    rows.forEach((row, index) => row.classList.toggle("now", message.spoken[index] === now));
  });
  return h("div", { class: "spoken" }, rows);
}

function showLine(box, line) {
  const words = line ? wordsOf(line) : [];
  if (box.dataset.shown === words.join("\n")) return;
  box.dataset.shown = words.join("\n");
  box.replaceChildren(...words.map((text) => h("p", text === line.text ? { lang: "ja" } : { class: "zh" }, text)));
}

/* Over the lower edge of a video. */
function drawFilmLines(message) {
  const film = $("viewerStage").querySelector(".film:last-child");
  if (!film) return;
  const video = film.querySelector("video");
  let box = film.querySelector(".film-words");
  if (!box) {
    box = h("div", { class: "film-words" });
    film.querySelector(".film-bar").before(box);
    video.addEventListener("timeupdate", () => showLine(box, lineAt(message.spoken || [], video.currentTime)));
  }
  showLine(box, lineAt(message.spoken || [], video.currentTime));
}

/* Above the bar at the bottom, while voices play one after the other. */
const playerLinesOn = () => localStorage.getItem(SPOKEN_ALWAYS) === "on";

function drawPlayerLines() {
  const message = player.queue[player.index];
  if (!message) return;
  $("playerSubtitles").setAttribute("aria-pressed", String(playerLinesOn()));
  const box = $("playerLines");
  box.hidden = !playerLinesOn();
  document.body.classList.toggle("with-lines", playerLinesOn());
  if (box.hidden) return;
  if (message.spoken?.length) {
    const now = lineAt(message.spoken, player.audio.currentTime);
    if (now || !box.dataset.shown || box.classList.contains("waiting")) showLine(box, now || message.spoken[0]);
    box.classList.remove("waiting");
    return;
  }
  box.classList.add("waiting");
  box.dataset.shown = "";
  box.replaceChildren(h("p", {}, speech.busy.has(message.id) ? "正在听写…" : "没有字幕"));
}

/* The next voice is written down while this one plays. */
async function listenAhead() {
  if (!playerLinesOn()) return;
  const wanted = player.queue.slice(player.index, player.index + 2);
  for (const message of wanted) {
    if (!message.spoken?.length && !message.unheard) {
      await listenTo(message, true).catch(() => { message.unheard = true; });
    }
  }
}

async function switchPlayerLines() {
  if (!playerLinesOn() && (await readKit()).state !== "ready") {
    await offerKit();
    return;
  }
  localStorage.setItem(SPOKEN_ALWAYS, playerLinesOn() ? "off" : "on");
  drawPlayerLines();
  void listenAhead();
}

function connectSubtitles() {
  player.audio.addEventListener("timeupdate", drawPlayerLines);
  $("playerSubtitles").addEventListener("click", () => reported(switchPlayerLines()));
  $("speechButton").addEventListener("click", () => reported((async () => {
    const { state, kept } = speech.kit;
    if (state === "ready" && !await askDialog({ title: "删除语音识别", body: `会空出 ${megabytes(kept)}。已经写好的字幕会保留。`, ok: "删除" })) return;
    await changeKit({ ready: "remove", loading: "cancel", absent: "install" }[state]);
  })()));
}
