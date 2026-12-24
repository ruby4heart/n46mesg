/* Runs before anything is painted: the look and the group chosen last, and the
   opening picture in their colours. */

const LOOK_STORAGE = "sakamichimsg-look";
const WORLD_STORAGE = "sakamichimsg-world";
const SPLASH_SECONDS = 1.6; /* for as long as it draws itself; the program gets ready in the meantime */
const darkOutside = window.matchMedia("(prefers-color-scheme: dark)");

function chosenLook() {
  return localStorage.getItem(LOOK_STORAGE) || "light";
}

const looksDark = () => chosenLook() === "dark" || (chosenLook() === "system" && darkOutside.matches);

document.documentElement.dataset.look = looksDark() ? "dark" : "light";
document.body.dataset.world = localStorage.getItem(WORLD_STORAGE) === "hinatazaka" ? "hinatazaka" : "nogizaka";
document.getElementById("splashDay").textContent = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit" })
  .format(new Date()).replaceAll("-", ".") + ` ${"SUN MON TUE WED THU FRI SAT".split(" ")[new Date().getDay()]}`;

document.getElementById("splashGroup").textContent = document.body.dataset.world === "hinatazaka" ? "日向坂46" : "乃木坂46";

/* One of the photos the user likes, chosen at the end of the last start. */
const splashPhotoPlace = (world) => `sakamichimsg-splash-photo-${world}`;
const splashKind = () => localStorage.getItem("sakamichimsg-splash") || "slope";

if (splashKind() === "photo" && localStorage.getItem(splashPhotoPlace(document.body.dataset.world))) {
  const photo = new Image();
  const { classList } = document.getElementById("splash");
  classList.add("with-photo");
  photo.addEventListener("load", () => {
    document.getElementById("splashPhoto").append(photo);
    document.getElementById("splashPhoto").hidden = false;
  });
  photo.addEventListener("error", () => classList.remove("with-photo")); /* it has been cleared away */
  photo.src = localStorage.getItem(splashPhotoPlace(document.body.dataset.world));
}

/* For the next start: another one than last time, and only what is on this computer. */
async function prepareSplash() {
  let found = 0;
  for (const world of ["nogizaka", "hinatazaka"]) {
    const { messages } = await localApi(`/api/library/favorites?service=${world}`);
    const photos = messages.filter(({ type, file_url: url }) => type === "photo" && url.startsWith("/archive/")).map((message) => message.file_url);
    const last = localStorage.getItem(splashPhotoPlace(world));
    const others = photos.length > 1 ? photos.filter((url) => url !== last) : photos;
    if (others.length) localStorage.setItem(splashPhotoPlace(world), others[Math.floor(Math.random() * others.length)]);
    else localStorage.removeItem(splashPhotoPlace(world));
    found += photos.length;
  }
  return found;
}

async function drawSplashChoice() {
  press(document.getElementById("splashKind"), "splash", splashKind());
  const photos = splashKind() === "photo" ? await prepareSplash() : 1;
  document.getElementById("splashState").textContent = !photos ? "还没有存在电脑上的收藏，先用坂道的画面"
    : splashKind() === "photo" ? "每次打开换一张你收藏的照片" : "两个团的颜色，跟着你看的团变";
}

/* What the window shows before the page has painted anything, so that no other colour flashes up. */
const GROUNDS = { nogizaka: { light: "#ffffff", dark: "#140e19" }, hinatazaka: { light: "#d9f0fb", dark: "#0c141a" } };
const tellGround = () => void window.pywebview?.api?.set_ground?.(GROUNDS[document.body.dataset.world][document.documentElement.dataset.look]);

/* Nobody has to wait for it: a click or a key opens the program as soon as it is ready. */
const splashSeen = new Promise((resolve) => {
  window.setTimeout(resolve, SPLASH_SECONDS * 1000 - performance.now());
  for (const name of ["pointerdown", "keydown"]) document.addEventListener(name, resolve, { once: true });
});
