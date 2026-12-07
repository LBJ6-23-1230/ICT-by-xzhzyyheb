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
    $("workNotice").textContent = text;
    $("workNotice").hidden = !text;
    clearTimeout(toastTimer);
    if (text) toastTimer = setTimeout(() => { $("workNotice").hidden = true; }, 6000);
  }
  window.showWorkNotice = showNotice;

  function selectNavigation(button, current) {
    nav.querySelector('[aria-current]')?.removeAttribute("aria-current");
    if (!button) return;
    button.setAttribute("aria-current", current);
    const group = button.closest("details");
    if (group) group.open = true;
  }

  function showPage(page, source, focus = true) {
    const panel = areas.find(area => area.dataset.screen === page);
    if (!panel) return;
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
    }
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
    secretary: ["学习秘书", "查看待办、截止与提醒。", "打开学习待办", () => showPage("personal")],
    diagnosis: ["学情诊断", "根据掌握度和错题证据，找出接下来优先复习的知识点。", "发起学情诊断",
      () => showChatPrompt("根据最近的作答记录，帮我诊断薄弱知识点并给出依据。")],
    planner: ["复习规划", "选课程并按可用时间重排，查看任务与计划变更。", "", null],
    exercise: ["练习辅导", "根据课程讲义出题，也可打开已经生成的题目。", "进入课程短测", () => {
      showPage("chat");
      window.Ark.coursePractice();
    }],
    assessment: ["学习评估", "查看判分、错题及知识点掌握情况。", "查看学情画像", () => showPage("profile")]
  };

  function showChatPrompt(text) {
    showPage("chat");
    $("input").value = text;
    $("input").focus();
    void send();
  }

  function openAgent(name, source) {
    const role = agentRoles[name];
    if (!role) return;
    $("agentHeading").textContent = role[0];
    $("agentPlan").hidden = name !== "planner";
    $("agentInformation").innerHTML = '<p>' + escapeHtml(role[1]) + '</p>' +
      (role[2] ? '<button class="primary" type="button" id="agentAction">' + escapeHtml(role[2]) + '</button>' : '');
    if (role[3]) $("agentAction").onclick = role[3];
    showPage("agent", source);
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
    return { rank: tag === "高" ? 0 : tag === "中" ? 1 : tag === "低" ? 2 : 3, tag };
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
    const pick = $("recommendCourse");
    const last = pick.value;
    pick.replaceChildren(new Option("选择课程", ""));
    courses.forEach(row => pick.add(new Option(row.courseName, row.courseName)));
    pick.value = courses.some(row => row.courseName === last) ? last : courses.length === 1 ? courses[0].courseName : "";
    $("courseRows").innerHTML = ordered(courses, row => daysUntil(row.examDate)).map(({ row, tag }) =>
      '<article class="archive-row"><div><h3>' + escapeHtml(row.courseName) + '</h3><p class="src">' +
      escapeHtml(row.examDate ? "考试 " + row.examDate : "考试日期待填写") + ' · ' + escapeHtml(row.pointCount) +
      ' 个知识点</p>' + marker(tag) + '</div><div class="archive-actions"><button type="button" data-points="' +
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
        await http("/api/v2/agent/courses", "POST", { ...data, oldName: name });
        closeModal();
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

  $("recommendForm").onsubmit = async event => {
    event.preventDefault();
    const button = event.currentTarget.querySelector("button");
    const output = $("recommendResult");
    const course = $("recommendCourse").value;
    button.disabled = true;
    output.textContent = "正在生成推荐…";
    try {
      const data = await http("/api/v2/workbench/recommend-points", "POST", { courseName: course });
      output.innerHTML = '<p class="src">' + (data.usedMaterials ? "根据本课程讲义生成 · 请核对后加入" : "按课程名称生成 · 请核对后加入") +
        '</p><div>' + data.points.map(point => '<label class="field-label"><span><input type="checkbox" value="' +
          escapeHtml(point) + '" checked style="width:auto"> ' + escapeHtml(point) + '</span></label>').join("") +
        '</div><button type="button" class="primary" id="acceptPoints">加入选中的知识点</button>';
      $("acceptPoints").onclick = async event => {
        const names = [...output.querySelectorAll("input:checked")].map(input => input.value);
        if (!names.length) return;
        event.currentTarget.disabled = true;
        try {
          await http("/api/v2/agent/points", "POST", { courseName: course, names });
          await loadCatalog();
          void loadProfile();
          output.textContent = "已加入 " + course + " 的学习范围。";
        } catch (error) {
          output.textContent = error.message;
        }
      };
    } catch (error) {
      output.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  };

  let importKind = "";
  let importRows = [];
  let importTicket = 0;
  const importStatus = $("impStatus");
  function invalidateImport() {
    ++importTicket;
    importRows = [];
    $("impRows").replaceChildren();
    $("impSave").disabled = true;
    importStatus.textContent = "";
  }

  function openImportView(kind) {
    importKind = kind;
    invalidateImport();
    const schedule = kind === "schedule";
    selectNavigation($(schedule ? "btnSchedule" : "btnDeadline"), "true");
    $("impTitle").textContent = schedule ? "导入课表" : "导入截止";
    $("impHint").textContent = schedule ? "支持课表截图、CSV、JSON 和逐行课程名，检查预览后确认。" :
      "支持 CSV、JSON，或逐行输入「课程 事项 YYYY-MM-DD」，检查预览后确认。";
    $("impFile").accept = schedule ? "image/*,.csv,.json,.txt" : ".csv,.json,.txt";
    $("impFile").value = "";
    $("impText").value = "";
    $("impText").placeholder = schedule ? "例如：数据结构" : "例如：数据结构 实验报告 2026-12-10";
    showDialog("importModal");
  }
  $("impClose").onclick = () => { invalidateImport(); hideDialog("importModal"); };
  $("impText").oninput = invalidateImport;
  $("impFile").onchange = invalidateImport;
  $("impPreview").onclick = async () => {
    const ticket = ++importTicket;
    importRows = [];
    $("impSave").disabled = true;
    $("impPreview").disabled = true;
    importStatus.textContent = "正在解析…";
    try {
      const file = $("impFile").files[0];
      const input = { kind: importKind };
      if (file?.type.startsWith("image/")) {
        input.imageBase64 = await imageToBase64(file);
      } else {
        if (file?.size > 250000) throw new Error("文件过大，请分批导入。");
        input.text = file ? await file.text() : $("impText").value;
      }
      const response = await http("/api/v2/workbench/import-preview", "POST", input);
      if (ticket !== importTicket || !$("importModal").classList.contains("open")) return;
      importRows = response.rows || [];
      $("impRows").innerHTML = '<ul class="record-list">' + importRows.map(row => '<li class="record-row"><span>' +
        escapeHtml([row.courseName, row.title].filter(Boolean).join(" · ")) + '</span><span class="src">' +
        escapeHtml([row.examDate || row.dueDate, row.priority].filter(Boolean).join(" · ")) + '</span></li>').join("") + '</ul>';
      importStatus.textContent = "可导入 " + importRows.length + " 条" + (response.skipped ? "，另有 " + response.skipped + " 条格式无效。" : "。");
      $("impSave").disabled = !importRows.length;
    } catch (error) {
      if (ticket === importTicket) importStatus.textContent = error.message;
    } finally {
      $("impPreview").disabled = false;
    }
  };
  $("impSave").onclick = async () => {
    if (!importRows.length) return;
    const kind = importKind;
    const rows = importRows;
    const ticket = importTicket;
    $("impSave").disabled = true;
    importStatus.textContent = "正在导入…";
    try {
      const data = await http("/api/v2/agent/" + kind, "POST", kind === "schedule" ? { courses: rows } : { items: rows });
      if (ticket === importTicket && $("importModal").classList.contains("open")) hideDialog("importModal");
      showNotice(["已导入 " + data.saved + " 条" + (kind === "schedule" ? "课程" : "截止事项"),
        window.Ark.rewardText(data.rewards)].filter(Boolean).join(" · "));
      void renderStudy();
      void window.loadPlan?.();
      if (kind === "schedule") void loadCatalog().catch(error => showNotice(error.message));
      if (active === "personal") void loadPersonal();
    } catch (error) {
      if (ticket === importTicket) {
        importStatus.textContent = error.message;
        $("impSave").disabled = false;
      }
    }
  };

  async function loadPersonal() {
    const [profileResult, reminderResult, deadlineResult] = await Promise.allSettled([
      getJson("/api/v2/agent/profile"),
      getJson("/api/v1/today"),
      getJson("/api/v2/workbench/deadlines")
    ]);
    const profile = profileResult.value;
    $("personalData").innerHTML = profile ?
      '<dl class="record-list"><div class="record-row"><dt>学习知识点</dt><dd>' + (profile.mastery || []).length +
      '</dd></div><div class="record-row"><dt>已评估</dt><dd>' + (profile.mastery || []).filter(row => row.assessed).length +
      '</dd></div><div class="record-row"><dt>错题</dt><dd>' + (profile.wrongBook || []).length + '</dd></div></dl>' :
      notice("当前无法读取学习数据。");
    const reminders = reminderResult.value?.allTasks || [];
    const due = ordered((deadlineResult.value?.deadlines || []).filter(item => !item.completed), item => item.daysLeft);
    $("personalReminders").innerHTML = reminders.map(task =>
      '<article class="archive-row"><div><h3>' + escapeHtml(task.title || task.objectTitle || "学习待办") +
      '</h3><p class="src">' + escapeHtml(task.reason || (task.status === "snoozed" ? "已稍后提醒" : "等待处理")) +
      '</p></div></article>').join("") + due.map(({ row, tag }) =>
      '<article class="archive-row"><div><h3>' + escapeHtml(row.title) + '</h3><p class="src">' +
      escapeHtml(row.dueDate) + '</p>' + marker(tag) + '</div><div class="archive-actions">' +
      deadlineProgress(row) + '</div></article>').join("") ||
      notice(reminderResult.status === "rejected" && deadlineResult.status === "rejected" ? "待办暂时无法读取。" : "暂无待办和截止提醒。");

    void window.Ark.loadAccountPanel?.();
  }

  async function openToday(suggestions) {
    openModal(suggestions ? "今日学习建议" : "今日任务", '<p class="empty" role="status">正在读取学习安排…</p>');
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
      if (suggestions) {
        const nextDue = dueNow[0] || (!today.highlight && due.find(item => item.days <= 3));
        const next = nextDue ? dueRow(nextDue) : today.highlight ? taskRow(today.highlight) : "";
        content.innerHTML = next ? '<h4>建议先做</h4>' + next : notice(today.guidance || "暂时没有可推荐的复习任务。");
      } else {
        content.innerHTML = '<h4>今日截止与逾期</h4>' + (dueNow.map(dueRow).join("") || notice("没有今天截止或逾期的事项。")) +
          '<h4>计划待办与复习提醒</h4>' + ((today.allTasks || []).map(taskRow).join("") || notice("暂无计划待办。"));
      }
      content.insertAdjacentHTML("beforeend", '<div class="panel-actions"><button type="button" id="todayOpenPlan">查看复习计划</button>' +
        (suggestions ? '<button type="button" id="todayOpenTasks">查看今日任务</button>' : '') + '</div>');
      $("todayOpenPlan").onclick = () => { closeModal(); openAgent("planner"); };
      if (suggestions) $("todayOpenTasks").onclick = () => void openToday(false);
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
      ["image", "添加图片", "可以上传一张错题图片。识别后，你可以先校对题干，再查看解析。", "打开错题识别", () => window.Ark.openPhoto(true)],
      ["file", "添加文件", "可以把讲义导入课程知识库，后续按资料检索和出题。", "选择讲义文件", () => window.Ark.chooseLecture()]
    ]],
    ["学习功能", [
      ["today-advice", "今日学习建议", "从当前计划和临近截止的事项中，查看今天可以优先做什么。", "查看学习建议", () => void openToday(true)],
      ["wrong-question", "错题诊断", "准备好题图或题干后，可以查看错因和解题步骤。", "打开错题诊断", () => window.Ark.openPhoto()],
      ["profile", "学情画像", "按科目查看掌握度、知识点和雷达图，了解哪些内容需要多练。", "查看学情画像", () => showPage("profile")],
      ["today-tasks", "今日任务", "把今天截止的事项和计划待办放在一起查看。", "查看今日任务", () => void openToday(false)],
      ["edit-profile", "更新学习画像", "可以调整目标课程、学习目标和空闲时段，供后续规划使用。", "编辑学习画像", () => void editLearningProfile()]
    ]],
    ["练习与规划", [
      ["diagnosis", "找出薄弱知识点", "可以根据已有作答和错题证据，找出值得优先复习的知识点。", "进入学情诊断", () => openAgent("diagnosis")],
      ["planner", "按可用时间重排计划", "选定课程和可用时间后，可以查看哪些任务适合保留、调整或延后。", "进入复习规划", () => openAgent("planner")],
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
    selectNavigationAction: button => selectNavigation(button, "true"),
    openPlanSettings: () => openAgent("planner"),
  };
  nav.onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.id === "newChat") return newConversation(button);
    if (button.dataset.agent) return openAgent(button.dataset.agent, button);
    if (button.dataset.page) showPage(button.dataset.page, button);
  };
  root.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button?.dataset.finishDeadline) void finishDeadline(button);
    if (button?.dataset.agent) openAgent(button.dataset.agent, button);
    if (button?.hasAttribute("data-new-chat")) newConversation();
    if (button?.dataset.import) openImportView(button.dataset.import);
  });

  async function finishDeadline(button) {
    if (button.disabled) return;
    button.disabled = true;
    try {
      const result = await http("/api/v2/workbench/deadlines/" + encodeURIComponent(button.dataset.finishDeadline) +
        "/complete", "POST");
      showNotice(window.Ark.rewardText(result.rewards) || "学习任务已完成。");
      await renderStudy();
      if (active === "personal") await loadPersonal();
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
  $("btnSchedule").onclick = () => openImportView("schedule");
  $("btnDeadline").onclick = $("studyDeadline").onclick = () => openImportView("deadlines");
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
