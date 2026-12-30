/* Backups: one file whenever it is wanted, a copy that makes itself every week,
   and the way back from either.  Part of the settings of the program. */

const weekly = { now: null, timer: 0 };

const plainSize = (bytes) => (bytes < 1e6 ? "不到 1 MB" : bytes < 1e9 ? `约 ${Math.round(bytes / 1e6)} MB` : `约 ${(bytes / 1e9).toFixed(1)} GB`);

/* ---------- one file ---------- */

async function saveBackup() {
  const sizes = await localApi("/api/backup");
  const all = h("input", { type: "checkbox" });
  const wanted = await askDialog({
    title: "备份到一个文件",
    body: [
      h("p", {}, `包括全部消息、博客、收藏、小图和设置，大小${plainSize(sizes.small)}。登录、API Key 和机器人的 Token 不会放进去。`),
      sizes.originals ? h("label", { class: "checkline" }, all, h("span", {}, `连同原图、视频和语音（另外${plainSize(sizes.originals)}）`)) : null
    ].filter(Boolean),
    ok: "备份"
  });
  if (!wanted) return;
  const query = new URLSearchParams({ nickname: app.nickname });
  if (all.checked) query.set("originals", "1");
  toast("正在整理备份文件…");
  saveFile(`/api/backup/file?${query}`, "sakamichimsg-backup.zip");
}

/* ---------- the way back ---------- */

async function restoreBackup(file) {
  if (!await askDialog({
    title: "从备份恢复",
    body: `把“${file.name}”里的内容加进来。这台电脑上已有的消息和收藏都会保留，设置会换成备份里的。`,
    ok: "恢复"
  })) return;
  await bringBack(async () => {
    const response = await fetch("/api/backup/restore", { method: "POST", body: file });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    return result;
  });
}

async function restoreFolder() {
  const chosen = await shell().choose_folder();
  if (!chosen) return;
  const found = await post("/api/backup/look", { folder: chosen });
  if (!await askDialog({
    title: "从自动备份恢复",
    body: [
      h("p", { class: "path" }, found.folder),
      h("p", {}, `最近一份是 ${savedDay(found.created)}存的，有 ${(found.messages || 0).toLocaleString()} 条消息。照片和语音会一起带回来。`),
      h("p", {}, "这台电脑上已有的消息和收藏都会保留，设置会换成备份里的。")
    ],
    ok: "恢复"
  })) return;
  await bringBack(() => post("/api/backup/restore-folder", { folder: chosen }));
}

async function bringBack(read) {
  toast("正在恢复，请稍等…");
  const looking = window.setInterval(() => void drawBringingBack().catch(() => {}), 700);
  await busy($("backupRestore"), async () => {
    const result = await read();
    if (result.nickname && !app.nickname) setNickname(result.nickname);
    app.watch = await localApi("/api/watch/status");
    await refreshLibrary();
    await refreshSite(true);
    await refreshSettings();
    const again = [app.connected.length ? "" : "登录账号", ...result.again.map((name) => (name === "翻译" ? "填写翻译的 API Key" : `连接 ${name}`))].filter(Boolean);
    await askDialog({
      title: "恢复好了",
      body: [
        h("p", {}, `新加进来 ${result.messages} 条消息、${result.articles} 篇文章和 ${result.files} 个文件。`),
        result.beside ? h("p", {}, "照片和语音存在这个文件旁边。再点一次“从备份恢复”，选“自动备份的文件夹…”，就能一起带回来。") : null,
        again.length ? h("p", {}, `还需要重新${again.join("、")}。`) : null
      ].filter(Boolean),
      ok: "好的", cancel: false
    });
  }).finally(() => {
    window.clearInterval(looking);
    $("backupState").textContent = BACKUP_WORDS;
  });
}

const BACKUP_WORDS = "消息、收藏和设置，不包括登录和 API Key";

async function drawBringingBack() {
  const { work } = await localApi("/api/backup/auto");
  if (work.state === "back" && $("backupRestore").disabled) {
    $("backupState").textContent = work.total ? `正在带回照片和语音：${fileSize(work.done)} / ${fileSize(work.total)}` : "正在带回消息和设置…";
  }
}

function restoreMenu(event) {
  const file = () => $("backupFile").click();
  if (!shell()?.choose_folder) file();
  else menuBelow(event.currentTarget, [
    { label: "选一个备份文件…", run: file },
    { label: "选自动备份的文件夹…", run: () => void busy($("backupRestore"), restoreFolder) }
  ]);
}

/* ---------- every week ---------- */

/* "今天", or the day with its year only if that is another one. */
function savedDay(moment) {
  const day = new Date(moment);
  if (day.toDateString() === new Date().toDateString()) return "今天";
  return `${day.getFullYear() === new Date().getFullYear() ? "" : `${day.getFullYear()}年`}${dayHere(moment)}`;
}

