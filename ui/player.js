/* Plays one voice message after the other while the user does something else.
   A small bar at the bottom of every page; the players inside the messages stay
   as they are.  Uses the helpers of app.js. */

const SPEEDS = [0.75, 1, 1.25, 1.5, 2];
const SPEED_STORAGE = "sakamichimsg-voice-speed";
const QUEUE_PAGE = 200;
const SLEEP_MINUTES = [15, 30, 60];
const FADE_SECONDS = 10;

/* "until" is when it falls silent by itself: a moment, or "end" for the end of this voice. */
const player = { audio: null, queue: [], index: -1, scope: null, more: false, until: null };

/* This voice and the ones after it.  In a chat those are the newer ones; the
   album shows the newest first and is played in that order.  Without a group it
   goes through all members. */
async function playVoices(message, { group = message.group_id, newestFirst = false } = {}) {
  const scope = { service: message.service_id, group: Number(group) || 0, newestFirst };
  Object.assign(player, { queue: [message], index: 0, scope, more: false });
  playCurrent();
  try {
    const { messages, more } = await loadVoices(scope, "around", message.id);
    if (player.scope !== scope) return;
    Object.assign(player, { queue: messages, index: messages.findIndex((item) => item.id === message.id), more });
    drawPlayer();
  } catch (error) {
    toast(error.message, "error");
  }
}

async function loadVoices({ service, group, newestFirst }, where, id) {
  const query = new URLSearchParams({ service, kind: "audio", limit: QUEUE_PAGE, [where]: id });
  if (group) query.set("group", group);
  const data = await localApi(`/api/library/messages?${query}`);
  return newestFirst
    ? { messages: data.messages.reverse(), more: data.has_older }
    : { messages: data.messages, more: data.has_newer };
}

function playCurrent() {
  const message = player.queue[player.index];
  const { audio } = player;
  audio.src = message.file_url;
  audio.loop = false;
  audio.playbackRate = Number(localStorage.getItem(SPEED_STORAGE)) || 1;
  $("player").hidden = false;
  document.body.classList.add("with-player");
  $("playerLines").dataset.shown = "";
  drawPlayer();
  laterDone(message);
  void listenAhead();
  audio.play().catch((error) => {
    if (error.name !== "AbortError") toast("这条语音无法播放，可能需要登录后联网读取", "error");
  });
}

async function stepVoice(direction) {
  const next = player.index + direction;
  if (next >= player.queue.length && player.more) {
    const { scope } = player;
    const { messages, more } = await loadVoices(scope, scope.newestFirst ? "before" : "after", player.queue.at(-1).id);
    if (scope !== player.scope) return;
    player.queue.push(...messages);
    player.more = more;
  }
  if (!player.queue[next]) return;
  player.index = next;
  playCurrent();
}

function drawPlayer() {
  const message = player.queue[player.index];
  const member = memberName(message);
  const when = `${dayLabel(message.published_at)} ${tokyo(message.published_at)?.time || ""}`;
  const face = avatar(member?.avatar_url, member?.name);
  face.id = "playerFace";
  $("playerFace").replaceWith(face);
  $("playerName").textContent = member?.name || "";
  $("playerTime").textContent = when;
  $("playerPrevious").disabled = player.index <= 0;
  $("playerNext").disabled = player.index >= player.queue.length - 1 && !player.more;
  drawPlayerWay();
  drawPlayerLines();
  document.querySelectorAll(".tile.sound").forEach((tile) => {
    tile.classList.toggle("playing", tile.dataset.message === String(message.id));
  });
  if (!navigator.mediaSession) return;
  /* The media keys of the keyboard, and the panel that Windows shows for them. */
  navigator.mediaSession.metadata = new MediaMetadata({
    title: when, artist: member?.name || "", artwork: member ? [{ src: member.avatar_url }] : []
  });
}

function drawPlayerWay() {
  const { audio, until } = player;
  const left = until === "end" ? "听完就停" : until ? `${Math.max(1, Math.ceil((until - Date.now()) / 60000))} 分钟` : "";
  const text = [`${audio.playbackRate}×`, audio.loop ? "反复" : "", left].filter(Boolean).join(" · ");
  if ($("playerSpeed").textContent !== text) $("playerSpeed").textContent = text;
}

function stopLater(until) {
  Object.assign(player, { until });
  player.audio.volume = 1;
  drawPlayerWay();
}

/* For falling asleep: it grows quiet first, and then stops. */
function sleepySound() {
  if (!player.until || player.until === "end") return;
  const left = (player.until - Date.now()) / 1000;
  if (left <= 0) {
    player.audio.pause();
    stopLater(null);
  } else {
    player.audio.volume = Math.min(1, left / FADE_SECONDS);
    drawPlayerWay();
  }
}

function playerWays() {
  const { audio, until } = player;
  return [
    ...SPEEDS.map((speed) => ({
      label: speed === 1 ? "正常速度" : `${speed} 倍`, checked: audio.playbackRate === speed,
      run: () => {
        localStorage.setItem(SPEED_STORAGE, String(speed));
        audio.playbackRate = speed;
        drawPlayer();
      }
    })),
    "-",
    { label: "反复听这条", checked: audio.loop, run: () => { audio.loop = !audio.loop; drawPlayerWay(); } },
    "-",
    { label: "听完这条就停", checked: until === "end", run: () => { audio.loop = false; stopLater("end"); } },
    ...SLEEP_MINUTES.map((minutes) => ({ label: `${minutes} 分钟后停`, run: () => stopLater(Date.now() + minutes * 60000) })),
    until && { label: "取消定时", run: () => stopLater(null) }
  ];
}

function closePlayer() {
  player.audio.pause();
  player.audio.removeAttribute("src");
  player.audio.volume = 1;
  Object.assign(player, { queue: [], index: -1, scope: null, more: false, until: null });
  $("player").hidden = true;
  document.querySelectorAll(".tile.playing").forEach((tile) => tile.classList.remove("playing"));
  document.body.classList.remove("with-player", "with-lines");
  if (navigator.mediaSession) navigator.mediaSession.metadata = null;
}

function connectPlayer() {
  const audio = player.audio = h("audio", { preload: "auto" });
  const { button, seek, time } = transport(audio);
  button.className = "player-play";
  $("playerPrevious").after(button);
  $("playerSeek").replaceWith(seek);
  $("playerClock").replaceWith(time);
  const step = (direction) => () => void stepVoice(direction).catch((error) => toast(error.message, "error"));
  audio.addEventListener("ended", () => (player.until === "end" ? stopLater(null) : step(1)()));
  audio.addEventListener("timeupdate", sleepySound);
  $("playerPrevious").addEventListener("click", step(-1));
  $("playerNext").addEventListener("click", step(1));
  $("playerClose").addEventListener("click", closePlayer);
  $("playerWords").addEventListener("click", () => {
    const message = player.queue[player.index];
    setWorld(message.service_id);
    void openChat(memberName(message), message.id);
  });
  $("playerSpeed").addEventListener("click", (event) => {
    event.stopPropagation();
    const place = event.currentTarget.getBoundingClientRect();
    openMenu(playerWays(), place.left, place.top - 6);
  });
  navigator.mediaSession?.setActionHandler("previoustrack", step(-1));
  navigator.mediaSession?.setActionHandler("nexttrack", step(1));
}
