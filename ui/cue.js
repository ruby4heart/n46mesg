/* For the day itself: what the user wants to say in large letters, with how it is read,
   and a countdown to practise with.  Uses the helpers of app.js and meets.js. */

const CUE_SECONDS = "sakamichimsg-cue-seconds"; /* for one ticket */
const CUE_READING = "sakamichimsg-cue-reading";
const cue = { meet: null, at: 0, left: 0, whole: 0, ends: 0, timer: 0, said: 0 };

const READINGS = { kana: "假名", roman: "罗马音", none: "不显示读音" };

const ROMAN = (() => {
  const rows = {
    "": "あいうえお", k: "かきくけこ", s: "さしすせそ", t: "たちつてと", n: "なにぬねの", h: "はひふへほ", m: "まみむめも",
    r: "らりるれろ", g: "がぎぐげご", z: "ざじずぜぞ", d: "だぢづでど", b: "ばびぶべぼ", p: "ぱぴぷぺぽ"
  };
  const table = { や: "ya", ゆ: "yu", よ: "yo", わ: "wa", を: "o", ん: "n", ゔ: "vu", ぁ: "a", ぃ: "i", ぅ: "u", ぇ: "e", ぉ: "o", "、": ",", "。": ".", "！": "!", "？": "?", "　": " " };
  for (const [first, row] of Object.entries(rows)) [...row].forEach((letter, index) => { table[letter] = first + "aiueo"[index]; });
  Object.assign(table, { し: "shi", ち: "chi", つ: "tsu", ふ: "fu", じ: "ji", ぢ: "ji", づ: "zu" });
  return table;
})();

/* "きょう わ" -> "kyou wa" */
function romanOf(kana) {
  /* Katakana are the same letters 96 places further on. */
  const text = kana.replace(/[ァ-ヴ]/g, (letter) => String.fromCharCode(letter.charCodeAt(0) - 96));
  let out = "";
  let twice = false;
  for (let index = 0; index < text.length; index += 1) {
    const letter = text[index];
    const small = "ゃゅょぁぃぅぇぉ".indexOf(text[index + 1] ?? "?");
    let sound = ROMAN[letter] ?? letter;
    if (letter === "っ") { twice = true; continue; }
    if (letter === "ー") { out += /[aiueo]$/.exec(out)?.[0] || ""; continue; }
    if (small >= 0 && ROMAN[letter]) {
      const vowel = "auoaiueo"[small];
      if (small < 3) sound = sound.slice(0, -1) + (/^(?:sh|ch|j)/.test(sound) ? "" : "y") + vowel;
      else sound = (sound === "u" ? "w" : sound.slice(0, -1)) + vowel;
      index += 1;
    }
    if (twice && /^[a-z]/.test(sound)) sound = (sound.startsWith("ch") ? "t" : sound[0]) + sound;
    twice = false;
    out += sound;
  }
  return out;
}

const linesToSay = (meet) => meet.lines.filter((line) => line.who === "me" && line.text);
const cueSeconds = () => Number(localStorage.getItem(CUE_SECONDS)) || 10;
const cueReading = () => (READINGS[localStorage.getItem(CUE_READING)] ? localStorage.getItem(CUE_READING) : "kana");

async function openCue(meet) {
  if (!linesToSay(meet).length) {
    toast("先在下面写几句想说的话");
    $("meetPane").querySelector(".say-bar textarea")?.focus();
    return;
  }
  stopCue();
  Object.assign(cue, { meet, at: 0, said: 0 });
  $("cue").dataset.world = app.world;
  $("cue").showModal();
  $("cue").focus();
  drawCue();
}

function drawCue() {
  const { meet } = cue;
  const lines = linesToSay(meet);
  const reading = cueReading();
  cue.at = Math.min(cue.at, lines.length - 1);
  $("cueWho").replaceChildren(faceOf(meet), h("div", {}, h("b", { lang: "ja" }, meet.member),
    h("span", {}, [plainDay(meet.day), partWords(meet), meet.time, `${meet.tickets} 张`].filter(Boolean).join(" · "))));
  $("cueLines").replaceChildren(...lines.map((line, index) => h("button", {
    type: "button", class: index < cue.at ? "said" : index === cue.at ? "now" : "", "aria-current": index === cue.at ? "true" : null,
    onclick: () => { cue.at = index; drawCue(); }
  },
    h("b", { lang: isJapanese(line.text) ? "ja" : "zh-CN" }, line.text),
    line.kana && reading !== "none" ? h("span", { class: "cue-kana", lang: "ja" }, reading === "roman" ? romanOf(line.kana) : line.kana) : null,
    line.zh ? h("small", {}, line.zh) : null)));
  /* Few words are large, many are smaller, so that most of it is on the screen. */
  const weight = lines.reduce((sum, { text }) => sum + text.length + 6, 0);
  $("cueLines").style.setProperty("--size", `${Math.round(Math.max(26, Math.min(52, 66 - weight * 0.24)))}px`);
  $("cueLines").querySelector(".now")?.scrollIntoView({ block: "center", behavior: calm() ? "auto" : "smooth" });
  $("cueReady").hidden = lines.every(({ kana }) => kana);
  $("cueReading").hidden = !lines.some(({ kana }) => kana);
  $("cueReading").value = reading;
  drawClock();
}

