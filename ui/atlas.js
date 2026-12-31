/* Everything this program can do, on one page: what it is called, where it is,
   and a click that leads there.  The search finds the same entries by their
   names.  Uses the helpers of the other files. */

/* Most of it belongs to a member: the one whose chat is open, or else the newest one. */
async function inChat(run) {
  const member = app.chat?.member || worldMembers()[0];
  if (!member) return toast("登录以后，这里才有成员", "error");
  await openChat(member);
  return run(member);
}

const toSetting = (tab, label) => () => {
  const found = finderSettings(plainName(label)).find((item) => plainName(item.label) === plainName(label));
  if (found) found.run();
  else goTo("settings", tab);
};

const toForward = (kind) => () => { goTo("settings", "forward"); showForward(kind); };

/* [icon, name, where it is, what a click does, other words for it] */
function atlasGroups() {
  const here = WORLDS[app.world].name;
  return [
    ["刚开始用", [
      ["slope", "新手教程", "设置 → 程序，最下面", () => openTour(), "帮助 怎么用 引导 说明 jiaocheng bangzhu xinshou help"]
    ]],
    ["官网 Message", [
      ["out", "打开官网 Message", "“消息”左上角的“打开官网”", () => openMessageSite(), "主页 网页 guanwang dakai"],
      ["chat", "某位成员在官网的聊天", "聊天右上角的 ⋯，或在成员上点右键", () => inChat(openOfficialChat), "网页 guanwang liaotian"],
      ["person", "管理订阅", "“设置 → 账号”，在登录按钮旁边", () => openMessageSite(app.world, "subscriptions"), "退订 续订 付款 扣款 取消 dingyue"]
    ]],
    ["看消息", [
      ["search", "搜索消息", "聊天右上角的放大镜，或 Ctrl+F", () => inChat(() => findInChat(true)), "sousuo zhao"],
      ["calendar", "按日期查找", "聊天右上角的 ⋯", () => inChat((member) => openDaysOf(member, today())), "riqi natian 哪天"],
      ["translate", "翻译、复制、收藏一条", "在那条消息上点右键", () => inChat(() => toast("在一条消息上点右键试试")), "fanyi fuzhi shoucang 稍后再看 未读"],
      ["photo", "几条消息做成图片", "聊天右上角的 ⋯", () => inChat(startPicking), "截图 分享 jietu tupian"],
      ["download", "一个月、一年的消息做成图片，打包成 ZIP", "聊天右上角的 ⋯，或“制图”右上角的“批量打包”。做好后能发到自己的 QQ", () => openPack({ kind: "messages", member: app.chat?.member }), "批量 导出 压缩包 翻译 全部 dabao daochu piliang zip"],
      ["text", "写信", "聊天右上角的 ⋯，中文写好翻成日语", () => inChat(writeLetter), "letter xiexin 寄信"],
      ["photo", "聊天背景", "聊天右上角的 ⋯", () => inChat((member) => openBackdrop(member)), "beijing 壁纸"],
      ["inbox", "补抓以前的消息和博客", "聊天右上角的 ⋯", () => inChat(openGather), "历史 全部 下载 收齐 bozhua lishi"]
    ]],
    ["照片", [
      ["photo", "相册", "回忆 → 相册", () => goTo("album"), "xiangce tupian"],
      ["desktop", "做壁纸", "放大照片后点右键，或在成员名片里", () => inChat((member) => openPoster({ member })), "桌面 日历 bizhi zhuomian"],
      ["history", "历代公式照", "点成员头像，在名片里", openLooksOfSomebody, "gongshizhao 以前"]
    ]],
    ["博客、新闻和日程", [
      ["blog", "博客", `${here}的全部博客，能翻译、收藏`, () => goTo("blog"), "boke"],
      ["studio", "博客长图", "制图 → 博客长图，或文章右上角的 ⋯", () => goTo("studio", "blog"), "changtu 官方样式"],
      ["download", "博客照片打包成 ZIP", "博客列表的 ⋯；只要一篇的，在那篇右上角的 ⋯", () => openPack({ kind: "blogs", member: app.chat?.member }), "原图 下载 导出 批量 dabao daochu xiazai zip"],
      ["calendar", "日程和提醒", "“新闻”最上面的“日程”", () => openPlan(), "richeng 演出 电视 tixing"]
    ]],
    ["回忆", [
      ["history", "那年今天", "回忆 → 那年今天", () => goTo("memories", "then"), "nanian"],
      ["steps", "足迹和年度回顾", "回忆 → 足迹", () => goTo("memories", "footprint"), "统计 niandu huigu tongji zuji"],
      ["heart", "收藏", "回忆 → 收藏", () => goTo("memories", "favorites"), "shoucang xihuan"],
      ["chat", "见面会 repo 和抽选提醒", "回忆 → 见面会", () => goTo("memories", "meets"), "咪咕力 miguli migu 抽票 报名"],
      ["live", "应援灯和应援色", "成员名片里的两种颜色", () => openLight(), "penlight yingyuan"]
    ]],
    ["接收和提醒", [
      ["inbox", "开机后在后台接收", "设置 → 接收和提醒", toSetting("receive", "开机后在后台接收"), "自启动 kaiji"],
      ["bell", "有新内容时提醒", "设置 → 接收和提醒，单个成员在聊天的 ⋯ 里关", toSetting("receive", "有新内容时提醒"), "通知 tongzhi"],
      ["quiet", "勿扰时段", "设置 → 接收和提醒", toSetting("receive", "勿扰时段"), "wurao 晚上"]
    ]],
    ["翻译", [
      ["translate", "翻译服务和 API Key", "设置 → 翻译", toSetting("translate", "翻译服务"), "deepseek openai miyao"],
      ["person", "成员叫法", "点成员头像，在名片里加减；或在设置 → 翻译里看全部", () => void openGlossary("names"), "缩写 昵称 爱称 别称 别名 外号 译名 中文名 jiaofa nicheng biecheng yiming"],
      ["text", "翻译词典", "设置 → 翻译", () => void openGlossary(), "专有名词 歌曲 节目 术语 cidian"],
      ["sound", "语音和视频的字幕", "在语音上点右键，选“听写成字幕”", toSetting("translate", "把语音和视频写成日文"), "zimu tingxie"]
    ]],
    ["转发和保存", [
      ["share", "转发到 QQ", "设置 → 转发 → QQ", toForward("qq"), "astrbot 机器人 jiqiren zhuanfa"],
      ["telegram", "转发到 Telegram", "设置 → 转发 → Telegram", toForward("telegram"), "tg zhuanfa"],
      ["disk", "保存位置", "设置 → 程序", toSetting("app", "保存位置"), "c盘 硬盘 文件夹 baocun"],
      ["history", "自动备份", "设置 → 程序", toSetting("app", "自动备份"), "每周 定期 beifen"],
      ["disk", "备份和搬家", "设置 → 程序", toSetting("app", "备份到一个文件"), "beifen huifu 换电脑"]
    ]]
  ];
}

