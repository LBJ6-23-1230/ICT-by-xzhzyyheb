(() => {
  const root = $("workspaceMain");
  const nav = $("workNav");
  const areas = [...root.querySelectorAll("[data-screen]")];
  const http = (path, method, data) => getJson(path, {
    method, headers: { "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data)
  });
  const notice = text => '<p class="empty">' + escapeHtml(text) + '</p>';
  const working = () => $("btnSend").disabled;
  function makeId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, "0")).join("");
  }
  let guestKey = localStorage.getItem("ark.web.client");
  if (!/^[a-f0-9]{32}$/.test(guestKey || "")) {
    guestKey = makeId();
    localStorage.setItem("ark.web.client", guestKey);
  }
  window.makeWorkbenchId = makeId;
  window.workbenchClient = () => guestKey;
  sessionId = "chat-" + makeId();
  window.workbenchToken = () => sessionStorage.getItem("ark.web.token");
  let active = "chat";
  let toastTimer;
  let courses = [];
  let deadlines = [];
  let historyTicket = 0;
  const pendingTurns = new Map();

  function showNotice(text) {
    const reward = text?.includes("方舟币");
    $("workNotice").classList.remove("coin-pop");
    if (reward) {
      void $("workNotice").offsetWidth;
      $("workNotice").classList.add("coin-pop");
    }
    $("workNotice").textContent = text;
    $("workNotice").hidden = !text;
    clearTimeout(toastTimer);
    if (text) toastTimer = setTimeout(() => { $("workNotice").hidden = true; }, reward ? 2600 : 6000);
  }
  window.showWorkNotice = showNotice;

  function selectNavigation(button, current) {
    nav.querySelector('[aria-current]')?.removeAttribute("aria-current");
    if (!button) return;
    button.setAttribute("aria-current", current);
    const group = button.closest("details");
    if (group) group.open = true;
  }

  let restoring = false;
  const navigationId = makeId();
  function remember(page, source) {
    if (restoring) return;
    const route = {page, agent: source?.dataset.agent, kind: source?.dataset.import};
    const previous = history.state;
    if (previous?.ark !== navigationId) {
      history.replaceState({ark: navigationId, page: "chat", depth: 0}, "");
      if (page === "chat") return;
    } else if (previous.page === page && previous.agent === route.agent && previous.kind === route.kind) return;
    history.pushState({...route, ark: navigationId, depth: history.state.depth + 1}, "");
  }
  window.addEventListener("popstate", event => {
    if ($("signedInWorkspace").hidden || event.state?.ark !== navigationId) return;
    restoring = true;
    try {
      while (modalStack.length) hideDialog(modalStack.at(-1).dialog.id);
      const {page, agent, kind} = event.state;
      if (page === "agent") openAgent(agent || "planner");
      else if (page === "import") openImportView(kind || "points");
      else if (page === "account") showPage("personal", $("personalChip"));
      else showPage(page, page === "chat" ? $("newChat") : null);
    } finally { restoring = false; }
  });
  for (const panel of areas) {
    const title = panel.querySelector(".screen-title");
    if (!title || panel.dataset.screen === "account") continue;
    const back = document.createElement("button");
    back.type = "button";
    back.className = "page-back";
    back.textContent = "← 返回";
    back.onclick = () => history.state?.depth ? history.back() : showPage("chat", $("newChat"));
    title.prepend(back);
  }

  function showPage(page, source, focus = true) {
    const panel = areas.find(area => area.dataset.screen === page);
    if (!panel) return;
    remember(page, source);
    active = page;
    if (page !== "chat") window.ArkVoice?.stop();
    showNotice("");
    areas.forEach(area => { area.hidden = area !== panel; });
    const selected = source && nav.contains(source) ? source :
      nav.querySelector(page === "agent" ? '[data-agent="' + CSS.escape(source?.dataset.agent || "planner") + '"]' :
        '[data-page="' + page + '"]');
    selectNavigation(selected, "page");
    $("sideRail").removeAttribute("data-mobile-open");
    $("railToggle").setAttribute("aria-expanded", "false");
    if (focus) (panel.querySelector(".screen-title h1") || ($("chatPage").classList.contains("has-chat") ? $("input") : $("chatHeading")))?.focus();
    window.scrollTo(0, 0);
    if (page === "history") void loadHistory();
    if (page === "courses") {
      void loadCatalog().catch(error => showNotice(error.message));
      void renderStudy();
      void window.Ark.loadArchivePoints?.();
    }
    if (page === "practice") void window.Ark.loadTopicPractice?.();
    if (page === "lecture") void window.Ark.loadLecturePage?.();
    if (page === "tasks") void loadTasks();
    if (page === "profile") void window.Ark.readProfile?.();
    if (page === "knowledge") void window.Ark.readLibraries?.();
    if (page === "wrong") void window.Ark.readWrongbook?.();
    if (page === "personal") void loadPersonal();
    window.Ark.setArkVisible?.(page === "ark");
    if (page === "ark") void window.Ark.loadArk?.();
    window.Ark.setRankingVisible?.(page === "ark-rank");
  }

  function clearConversation() {
    window.ArkVoice?.reset();
    chat.replaceChildren();
    timeline.replaceChildren();
    $("traceCount").textContent = "暂无记录";
    $("tracePanel").open = false;
    $("runinfo").innerHTML = notice("开始对话后显示运行信息。");
    $("artifactInfo").replaceChildren();
    document.querySelectorAll("[data-workflow][data-hit]").forEach(node => {
      node.removeAttribute("data-hit");
      node.removeAttribute("aria-label");
    });
    $("chatPage").classList.remove("has-chat");
    $("input").value = "";
    $("tip").textContent = "";
  }

  function newConversation(source) {
    if (working()) {
      showNotice("请等待当前回复结束，再开始新对话。");
      return;
    }
    ++historyTicket;
    sessionId = "chat-" + makeId();
    clearConversation();
    setLocalMode(false);
    showPage("chat", source);
    $("input").focus();
  }

  function persistTurn(entry) {
    return getJson("/api/v2/workbench/conversations/" + encodeURIComponent(entry.sessionId) + "/turns/" +
      encodeURIComponent(entry.turnId), {
        method: "PUT", headers: { "Content-Type": "application/json" }, signal: AbortSignal.timeout(4000),
        body: JSON.stringify(entry.turn)
      });
  }

  window.recordConversationTurn = async (session, turnId, question, reply, completed, channel,
                                          { skillId, items = [] } = {}) => {
    const entry = { sessionId: session, turnId, turn: {
      question, reply, status: completed ? "completed" : "failed", channel, skillId,
      exerciseIds: items.map(item => item.exerciseId)
    } };
    pendingTurns.set(turnId, entry);
    try {
      await persistTurn(entry);
      pendingTurns.delete(turnId);
      if (active === "history") void loadHistory();
    } catch {
      $("tip").textContent = "本轮历史暂未同步，打开历史记录时会再试一次。";
    }
  };

  const formatDate = value => {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "" : new Intl.DateTimeFormat("zh-CN", {
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit"
    }).format(date);
  };

  async function loadHistory() {
    const ticket = ++historyTicket;
    const container = $("historyList");
    container.innerHTML = notice("正在读取历史对话…");
    try {
      for (const entry of pendingTurns.values()) {
        await persistTurn(entry);
        pendingTurns.delete(entry.turnId);
      }
      const result = await getJson("/api/v2/workbench/conversations");
      if (ticket !== historyTicket) return;
      container.innerHTML = (result.conversations || []).map(row =>
        '<article class="archive-row"><div><h3>' + escapeHtml(row.summary) + '</h3><p class="src">' +
        escapeHtml(formatDate(row.updatedAt)) + ' · ' + escapeHtml(row.turnCount) +
        ' 轮</p></div><div class="archive-actions"><button type="button" data-conversation="' + escapeHtml(row.sessionId) +
        '">详情 / 继续对话</button></div></article>').join("") || notice("发送第一条消息后，历史对话会出现在这里。");
    } catch (error) {
      if (ticket === historyTicket) container.innerHTML = notice("历史读取失败：" + error.message);
    }
  }

  async function resumeConversation(id) {
    if (working()) {
      showNotice("请等待当前回复结束，再继续历史对话。");
      return;
    }
    if (id === sessionId && chat.hasChildNodes()) {
      showPage("chat");
      return;
    }
    const ticket = ++historyTicket;
    try {
      const data = await getJson("/api/v2/workbench/conversations/" + encodeURIComponent(id));
      if (ticket !== historyTicket || active !== "history" || working()) return;
      clearConversation();
      sessionId = data.sessionId;
      setLocalMode(data.turns?.findLast(turn => ["local", "agentarts"].includes(turn.channel))?.channel === "local");
      for (const turn of data.turns || []) {
        addMsg("user", turn.question);
        const reply = turn.reply || "这轮没有生成回复。";
        if (turn.channel === "skill") renderSkillReply(reply, skillsById.get(turn.skillId));
        else {
          const bubble = addMsg("agent", "");
          renderRich(bubble, reply);
          if (turn.exercises?.length) {
            renderQuiz(bubble, turn.exercises, { turnId: turn.turnId, result: turn.quizResult });
          }
        }
      }
      showPage("chat");
      $("input").focus();
      chat.scrollTop = chat.scrollHeight;
    } catch (error) {
      showNotice("对话详情读取失败：" + error.message);
    }
  }
  $("historyList").onclick = event => {
    const id = event.target.closest("[data-conversation]")?.dataset.conversation;
    if (id) void resumeConversation(id);
  };

  const agentRoles = {
    secretary: ["学习秘书", "汇总作业截止、考试和复习任务，也可用舟管家录入课程或考试。", "打开待办与提醒", () => showPage("tasks")],
    diagnosis: ["学情诊断", "根据掌握度和错题证据，找出接下来优先复习的知识点。", "发起学情诊断",
      () => showChatPrompt("根据最近的作答记录，帮我诊断薄弱知识点并给出依据。")],
    planner: ["复习规划", "选课程并按可用时间重排，查看任务与计划变更。", "", null],
    exercise: ["练习辅导", "从知识点练习、讲义短测和历史练习中选择。", "按知识点出题", () => showPage("practice")],
    assessment: ["学习评估", "查看判分、错题及知识点掌握情况。", "查看学情画像", () => showPage("profile")]
  };

  function showChatPrompt(text) {
    showPage("chat");
    $("input").value = text;
    $("input").focus();
    void send();
  }

  let agentTicket = 0;
  const stat = (label, value) => '<div><dt>' + escapeHtml(label) + '</dt><dd>' + escapeHtml(value) + '</dd></div>';
  const shortcut = (label, page) => '<button type="button" data-work-page="' + page + '">' + escapeHtml(label) + '</button>';
  const actionPanel = (title, content) =>
    '<section class="panel"><div class="panel-header"><h2>' + escapeHtml(title) + '</h2></div><div class="body">' + content + '</div></section>';
  const archiveItem = (title, subtitle) => '<article class="archive-row"><div><h3>' + escapeHtml(title) +
    '</h3><p class="src">' + escapeHtml(subtitle) + '</p></div></article>';

  async function renderAgentWorkspace(name) {
    const ticket = ++agentTicket;
    const host = $("agentWorkspace");
    host.innerHTML = notice("正在读取学习档案…");
    try {
      if (name === "secretary") {
        const [today, study] = await Promise.all([getJson("/api/v1/today"), getJson("/api/v2/workbench/deadlines")]);
        if (ticket !== agentTicket) return;
        const due = ordered((study.deadlines || []).filter(row => !row.completed), row => row.daysLeft);
        host.innerHTML = actionPanel("最近截止", due.slice(0, 4).map(({row}) =>
          archiveItem(row.title, [row.courseName, row.dueDate].filter(Boolean).join(" · "))).join("") ||
          notice("近期没有待处理的截止事项。") + '<button type="button" data-import="deadlines">导入 DDL</button>') +
          actionPanel("复习待办", (today.allTasks || []).slice(0, 4).map(task =>
            archiveItem(task.title || "学习任务", task.reason || task.courseName || "待完成")).join("") ||
            notice("计划里暂无待办。") + '<button type="button" data-agent="planner">打开复习规划</button>');
        return;
      }
      const [profile, catalog] = await Promise.all([getJson("/api/v2/agent/profile"), getJson("/api/v2/agent/catalog")]);
      if (ticket !== agentTicket) return;
      const points = profile.mastery || [], assessed = points.filter(point => point.assessed);
      const wrongs = profile.wrongBook || [];
      const weak = [...assessed].filter(point => point.masteryScore != null)
        .sort((left, right) => left.masteryScore - right.masteryScore).slice(0, 4);
      const counts = '<dl class="summary-strip archive-brief">' +
        stat("知识点", points.length) + stat("已评估", assessed.length) +
        stat("待评估", points.length - assessed.length) + stat("错题数", wrongs.length) + '</dl>';
      if (name === "exercise") {
        host.innerHTML = actionPanel("按知识点练习", notice("已有 " + points.length + " 个知识点。选择一个知识点，生成5至10题并查看解析。") +
          shortcut("选择知识点", "practice") + '<button type="button" data-import="points">导入知识点</button>') +
          actionPanel("按讲义或历史练习", notice("讲义短测会标注题目依据。也可以继续最近生成的练习。") +
            '<div class="bar"><button type="button" id="agentLecturePractice">根据课程讲义出题</button>' +
            '<button type="button" id="agentRecentPractice">继续最近练习</button></div>');
        $("agentLecturePractice").onclick = () => { showPage("chat"); window.Ark.coursePractice(); };
        $("agentRecentPractice").onclick = () => { showPage("chat"); void window.Ark.recentPractice(); };
      } else if (name === "planner") {
        host.innerHTML = actionPanel("规划依据", notice("当前学习范围有 " + (catalog.courses || []).length + " 门课程、" + points.length + " 个知识点。") +
          shortcut("管理课程与知识点", "courses")) +
          actionPanel("计划与截止", notice("选择主攻课程和可用时间后，核对任务的保留、调整和延后建议。") + shortcut("查看待办与提醒", "tasks"));
      } else {
        host.innerHTML = actionPanel("学情证据", counts + '<div class="bar">' + shortcut("查看学情画像", "profile") +
          shortcut("查看错题本", "wrong") + '</div>') +
          actionPanel(name === "diagnosis" ? "优先复习的知识点" : "近期错题", name === "diagnosis" ?
            (weak.map(point => archiveItem(point.knowledgePointName, [point.sourceCourse, Math.round(point.masteryScore) + "% 掌握"].filter(Boolean).join(" · "))).join("") ||
              notice("完成知识点练习后，这里会列出优先复习项。") + shortcut("开始练习", "practice")) :
            (wrongs.slice(0, 4).map(item => archiveItem(item.knowledgePointName || item.stem || "错题", item.courseName || "待归类")).join("") ||
              notice("暂未记录错题。") + shortcut("开始练习", "practice")));
      }
    } catch (error) {
      if (ticket === agentTicket) host.innerHTML = notice("学习数据读取失败：" + error.message);
    }
  }

  function openAgent(name, source) {
    const role = agentRoles[name];
    if (!role) return;
    $("agentHeading").textContent = role[0];
    $("agentPlan").hidden = name !== "planner";
    $("agentInformation").innerHTML = '<p>' + escapeHtml(role[1]) + '</p>' +
      (role[2] ? '<button class="primary" type="button" id="agentAction">' + escapeHtml(role[2]) + '</button>' : '');
    if (role[3]) $("agentAction").onclick = role[3];
    showPage("agent", source || nav.querySelector('[data-agent="' + name + '"]'));
    void renderAgentWorkspace(name);
    if (name === "planner") void window.loadPlan?.();
  }

  function bindModal(title, markup, onSubmit) {
    openModal(title, markup);
    const form = $("modalBody").querySelector("form");
    if (!form) return;
    form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector('button[type="submit"]');
      const output = form.querySelector("[role=status]");
      button.disabled = true;
      output.textContent = "正在保存…";
      try {
        await onSubmit(Object.fromEntries(new FormData(form)), form);
      } catch (error) {
        output.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  }

  const priorities = value => ["高", "中", "低"].map(item =>
    '<option' + (item === value ? ' selected' : '') + '>' + item + '</option>').join("");
  const daysUntil = value => {
    if (!value) return null;
    const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" }).format(new Date());
    const days = (Date.parse(value.slice(0, 10)) - Date.parse(today)) / 86400000;
    return Number.isFinite(days) ? days : null;
  };
  function urgency(row, days) {
    const priority = row.priority;
    const tag = days != null && days < 0 ? "已逾期" : priority === "高" || (days != null && days <= 3) ? "高" :
      priority === "低" || (days != null && days > 14) ? "低" : "中";
    return { rank: tag === "已逾期" ? -1 : tag === "高" ? 0 : tag === "中" ? 1 : 2, tag };
  }

  function ordered(rows, getDays) {
    return rows.map(row => {
      const days = getDays(row);
      return { row, days, ...urgency(row, days) };
    }).sort((a, b) => a.rank - b.rank || (a.days ?? Infinity) - (b.days ?? Infinity));
  }

  function marker(tag) {
    return '<span class="urgency" data-urgent="' + tag + '">' + (tag === "已逾期" ? tag : tag + "优先") + '</span>';
  }

  function syncCourses(items) {
    courses = items;
    window.Ark.syncLectureOptions?.(courses);
    syncRecommendationOwner();
    const known = new Set(courses.map(row => row.courseName));
    for (const course of recommendationDrafts.keys()) {
      if (!known.has(course)) recommendationDrafts.delete(course);
    }
    const last = preferredRecommendation || recommendationCourse.value;
    preferredRecommendation = "";
    recommendationCourse.replaceChildren(new Option("选择课程", ""), ...courses.map(row =>
      new Option(recommendationLabel(row.courseName), row.courseName)));
    recommendationCourse.value = known.has(last) ? last : courses.length === 1 ? courses[0].courseName : "";
    renderCourseRecommendation();
    renderOnboardRecommendation();
    $("courseRows").innerHTML = ordered(courses, row => daysUntil(row.examDate)).map(({ row, tag }) =>
      '<article class="archive-row"><div><h3>' + escapeHtml(row.courseName) + '</h3><p class="src">' +
      escapeHtml(row.examDate ? "考试 " + row.examDate : "考试日期待填写") + ' · ' + escapeHtml(row.pointCount) +
      ' 个知识点</p>' + marker(tag) + '</div><div class="archive-actions"><button type="button" data-practice-course="' +
      escapeHtml(row.courseName) + '">练习</button><button type="button" data-points="' +
      escapeHtml(row.courseName) + '">知识点</button><button type="button" data-edit-course="' +
      escapeHtml(row.courseName) + '">编辑</button></div></article>').join("") || notice("还没有课程。可导入课表或手动添加。");
  }

  function editCourse(name) {
    const course = courses.find(row => row.courseName === name);
    if (!course) return;
    bindModal("编辑课程", '<form><label class="field-label">课程名称<input name="courseName" maxlength="60" required value="' + escapeHtml(name) +
      '"></label><label class="field-label">考试日期<input name="examDate" type="date" value="' +
      escapeHtml(course.examDate?.slice(0, 10)) + '"></label><label class="field-label">优先级<select name="priority">' +
      priorities(course.priority || "中") + '</select></label><button class="primary" type="submit">保存课程</button><div class="page-status" role="status"></div></form>',
      async data => {
        const saved = await http("/api/v2/agent/courses", "POST", { ...data, oldName: name });
        closeModal();
        if (saved.course.courseName !== name) {
          if (catalogState.course === name) catalogState.course = saved.course.courseName;
          suggestCourses(saved.recommendCourses, true);
        }
        await loadCatalog();
        showNotice("课程已更新。");
      });
  }

  function editDeadline(id) {
    const row = deadlines.find(item => item.deadlineId === id);
    if (!row) return;
    bindModal("编辑截止事项", '<form><label class="field-label">事项<input name="title" required maxlength="120" value="' +
      escapeHtml(row.title) + '"></label><label class="field-label">课程<input name="courseName" maxlength="60" value="' +
      escapeHtml(row.courseName) + '"></label><label class="field-label">截止日期<input type="date" name="dueDate" value="' +
      escapeHtml(row.dueDate) + '" required></label><label class="field-label">优先级<select name="priority">' +
      priorities(row.priority) + '</select></label><button class="primary" type="submit">保存截止</button><div class="page-status" role="status"></div></form>',
      async data => {
        await http("/api/v2/workbench/deadlines/" + encodeURIComponent(id), "PATCH", data);
        closeModal();
        await renderStudy();
        showNotice("截止事项已更新。");
      });
  }

  function renderDeadlineRows(rows) {
    deadlines = rows;
    $("study").innerHTML = ordered(deadlines, row => row.daysLeft).map(({ row, days, tag }) =>
      '<article class="archive-row"><div><h3>' + escapeHtml(row.title) + '</h3><p class="src">' +
      escapeHtml([row.courseName, row.dueDate, days === 0 ? "今天截止" : days > 0 ? days + " 天后" : ""].filter(Boolean).join(" · ")) +
      '</p>' + marker(tag) + '</div><div class="archive-actions"><button type="button" data-edit-deadline="' +
      escapeHtml(row.deadlineId) + '">编辑</button>' + deadlineProgress(row) + '</div></article>').join("") ||
      notice("暂未导入作业或考试截止。");
  }
  window.renderDeadlineRows = renderDeadlineRows;

  function deadlineProgress(row) {
    return row.completed ? '<span class="src">已完成</span>' : '<button type="button" data-finish-deadline="' +
      escapeHtml(row.deadlineId) + '">标为完成</button>';
  }

  $("courseRows").onclick = event => {
    const target = event.target.closest("button");
    if (target?.dataset.points) {
      catalogState.course = target.dataset.points;
      openOnboard();
    }
    if (target?.dataset.editCourse) editCourse(target.dataset.editCourse);
  };
  $("study").onclick = event => {
    const id = event.target.closest("[data-edit-deadline]")?.dataset.editDeadline;
    if (id) editDeadline(id);
  };
  $("manageCourses").onclick = openOnboard;

  const recommendationCourse = $("recommendCourse");
  const recommendationButton = $("recommendForm").querySelector("button");
  const recommendationDrafts = new Map();
  const recommendationBatchSize = 8;
  let recommendationOwner = window.workbenchToken();
  let autoRecommending = false;
  let preferredRecommendation = "";

  function syncRecommendationOwner() {
    const owner = window.workbenchToken();
    if (owner !== recommendationOwner) {
      recommendationDrafts.clear();
      preferredRecommendation = "";
      recommendationOwner = owner;
    }
    return owner;
  }

  function recommendationLabel(course) {
    const draft = recommendationDrafts.get(course);
    if (draft?.pending) return course + " · 生成中";
    return draft?.points?.length ? course + " · " + draft.points.length + " 条推荐" : course;
  }

  function renderCourseRecommendation() {
    const course = recommendationCourse.value;
    const draft = recommendationDrafts.get(course);
    recommendationButton.disabled = !course || !!(draft?.pending || draft?.saving);
    recommendationButton.textContent = draft?.points?.length ? "重新生成" : "生成推荐";
    renderRecommendation($("recommendResult"), course, false);
  }

  function renderOnboardRecommendation() {
    renderRecommendation($("obRecommendation"), catalogState.course, true);
  }

  function updateRecommendation(course) {
    const option = [...recommendationCourse.options].find(option => option.value === course);
    if (option) option.textContent = recommendationLabel(course);
    if (recommendationCourse.value === course) renderCourseRecommendation();
    if (catalogState.course === course) renderOnboardRecommendation();
  }

  function renderRecommendation(host, course, inDialog) {
    const draft = recommendationDrafts.get(course);
    if (inDialog) host.hidden = !draft;
    host.replaceChildren();
    if (!draft) return;
    if (draft.pending) {
      host.textContent = "正在为「" + course + "」生成知识点推荐…";
      return;
    }
    const points = draft.points || [];
    if (!points.length) {
      host.innerHTML = '<p>' + escapeHtml(draft.message) + '</p>' + (inDialog && draft.error ?
        '<button type="button">重试推荐</button>' : "");
      const retry = host.querySelector("button");
      if (retry) retry.onclick = () => generateRecommendation(course);
      return;
    }
    const source = draft.usedMaterials ? "参考课程讲义" : "按课程名称生成";
    host.innerHTML = '<p class="src">' + escapeHtml(course + " · " + source + " · 核对后勾选要练习的知识点") +
      '</p><div>' + points.map(point => '<label class="field-label"><span><input type="checkbox" value="' +
        escapeHtml(point) + '"' + (draft.selected.has(point) ? ' checked' : '') +
        (draft.saving ? ' disabled' : '') + ' style="width:auto"> ' + escapeHtml(point) + '</span></label>').join("") +
      '</div><button type="button" class="primary"' + (draft.saving || !draft.selected.size ? ' disabled' : '') +
      '>加入选中的知识点</button>' + (draft.message ? '<p>' + escapeHtml(draft.message) + '</p>' : '');
    const accept = host.querySelector("button");
    host.querySelectorAll("input").forEach(input => {
      input.onchange = () => {
        if (input.checked) draft.selected.add(input.value);
        else draft.selected.delete(input.value);
        accept.disabled = !draft.selected.size;
        if (inDialog && recommendationCourse.value === course) renderCourseRecommendation();
        if (!inDialog && catalogState.course === course) renderOnboardRecommendation();
      };
    });
    accept.onclick = () => acceptRecommendations(course, draft);
  }

  async function acceptRecommendations(course, draft) {
    const owner = syncRecommendationOwner();
    if (recommendationDrafts.get(course) !== draft || draft.saving || !draft.selected.size) return;
    const names = [...draft.selected];
    draft.saving = true;
    draft.message = "正在加入学习范围…";
    updateRecommendation(course);
    try {
      const saved = await http("/api/v2/agent/points", "POST", { courseName: course, names, requireCourse: true });
      if (owner !== window.workbenchToken() || recommendationDrafts.get(course) !== draft) return;
      draft.points = draft.points.filter(point => !draft.selected.has(point));
      draft.selected.clear();
      draft.message = saved.added.length ? "已为「" + course + "」加入 " + saved.added.length + " 个知识点，可用于练习。" :
        "所选知识点已在「" + course + "」的学习范围内。";
      void loadCatalog().catch(error => showNotice(error.message));
      void loadProfile();
      void window.Ark.loadArchivePoints?.();
      if (active === "practice") void window.Ark.loadTopicPractice?.($("topicPracticeCourse").value || course);
    } catch (error) {
      draft.message = error.message;
    } finally {
      draft.saving = false;
      if (owner === window.workbenchToken() && recommendationDrafts.get(course) === draft) updateRecommendation(course);
    }
  }

  async function fetchRecommendations(entries, batch) {
    const owner = syncRecommendationOwner();
    const names = entries.map(([course]) => course);
    let results;
    let message = "本次未得到可用的推荐知识点，请重试。";
    try {
      const payload = batch ? { courses: names } : { courseName: names[0] };
      const data = await http("/api/v2/workbench/recommend-points", "POST", payload);
      results = new Map((batch ? data.recommendations : [{ ...data, courseName: names[0] }])
        .map(row => [row.courseName, row]));
    } catch (error) {
      message = error.message;
    }
    if (owner !== window.workbenchToken()) return;
    for (const [course, draft] of entries) {
      if (recommendationDrafts.get(course) !== draft) continue;
      const result = results?.get(course);
      const points = result?.points || [];
      Object.assign(draft, { pending: false, points, selected: new Set(points), usedMaterials: result?.usedMaterials,
        error: !points.length, message: points.length ? "" : result?.error || message });
      updateRecommendation(course);
      if (batch && points.length && owner === window.workbenchToken()) await acceptRecommendations(course, draft);
    }
    return results ? "" : message;
  }

  async function runAutomaticRecommendations() {
    if (autoRecommending) return;
    autoRecommending = true;
    try {
      const owner = syncRecommendationOwner();
      while (owner === window.workbenchToken()) {
        const queued = [...recommendationDrafts].filter(([, draft]) => draft.queued);
        if (!queued.length) break;
        const entries = queued.slice(0, recommendationBatchSize);
        entries.forEach(([, draft]) => { draft.queued = false; });
        const error = await fetchRecommendations(entries, true);
        if (!error || owner !== window.workbenchToken()) continue;
        for (const [course, draft] of recommendationDrafts) {
          if (!draft.queued) continue;
          Object.assign(draft, { queued: false, pending: false, error: true, message: error });
          updateRecommendation(course);
        }
      }
    } finally {
      autoRecommending = false;
      if ([...recommendationDrafts.values()].some(draft => draft.queued)) void runAutomaticRecommendations();
    }
  }

  function suggestCourses(names = [], select = false) {
    syncRecommendationOwner();
    if (select && names.length) {
      preferredRecommendation = names[0];
      if ([...recommendationCourse.options].some(option => option.value === names[0])) recommendationCourse.value = names[0];
    }
    for (const course of names) {
      if (!recommendationDrafts.has(course)) recommendationDrafts.set(course, { pending: true, queued: true });
      updateRecommendation(course);
    }
    void runAutomaticRecommendations();
  }

  function generateRecommendation(course) {
    syncRecommendationOwner();
    const current = recommendationDrafts.get(course);
    if (!course || current?.pending || current?.saving) return;
    const draft = { pending: true };
    recommendationDrafts.set(course, draft);
    updateRecommendation(course);
    void fetchRecommendations([[course, draft]], false);
  }

  recommendationCourse.onchange = renderCourseRecommendation;
  $("recommendForm").onsubmit = event => {
    event.preventDefault();
    generateRecommendation(recommendationCourse.value);
  };

  let importKind = "";
  let importTicket = 0;
  const importStatus = $("impStatus");
  const importFields = {
    schedule: { courseName: ["课程", "", true, 60], examDate: ["考试日期（可空）", "date"], priority: ["优先级"] },
    deadlines: { courseName: ["课程（可空）", "", false, 60], title: ["事项", "", true, 120], dueDate: ["截止日期", "date", true], priority: ["优先级"], type: ["类型"] },
    points: { name: ["知识点", "", true, 60] }
  };

  function reportImport(message, error = false) {
    importStatus.textContent = message;
    importStatus.toggleAttribute("data-error", error);
    if (error && active === "import") importStatus.scrollIntoView({ block: "nearest" });
  }

  function invalidateImport() {
    ++importTicket;
    $("impRows").replaceChildren();
    $("impReview").hidden = true;
    $("impSave").disabled = true;
    reportImport("");
  }

  function openImportView(kind) {
    const links = { schedule: "btnSchedule", deadlines: "btnDeadline", points: "btnPointImport" };
    if (!links[kind]) return;
    if (active === "import" && importKind === kind) return;
    importKind = kind;
    invalidateImport();
    const schedule = kind === "schedule";
    const points = kind === "points";
    $("impTitle").textContent = schedule ? "导入课表" : points ? "导入知识点" : "导入 DDL";
    $("impHint").textContent = schedule ? "支持课表截图、CSV、JSON 和逐行课程名，检查预览后确认。" :
      points ? "选择所属课程。可粘贴知识点或上传 TXT、Markdown、单列 CSV，每行一个。" :
      "录入作业、报告或考试的截止日期。支持 CSV、JSON，或逐行输入「课程 事项 YYYY-MM-DD」。";
    $("impFile").accept = schedule ? "image/*,.csv,.json,.txt" : points ? ".txt,.md,.csv" : ".csv,.json,.txt";
    $("impFile").value = "";
    $("impText").value = "";
    $("impText").placeholder = schedule ? "例如：数据结构" : points ? "例如：二叉树后序遍历" : "例如：数据结构 实验报告 2026-12-10";
    $("impCourseRow").hidden = !points;
    showPage("import", $(links[kind]));
    if (points) {
      const select = $("impCourse");
      const update = () => {
        const selected = select.value || catalogState.course;
        select.replaceChildren(new Option("选择已录入的课程", ""),
          ...courses.map(row => new Option(row.courseName, row.courseName)));
        select.value = courses.some(row => row.courseName === selected) ? selected : courses.length === 1 ? courses[0].courseName : "";
      };
      update();
      void loadCatalog().then(update).catch(error => reportImport(error.message, true));
    }
  }

  function appendImportRow(values = {}) {
    const row = document.createElement("div");
    row.className = "import-row";
    const fields = Object.entries(importFields[importKind]).map(([name, [label, type, required, max]]) => {
      const value = values[name] || "";
      let field;
      if (name === "priority") field = '<select name="priority">' + priorities(value || "中") + '</select>';
      else if (name === "type") field = '<select name="type"><option value="assignment">作业</option><option value="exam"' +
        (value === "exam" ? ' selected' : '') + '>考试</option></select>';
      else field = '<input name="' + name + '" type="' + (type || "text") +
        '" value="' + escapeHtml(value) + '"' + (max ? ' maxlength="' + max + '"' : '') + (required ? ' required' : '') + '>';
      return '<label class="field-label">' + label + field + '</label>';
    });
    row.innerHTML = fields.join("") + '<button type="button" class="import-remove">删除此行</button>';
    row.lastElementChild.onclick = () => {
      row.remove();
      $("impSave").disabled = !$("impRows").childElementCount;
    };
    $("impRows").append(row);
    $("impSave").disabled = false;
    return row;
  }

  $("impAdd").onclick = () => {
    if ($("impRows").childElementCount >= 300) return reportImport("一次最多导入 300 条。", true);
    appendImportRow().querySelector("input")?.focus();
  };
  $("impText").oninput = invalidateImport;
  $("impFile").onchange = invalidateImport;
  $("impReviewForm").addEventListener("invalid", event => {
    const field = event.target.closest("label")?.textContent.trim() || "必填项";
    reportImport("请检查预览中的“" + field + "”。", true);
  }, true);
  $("impPreview").onclick = async () => {
    const ticket = ++importTicket;
    const kind = importKind;
    $("impPreview").disabled = true;
    reportImport("正在解析…");
    try {
      const file = $("impFile").files[0];
      const input = { kind };
      if (file?.type.startsWith("image/")) input.imageBase64 = await imageToBase64(file);
      else {
        if (file?.size > 250000) throw new Error("文件过大，请分批导入。");
        input.text = file ? await file.text() : $("impText").value;
      }
      let response;
      if (kind === "points") {
        if (!$("impCourse").value) throw new Error("请先选择已录入的课程。");
        const names = (input.text || "").replace(/^\uFEFF/, "").split(/\r?\n/)
          .map(line => line.trim().replace(/^[-*]\s+|^\d+[.、]\s*/, "").replace(/^"(.*)"$/, "$1").trim())
          .filter(Boolean);
        if (/^(知识点|知识点名称|名称|knowledgePointName)$/i.test(names[0] || "")) names.shift();
        if (names.length > 300) throw new Error("一次最多预览 300 条，请分批导入。");
        if (!names.length) throw new Error("请填写至少一个知识点。");
        response = { rows: [...new Set(names)].map(name => ({ name })) };
      } else {
        response = await http("/api/v2/workbench/import-preview", "POST", input);
      }
      if (ticket !== importTicket) return;
      $("impRows").replaceChildren();
      (response.rows || []).forEach(appendImportRow);
      $("impReview").hidden = false;
      reportImport("已解析 " + response.rows.length + " 条" + (response.skipped ?
        "，另有 " + response.skipped + " 条格式无效，可修正原文或在预览里补录。" : "，请核对后确认导入。"));
      if (active === "import") $("impReview").scrollIntoView({ block: "nearest" });
    } catch (error) {
      if (ticket === importTicket) reportImport(error.message, true);
    } finally {
      $("impPreview").disabled = false;
    }
  };
  $("impReviewForm").onsubmit = async event => {
    event.preventDefault();
    if ($("impSave").disabled) return;
    const kind = importKind;
    const names = Object.keys(importFields[kind]);
    const rows = [...$("impRows").children].map(row => Object.fromEntries(
      names.map(name => [name, row.querySelector('[name="' + name + '"]').value.trim()])));
    if (!rows.length) return;
    for (const [index, row] of rows.entries()) {
      if (names.some(name => {
        const [, , required, max] = importFields[kind][name];
        return (required && !row[name]) || (max && row[name].length > max);
      })) return reportImport("请检查第 " + (index + 1) + " 行的必填项或文字长度。", true);
      const date = row.examDate || row.dueDate;
      if (date && !/^\d{4}-\d{2}-\d{2}$/.test(date)) return reportImport("第 " + (index + 1) + " 行的日期须使用四位年份。", true);
    }
    const courseName = $("impCourse").value;
    if (kind === "points" && !courseName) return reportImport("请先选择已录入的课程。", true);
    const ticket = importTicket;
    const owner = window.workbenchToken();
    $("impSave").disabled = true;
    $("impReview").inert = true;
    $("impPreview").disabled = true;
    reportImport("正在导入…");
    try {
      const payload = kind === "schedule" ? { courses: rows } : kind === "points" ?
        { courseName, names: rows.map(row => row.name) } : { items: rows };
      const data = await http("/api/v2/agent/" + kind, "POST", payload);
      if (owner !== window.workbenchToken()) return;
      const summary = kind === "points" ? "“" + courseName + "”已加入 " + data.added.length + " 个新知识点。" :
        "已导入 " + data.saved + " 条" + (kind === "schedule" ? "课程" : "截止事项") + "。";
      const message = [summary, window.Ark.rewardText(data.rewards)].filter(Boolean).join(" ");
      const reviewRecommendations = kind === "schedule" && data.recommendCourses?.length &&
        ticket === importTicket && active === "import";
      if (ticket === importTicket) {
        invalidateImport();
        $("impText").value = $("impFile").value = "";
        reportImport(message);
        if (active === "import") window.scrollTo(0, 0);
      }
      if (kind === "schedule") suggestCourses(data.recommendCourses, reviewRecommendations);
      if (reviewRecommendations) {
        showPage("courses");
        showNotice(message);
        return;
      }
      if (kind === "deadlines") {
        void renderStudy();
        if (active === "tasks") void loadTasks();
      } else void loadCatalog().catch(error => showNotice(error.message));
      if (kind === "points") void loadProfile();
    } catch (error) {
      if (ticket === importTicket) {
        reportImport(error.message, true);
        $("impSave").disabled = false;
      }
    } finally {
      $("impReview").inert = false;
      $("impPreview").disabled = false;
    }
  };

  async function loadPersonal() {
    const [profileResult] = await Promise.allSettled([getJson("/api/v2/agent/profile")]);
    const profile = profileResult.value;
    $("personalData").innerHTML = profile ?
      '<dl class="record-list"><div class="record-row"><dt>学习知识点</dt><dd>' + (profile.mastery || []).length +
      '</dd></div><div class="record-row"><dt>已评估</dt><dd>' + (profile.mastery || []).filter(row => row.assessed).length +
      '</dd></div><div class="record-row"><dt>错题</dt><dd>' + (profile.wrongBook || []).length + '</dd></div></dl>' :
      notice("当前无法读取学习数据。");
    void window.Ark.loadAccountPanel?.();
  }

  let tasksTicket = 0;
  async function loadTasks() {
    const ticket = ++tasksTicket;
    const [reminderResult, deadlineResult] = await Promise.allSettled([
      getJson("/api/v1/today"), getJson("/api/v2/workbench/deadlines")
    ]);
    if (ticket !== tasksTicket) return;
    const reminders = reminderResult.value?.allTasks || [];
    const due = ordered((deadlineResult.value?.deadlines || []).filter(item => !item.completed), item => item.daysLeft);
    const total = deadlineResult.status === "fulfilled" ? due.length : "—";
    $("taskSummary").innerHTML = stat("未完成 DDL", total) + stat("已经逾期", total === "—" ? total :
      due.filter(item => item.days != null && item.days < 0).length) + stat("今天截止", total === "—" ? total :
      due.filter(item => item.days === 0).length) + stat("计划待办", reminderResult.status === "fulfilled" ? reminders.length : "—");
    $("taskDeadlines").innerHTML = due.map(({ row, tag }) =>
      '<article class="archive-row"><div><h3>' + escapeHtml(row.title) + '</h3><p class="src">' +
      escapeHtml([row.courseName, row.dueDate].filter(Boolean).join(" · ")) + '</p>' + marker(tag) +
      '</div><div class="archive-actions">' + deadlineProgress(row) + '</div></article>').join("") ||
      notice(deadlineResult.status === "rejected" ? "截止提醒暂时无法读取。" : "暂无未完成的作业或考试。");
    $("taskPlan").innerHTML = reminders.map(task => archiveItem(task.title || task.objectTitle || "学习待办",
      [task.courseName, task.reason || (task.status === "snoozed" ? "已稍后提醒" : "等待处理"),
        task.durationMinutes > 0 ? task.durationMinutes + " 分钟" : ""].filter(Boolean).join(" · "))).join("") ||
      notice(reminderResult.status === "rejected" ? "计划待办暂时无法读取。" : "暂时没有复习待办。");
  }

  async function openToday() {
    openModal("今日学习建议", '<p class="empty" role="status">正在读取学习安排…</p>');
    const content = $("modalBody");
    const loading = content.firstElementChild;
    const isCurrent = () => loading.isConnected && $("modal").classList.contains("open");
    const details = (title, items) => '<article class="archive-row"><div><h3>' + escapeHtml(title) +
      '</h3><p class="src">' + escapeHtml(items.filter(Boolean).join(" · ")) + '</p></div></article>';
    const taskRow = task => details(task.title, [task.courseName, task.reason,
      task.durationMinutes > 0 ? task.durationMinutes + " 分钟" : ""]);
    const dueRow = ({ row, days }) => details(row.title, [row.courseName, row.dueDate,
      days < 0 ? "已逾期" : days === 0 ? "今天截止" : days + " 天后截止"]);
    try {
      const [today, study] = await Promise.all([getJson("/api/v1/today"), getJson("/api/v2/workbench/deadlines")]);
      if (!isCurrent()) return;
      const due = ordered((study.deadlines || []).filter(row => !row.completed), row => row.daysLeft);
      const dueNow = due.filter(item => item.days <= 0);
      const nextDue = dueNow[0] || (!today.highlight && due.find(item => item.days <= 3));
      const next = nextDue ? dueRow(nextDue) : today.highlight ? taskRow(today.highlight) : "";
      content.innerHTML = next ? '<h4>建议先做</h4>' + next : notice(today.guidance || "暂时没有可推荐的复习任务。");
      content.insertAdjacentHTML("beforeend", '<div class="panel-actions"><button type="button" id="todayOpenPlan">查看复习计划</button>' +
        '<button type="button" id="todayOpenTasks">查看待办与提醒</button></div>');
      $("todayOpenPlan").onclick = () => { closeModal(); openAgent("planner"); };
      $("todayOpenTasks").onclick = () => { closeModal(); showPage("tasks"); };
    } catch (error) {
      if (isCurrent()) loading.textContent = "学习安排暂时无法读取：" + error.message;
    }
  }

  async function editLearningProfile() {
    const title = "更新学习画像";
    openModal(title, '<p class="empty" role="status">正在读取学习画像…</p>');
    const loading = $("modalBody").firstElementChild;
    const isCurrent = () => loading.isConnected && $("modal").classList.contains("open");
    try {
      const [identity, catalog] = await Promise.all([getJson("/api/v1/auth/me"), getJson("/api/v2/agent/catalog")]);
      const path = "/api/v1/profile/" + encodeURIComponent(identity.user.userId);
      const { profile, profileVersion } = await getJson(path);
      if (!isCurrent()) return;
      const chosen = profile.targetCourses || [];
      const names = [...new Set([...chosen, ...(catalog.courses || []).map(course => course.courseName)])];
      if (!names.length) {
        openModal(title, notice("添加课程后即可设置学习目标和空闲时间。") +
          '<button type="button" class="primary" id="addProfileCourse">添加课程</button>');
        $("addProfileCourse").onclick = () => { closeModal(); showPage("courses"); openOnboard(); };
        return;
      }
      const choices = names.map(name => '<label><input type="checkbox" name="course" value="' + escapeHtml(name) + '"' +
        (chosen.includes(name) ? ' checked' : '') + '> ' + escapeHtml(name) + '</label>').join("");
      bindModal(title, '<form><fieldset class="profile-targets"><legend>目标课程</legend>' + choices + '</fieldset>' +
        '<label class="field-label">学习目标<textarea name="goal" maxlength="200" rows="3">' + escapeHtml(profile.goal) + '</textarea></label>' +
        '<label class="field-label">空闲时段（每行一段，格式 HH:MM-HH:MM）<textarea name="slots" rows="3">' +
        escapeHtml((profile.freeTimeSlots || []).join("\n")) + '</textarea></label>' +
        '<button type="submit" class="primary">保存学习画像</button><p class="page-status" role="status"></p></form>',
      async (values, form) => {
        const targetCourses = new FormData(form).getAll("course");
        if (!targetCourses.length) throw new Error("请选择至少一门目标课程。");
        const freeTimeSlots = values.slots.split("\n").map(slot => slot.trim()).filter(Boolean);
        await http(path + "/preferences", "PUT", { targetCourses, goal: values.goal, freeTimeSlots, expectedProfileVersion: profileVersion });
        if (!form.isConnected || !$("modal").classList.contains("open")) return;
        closeModal();
        showPage("profile");
        showNotice("学习画像已更新。");
      });
    } catch (error) {
      if (isCurrent()) loading.textContent = "学习画像暂时无法读取：" + error.message;
    }
  }

  function setLocalMode(useLocal, announce = false) {
    if (window.workbenchLocalGuest) return;
    const control = $("localChatMode");
    control.setAttribute("aria-pressed", String(useLocal));
    control.textContent = "回答来源 · " + (useLocal ? "本地规则 / 模型" : "AgentArts");
    if (announce) $("tip").textContent = useLocal ? "接下来的消息将使用本地编排。" : "接下来的消息将发送到 AgentArts。";
  }

  const skillGroups = [
    ["添加内容", [
      ["image", "添加图片", "可以上传一张错题图片。识别后，你可以先校对题干，再查看解析。", "打开错题识别", () => window.Ark.openPhoto()],
      ["file", "添加文件", "可以把讲义导入课程知识库，后续按资料检索和出题。", "选择讲义文件", () => window.Ark.chooseLecture()]
    ]],
    ["学习功能", [
      ["today-advice", "今日学习建议", "从当前计划和临近截止的事项中，查看今天可以优先做什么。", "查看学习建议", () => void openToday()],
      ["wrong-question", "错题诊断", "准备好题图或题干后，可以查看错因和解题步骤。", "打开错题诊断", () => window.Ark.openPhoto()],
      ["profile", "学情画像", "按科目查看掌握度、知识点和雷达图，了解哪些内容需要多练。", "查看学情画像", () => showPage("profile")],
      ["today-tasks", "待办与提醒", "把作业、考试截止和复习计划中的待办放在一起查看。", "打开待办与提醒", () => showPage("tasks")],
      ["edit-profile", "更新学习画像", "可以调整目标课程、学习目标和空闲时段，供后续规划使用。", "编辑学习画像", () => void editLearningProfile()]
    ]],
    ["练习与规划", [
      ["diagnosis", "找出薄弱知识点", "可以根据已有作答和错题证据，找出值得优先复习的知识点。", "进入学情诊断", () => openAgent("diagnosis")],
      ["planner", "按可用时间重排计划", "选定课程和可用时间后，可以查看哪些任务适合保留、调整或延后。", "进入复习规划", () => openAgent("planner")],
      ["topic-practice", "按知识点出题", "选一个学习范围内的知识点，由大模型生成5至10道题。", "打开知识点练习", () => showPage("practice")],
      ["course-practice", "根据课程讲义出题", "选一门已上传讲义的课程，就可以按资料生成短测。", "准备讲义短测", () => window.Ark.coursePractice()],
      ["quiz", "课程题库短测", "可以从课程题库抽题。交卷后能查看得分和复习建议。", "打开题库短测", () => void window.Ark.localQuiz()],
      ["recent-practice", "继续最近的练习题", "可以查看最近生成的练习，继续作答。", "打开最近练习", () => window.Ark.recentPractice()]
    ]]
  ];
  const skillsById = new Map(skillGroups.flatMap(([, skills]) => skills.map(([id, title, reply, label, open]) =>
    [id, { id, title, reply, label, open }])));

  function renderSkillReply(reply, skill) {
    const bubble = addMsg("agent", reply);
    if (!skill) return bubble;
    const actions = document.createElement("div");
    actions.className = "skill-reply-actions";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = skill.label;
    button.addEventListener("click", () => skill.open());
    actions.append(button);
    bubble.append(actions);
    chat.scrollTop = chat.scrollHeight;
    return bubble;
  }

  function drawSkills() {
    const search = $("skillSearch").value.trim().toLowerCase();
    $("skillList").innerHTML = skillGroups.map(([label, skills]) => {
      const matches = skills.map(([id, name, description]) => {
        return (name + description).toLowerCase().includes(search) ?
          '<button type="button" data-skill="' + id + '"><strong>' + escapeHtml(name) +
          '</strong><small>' + escapeHtml(description) + '</small></button>' : "";
      }).join("");
      const attachments = label === "添加内容" ? ' skill-attachments' : '';
      return matches ? '<div class="skill-group' + attachments + '" role="group" aria-label="' + escapeHtml(label) +
        '"><p aria-hidden="true">' + escapeHtml(label) + '</p>' + matches + '</div>' : "";
    }).join("") || notice("没有匹配的学习技能。");
  }
  function toggleSkills(open, restore = false) {
    $("skillPanel").hidden = !open;
    $("openSkills").setAttribute("aria-expanded", String(open));
    if (open) {
      $("skillSearch").value = "";
      drawSkills();
      $("skillSearch").focus();
    } else if (restore) $("openSkills").focus();
  }
  $("openSkills").onclick = () => toggleSkills($("skillPanel").hidden);
  $("skillSearch").oninput = drawSkills;
  $("skillList").onclick = event => {
    const button = event.target.closest("[data-skill]");
    if (!button) return;
    const skill = skillsById.get(button.dataset.skill);
    if (!skill) return;
    if (working()) {
      showNotice("请等待当前回复结束，再选择学习技能。");
      return;
    }
    toggleSkills(false, true);
    addMsg("user", skill.title);
    renderSkillReply(skill.reply, skill);
    void window.recordConversationTurn(sessionId, makeId(), skill.title, skill.reply, true, "skill", { skillId: skill.id });
  };
  $("skillPanel").onkeydown = event => {
    if (event.key === "Escape") {
      event.preventDefault();
      toggleSkills(false, true);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const buttons = [...$("skillList").querySelectorAll("button")];
      const index = buttons.indexOf(document.activeElement);
      const next = index < 0 ? 0 : (index + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
      buttons[next]?.focus();
    }
  };
  document.addEventListener("pointerdown", event => {
    if (!$("skillPanel").hidden && !event.target.closest(".skill-control")) toggleSkills(false);
  });


  window.Ark = {
    showPage, showNotice, http, notice, syncCourses, courses: () => courses, bindModal, showChatPrompt, working,
    suggestCourses, renderOnboardRecommendation,
    selectNavigationAction: button => selectNavigation(button, "true"),
    openPlanSettings: () => openAgent("planner"),
  };
  nav.onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.id === "newChat") return newConversation(button);
    if (button.dataset.agent) return openAgent(button.dataset.agent, button);
    if (button.dataset.import) return openImportView(button.dataset.import);
    if (button.dataset.page && button.id !== "btnPhoto") showPage(button.dataset.page, button);
  };
  root.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button?.dataset.finishDeadline) void finishDeadline(button);
    if (button?.dataset.agent) openAgent(button.dataset.agent, button);
    if (button?.hasAttribute("data-new-chat")) newConversation();
    if (button?.dataset.import) openImportView(button.dataset.import);
    if (button?.dataset.workPage) showPage(button.dataset.workPage);
    if (button?.dataset.practiceCourse) window.Ark.openTopicPractice?.(button.dataset.practiceCourse, button.dataset.practicePoint);
  });

  async function finishDeadline(button) {
    if (button.disabled || !confirm("已完成「" + button.closest(".archive-row, .record-row")?.querySelector("h3,strong")?.textContent + "」并检查过成果了吗？")) return;
    button.disabled = true;
    try {
      const result = await http("/api/v2/workbench/deadlines/" + encodeURIComponent(button.dataset.finishDeadline) +
        "/complete", "POST");
      showNotice(window.Ark.rewardText(result.rewards) || "学习任务已完成。");
      await renderStudy();
      if (active === "tasks") await loadTasks();
      void window.loadPlan?.();
    } catch (error) {
      showNotice(error.message);
      button.disabled = false;
    }
  }
  $("railToggle").onclick = () => {
    const expanded = $("sideRail").toggleAttribute("data-mobile-open");
    $("railToggle").setAttribute("aria-expanded", String(expanded));
  };
  $("profileDetails").onclick = showProfileOverview;
  $("editLearningProfile").onclick = editLearningProfile;
  $("localChatMode").onclick = event => setLocalMode(event.currentTarget.getAttribute("aria-pressed") !== "true", true);
  $("input").addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      $("messageForm").requestSubmit();
    }
  });
})();