function weeklyWords({ work, trouble, last, soon, same_disk: together, keep }) {
  const before = last ? `上次存好：${savedDay(last)}` : "";
  if (work.state === "pictures" && work.total) return [`正在存照片和语音：${fileSize(work.done)} / ${fileSize(work.total)}，可以照常使用`];
  if (work.state === "messages") return ["正在存消息和设置…"];
  if (trouble) return [[trouble, before].filter(Boolean).join("。"), "error"];
  if (work.state === "back") return ["正在恢复"];
  if (work.state || soon) return ["正在清点文件…"];
  if (together) return [`${before}。和数据在同一块硬盘上，硬盘坏了会一起丢`, "warn"];
  return [`${before} · 每周一次，留最近 ${keep} 份`];
}

function drawWeekly() {
  const { on, folder, work, soon } = weekly.now;
  $("autoBackup").checked = on;
  $("autoBackupPlace").hidden = !on;
  $("autoBackupFolder").textContent = folder;
  $("autoBackupFolder").title = folder;
  const [words, tone = ""] = weeklyWords(weekly.now);
  $("autoBackupState").textContent = words;
  $("autoBackupState").dataset.tone = tone;
  const running = on && Boolean(work.state || soon);
  $("autoBackupProgress").hidden = !(running && work.total);
  $("autoBackupProgress").max = work.total || 1;
  $("autoBackupProgress").value = work.done || 0;
  window.clearTimeout(weekly.timer);
  if (running) weekly.timer = window.setTimeout(() => void refreshWeekly().catch(() => {}), 700);
}

async function refreshWeekly() {
  if (!shell()?.choose_folder || $("autoBackupRows").offsetParent === null) return;
  weekly.now = await localApi("/api/backup/auto");
  drawWeekly();
}

async function changeWeekly(values) {
  weekly.now = await post("/api/backup/auto", values);
  drawWeekly();
}

/* The place, what goes there, and how much it is; nothing is made before the answer. */
async function chooseWeekly() {
  const chosen = await shell().choose_folder();
  if (!chosen) return false;
  const found = await post("/api/backup/auto/look", { folder: chosen });
  const all = h("input", { type: "checkbox", checked: weekly.now.originals });
  const moved = weekly.now.on && weekly.now.folder && weekly.now.folder !== found.folder;
  const wanted = await askDialog({
    title: "每周备份到这里",
    body: [
      h("p", { class: "path to" }, found.folder),
      h("p", {}, `第一次存全部内容，${plainSize(found.small)}。以后每周只加新的照片和语音，不占用多少时间，可以照常使用。`),
      found.originals ? h("label", { class: "checkline" }, all, h("span", {}, `连同原图、视频和语音（另外${plainSize(found.originals)}）`)) : null,
      found.same_disk ? h("p", { class: "caution" }, "这里和数据在同一块硬盘上，硬盘坏了会一起丢。选移动硬盘或会同步到网盘的文件夹更稳妥。") : null,
      h("p", { class: "hint" }, `登录、API Key 和机器人的 Token 不会放进去。${moved ? "原来那里的备份会留着。" : ""}`)
    ].filter(Boolean),
    ok: "开始备份"
  });
  if (wanted) await changeWeekly({ folder: chosen, on: true, originals: found.originals ? all.checked : weekly.now.originals });
  return wanted;
}

async function setWeekly(on) {
  try {
    if (!on) {
      await changeWeekly({ on: false });
      toast("以后不再自动备份，已经存好的都留着");
    } else if (weekly.now.folder) await changeWeekly({ on: true });
    else await chooseWeekly();
  } catch (error) {
    toast(error.message, "error");
  }
  drawWeekly();
}

function weeklyMenu(event) {
  const button = event.currentTarget;
  const { originals, work, soon } = weekly.now;
  menuBelow(button, [
    { label: "现在备份一次", disabled: Boolean(work.state || soon), run: () => void busy(button, () => changeWeekly({ now: true })) },
    { label: "换一个文件夹…", run: () => void busy(button, chooseWeekly) },
    "-",
    { label: "连同原图、视频和语音", checked: originals, run: () => void busy(button, () => changeWeekly({ originals: !originals })) }
  ]);
}

function connectBackup() {
  const on = (id, run, event = "click") => $(id).addEventListener(event, run);
  $("backupState").textContent = BACKUP_WORDS;
  on("backupSave", () => void busy($("backupSave"), saveBackup));
  on("backupRestore", restoreMenu);
  on("backupFile", () => {
    const [file] = $("backupFile").files;
    $("backupFile").value = "";
    if (file) void restoreBackup(file);
  }, "change");
  on("autoBackup", (event) => void setWeekly(event.target.checked), "change");
  on("openBackupFolder", () => void shell().open_backup_folder());
  on("changeAutoBackup", weeklyMenu);
}