/* "⋯" stands for the button that looks like it. */
const drawWhere = (text) => text.split("⋯").flatMap((part, at) => at ? [icon("more"), part] : [part]);

/* On a server there are no subtitles and nothing that belongs to Windows. */
const NOT_HOSTED = new Set(["语音和视频的字幕", "保存位置", "自动备份", "开机后在后台接收"]);
const isHere = ([, name]) => !hosted || !NOT_HOSTED.has(name);

const usesAtlas = ([, , , run]) => () => { $("atlas").close(); void run(); };

function openAtlas() {
  $("atlasGroups").replaceChildren(h("div", {}, atlasGroups().map(([name, entries]) => h("section", {}, h("h3", {}, name),
    entries.filter(isHere).map((entry) => h("button", { type: "button", onclick: usesAtlas(entry) },
      icon(entry[0]), h("span", {}, h("b", {}, entry[1]), h("small", {}, ...drawWhere(entry[2])))))))));
  if (!$("atlas").open) $("atlas").showModal();
  $("atlasGroups").scrollTop = 0;
  $("atlas").focus();
}

/* For the search: only what is not already among the places that match. */
function atlasFound(needle, taken) {
  return atlasGroups().flatMap(([, entries]) => entries.filter(isHere))
    .filter(([, name, , , words]) => !taken.has(plainName(name)) && (plainName(name).includes(needle)
      || (needle.length > 1 && words.split(" ").some((word) => plainName(word).startsWith(needle)))))
    .map(([sign, label, note, run]) => ({ icon: sign, label, note: note.replaceAll("⋯", "“更多”"), run: () => void run() }));
}

function connectAtlas() {
  $("atlasClose").addEventListener("click", () => $("atlas").close());
  $("atlas").addEventListener("click", (event) => { if (event.target === $("atlas")) $("atlas").close(); });
  $("openAtlas").addEventListener("click", openAtlas);
}
