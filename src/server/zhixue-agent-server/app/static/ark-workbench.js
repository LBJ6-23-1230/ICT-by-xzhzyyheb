(() => {
  const courseSelect = $("activeCourse");
  const minutesInput = $("planMinutes");
  const planStatus = $("planStatus");
  const planContent = $("planContent");
  const applyButton = $("applyBudget");
  const notice = message => '<p class="empty">' + escapeHtml(message) + '</p>';
  let currentPlan = null;
  let currentDiff = null;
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
    applyButton.disabled = updatingPlan || !currentPlan || !courseSelect.value;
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

  function renderPlan() {
    if (!currentPlan) {
      planContent.innerHTML = notice("还没有复习计划。可先导入作业截止，或在学习对话中请 AgentArts 制定计划。");
      return;
    }
    const tasks = currentPlan.tasks || [];
    const deferred = currentPlan.unscheduledTasks || [];
    const budget = currentPlan.budgetSummary;
    const row = (task, deferred = false) => {
      const note = [task.sourceCourse, task.dueDate].filter(Boolean).join(" · ");
      return '<li class="record-row"><span><strong>' + escapeHtml(task.title || task.knowledgePointName || "复习任务") +
        '</strong>' + (note ? '<br><span class="src">' + escapeHtml(note) + '</span>' : '') +
        '</span><span class="src">' + escapeHtml(task.status === "completed" ? "已完成" :
          task.change === "removed" ? "本版移出" : deferred ? "待安排" : task.durationMinutes != null ? task.durationMinutes + " 分钟" : "待复习") + '</span></li>';
    };
    const summary = ["版本 " + currentPlan.version,
      Number.isInteger(budget?.availableMinutes) ? "可用 " + budget.availableMinutes + " 分钟" : "",
      Number.isInteger(budget?.scheduledMinutes) ? "已排 " + budget.scheduledMinutes + " 分钟" : ""
    ].filter(Boolean).join(" · ");
    let html = '<p class="src">' + escapeHtml(summary) + '</p>';
    if (tasks.length) html += '<ul class="record-list">' + tasks.slice(0, 4).map(task => row(task)).join("") + '</ul>';
    else html += notice("本计划暂无已排任务。");
    if (tasks.length > 4 || deferred.length) {
      html += '<details><summary>其余任务 ' + (Math.max(tasks.length - 4, 0) + deferred.length) + ' 项</summary>' +
        '<ul class="record-list">' + tasks.slice(4).map(task => row(task)).join("") +
        deferred.map(task => row(task, true)).join("") + '</ul></details>';
    }
    const diff = currentDiff;
    const reason = diff?.reason || diff?.adjustmentReason || currentPlan.reason;
    if (reason || diff) {
      const versions = diff?.oldVersion != null && diff?.newVersion != null ? " " + diff.oldVersion + " → " + diff.newVersion : "";
      const changes = Array.isArray(diff?.changedTasks) ? diff.changedTasks : [];
      html += '<details><summary>' + escapeHtml(versions ? "计划变更" + versions + " · " + changes.length + " 项" : "安排依据") +
        '</summary>' + (reason ? '<p class="src">' + escapeHtml(reason) + '</p>' : '') +
        (changes.length ? '<ul class="record-list">' + changes.map(task => row(task, task.change === "deferred" || !!task.unscheduledReason)).join("") + '</ul>' : '') +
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
      const response = await apiFetch("/api/v1/plans/current", { cache: "no-store" });
      const plan = response.ok ? await response.json() : null;
      if (request !== planRequest) return;
      if (!response.ok && response.status !== 404) throw new Error("HTTP " + response.status);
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
    const request = { availableMinutes: Number(minutesInput.value), expectedPlanVersion: currentPlan.version,
      targetCourse: courseSelect.value };
    const signature = JSON.stringify([currentPlan.planId, request]);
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
      planStatus.textContent = payload.changed ? "已按本地规则重排计划。" : "当前计划已符合时间预算。";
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
    const course = courseSelect.value || catalogState.course;
    if (!course) {
      openOnboard();
      return;
    }
    if ($("btnSend").disabled) return;
    $("input").value = "请根据「" + course + "」课程讲义出两道课程短测题，并标注每题的讲义依据。";
    send();
    $("input").focus();
  }

  async function openRecentPractice() {
    if (openRecentPractice.pending) return;
    openRecentPractice.pending = true;
    try {
      const data = await getJson("/api/v2/agent/exercises?limit=3");
      const items = (data.exercises || []).filter(item => item.exerciseId && item.options?.length);
      if (!items.length) {
        $("tip").textContent = "暂无已生成的题目，可先从课程短测出题。";
        return;
      }
      const bubble = addMsg("agent", "最近生成的练习");
      renderQuiz(bubble, items);
      bubble.querySelector(".opt")?.focus();
    } catch {
      $("tip").textContent = "最近练习读取失败，请重试。";
    } finally {
      openRecentPractice.pending = false;
    }
  }

  courseSelect.addEventListener("change", syncControls);
  $("planForm").addEventListener("submit", applyBudget);
  $("refreshPlan").addEventListener("click", () => { planStatus.textContent = ""; void window.loadPlan(); });
  window.Ark.coursePractice = coursePractice;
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
