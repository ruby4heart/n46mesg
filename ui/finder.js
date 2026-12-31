/* Ctrl+K: one field that leads to a member, a day, a page or a message.
   Uses the helpers of app.js. */

const FINDER_MESSAGES = 6;
const FINDER_MEMBERS = 5;

const finder = { items: [], active: 0, asked: 0 };
let kanji = {};

/* The same for every way to write a name, see names.py. */
const plainName = (text) => [...String(text).replace(/\s/g, "").toLowerCase()].map((letter) => kanji[letter] || letter).join("");
const nameMatches = (member, typed) => {
  const needle = plainName(typed);
  return plainName(member.name).includes(needle) || plainName(member.roman || "").includes(needle) || calledSo(member.name, typed) > 0;
};

/* What each member is called as well: かっきー, kakki, jsh.  See people.py, which makes this list
   and writes the words the same way. */
let nicknames = {};
let written = {};

const plainWord = (text) => {
  const plain = plainName(String(text).normalize("NFKC")).replace(/[ー〜～~・.·'’"\-_]/g, "")
    .replace(/[ァ-ヶ]/g, (letter) => String.fromCharCode(letter.charCodeAt(0) - 0x60))
    .replace(/./gu, (letter) => written[letter] || letter).replace(/(.)々/gu, "$1$1");
  return /^[\x20-\x7e]*$/.test(plain) ? plain.replace(/ou|oo|uu/g, (pair) => pair[0]) : plain;
};

/* 2 if a member is called exactly this, 1 if it is how one of the words begins. */
function calledSo(name, typed) {
  const wanted = plainWord(typed);
  if (!wanted) return 0;
  const words = nicknames[String(name).replace(/\s/g, "")] || [];
  /* 小樱 and 飞鸟酱 as well. */
  const bare = plainWord(String(typed).trim().replace(/(?:さん|ちゃん|さま|様|くん|酱|桑|宝宝|宝|chan)$/i, "").replace(/^[小阿](?=.)|^(.)(?=\1$)/u, ""));
  if (words.includes(wanted) || (bare && words.includes(bare))) return 2;
  const enough = /^[\x20-\x7e]*$/.test(wanted) ? 3 : 2;
  return Number(wanted.length >= enough && words.some((word) => word.startsWith(wanted)));
}

async function learnNicknames() {
  ({ members: nicknames, written } = await localApi("/api/known-as"));
}

/* "2025-9-12", "9月12日", "9/12", "2025年9月", "昨天" */
function parseDay(text) {
  const now = tokyo(Date.now()).day;
  const back = { 今天: 0, 昨天: 1, 前天: 2 }[text];
  if (back !== undefined) return { day: tokyo(Date.now() - back * 86400000).day };
  if (text === "去年今天") return parseDay(`${Number(now.slice(0, 4)) - 1}${now.slice(4)}`);
  const full = /^(?:(\d{4})\s*[-/.年]\s*)?(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?$/.exec(text);
  if (full) {
    const [, year, month, date] = full;
    const built = (wanted) => `${wanted}-${pad(Number(month))}-${pad(Number(date))}`;
    let day = built(year || now.slice(0, 4));
    if (!year && day > now) day = built(Number(now.slice(0, 4)) - 1);
    const real = new Date(`${day}T00:00:00Z`);
    return !Number.isNaN(real.getTime()) && real.toISOString().startsWith(day) && day <= now && day >= `${OLDEST_YEAR}` ? { day } : null;
  }
  const month = /^(\d{4})\s*[-/.年]\s*(\d{1,2})\s*月?$/.exec(text);
  if (month && Number(month[2]) >= 1 && Number(month[2]) <= 12) {
    const day = `${month[1]}-${pad(Number(month[2]))}`;
    return day <= now.slice(0, 7) && day >= `${OLDEST_YEAR}` ? { month: day } : null;
  }
  return null;
}

function finderPlaces() {
  const place = (label, name, words, run) => ({ icon: name, label, words, run });
  const receiving = Boolean(app.watch?.settings?.enabled);
  return [
    place("那年今天", "history", "nanianjintian", () => goTo("memories", "then")),
    place("收藏", "heart", "shoucang", () => goTo("memories", "favorites")),
    place("足迹", "steps", "zuji tongji", () => goTo("memories", "footprint")),
    place("见面会 repo", "chat", "咪咕力 miguli repo meet migu", () => goTo("memories", "meets")),
    place("首页", "home", "shouye", () => goTo("home")),
    place("消息", "chat", "xiaoxi", () => goTo("messages")),
    place("相册", "photo", "xiangce zhaopian", () => goTo("album")),
    place("历代公式照", "history", "lidai gongshizhao yiqian", () => void openLooksOfSomebody()),
    place("应援灯和应援色", "live", "yingyuan deng penlight sairiumu サイリウム ペンライト", () => openLight()),
    place("日历", "calendar", "rili zhengli", () => goTo("days")),
    place("博客", "blog", "boke blog", () => goTo("blog")),
    place("新闻", "news", "xinwen news", () => { site.view = "list"; goTo("news"); }),
    place("日程", "bell", "richeng jiezhi", () => openPlan()),
    place("下一位未读", "chat", "xiayiwei weidu", () => void readNext()),
    place("制图", "studio", "zhitu", () => goTo("studio")),
    place("打开官网 Message", "out", "guanwang yuanwangye message dakai 主页 网页", () => void openMessageSite()),
    place("成员叫法", "person", "jiaofa aicheng nicheng suoxie biecheng yiming 爱称 昵称 别称 别名 缩写 译名 中文名", () => void openGlossary("names")),
    place("全部功能", "slope", "gongneng yilan bangzhu help 帮助 怎么 在哪", openAtlas),
    place(`切换到${WORLDS[WORLDS[app.world].other].name}`, "split", "qiehuan rixiangban naimuban", () => setWorld(WORLDS[app.world].other)),
    place(receiving ? "停止自动接收" : "开始自动接收", "inbox", "jieshou", () => void setReceiving(!receiving)),
    ...[...document.querySelectorAll('[data-tabs="settings"] button')].map((button) =>
      place(`设置：${button.querySelector("b").textContent}`, "settings", "shezhi", () => goTo("settings", button.dataset.tab)))
  ];
}

/* Other words under which people look for a setting. */
const SETTING_WORDS = {
  外观: "深色 夜间 主题 waiguan shense dark", 开屏画面: "启动 kaiping", 你的昵称: "名字 称呼 nicheng mingzi",
  保存位置: "数据 文件夹 硬盘 c盘 baocun weizhi", 存出的照片: "图片 文件夹 tupian", 备份到一个文件: "恢复 搬家 beifen huifu",
  成员叫法: "昵称 爱称 别称 别名 缩写 外号 译名 中文名 nicheng aicheng biecheng suoxie yiming", 翻译词典: "固定译法 专有名词 歌曲 节目 用词 术语 yifa cidian",
  自动备份: "定期 每周 zidong beifen", "有新内容时提醒": "通知 tongzhi tixing", 勿扰时段: "免打扰 wurao", 翻译服务: "fanyi deepseek openai", "API Key": "密钥 miyao",
  成员消息: "接收 jieshou", 开机后在后台接收: "自启动 kaiji qidong", 自动保持登录: "登录 denglu", 把语音和视频写成日文: "字幕 听写 zimu"
};

/* Every setting that can be seen, read from the page itself. */
function finderSettings(needle) {
  return [...document.querySelectorAll('[data-tab-of="settings"] .setting-name')].flatMap((name) => {
    const row = name.closest(".setting");
    const page = name.closest("[data-tab-of]");
    const hidden = row?.closest("[hidden]");
    if (!row || (hidden !== page && page.contains(hidden))) return [];
    const { tab } = page.dataset;
    const label = name.querySelector("b") ? row.closest(".group").querySelector("h2").textContent : name.firstChild.textContent.trim();
    const words = `${SETTING_WORDS[label] || ""} ${plainName(label)}`.toLowerCase();
    const said = needle.length > 1 && [...name.children, ...row.querySelectorAll("option, .segmented button")].some((part) => plainName(part.textContent).includes(needle));
    if (!plainName(label).includes(needle) && !(needle.length > 1 && words.split(" ").some((word) => word.startsWith(needle))) && !said) return [];
    return [{ icon: "settings", label, note: document.querySelector(`[data-tabs="settings"] [data-tab="${tab}"] b`).textContent, run: () => showSetting(row, tab) }];
  });
}

function showSetting(row, tab) {
  goTo("settings", tab);
  const fold = row.closest("details");
  if (fold) fold.open = true;
  row.scrollIntoView({ block: "center" });
  row.classList.remove("pointed");
  void row.offsetWidth; /* so that it lights up again */
  row.classList.add("pointed");
}

function finderMember(member) {
  return {
    face: member, label: member.name, japanese: true,
    note: member.unread ? `${member.unread} 条未读` : `${member.count} 条消息`,
    run: () => { setWorld(member.service_id); void openChat(member); }
  };
}

/* Somebody whose messages are not here still has a blog. */
function finderOthers(text) {
  const here = new Set(app.members.map(({ name }) => flatName(name)));
  return wording.members.filter((member) => !here.has(flatName(member.name)) && nameMatches(member, text))
    .sort((a, b) => calledSo(b.name, text) - calledSo(a.name, text) || Number(a.left) - Number(b.left))
    .map(({ name, zh, service, left }) => ({
      face: { name }, label: name, japanese: true, note: `${zh}${left ? " · 已毕业" : ""} · 看博客`, run: () => openBlogOf(name, service)
    }));
}

function finderDay({ day, month }) {
  return {
    icon: "calendar", label: day ? niceDay(day) : `${month.slice(0, 4)}年${Number(month.slice(5))}月`,
    note: "看这一天",
    run: () => {
      Object.assign(days, { day: day || days.day, month: month || day.slice(0, 7), query: "", group: "" });
      $("daysSearch").value = "";
      goTo("days");
    }
  };
}

/* The part of the text around the words, with the words marked. */
function excerpt(message, needle) {
  const texts = [message.text, message.translation_zh].map((text) => personalText(text).replace(/\s+/g, " "));
  const text = texts.find((item) => item.toLowerCase().includes(needle)) || texts[0];
  const at = text.toLowerCase().indexOf(needle);
  if (at < 0) return [text.slice(0, 60)];
  const start = Math.max(0, at - 16);
  return [
    `${start ? "…" : ""}${text.slice(start, at)}`, h("mark", {}, text.slice(at, at + needle.length)),
    text.slice(at + needle.length, at + needle.length + 60)
  ];
}

function finderMessage(message, needle) {
  const member = memberName(message);
  return {
    face: member, label: excerpt(message, needle), japanese: true,
    note: `${member?.name || ""} · ${shortTime(message.published_at)}`,
    run: () => void openChat(member, message.id)
  };
}

function finderArticle(article) {
  return {
    icon: article.kind, label: articleTitle(article), japanese: !article.title_zh,
    note: [article.kind === "blog" ? article.member_name : article.category_name, articleShortDate(article)].join(" · "),
    run: () => visitArticle(article)
  };
}

function finderMeets(text) {
  const needle = text.toLowerCase();
  const has = (words) => words && words.toLowerCase().includes(needle);
  return meets.list.map((meet) => {
    const line = wordsIn(meet).find(({ text: words, zh }) => has(words) || has(zh));
    return line || has(meet.note) || has(meet.event) ? { meet, words: line || { text: has(meet.note) ? meet.note : meet.event } } : null;
  }).filter(Boolean).slice(0, 4).map(({ meet, words }) => ({
    face: { name: meet.member, avatar_url: faceUrl(meet.member) }, label: excerpt({ text: words.text, translation_zh: words.zh || "" }, needle), japanese: true,
    note: `见面会 · ${plainDay(meet.day)}`, run: () => void visitMeet(meet.id)
  }));
}

function finderGroups(text) {
  const needle = plainName(text);
  if (!needle) {
    return [
      ["成员", [...worldMembers()].sort((a, b) => Number(b.unread > 0) - Number(a.unread > 0)).slice(0, 4).map(finderMember)],
      ["去哪里", [...finderPlaces().slice(0, 2), finderPlaces().find(({ label }) => label === "全部功能")]]
    ];
  }
  const members = [...app.members].sort((a, b) => Number(b.service_id === app.world) - Number(a.service_id === app.world));
  const day = parseDay(text);
  const places = finderPlaces().filter(({ label, words }) =>
    plainName(label).includes(needle) || (needle.length > 1 && words.split(" ").some((word) => word.startsWith(needle)))).slice(0, 4);
  const settings = finderSettings(needle).slice(0, 4);
  const taken = new Set([...places, ...settings].map(({ label }) => plainName(label)));
  return [
    ["日期", day ? [finderDay(day)] : []],
    ["成员", [...members.filter((member) => nameMatches(member, text)).sort((a, b) => calledSo(b.name, text) - calledSo(a.name, text)).map(finderMember),
      ...(needle.length > 1 ? finderOthers(text) : [])].slice(0, FINDER_MEMBERS)],
    ["去哪里", places],
    ["功能", atlasFound(needle, taken).slice(0, 4)],
    ["设置", settings]
  ];
}

function drawFinder(groups) {
  finder.items = groups.flatMap(([, items]) => items);
  finder.active = 0;
  let index = 0;
  $("finderList").replaceChildren(...groups.filter(([, items]) => items.length).flatMap(([name, items]) => [
    h("h3", {}, name),
    ...items.map((item) => {
      const position = index++;
      return h("button", {
        type: "button", role: "option", id: `found${position}`, tabIndex: -1,
        onmousemove: () => markFound(position), onclick: () => useFound(position)
      },
        item.face !== undefined ? avatar(item.face?.avatar_url, item.face?.name) : h("span", { class: "found-icon" }, icon(item.icon)),
        h("span", { class: "found-label", lang: item.japanese ? "ja" : null }, item.label),
        item.note ? h("small", {}, item.note) : null);
    })
  ]));
  if (!finder.items.length) $("finderList").replaceChildren(h("p", { class: "timeline-note" }, "没有找到"));
  markFound(0);
}

function markFound(position) {
  finder.active = position;
  $("finderList").querySelectorAll("button").forEach((button, index) => {
    button.setAttribute("aria-selected", String(index === position));
  });
  const active = $(`found${position}`);
  if (active) $("finderInput").setAttribute("aria-activedescendant", active.id);
  else $("finderInput").removeAttribute("aria-activedescendant");
  active?.scrollIntoView({ block: "nearest" });
}

function useFound(position) {
  const item = finder.items[position];
  if (!item) return;
  $("finder").close();
  item.run();
}

/* When nothing was found, it may be a name for somebody that is not known here. */
function finderUnknown(typed) {
  return ["没有找到", [{ icon: "plus", label: `把“${typed}”加成一位成员的叫法`, note: "以后就找得到", run: () => void openGlossary("names", { add: typed }) }]];
}

async function runFinder() {
  const text = $("finderInput").value.trim();
  const asked = ++finder.asked;
  const groups = finderGroups(text);
  drawFinder(groups);
  if ([...text].length < 2 || parseDay(text)) return;
  await new Promise((resolve) => window.setTimeout(resolve, 180));
  if (asked !== finder.asked) return;
  try {
    const query = new URLSearchParams({ service: app.world, q: text, limit: FINDER_MESSAGES });
    const [data, articles] = await Promise.all([localApi(`/api/library/messages?${query}`), findArticles(text), meetsLoaded()]);
    const met = finderMeets(text);
    if (asked !== finder.asked) return;
    if (!(data.total || articles.length || met.length)) {
      if (!finder.items.length) drawFinder([finderUnknown(text)]);
      return;
    }
    const { active } = finder;
    const found = data.messages.reverse().map((message) => finderMessage(message, text.toLowerCase()));
    if (data.total > found.length) {
      found.push({
        icon: "search", label: `查看全部 ${data.total} 条`,
        run: () => { days.group = ""; days.query = $("daysSearch").value = text; goTo("days"); }
      });
    }
    drawFinder([...groups, ["见面会", met], ["博客和新闻", articles.map(finderArticle)], ["消息", found]]);
    markFound(active);
  } catch (error) {
    toast(error.message, "error");
  }
}

function openFinder() {
  if (document.querySelector("dialog[open]")) return;
  $("finderInput").value = "";
  $("finder").showModal();
  void runFinder();
}

function connectFinder() {
  void localApi("/ui/kanji.json").then((table) => { kanji = table; }).catch(() => {});
  void learnNicknames().catch(() => {});
  $("openFinder").addEventListener("click", openFinder);
  $("finderInput").addEventListener("input", () => void runFinder());
  $("finder").addEventListener("mousedown", (event) => { if (event.target === $("finder")) $("finder").close(); });
  $("finder").addEventListener("keydown", (event) => {
    if (event.isComposing) return; /* the keys belong to the input method */
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    const count = finder.items.length;
    if (step && count) markFound((finder.active + step + count) % count);
    else if (event.key === "Enter") useFound(finder.active);
    else if (event.ctrlKey && event.key.toLowerCase() === "k") $("finder").close();
    else return;
    event.preventDefault();
    event.stopPropagation(); /* the page would open it again */
  });
}
