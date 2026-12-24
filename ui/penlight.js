/* The colours the fans wave for a member, and the whole window as such a penlight.
   Taken from the lists of fans that follow what the members announce; the user can
   change them, as members do so now and then.  Uses the helpers of app.js. */

const PENS_STORAGE = "sakamichimsg-penlights";
const LIGHT_IDLE = 2600; /* until only the colours are left */

/* How it looks on a screen, and what each group calls it. */
const PENS = {
  white: ["#ffffff", "白", "ホワイト"], yellow: ["#ffe500", "黄", "イエロー"], orange: ["#ff8a00", "橙", "オレンジ"], red: ["#ff1f33", "赤", "レッド"],
  pink: ["#ff45a0", "ピンク", "ピンク"], sakurapink: ["#ffa3cb", "", "サクラピンク"], purple: ["#8f2be8", "紫", "パープル"], violet: ["#6340ff", "", "バイオレット"],
  blue: ["#0b4dff", "青", "ブルー"], lightblue: ["#45bfff", "水色", ""], pastelblue: ["#8ed9ff", "", "パステルブルー"], turquoise: ["#00d3cf", "ターコイズ", ""],
  emerald: ["#00d391", "", "エメラルドグリーン"], green: ["#00ad3f", "緑", "グリーン"], pearlgreen: ["#b4f3c6", "", "パールグリーン"], yellowgreen: ["#a2e600", "黄緑", ""]
};
/* As of December 2026; one colour alone means both hands. */
const PENLIGHTS = {
  nogizaka: `
    伊藤理々杏 red purple, 岩本蓮加 red pink, 梅澤美波 lightblue blue, 吉田綾乃クリスティー pink purple, 遠藤さくら pink white, 賀喜遥香 orange green, 金川紗耶 lightblue red,
    黒見明香 purple green, 柴田柚菜 blue yellowgreen, 田村真佑 lightblue purple, 筒井あやめ purple, 林瑠奈 pink, 弓木奈於 red yellowgreen, 五百城茉央 turquoise blue,
    池田瑛紗 green white, 一ノ瀬美空 lightblue, 井上和 red white, 岡本姫奈 purple blue, 小川彩 white, 奥田いろは yellowgreen pink, 川﨑桜 pink green,
    菅原咲月 pink lightblue, 冨里奈央 turquoise, 中西アルノ lightblue turquoise, 愛宕心響 pink blue, 大越ひなの white yellow, 小津玲奈 purple turquoise,
    川端晃菜 lightblue green, 海邉朱莉 red blue, 鈴木佑捺 lightblue white, 瀬戸口心月 blue yellow, 長嶋凛桜 pink orange, 増田三莉音 blue, 森平麗心 yellow,
    矢田萌華 white purple, 久保史緒里 lightblue yellow, 中村麗乃 blue white, 矢久保美緒 pink yellow, 松尾美佑 turquoise white`,
  hinatazaka: `
    金村美玖 yellow pastelblue, 小坂菜緒 violet white, 上村ひなの red emerald, 髙橋未来虹 green purple, 清水理央 pastelblue pink, 小西夏菜実 purple blue,
    宮地すみれ violet red, 山下葉留花 emerald sakurapink, 藤嶌果歩 sakurapink blue, 平岡海月 blue yellow, 正源司陽子 orange red, 平尾帆夏 pastelblue orange,
    石塚瑶季 sakurapink orange, 竹内希来里 yellow red, 渡辺莉奈 blue white, 下田衣珠季 pastelblue emerald, 高井俐香 purple yellow, 佐藤優羽 emerald, 坂井新奈 white,
    松尾桜 sakurapink white, 蔵盛妃那乃 sakurapink red, 大田美月 sakurapink pink, 大野愛実 red, 鶴崎仁香 yellow orange, 片山紗希 pastelblue, 河田陽菜 sakurapink yellow,
    富田鈴花 purple, 松田好花 sakurapink pearlgreen, 山口陽世 pearlgreen yellow, 森本茉莉 orange blue, 岸帆夏 yellow white, 井口眞緒 orange red, 潮紗理菜 yellow purple,
    柿崎芽実 pearlgreen, 影山優佳 red, 加藤史帆 blue, 齊藤京子 white, 佐々木久美 pastelblue purple, 佐々木美玲 yellow, 高瀬愛奈 white pink, 高本彩花 white emerald,
    東村芽依 sakurapink, 丹生明里 orange, 濱岸ひより white orange, 宮田愛萌 red sakurapink, 渡邉美穂 white pastelblue`
};
const light = { name: "", world: "", side: "both", timer: 0 };

