/* Where everything is kept, moving it to another disk, and the user's own
   folder for photos.  Both are part of the settings of the program. */

const places = { data: null, photos: null, measured: false, timer: 0 };

const shell = () => window.pywebview?.api;
const diskOf = (path) => (/^([a-z]):/i.exec(path) ? `${path[0].toUpperCase()} 盘` : "磁盘");

async function askPlace(action = "", body = null) {
  places.data = body ? await post(`/api/data-folder/${action}`, body) : await localApi(`/api/data-folder${action}`);
  drawDataPlace();
  return places.data;
}

/* ---------- where the data is ---------- */

function drawDataPlace() {
  const { root, size, speech, free, disk, work, left, unfinished } = places.data;
  const busy = work?.state === "busy";
  $("dataFolder").textContent = root;
  $("dataFolder").title = root;
  $("dataSize").textContent = size === undefined ? "正在计算占用的空间…"
    : [`共 ${fileSize(size)}`, speech ? `其中字幕工具 ${fileSize(speech)}` : "", `${diskOf(root)}还剩 ${fileSize(free)}`].filter(Boolean).join(" · ");
  $("dataMeter").hidden = size === undefined;
  if (size !== undefined) {
    /* Even a small share of a large disk is to be seen. */
    $("dataMeter").style.setProperty("--others", `${Math.max(0, 100 * (1 - (free + size) / disk))}%`);
    $("dataMeter").style.setProperty("--ours", `${Math.max(0.6, 100 * size / disk)}%`);
  }
  $("changeDataFolder").disabled = Boolean(work && work.state !== "failed");

  const failed = work?.state === "failed";
  $("moveRow").hidden = !work && !unfinished;
  if (work || unfinished) {
    $("moveTitle").textContent = busy ? "正在搬到新位置" : work?.state === "done" ? "快好了，正在重新打开窗口…" : failed ? "没有搬成" : "上次没有搬完";
    $("moveState").textContent = busy
      ? `${work.to} · ${work.total ? `${fileSize(work.done)} / ${fileSize(work.total)}` : "正在清点文件…"}，可以照常使用`
      : work?.state === "done" ? work.to : `${failed ? `${work.error}。` : ""}数据还在现在的位置。${work?.to || unfinished}`;
    $("moveState").dataset.tone = failed ? "error" : "";
    $("moveProgress").hidden = !(busy || work?.state === "done");
    $("moveProgress").max = work?.total || 1;
    $("moveProgress").value = work?.state === "done" ? work.total || 1 : work?.done || 0;
    $("moveAgain").hidden = busy || work?.state === "done";
    $("moveStop").hidden = work?.state === "done";
    $("moveStop").textContent = busy ? "停止" : "不搬了";
  }

  $("leftRow").hidden = !left || busy;
  if (left) {
    $("leftState").textContent = `占 ${fileSize(left.size)}，看过没问题就可以删掉 · ${left.folders.join("、")}`;
  }
  window.clearTimeout(places.timer);
  if (busy) places.timer = window.setTimeout(() => void askPlace().catch(() => {}), 500);
}

async function changeDataFolder(chosen = "") {
  const folder = chosen || await shell().choose_folder();
  if (!folder) return;
  const found = await post("/api/data-folder/look", { folder });
  const caution = found.warning ? h("p", { class: "caution" }, found.warning) : null;
  const wanted = await askDialog(found.taken ? {
    title: "这里已经有数据了",
    body: [
      h("p", { class: "path" }, found.folder),
      h("p", {}, `里面有 ${found.messages.toLocaleString()} 条消息${found.members.length ? `（${found.members.slice(0, 3).join("、")}${found.members.length > 3 ? "等" : ""}）` : ""}。改用那里的数据后，窗口会重新打开；现在这里的不会动，到时可以一起带过去。`),
      caution
    ].filter(Boolean),
    ok: "改用那里的"
  } : {
    title: "搬到这里吗？",
    body: [
      h("div", { class: "from-to" }, h("p", { class: "path" }, places.data.root), icon("down"), h("p", { class: "path to" }, found.folder)),
      h("p", {}, `约 ${fileSize(found.size)}。搬的时候可以照常使用，搬好后窗口会自己重新打开。原来的那份先留着，由你来删。`),
      caution
    ].filter(Boolean),
    ok: "开始搬"
  });
  if (!wanted) return;
  await askPlace("move", { folder: found.folder });
  if (places.data.work?.state === "done" && !places.data.work.again) toast("请重新打开程序");
}

