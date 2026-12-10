(() => {
  const ark = window.Ark;
  const cameraViews = $("arkCameraViews");
  const sea = window.ArkSea.mount($("arkSea"));
  const dock = window.ArkYacht.mount($("arkVessel"), {
    onHeading: heading => sea.setHeading(heading), onView: markView,
  });
  window.ArkVessel.mount($("authVessel"));
  const categories = new Map([
    ["all", "全部"], ["paint", "船身喷漆"], ["lamp", "船灯"], ["flag", "旗帜"],
    ["sails", "船帆"], ["hull", "船型"],
  ]);
  const shop = $("arkShop");
  const status = $("arkShopStatus");
  const points = $("arkSeaPoints");
  const sailButton = $("arkSail");
  const previewStatus = $("arkPreview");
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const markerPositions = [[17, 25], [79, 20], [11, 56], [87, 48], [22, 79], [81, 76]];
  let wallet;
  let category = "all";
  let previewItem = null;
  let savingToken = null;
  let ticket = 0;

  ark.rewardText = (rewards = []) => {
    if (!rewards.length) return "";
    const amount = rewards.reduce((total, entry) => total + entry.coins, 0);
    const labels = [...new Set(rewards.map(entry => entry.label))].join("、");
    return labels + " · 获得 " + amount + " 枚方舟币";
  };
  ark.showRewards = rewards => {
    const text = ark.rewardText(rewards);
    if (text) ark.showNotice(text);
  };

  function renderShop() {
    if (!wallet) return;
    $("arkFilters").innerHTML = [...categories].map(([key, title]) =>
      '<button type="button" data-category="' + key + '" aria-pressed="' + (category === key) + '">' +
        title + ' <span>' + wallet.shop.filter(item => key === "all" || item.slot === key).length + '</span></button>').join("");
    const items = wallet.shop.filter(item => category === "all" || item.slot === category);
    shop.innerHTML = items.map(item => {
      const equipped = wallet.equipped[item.slot] === item.itemId;
      const owned = wallet.unlocked.includes(item.itemId);
      const unavailable = !owned && wallet.balance < item.cost;
      const label = equipped ? "恢复默认" : owned ? "装备" :
        unavailable ? "还差 " + (item.cost - wallet.balance) + " 枚" : "兑换并装备";
      const action = equipped ? "reset" : owned ? "equip" : "unlock";
      const previewing = previewItem?.itemId === item.itemId;
      return '<article class="ark-item"' + (previewing ? ' data-previewing' : '') +
        '><button type="button" class="ark-item-preview" data-preview-item="' + escapeHtml(item.itemId) +
        '" aria-pressed="' + previewing + '" aria-label="' + (previewing ? "取消预览" : "预览") + escapeHtml(item.name) +
        '"><span class="ark-swatch" style="--swatch:' + escapeHtml(item.color) +
        '" data-slot="' + escapeHtml(item.slot) + '" data-style="' + escapeHtml(item.style || "") +
        '" aria-hidden="true"></span><strong>' + escapeHtml(item.name) + '</strong><span class="src ark-preview-label">' +
        (previewing ? "取消预览" : "预览外观") + '</span></button><p class="src">' +
        escapeHtml(item.category) + ' · ' + (equipped ? "已装备" : owned ? "已兑换" : item.cost + " 枚") +
        '</p><button type="button" data-item="' + escapeHtml(item.itemId) + '" data-action="' + action +
        '"' + (savingToken || unavailable ? " disabled" : "") + '>' + label + '</button></article>';
    }).join("");
  }

  function renderAppearance() {
    const equipped = wallet?.shop.filter(item => wallet.equipped[item.slot] === item.itemId) || [];
    const appearance = new Map(equipped.map(item => [item.slot, item]));
    if (previewItem) appearance.set(previewItem.slot, previewItem);
    $("arkHullName").textContent = appearance.get("hull")?.name || "学习方舟";
    previewStatus.hidden = !previewItem;
    previewStatus.textContent = previewItem ? "预览 · " + previewItem.name : "";
    dock.show(Object.fromEntries(Array.from(appearance.values()).flatMap(item =>
      [[item.slot, item.color], [item.slot === "sails" ? "sailStyle" : item.slot + "Style", item.style]])));
  }

  function renderPoints(rows) {
    const shown = rows.slice(0, markerPositions.length);
    points.replaceChildren(...shown.map((point, index) => {
      const row = document.createElement("li");
      const text = document.createElement("span");
      const [x, y] = markerPositions[index];
      row.style.setProperty("--mark-x", x + "%");
      row.style.setProperty("--mark-y", y + "%");
      row.title = [point.course, point.name].filter(Boolean).join(" · ");
      text.textContent = point.name;
      row.append(text);
      return row;
    }));
    points.hidden = shown.length === 0;
    $("arkPointCount").hidden = points.hidden;
    $("arkPointCount").textContent = shown.length + " 个知识点";
  }

  function render() {
    $("arkBalance").textContent = wallet.balance;
    $("arkWalletSummary").textContent = "累计获得 " + wallet.earned + " 枚 · 已使用 " + wallet.spent + " 枚";
    $("arkRules").innerHTML = wallet.rules.map(rule =>
      '<div class="record-row"><dt>' + escapeHtml(rule.label) + '</dt><dd>+' + rule.coins + ' 枚</dd></div>').join("");
    $("arkActivity").innerHTML = wallet.recent.length ? '<ul class="record-list">' + wallet.recent.map(entry =>
      '<li class="record-row"><span><strong>' + escapeHtml(entry.title) + '</strong><br><span class="src">' +
        escapeHtml(entry.label) + '</span></span><span>+' + entry.coins + ' 枚</span></li>').join("") + '</ul>' :
      ark.notice("完成一次学习行动后，方舟币记录会出现在这里。");
    renderAppearance();
    renderPoints(wallet.knowledgePoints || []);
    renderShop();
  }

  ark.loadArk = async () => {
    const request = ++ticket;
    const token = window.workbenchToken();
    wallet = null;
    previewItem = null;
    $("arkBalance").textContent = "—";
    $("arkWalletSummary").textContent = "";
    $("arkRules").replaceChildren();
    $("arkFilters").replaceChildren();
    $("arkActivity").replaceChildren();
    renderAppearance();
    renderPoints([]);
    shop.replaceChildren();
    status.textContent = "正在读取方舟…";
    try {
      const data = await getJson("/api/v2/workbench/ark");
      if (ticket !== request || window.workbenchToken() !== token) return;
      wallet = data;
      render();
      status.textContent = "";
    } catch (error) {
      if (ticket === request) status.textContent = error.message;
    }
  };

  function sailing(value) {
    const playing = value && !motion.matches;
    sailButton.setAttribute("aria-pressed", String(playing));
    sailButton.lastElementChild.textContent = playing ? "暂停航行" : "播放航行";
    dock.setSailing(playing);
    sea.setSailing(playing);
  }
  ark.setArkVisible = visible => {
    if (!visible && sailButton.getAttribute("aria-pressed") === "true") sailing(false);
    dock.setVisible(visible);
    sea.setVisible(visible);
    if (!visible && previewItem) {
      previewItem = null;
      renderAppearance();
      renderShop();
    }
  };
  motion.addEventListener("change", () => { if (motion.matches) sailing(false); });
  sailButton.onclick = () => {
    if (motion.matches) return ark.showNotice("系统已开启减少动态效果，可手动拖动查看方舟。");
    sailing(sailButton.getAttribute("aria-pressed") !== "true");
  };
  ark.setArkVisible(false);

  $("arkHelp").onclick = () => {
    if (!wallet) return openModal("我的方舟玩法", '<p>方舟数据载入后可查看奖励与装饰价格。</p>');
    const rewards = wallet.rules.map(rule => '<div class="record-row"><dt>' + escapeHtml(rule.label) +
      '</dt><dd>+' + rule.coins + ' 枚</dd></div>').join("");
    const prices = [...categories].filter(([key]) => key !== "all").map(([key, title]) => {
      const costs = [...new Set(wallet.shop.filter(item => item.slot === key).map(item => item.cost))];
      return '<div class="record-row"><dt>' + escapeHtml(title) + '</dt><dd>' + costs.join(" / ") + ' 枚</dd></div>';
    }).join("");
    openModal("我的方舟玩法", '<div class="ark-guide"><h3>怎么获得方舟币</h3><dl class="record-list">' + rewards +
      '</dl><p class="src">每门课程、每个任务和每道错题的相应奖励各结算一次。题目重练答对后发放订正奖励。</p>' +
      '<h3>装饰兑换价格</h3><dl class="record-list">' + prices +
      '</dl><p class="src">未解锁的装饰也可免费预览。再次点击或离开方舟展示就会退出预览。兑换后可反复装备或恢复默认外观。</p>' +
      '<p class="src">海面标记来自你的学习档案。点击「播放航行」可查看动效。方舟排名按累计获得的方舟币实时更新，兑换装饰只扣除钱包余额。</p></div>');
  };

  function markView(name) {
    cameraViews.querySelectorAll("[data-view]").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset.view === name)));
  }
  cameraViews.onclick = event => {
    const button = event.target.closest("[data-view]");
    if (!button) return;
    dock.setView(button.dataset.view);
  };
  $("arkReset").onclick = () => dock.reset();
  $("personalArk").onclick = () => ark.showPage("ark");
  $("arkFilters").onclick = event => {
    const button = event.target.closest("[data-category]");
    if (!button) return;
    category = button.dataset.category;
    renderShop();
    $("arkFilters").querySelector("[aria-pressed=true]")?.focus();
  };
  shop.onclick = async event => {
    const preview = event.target.closest("[data-preview-item]");
    if (preview && wallet) {
      const choice = wallet.shop.find(entry => entry.itemId === preview.dataset.previewItem);
      previewItem = previewItem?.itemId === choice?.itemId ? null : choice;
      renderAppearance();
      renderShop();
      shop.querySelector('[data-preview-item="' + CSS.escape(preview.dataset.previewItem) + '"]')?.focus();
      return;
    }
    const button = event.target.closest("[data-item]");
    if (!button || !wallet || savingToken) return;
    const token = window.workbenchToken();
    const item = wallet.shop.find(entry => entry.itemId === button.dataset.item);
    const action = button.dataset.action;
    if (!item) return;
    savingToken = token;
    renderShop();
    try {
      const data = await ark.http("/api/v2/workbench/ark/" + (action === "unlock" ? "unlock" : "equip"), "POST",
        { slot: item.slot, itemId: action === "reset" ? null : item.itemId });
      if (window.workbenchToken() !== token) return;
      // A page refresh may have started reading before the purchase committed.
      ++ticket;
      wallet = data;
      if (previewItem?.slot === item.slot) previewItem = null;
      render();
      status.textContent = action === "reset" ? "已恢复默认外观。" : item.name + "已装备。";
    } catch (error) {
      if (window.workbenchToken() === token) status.textContent = error.message;
    } finally {
      savingToken = null;
      renderShop();
      if (window.workbenchToken() === token) {
        shop.querySelector('[data-item="' + CSS.escape(item.itemId) + '"]')?.focus();
      }
    }
  };
})();
