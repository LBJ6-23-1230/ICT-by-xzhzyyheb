(() => {
  const ark = window.Ark;
  const podium = $("arkPodium");
  const myRank = $("arkOwnRank");
  const meta = $("arkRankMeta");
  const list = $("arkRankRows");
  const status = $("arkRankStatus");
  const paging = $("arkRankPaging");
  const previous = $("arkRankPrevious");
  const next = $("arkRankNext");
  let active = false, page = 1, timer = 0, ticket = 0, loading = false;

  function label(entry) {
    return escapeHtml(entry.nickname || "方舟船员");
  }
  function avatar(entry) {
    const initial = Array.from(entry.nickname || "舟")[0];
    return '<span class="ark-rank-avatar" aria-hidden="true">' + escapeHtml(initial) + '</span>';
  }
  function coins(entry) {
    return '<span class="ark-rank-coins"><span class="ark-coin-icon" aria-hidden="true"></span>' +
      '<strong>' + entry.coins + '</strong><span>枚</span></span>';
  }

  function render(result) {
    page = result.page;
    const totalPages = Math.max(1, Math.ceil(result.total / result.pageSize));
    const cards = result.top.map((entry, index) => {
      return '<article class="ark-podium-card" data-podium="' + (index + 1) + '"><span class="ark-rank-medal">' +
        '<span class="ark-ranking-sr">第</span>' + entry.rank + '<span class="ark-ranking-sr">名</span></span>' + avatar(entry) +
        '<strong class="ark-podium-name">' + label(entry) + (entry.isYou ? ' <span class="ark-rank-you">你</span>' : '') +
        '</strong>' + coins(entry) + '</article>';
    });
    podium.hidden = !cards.length;
    podium.innerHTML = cards.join("");
    myRank.hidden = !result.mine;
    myRank.innerHTML = result.mine ? '<span>我的排名 <strong>第 ' + result.mine.rank + ' 名</strong></span>' + coins(result.mine) : "";
    list.innerHTML = result.rows.map(entry =>
      '<li class="ark-rank-row"' + (entry.isYou ? ' data-current-user' : '') + '><span class="ark-rank-place" aria-label="第 ' +
        entry.rank + ' 名">' + entry.rank + '</span>' + avatar(entry) + '<span class="ark-rank-name">' + label(entry) +
        (entry.isYou ? ' <span class="ark-rank-you">你</span>' : '') + '</span>' + coins(entry) + '</li>').join("");
    meta.textContent = "按累计获得的方舟币 · " + result.total + " 位";
    status.textContent = result.total ? "" : "当前没有参与排名的账号。";
    paging.hidden = totalPages <= 1;
    $("arkRankPage").textContent = page + " / " + totalPages;
    previous.disabled = page <= 1;
    next.disabled = page >= totalPages;
  }

  function queueRefresh() {
    clearTimeout(timer);
    if (active && !document.hidden) timer = setTimeout(load, 5000);
  }

  async function load() {
    if (!active || document.hidden || loading) return;
    clearTimeout(timer);
    const request = ++ticket;
    const token = window.workbenchToken();
    loading = true;
    $("arkRankRefresh").disabled = true;
    try {
      const result = await getJson("/api/v2/workbench/ark/leaderboard?page=" + page, { cache: "no-store" });
      if (active && ticket === request && window.workbenchToken() === token) render(result);
    } catch (error) {
      if (active && ticket === request) status.textContent = "暂时无法刷新排名。" + error.message;
    } finally {
      if (ticket === request) {
        loading = false;
        $("arkRankRefresh").disabled = false;
        queueRefresh();
      }
    }
  }

  ark.setRankingVisible = visible => {
    if (active === visible) return;
    active = visible;
    if (visible) {
      page = 1;
      podium.hidden = true;
      myRank.hidden = true;
      paging.hidden = true;
      list.replaceChildren();
      meta.textContent = "";
      status.textContent = "正在读取最新排名…";
      void load();
    } else {
      ++ticket;
      loading = false;
      clearTimeout(timer);
    }
  };
  $("arkRankRefresh").onclick = load;
  previous.onclick = () => { if (!loading) { page -= 1; void load(); } };
  next.onclick = () => { if (!loading) { page += 1; void load(); } };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(timer);
    else if (active) void load();
  });
})();