/* One step for whoever has never changed it, two choices for the others. */
function changePlaceMenu(event) {
  const button = event.currentTarget;
  const choose = () => void busy(button, () => changeDataFolder());
  if (places.data.is_usual) choose();
  else menuBelow(button, [{ label: "选别的文件夹…", run: choose }, { label: "搬回默认位置", run: () => void busy(button, () => changeDataFolder(places.data.usual)) }]);
}

async function clearLeft() {
  const { folders, size } = places.data.left;
  if (!await askDialog({
    title: "删掉原来的那份？",
    body: [...folders.map((folder) => h("p", { class: "path" }, folder)), h("p", {}, `会直接删除，腾出 ${fileSize(size)}。现在用的数据在 ${places.data.root}，不受影响。`)],
    ok: "删掉"
  })) return;
  await askPlace("clear", {});
  await askPlace("?measure=1");
  toast(`已删掉，腾出 ${fileSize(size)}`);
}

/* At the first start in the new place, or after a move that did not work out. */
async function tellMove() {
  const { moved, trouble, left, root } = await localApi("/api/data-folder");
  if (!moved && !trouble) return;
  void post("/api/data-folder/seen");
  if (trouble) {
    await askDialog({ title: "这次没有搬成", body: `${trouble}。数据还在原来的位置，什么都没有丢。可以到“设置 → 程序”里再试。`, ok: "知道了", cancel: false });
    return;
  }
  await askDialog({
    title: "搬好了",
    body: [h("p", { class: "path to" }, root), left ? h("p", {}, `以后都存在这里。原来的那份还留着，占 ${fileSize(left.size)}，看过没问题后，可以到“设置 → 程序”里删掉。`) : h("p", {}, "以后都存在这里。")],
    ok: "好的", cancel: false
  });
}

/* ---------- the folder for photos ---------- */

function drawPhotoFolder() {
  const { folder, ask, auto, trouble, done, total } = places.photos;
  $("photoFolder").textContent = folder;
  $("photoFolder").title = folder;
  $("saveStraight").checked = !ask;
  $("photoCopies").checked = auto;
  $("photoCopyState").textContent = !auto ? "成员发来新的照片和视频，就按名字分好放一份进去。选网盘的文件夹，手机上也能看"
    : trouble || (total ? `正在放进去：${done.toLocaleString()} / ${total.toLocaleString()}` : "成员发来新的照片和视频，就按名字分好放一份进去");
  $("photoCopyState").dataset.tone = auto && trouble ? "error" : "";
}

async function changePhotoFolder(values) {
  try {
    places.photos = await post("/api/photo-folder", values);
  } catch (error) {
    toast(error.message, "error");
  }
  drawPhotoFolder();
}

async function setPhotoCopies(on) {
  if (!on) return changePhotoFolder({ auto: false });
  const { waiting, size } = await localApi("/api/photo-folder?measure=1");
  const all = waiting > 0 && await askDialog({
    title: "以前的也放进去吗？",
    body: `这台电脑上已经存着 ${waiting.toLocaleString()} 张照片和视频的原文件，一共 ${fileSize(size)}。`,
    ok: "都放进去", cancel: "只放以后的"
  });
  await changePhotoFolder({ auto: true, all });
  return undefined;
}

/* ---------- both ---------- */

async function refreshPlaces() {
  if (!shell()?.choose_folder || $("folderGroup").offsetParent === null) return;
  const [, photos] = await Promise.all([places.data?.work?.state === "busy" ? null : askPlace(), localApi("/api/photo-folder")]);
  places.photos = photos;
  drawPhotoFolder();
  if (places.measured) return;
  places.measured = true;
  await askPlace("?measure=1");
}

function connectPlaces() {
  const on = (id, run, event = "click") => $(id).addEventListener(event, run);
  const tap = (id, run) => on(id, (event) => void busy(event.currentTarget, run));
  on("openDataFolder", () => void shell().open_data_folder());
  on("changeDataFolder", changePlaceMenu);
  tap("moveAgain", () => askPlace("move", { folder: places.data.unfinished || places.data.work.to }));
  tap("moveStop", () => askPlace("stop", {}));
  tap("clearLeft", clearLeft);
  on("openPhotoFolder", () => void shell().open_photo_folder());
  tap("changePhotoFolder", async () => {
    const folder = await shell().choose_folder();
    if (folder) await changePhotoFolder({ folder });
  });
  on("saveStraight", (event) => void changePhotoFolder({ ask: !event.target.checked }), "change");
  on("photoCopies", (event) => void setPhotoCopies(event.target.checked).catch((error) => { toast(error.message, "error"); drawPhotoFolder(); }), "change");
}