const penLists = {};
function pensKnown(world) {
  return penLists[world] ||= new Map(PENLIGHTS[world].trim().split(/,\s*/).map((entry) => {
    const [name, ...colours] = entry.split(" ");
    return [plainName(name), { name, colours: [colours[0], colours[1] || colours[0]] }];
  }));
}

function ownPens() {
  try { return JSON.parse(localStorage.getItem(PENS_STORAGE)) || {}; } catch { return {}; }
}

function pensOf(name, world = app.world) {
  const own = ownPens()[`${world}:${plainName(name)}`];
  return own?.length === 2 && own.every((colour) => PENS[colour]) ? own : pensKnown(world).get(plainName(name))?.colours || null;
}

const penName = (colour, world) => PENS[colour][world === "hinatazaka" ? 2 : 1] || PENS[colour][1] || PENS[colour][2];
const penWords = (colours, world) => [...new Set(colours)].map((colour) => penName(colour, world)).join(" × ");
const penDots = (colours) => h("span", { class: "pens" }, (colours || ["", ""]).map((colour) => h("i", { style: colour ? `--pen:${PENS[colour][0]}` : "" })));

/* On the member's card. */
function drawCardPens(member) {
  const colours = pensOf(member.name, member.service_id);
  $("cardPens").replaceChildren(penDots(colours), colours ? h("span", { lang: "ja" }, penWords(colours, member.service_id)) : "选应援色");
  $("cardPens").onclick = () => openLight(member.name, member.service_id);
}

/* ---------- the window as a light ---------- */

function openLight(name = "", world = app.world) {
  Object.assign(light, { world, side: "both", name: name || worldMembers().find((member) => pensOf(member.name))?.name || [...pensKnown(world).values()][0].name });
  if (!$("light").open) $("light").showModal();
  $("light").focus();
  drawLight();
  if (!pensOf(light.name, world)) void changePens();
}

/* The user's members first, then the others in the order of their generations. */
function lightPeople() {
  const own = app.members.filter((member) => member.service_id === light.world).map(({ name }) => ({ name, near: true }));
  const known = new Set(own.map(({ name }) => plainName(name)));
  if (!known.has(plainName(light.name))) known.add(plainName(light.name)) && own.push({ name: light.name });
  return [...own, ...[...pensKnown(light.world).values()].filter(({ name }) => !known.has(plainName(name)))];
}

function drawLight() {
  const { world, side } = light;
  const colours = pensOf(light.name, world) || ["white", "white"];
  const [left, right] = side === "first" ? [colours[0], colours[0]] : side === "second" ? [colours[1], colours[1]] : colours;
  $("lightGlow").style.setProperty("--left", PENS[left][0]);
  $("lightGlow").style.setProperty("--right", PENS[right][0]);
  const two = colours[0] !== colours[1];
  $("lightName").replaceChildren(h("b", { lang: "ja" }, light.name), h("span", { lang: "ja" }, penWords(side === "both" ? colours : [left], world)));
  $("lightSide").hidden = !two;
  $("lightSide").replaceChildren(...[["both", "两种颜色"], ["first", penName(colours[0], world)], ["second", penName(colours[1], world)]].map(([value, label]) =>
    h("button", { type: "button", "aria-pressed": String(side === value), onclick: () => { light.side = value; drawLight(); } }, label)));
  const list = $("lightPeople");
  const top = list.scrollTop;
  list.replaceChildren(...lightPeople().map(({ name, near }) => h("button", {
    type: "button", class: near ? "near" : "", "aria-pressed": String(plainName(name) === plainName(light.name)),
    onclick: () => { Object.assign(light, { name, side: "both" }); drawLight(); }
  }, penDots(pensOf(name, world)), h("span", { lang: "ja" }, name))));
  list.scrollTop = top;
  wakeLight();
}