function drawClock() {
  const { meet } = cue;
  const whole = cueSeconds() * meet.tickets;
  const running = Boolean(cue.timer);
  $("cue").classList.toggle("running", running);
  $("cueSeconds").hidden = running;
  $("cueSeconds").value = String(cueSeconds());
  $("cueStart").textContent = running ? "停止" : cue.said ? "再练一次" : "开始练习";
  $("cueWords").textContent = running ? "空格键 下一句" : cue.said || `${meet.tickets} 张 × ${cueSeconds()} 秒`;
  const left = running ? Math.max(0, cue.left) : whole;
  $("cueLeft").textContent = String(Math.ceil(left));
  $("cueClock").style.setProperty("--part", String(running ? left / cue.whole : 1));
  $("cue").classList.toggle("ending", running && left <= Math.min(5, cue.whole / 3));
}

function startCue() {
  cue.whole = cue.left = cueSeconds() * cue.meet.tickets;
  cue.ends = performance.now() + cue.whole * 1000;
  Object.assign(cue, { at: 0, said: "" });
  window.clearInterval(cue.timer);
  cue.timer = window.setInterval(() => {
    cue.left = (cue.ends - performance.now()) / 1000;
    if (cue.left > 0) { drawClock(); return; }
    const all = linesToSay(cue.meet).length;
    stopCue();
    cue.said = cue.at + 1 >= all ? "时间到，刚好都说到了" : `时间到，说到第 ${cue.at + 1} 句，一共 ${all} 句`;
    drawClock();
  }, 100);
  drawCue();
}

function stopCue() {
  window.clearInterval(cue.timer);
  cue.timer = 0;
}

/* The last sentence is said: the rest of the time is left over. */
function nextCue(step = 1) {
  const all = linesToSay(cue.meet).length;
  if (cue.timer && step > 0 && cue.at + 1 >= all) {
    const left = Math.max(0, Math.round(cue.left));
    stopCue();
    cue.said = left ? `都说完了，还剩 ${left} 秒` : "都说完了，刚刚好";
    drawClock();
    return;
  }
  cue.at = Math.max(0, Math.min(all - 1, cue.at + step));
  drawCue();
}

/* Japanese and how it is read, for what is still missing. */
async function readyToSay(meet, button = null) {
  if (button) button.disabled = true;
  toast("正在准备日语和读音…");
  try {
    await saveMeet(meet);
    const before = meet.lines.map(({ who, text, kana }) => ({ who, text, kana }));
    const { meet: done } = await post("/api/meets/prepare", { id: meet.id });
    /* The lines are still in the same order; those the user has changed meanwhile stay. */
    done.lines.forEach((line, index) => {
      const old = before[index];
      const own = old && meet.lines.find((other) => other.who === "me" && !other.kana && other.text === old.text);
      if (own && old.who === "me" && !old.kana && line.kana) Object.assign(own, { text: line.text, kana: line.kana, zh: line.zh });
    });
    void saveMeet(meet);
    if (meets.open === meet) drawTalk(meet);
    if ($("cue").open && cue.meet === meet) drawCue();
    toast("准备好了，读音是翻译服务给的，重要的句子请再核对一下");
  } catch (error) {
    toast(error.message, "error");
  } finally {
    if (button) button.disabled = false;
  }
}

function connectCue() {
  $("cueClose").addEventListener("click", () => $("cue").close());
  $("cue").addEventListener("close", stopCue);
  $("cueReady").addEventListener("click", (event) => void readyToSay(cue.meet, event.currentTarget));
  $("cueReading").replaceChildren(...Object.entries(READINGS).map(([value, label]) => h("option", { value }, label)));
  $("cueReading").addEventListener("change", (event) => { localStorage.setItem(CUE_READING, event.target.value); drawCue(); });
  $("cueSeconds").replaceChildren(...[5, 8, 10, 15, 20].map((seconds) => h("option", { value: String(seconds) }, `每张 ${seconds} 秒`)));
  $("cueSeconds").addEventListener("change", (event) => { localStorage.setItem(CUE_SECONDS, event.target.value); cue.said = ""; drawClock(); });
  $("cueStart").addEventListener("click", () => { if (cue.timer) { stopCue(); drawClock(); } else startCue(); $("cue").focus(); });
  $("cue").addEventListener("keydown", (event) => {
    if (event.target.closest("select")) return;
    const step = { " ": 1, ArrowDown: 1, ArrowRight: 1, PageDown: 1, ArrowUp: -1, ArrowLeft: -1, PageUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    nextCue(step);
  });
}
