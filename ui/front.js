/* What the blog and the news page show beside the list while nothing is open:
   the newest blogs like the front of a magazine, and for the news what is
   coming up and what concerns the own members.  Uses the helpers of site.js. */

function drawFront(shelf) {
  if (shelf.article) return;
  const reader = shelfReader(shelf);
  const front = shelf.kind === "blog" ? blogFront(shelf) : newsFront(shelf);
  const shown = front?.key || (shelf.items.length ? "choose" : "nothing");
  if (reader.dataset.front === shown) return;
  reader.dataset.front = shown;
  /* An empty list says itself what to do. */
  reader.replaceChildren(front ? h("div", { class: `front front-${shelf.kind}`, "data-drag": true }, front.draw())
    : h("div", { class: "blank", "data-drag": true }, icon(shelf.kind),
      shelf.items.length ? h("p", {}, shelf.kind === "blog" ? "选一篇博客开始读" : "选一条新闻看看") : null));
}

const articlesKey = (articles) => articles.map((article) => `${article.entry_id}${article.unread ? "*" : ""}`).join();

function blogFront(shelf) {
  const pictured = shelf.items.filter((article) => article.pictures);
  const [lead, ...rest] = pictured.slice(0, 7);
  if (!lead) return null;
  const draw = () => {
    /* The small picture first; the large one takes its place once it has been read. */
    const small = siteUrl("thumb", { id: lead.entry_id });
    const picture = sitePicture(small, FOR_LIST - 1, (arrived) => {
      if (arrived) askPicture({
        image: picture, url: siteUrl("picture", { id: lead.entry_id, n: 1 }), rank: FOR_LIST,
        then: (better) => { if (!better) picture.src = small; }
      });
    });
    return [
      h("button", { type: "button", class: `headline ${lead.unread ? "fresh" : ""}`, "data-entry": lead.entry_id, onclick: () => void openArticle(lead.entry_id, "blog") },
        h("span", { class: "headline-picture" }, picture),
        h("span", { class: "headline-words" },
          h("small", { lang: "ja" }, `${lead.member_name} · ${articleShortDate(lead)}`),
          h("b", { lang: lead.title_zh ? "zh-CN" : "ja" }, articleTitle(lead)),
          h("span", { class: "btn" }, "开始读"))),
      rest.length ? h("div", { class: "front-cards" }, rest.map(blogCard)) : null
    ].filter(Boolean);
  };
  return { key: `${app.world}|${articlesKey(pictured.slice(0, 7))}`, draw };
}

function newsFront(shelf) {
  const mine = shelf.items.filter((article) => article.members.some(siteMember)).slice(0, 6);
  const coming = upcomingBlock();
  if (!mine.length && !coming) return null;
  const now = tokyo(Date.now());
  const [, month, day] = now.day.split("-").map(Number);
  const planned = (site.overview?.upcoming || []).filter((item) => item.day === now.day && isComing(item)).length;
  const draw = () => [
    h("button", { type: "button", class: "front-day", onclick: () => openPlan(now.day) }, slopeArt(),
      h("b", {}, String(day)),
      h("span", {}, h("strong", {}, `${month}月${day}日 ${now.label.split(" ").at(-1)}`),
        h("small", {}, planned ? `今天还有 ${planned} 项值得留意` : "今天没有特别的安排")),
      h("span", { class: "btn" }, "看日程")),
    h("div", { class: "front-columns" },
      mine.length ? h("section", { class: "home-block" }, h("header", {}, h("h2", {}, "和我的成员有关")),
        h("div", { class: "lines" }, mine.map((article) => articleLine(article)))) : null,
      coming)
  ];
  return { key: `${app.world}|${now.day}|${planned}|${articlesKey(mine)}|${coming?.textContent || ""}`, draw };
}
