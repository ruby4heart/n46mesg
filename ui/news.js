/* After an update, once: whether anybody has to sign in again, and what is new. */

const NEWS = [
  ["translate", "词库可以联网更新", "译名、叫法和用语一直用最新的，不用等软件更新。在“设置 → 翻译 → 联网词库”填上服务器的地址；自己改过的不受影响"],
  ["pen", "“饭撒”“C位”“完售”留着了", "粉丝通用的说法照用，不再换掉。アイドル还是译成“偶像”"],
  ["blog", "博客往下翻，一直到第一篇", "列表拉到底会自动从官网接着读更早的，不再停在最近几十篇。只看一位成员时也一样"],
  ["translate", "日文和中文，一行对一行", "打开一篇博客，选“双语”，每句日文下面就是中文；也可以只看译文或原文"],
  ["pen", "博客的译文可以直接改", "点“编辑”，标题和每一行都能改，自己存好；没有翻译的也能自己写。改坏了，随时恢复自动译文"],
  ["photo", "博客长图重新做过", "预览能一直翻到最后，点哪一行就改哪一行。文字和照片一处不少，一张放不下就接着存下一张；还能选几篇一起存"],
  ["share", "打包好的 ZIP，直接发到 QQ", "做好后点“发到 QQ”，只发到自己的私聊，太大时自动分成几个。在 QQ 里发“/46 打包 名字 12月”，机器人会做好博客照片的 ZIP 发回来"],
  ["photo", "一个月、一年的消息，一键做成图片", "按日期一天一张，带译文，保持 Message 的样子，最后打包成一个 ZIP。在聊天右上角的 ⋯，或“制图”的“批量打包”"],
  ["blog", "博客照片一键打包", "一位成员或全部成员、一段时间或全部的博客，都取官网原图，存成一个 ZIP。在博客列表的 ⋯"],
  ["home", "这一版专门找问题、修问题", "语音播到一半不会没了按钮；过了零点，日程和日历自己换到新的一天；小窗口里的日历也显示完整"],
  ["inbox", "放在服务器上的，手机上也好用了", "每一页都放得下、回得去；只看成员列表，不会把消息当成已读"],
  ["photo", "右键复制照片，不再挡住画面", "菜单短了，贴着鼠标出现。在博客的照片上点右键就能复制和保存；点菜单旁边只会关掉菜单"],
  ["person", "中文译名照官网改正，叫法可以直接加减", "点成员的头像，在名片里点 × 删掉，点“加叫法”添加；中文名也能改成自己习惯的"],
  ["inbox", "可以放到自己的服务器上 24 小时运行", "电脑关着也马上收到，发到 Telegram 或 QQ。装法在“设置 → 程序 → 24 小时运行”"],
  ["chat", "“咪咕力”改叫“见面会”", "还在“回忆”里，记录都在原处"],
  ["share", "转发到 QQ 的，要重新装一次插件", "在“设置 → 转发 → QQ”里保存插件文件，再到 AstrBot 里安装。不用 QQ 的不用管"]
];

function loginNews(world) {
  const item = set.accounts?.services?.[world] || {};
  const state = accountState(world);
  if (!item.signed_in) return null;
  const sure = ["ready", "retrying", "disabled"].includes(item.state) && item.works;
  return h("div", { class: `news-login ${state.bad ? "bad" : sure ? "sure" : ""}`, "data-world": world },
    worldMark(world),
    h("span", {}, h("b", {}, WORLDS[world].name),
      h("small", {}, state.bad ? `需要重新登录一次：${state.note || "以前的登录已经失效"}` : sure ? "登录还在，不用重新登录" : state.waiting ? state.text : "正在确认登录…")),
    state.bad ? h("button", { class: "btn", type: "button", onclick: () => void signIn(world) }, "登录") : null);
}

async function tellUpdate() {
  const { before, version, mended, lost_key: lostKey } = await localApi("/api/app/updated");
  if (old.open || guide.open) return;
  if (mended.length) {
    await askDialog({
      title: "修好了一处损坏",
      body: `${mended.join("、")}的文件坏了，多半是因为突然断电。已经换回最近一天的备份，没有备份的会重新开始；坏掉的文件也还留着。`,
      ok: "知道了", cancel: false
    });
    if (!before) void post("/api/app/updated").catch(() => {});
  }
  if (lostKey) toast("翻译的 API Key 在这台电脑上读不出来，请重新填一次", "", { label: "去填写", run: () => goTo("settings", "translate") });
  if (!before) return;
  const logins = h("div", { class: "news-logins" });
  const draw = () => logins.replaceChildren(...Object.keys(WORLDS).map(loginNews).filter(Boolean));
  draw();
  const timer = window.setInterval(() => void refreshAccounts().then(draw).catch(() => {}), 1500);
  await askDialog({
    title: `已经更新到 ${version}`,
    body: [logins, h("ul", { class: "news-list" }, ...NEWS.map(([sign, title, text]) =>
      h("li", {}, icon(sign), h("span", {}, h("b", {}, title), h("small", {}, text)))))],
    ok: "开始用", cancel: false
  });
  window.clearInterval(timer);
  void post("/api/app/updated").catch(() => {});
}
