(() => {
  const courseSelect = $("activeCourse");
  const minutesInput = $("planMinutes");
  const planStatus = $("planStatus");
  const planContent = $("planContent");
  const planReview = $("planReview");
  const applyButton = $("applyBudget");
  const notice = message => '<p class="empty">' + escapeHtml(message) + '</p>';
  let currentPlan = null;
  let currentDiff = null;
  let currentReview = null;
  let planRequest = 0;
  let updatingPlan = false;
  let pendingBudget = null;

  async function checkBackend() {
    const badge = $("backendBadge");
    try {
      const response = await apiFetch("/ready", { cache: "no-store" });
      badge.textContent = response.ok ? "后端已就绪" : "数据服务未就绪";
      badge.className = "badge " + (response.ok ? "cloud" : "local");
    } catch {
      badge.textContent = "后端连接失败";
      badge.className = "badge local";
    }
  }

  function syncControls() {
    const starting = !courseSelect.value && (!currentPlan || currentReview?.status === "needs_time" || currentReview?.status === "stale");
    applyButton.textContent = starting ? "保存今日可用时间" : currentPlan ? "按时间重排" : "生成今日计划";
    $("fillPractice").disabled = !currentPlan || updatingPlan;
    if (!currentPlan) $("fillPractice").checked = true;
    applyButton.disabled = updatingPlan || (!starting && !courseSelect.value);
    courseSelect.disabled = updatingPlan || courseSelect.options.length <= 1;
    minutesInput.disabled = updatingPlan;
  }

  // Called by the existing course manager after imports and edits.
  window.syncStudyCourses = courses => {
    const before = courseSelect.value;
    courseSelect.replaceChildren(new Option(courses.length ? "选择课程" : "请先添加课程", ""));
    courses.forEach(course => courseSelect.add(new Option(course.courseName, course.courseName)));
    courseSelect.value = courses.some(course => course.courseName === before) ? before :
      (courses.length === 1 ? courses[0].courseName : currentPlan?.targetCourse || "");
    $("courseTotal").textContent = courses.length;
    syncControls();
    window.Ark.syncCourses(courses);
  };

  function renderReview(host, review) {
    if (!review || !["proposed", "needs_time", "stale"].includes(review.status)) return;
    const section = document.createElement("section");
    section.className = "catalog-status";
    const reason = document.createElement("p");
    reason.textContent = review.reason;
    section.append(reason);
    if (review.status === "proposed") {
      const list = document.createElement("ul");
      list.className = "record-list";
      for (const change of review.changes || []) {
        const row = document.createElement("li");
        row.className = "record-row";
        const after = change.after;
        const placement = !after ? "移出计划" : after.placement === "deferred" ? "待安排" :
          [after.date, after.minutes == null ? "" : after.minutes + " 分钟"].filter(Boolean).join(" · ");
        row.textContent = [change.title, placement].filter(Boolean).join(" · ");
        list.append(row);
      }
      section.append(list);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = review.status === "proposed" ? "采纳复习建议" :
      review.status === "stale" ? "重新复核" : "填写今日可用时间";
    const feedback = document.createElement("p");
    feedback.setAttribute("role", "status");
    section.append(button, feedback);
    button.onclick = async () => {
      if (review.status === "needs_time") {
        window.Ark.openPlanSettings();
        minutesInput.focus();
        return;
      }
      button.disabled = true;
      try {
        const path = review.status === "stale" ? "/refresh" :
          "/" + encodeURIComponent(review.reviewId) + "/accept";
        const state = await getJson("/api/v2/agent/plan-review" + path, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ expectedPlanVersion: review.baseVersion }),
        });
        if (state.review?.status === "accepted") {
          section.replaceChildren(feedback);
          feedback.textContent = "已采纳，复习计划更新至版本 " + state.plan.version + "。";
        }
        await window.loadPlan();
      } catch (error) {
        feedback.textContent = error.message;
        button.disabled = false;
        void window.loadPlan();
      }
    };
    host.append(section);
  }

  function renderPlan() {
    if (!currentPlan) {
      planContent.innerHTML = notice("还没有复习计划。可先导入作业截止，或在学习对话中请 AgentArts 制定计划。");
      return;
    }
    const tasks = currentPlan.tasks || [];
    const deferred = currentPlan.unscheduledTasks || [];
    const budget = currentPlan.budgetSummary;
    const row = (task, deferred = false, showAction = true) => {
      const note = [task.sourceCourse, task.dueDate && "截止 " + task.dueDate,
        deferred ? task.deferredReason : (task.scheduledDate && "安排在 " + task.scheduledDate)
      ].filter(Boolean).join(" · ");
      const action = showAction && task.taskId && !["completed", "cancelled", "deleted"].includes(task.status) ?
        '<button type="button" data-complete-plan-task="' + escapeHtml(task.taskId) + '">标为完成</button>' : "";
      return '<li class="record-row"><span><strong>' + escapeHtml(task.title || task.knowledgePointName || "复习任务") +
        '</strong>' + (note ? '<br><span class="src">' + escapeHtml(note) + '</span>' : '') +
        '</span><div class="archive-actions"><span class="src">' + escapeHtml(task.status === "completed" ? "已完成" :
          task.change === "removed" ? "本版移出" : deferred ? "待安排" + (task.durationMinutes ? " · " + task.durationMinutes + " 分钟" : "") :
          task.durationMinutes != null ? task.durationMinutes + " 分钟" : "待复习") +
        '</span>' + action + '</div></li>';
    };
    const summary = ["版本 " + currentPlan.version,
      Number.isInteger(budget?.availableMinutes) ? "可用 " + budget.availableMinutes + " 分钟" : "",
      Number.isInteger(budget?.scheduledMinutes) ? "已排 " + budget.scheduledMinutes + " 分钟" : "",
      Number.isInteger(budget?.unallocatedMinutes) ? "剩余 " + budget.unallocatedMinutes + " 分钟" : ""
    ].filter(Boolean).join(" · ");
    let html = '<p class="budget-meter">' + escapeHtml(summary) + '</p>';
    if (budget?.unallocatedMinutes) html += '<p>剩余时间可用于复盘或休息。可再添加知识点或任务后重排。</p>';
    if (tasks.length) html += '<ul class="record-list">' + tasks.map(task => row(task)).join("") + '</ul>';
    else html += notice("本计划暂无已排任务。");
    if (deferred.length) {
      html += '<details><summary>暂缓任务 ' + deferred.length + ' 项</summary>' +
        '<ul class="record-list">' +
        deferred.map(task => row(task, true)).join("") + '</ul></details>';
    }
    const diff = currentDiff;
    const reason = diff?.reason || diff?.adjustmentReason || currentPlan.reason;
    if (reason || diff) {
      const versions = diff?.oldVersion != null && diff?.newVersion != null ? " " + diff.oldVersion + " → " + diff.newVersion : "";
      const changes = Array.isArray(diff?.changedTasks) ? diff.changedTasks : [];
      html += '<details><summary>' + escapeHtml(versions ? "计划变更" + versions + " · " + changes.length + " 项" : "安排依据") +
        '</summary>' + (reason ? '<p class="src">' + escapeHtml(reason) + '</p>' : '') +
        (changes.length ? '<ul class="record-list">' + changes.map(task => row(task, task.change === "deferred" || !!task.unscheduledReason, false)).join("") + '</ul>' : '') +
        '</details>';
    }
    planContent.innerHTML = html;
  }

  function usePlan(plan, diff) {
    if (currentPlan?.planId !== plan?.planId || currentPlan?.version !== plan?.version) currentDiff = null;
    currentPlan = plan;
    if (diff?.newVersion === plan?.version && diff?.oldVersion !== diff?.newVersion) currentDiff = diff;
    if (!minutesInput.value && Number.isInteger(plan?.budgetSummary?.availableMinutes)) {
      minutesInput.value = plan.budgetSummary.availableMinutes;
    }
    if (!courseSelect.value && plan?.targetCourse &&
      [...courseSelect.options].some(option => option.value === plan.targetCourse)) {
      courseSelect.value = plan.targetCourse;
    }
    syncControls();
    renderPlan();
  }

  window.loadPlan = async (diff = null) => {
    if (updatingPlan) return;
    const request = ++planRequest;
    try {
      // The review endpoint returns a consistent plan + proposal snapshot.
      // A version of zero is a normal new account, not a failed plan request.
      const workspace = await getJson("/api/v2/agent/plan-review", { cache: "no-store" }).catch(() => null);
      if (request !== planRequest) return;
      let plan = workspace?.plan?.version > 0 ? workspace.plan : null;
      // Keep the legacy read path for imported backlogs that are upgraded on read.
      if (!workspace?.plan || (plan && !plan.calendarDays?.length)) {
        const response = await apiFetch("/api/v1/plans/current", { cache: "no-store" });
        if (response.ok) plan = await response.json();
        else if (response.status !== 404) throw new Error("HTTP " + response.status);
      }
      if (request !== planRequest) return;
      currentReview = workspace?.review || null;
      planReview.replaceChildren();
      renderReview(planReview, currentReview);
      usePlan(plan, diff);
      if (!currentDiff && plan?.version > 1) {
        try {
          const latest = await getJson("/api/v1/plans/" + encodeURIComponent(plan.planId) + "/diff");
          if (request === planRequest && latest.oldVersion !== latest.newVersion && latest.newVersion === plan.version) {
            currentDiff = latest;
            renderPlan();
          }
        } catch { /* Keep the plan visible when the history endpoint is unavailable. */ }
      }
    } catch {
      if (request !== planRequest) return;
      usePlan(null);
      planContent.innerHTML = notice("计划读取失败，请刷新重试。");
    }
  };

  async function applyBudget(event) {
    event.preventDefault();
    if (applyButton.disabled || !event.currentTarget.reportValidity()) return;
    if (!courseSelect.value && (!currentPlan || currentReview?.status === "needs_time" || currentReview?.status === "stale")) {
      updatingPlan = true;
      syncControls();
      try {
        const dateParts = new Intl.DateTimeFormat("en-CA", {
          timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
        }).formatToParts();
        const date = ["year", "month", "day"].map(part => dateParts.find(item => item.type === part).value).join("-");
        const options = { method: "POST", headers: { "Content-Type": "application/json" } };
        await getJson("/api/v2/agent/study-context", {
          ...options, body: JSON.stringify({ date, availableMinutes: Number(minutesInput.value) }),
        });
        await getJson("/api/v2/agent/plan-review/refresh", options);
        planStatus.textContent = "已保存今日可用时间。";
        planStatus.removeAttribute("data-error");
      } catch (error) {
        planStatus.textContent = error.message;
        planStatus.setAttribute("data-error", "");
      } finally {
        updatingPlan = false;
        syncControls();
        await window.loadPlan();
      }
      return;
    }
    const request = { availableMinutes: Number(minutesInput.value), expectedPlanVersion: currentPlan?.version || 0, includePractice: $("fillPractice").checked || !currentPlan,
      targetCourse: courseSelect.value };
    const signature = JSON.stringify([currentPlan?.planId, request]);
    if (pendingBudget?.signature !== signature) {
      pendingBudget = { signature, key: sessionId + "-budget-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8) };
    }
    const key = pendingBudget.key;
    ++planRequest;
    updatingPlan = true;
    syncControls();
    $("refreshPlan").disabled = true;
    planStatus.textContent = "正在按时间重排…";
    planStatus.removeAttribute("data-error");
    try {
      const response = await apiFetch("/api/v1/plans/current/availability", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...request, idempotencyKey: key })
      });
      const payload = await response.json();
      if (!response.ok || !payload.plan) {
        if (response.status === 409) {
          pendingBudget = null;
          updatingPlan = false;
          await window.loadPlan();
          throw new Error("计划已更新，请核对最新版本后再提交。");
        }
        throw new Error(payload.message || "HTTP " + response.status);
      }
      usePlan(payload.plan, payload.planDiff);
      pendingBudget = null;
      planStatus.textContent = payload.changed ? "已按确认的时间重排计划。" : "当前计划已符合时间预算。";
    } catch (error) {
      planStatus.textContent = "重排未完成，" + error.message;
      planStatus.setAttribute("data-error", "");
    } finally {
      updatingPlan = false;
      $("refreshPlan").disabled = false;
      syncControls();
    }
  }

  function coursePractice() {
    const courses = Array.from(courseSelect.options).filter(o => o.value);
    if (!courses.length) return openOnboard();
    if ($("btnSend").disabled) return;
    openModal("按讲义出题", '<form id="lectureQuizForm">' +
      '<label class="field-label">课程<select id="quizCourse" required></select></label>' +
      '<label class="field-label">题量<select id="lectureCount">' +
      [5,6,7,8,9,10].map(n => '<option value="' + n + '">' + n + ' 题</option>').join("") +
      '</select></label><p class="src">每题附讲义原文。考点不足时，展示全部通过核验的题目，不用通用题补足。</p>' +
      '<div class="bar"><button id="startLectureQuiz" class="primary" type="submit">生成练习</button>' +
      '<button id="cancelLectureQuiz" type="button">取消</button></div></form>');
    const picker = $("quizCourse");
    courses.forEach(o => picker.add(new Option(o.text, o.value)));
    picker.value = courseSelect.value || catalogState.course || courses[0].value;
    if (!picker.value) picker.selectedIndex = 0;
    $("cancelLectureQuiz").onclick = closeModal;
    $("lectureQuizForm").onsubmit = event => {
      event.preventDefault();
      const selectedCourse = picker.value;
      const size = $("lectureCount").value;
      closeModal();
      send({ selectedCourse, lectureRequest: "请根据「" + selectedCourse + "」课程讲义出" + size + "道题" });
      $("input").focus();
    };
  }

  function addPractice(session, question, reply, items) {
    const turnId = window.makeWorkbenchId();
    const recording = window.recordConversationTurn(session, turnId, question, reply, true, "quiz", { items });
    if (session !== sessionId) return recording;
    addMsg("user", question);
    const bubble = addMsg("agent", reply);
    renderQuiz(bubble, items, { turnId });
    bubble.querySelector(".opt")?.focus();
    return recording;
  }

  async function localQuiz() {
    const courseName = courseSelect.value || catalogState.course;
    if (!courseName) {
      openOnboard();
      return;
    }
    if (localQuiz.pending) return;
    localQuiz.pending = true;
    const activeSession = sessionId;
    try {
      const data = await getJson("/api/v2/agent/short-quiz", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ courseName }),
      });
      if (!data.exercises?.length) {
        $("tip").textContent = data.message;
        return;
      }
      await addPractice(activeSession, "「" + courseName + "」课程题库短测",
        data.sourceLabel || "课程题库短测", data.exercises);
    } catch (error) {
      $("tip").textContent = error.message;
    } finally {
      localQuiz.pending = false;
    }
  }

  async function openRecentPractice() {
    if (openRecentPractice.pending) return;
    openRecentPractice.pending = true;
    const activeSession = sessionId;
    try {
      const data = await getJson("/api/v2/agent/exercises?limit=3");
      const items = (data.exercises || []).filter(item => item.exerciseId && item.options?.length);
      if (!items.length) {
        $("tip").textContent = "暂无已生成的题目，可先从课程短测出题。";
        return;
      }
      await addPractice(activeSession, "继续最近的练习题", "最近生成的练习", items);
    } catch {
      $("tip").textContent = "最近练习读取失败，请重试。";
    } finally {
      openRecentPractice.pending = false;
    }
  }

  courseSelect.addEventListener("change", syncControls);
  planContent.addEventListener("click", async event => {
    const button = event.target.closest("[data-complete-plan-task]");
    if (!button || button.disabled || !confirm("确定已经完成「" + button.closest("li").querySelector("strong").textContent + "」了吗？")) return;
    button.disabled = true;
    try {
      const result = await window.Ark.http("/api/v2/workbench/plan-tasks/" +
        encodeURIComponent(button.dataset.completePlanTask) + "/complete", "POST");
      window.Ark.showRewards(result.rewards);
      planStatus.textContent = window.Ark.rewardText(result.rewards) || "学习任务已完成。";
      planStatus.removeAttribute("data-error");
      await window.loadPlan();
      void renderStudy();
    } catch (error) {
      planStatus.textContent = error.message;
      planStatus.setAttribute("data-error", "");
      button.disabled = false;
    }
  });
  $("planForm").addEventListener("submit", applyBudget);
  $("refreshPlan").addEventListener("click", () => { planStatus.textContent = ""; void window.loadPlan(); });
  window.Ark.coursePractice = coursePractice;
  window.Ark.localQuiz = localQuiz;
  window.Ark.renderPlanReview = renderReview;
  window.Ark.recentPractice = openRecentPractice;
  window.Ark.loadWorkspace = () => {
    void checkBackend();
    void refreshRuntime();
    void loadProfile();
    void renderStudy();
    void window.loadPlan();
    void loadCatalog().catch(() => { $("courseRows").innerHTML = window.Ark.notice("课程目录暂不可读取。"); });
  };
})();
