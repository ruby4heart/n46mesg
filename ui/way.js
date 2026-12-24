/* The way back to where the user was: the side button of the mouse, or Alt and the left
   arrow.  Nothing is shown for it.  Uses the helpers of app.js and site.js. */

const STAYED = 450; /* milliseconds after which a place counts as visited */
const way = { past: [], now: null, timer: 0, returning: false };

function placeNow() {
  const { page, world, chat } = app;
  const shelf = site[page]?.kind ? site[page] : null;
  return {
    world, page, tab: page === "memories" ? memories.place : "",
    member: page === "messages" ? chat?.member || null : null,
    article: shelf?.article?.entry_id || "", view: page === "news" ? site.view : ""
  };
}

const placeKey = (place) => place && [place.world, place.page, place.tab, place.member?.group_id, place.article, place.view].join("|");

function noteWay() {
  window.clearTimeout(way.timer);
  way.timer = window.setTimeout(keepWay, STAYED);
}

function keepWay() {
  window.clearTimeout(way.timer);
  if (way.returning || !app.loaded) return;
  const now = placeNow();
  if (placeKey(now) === placeKey(way.now)) return;
  if (way.now) way.past.push(way.now);
  if (way.past.length > 40) way.past.shift();
  way.now = now;
}

async function goBack() {
  if (guide.open || story.open || way.returning || document.querySelector("dialog[open]")) return;
  if (app.viewer) { leaveViewer(); return; }
  keepWay();
  const to = way.past.pop();
  if (!to) return;
  way.returning = true;
  try {
    if (to.world !== app.world) setWorld(to.world);
    if (to.view) site.view = to.view;
    if (to.member) await openChat(to.member);
    else if (to.article) {
      if (app.page !== to.page) goTo(to.page);
      await openArticle(to.article, to.page);
    } else {
      if (site[to.page]?.article) closeArticle(site[to.page]);
      goTo(to.page, to.tab);
    }
  } finally {
    way.now = to;
    way.returning = false;
  }
}

function connectWay() {
  document.addEventListener("mouseup", (event) => {
    if (event.button !== 3) return;
    event.preventDefault();
    void goBack();
  });
  document.addEventListener("keydown", (event) => {
    if (!event.altKey || event.key !== "ArrowLeft" || event.ctrlKey) return;
    event.preventDefault();
    void goBack();
  });
}