function wakeLight() {
  window.clearTimeout(light.timer);
  $("light").classList.remove("alone");
  light.timer = window.setTimeout(() => {
    if (!$("lightBar").matches(":hover") && !$("dialog").open) $("light").classList.add("alone"); else if ($("light").open) wakeLight();
  }, LIGHT_IDLE);
}

function stepLight(step) {
  const people = lightPeople();
  const at = people.findIndex(({ name }) => plainName(name) === plainName(light.name));
  Object.assign(light, { name: people[(at + step + people.length) % people.length].name, side: "both" });
  drawLight();
  $("lightPeople").querySelector('[aria-pressed="true"]').scrollIntoView({ block: "nearest" });
}

function turnLight() {
  const colours = pensOf(light.name, light.world);
  if (!colours || colours[0] === colours[1]) return;
  light.side = { both: "first", first: "second", second: "both" }[light.side];
  drawLight();
}

async function changePens() {
  const { name, world } = light;
  const chosen = [...(pensOf(name, world) || ["white", "white"])];
  const usual = Object.keys(PENS).filter((colour) => PENS[colour][world === "hinatazaka" ? 2 : 1]);
  const row = (index) => h("div", { class: "pen-row", role: "group", "aria-label": index ? "右手" : "左手" },
    h("small", {}, index ? "右手" : "左手"), usual.map((colour) => h("button", {
      type: "button", style: `--pen:${PENS[colour][0]}`, "data-hint": penName(colour, world), "aria-label": penName(colour, world), "aria-pressed": String(chosen[index] === colour),
      onclick: (event) => {
        chosen[index] = colour;
        for (const other of event.currentTarget.parentElement.querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === event.currentTarget));
      }
    })));
  if (!await askDialog({ title: `${name}的应援色`, ok: "保存", body: [row(0), row(1), h("p", { class: "hint" }, "成员偶尔会换颜色，以本人和官网公布的为准。")] })) return;
  const own = ownPens();
  const key = plainName(name);
  const known = pensKnown(world).get(key)?.colours;
  if (known && known.join() === chosen.join()) delete own[`${world}:${key}`]; else own[`${world}:${key}`] = chosen;
  localStorage.setItem(PENS_STORAGE, JSON.stringify(own));
  drawLight();
  if ($("card").open) drawCardPens(card.member);
}

async function fillScreen() {
  const page = $("lightPage");
  try { await (document.fullscreenElement ? document.exitFullscreen() : page.requestFullscreen()); } catch { /* the window is all there is */ }
}

function connectLight() {
  $("lightClose").addEventListener("click", () => $("light").close());
  $("lightPens").addEventListener("click", () => void changePens());
  $("lightFull").addEventListener("click", () => void fillScreen());
  $("lightGlow").addEventListener("click", turnLight);
  $("light").addEventListener("close", () => {
    window.clearTimeout(light.timer);
    if (document.fullscreenElement) void document.exitFullscreen();
  });
  for (const name of ["pointermove", "pointerdown", "keydown"]) $("light").addEventListener(name, wakeLight);
  $("light").addEventListener("keydown", (event) => {
    if (event.target.closest("button") && (event.key === " " || event.key === "Enter")) return;
    const run = { " ": turnLight, Enter: turnLight, ArrowRight: () => stepLight(1), ArrowDown: () => stepLight(1), ArrowLeft: () => stepLight(-1), ArrowUp: () => stepLight(-1), f: fillScreen }[event.key];
    if (!run) return;
    event.preventDefault();
    void run();
  });
}
