(() => {
  const ark = window.Ark;
  const courseSelect = $("topicPracticeCourse");
  const pointSelect = $("topicPracticePoint");
  const start = $("topicPracticeStart");
  const status = $("topicPracticeStatus");
  const archive = $("archivePoints");
  let catalog = { courses: [], points: [] };
  let archiveCourse = "";
  let practiceTicket = 0;
  let archiveTicket = 0;
  let generating = false;
  let pendingRound;
  let lastRound;

  function pointsFor(course) {
    return catalog.points.filter(point => point.inScope && point.course === course);
  }

  function fill(select, rows, placeholder, selected, value, label) {
    select.replaceChildren(new Option(placeholder, ""), ...rows.map(row => new Option(row[label], row[value])));
    select.value = rows.some(row => row[value] === selected) ? selected : rows.length === 1 ? rows[0][value] : "";
  }

  function updateStart() {
    start.disabled = generating || !courseSelect.value || !pointSelect.value;
    start.textContent = lastRound?.course === courseSelect.value && lastRound?.point === pointSelect.value ?
      "换一组新题" : "生成练习";
  }

  function updateSelection() {
    const panel = $("topicPracticePanel");
    panel.hidden = lastRound?.course !== courseSelect.value || lastRound?.point !== pointSelect.value;
    status.textContent = "";
    updateStart();
  }

  function fillPracticePoints(selected = "") {
    const options = pointsFor(courseSelect.value);
    fill(pointSelect, options, options.length ? "选择知识点" : "本课程暂无知识点", selected, "kpId", "name");
    updateSelection();
    if (courseSelect.value && !options.length) status.textContent = "尚无知识点。新课程推荐完成后会自动显示，也可自行导入。";
  }

  async function loadPractice(course = courseSelect.value, point = pointSelect.value, auto = false) {
    const ticket = ++practiceTicket;
    start.disabled = true;
    try {
      const data = await getJson("/api/v2/agent/catalog");
      if (ticket !== practiceTicket) return;
      catalog = data;
      fill(courseSelect, catalog.courses, "选择课程", course, "courseName", "courseName");
      fillPracticePoints(point);
      if (!catalog.courses.length) status.textContent = "请先添加课程，系统会自动推荐知识点。";
      else if (auto && courseSelect.value === course && pointSelect.value === point) {
        if (lastRound?.course !== course || lastRound?.point !== point) void generate();
        else $("topicPracticePanel").scrollIntoView({ block: "nearest" });
      }
    } catch (error) {
      if (ticket === practiceTicket) status.textContent = "学习范围读取失败：" + error.message;
    }
  }

  async function generate() {
    if (generating || !courseSelect.value || !pointSelect.value) return;
    const course = courseSelect.value;
    const point = pointSelect.value;
    const name = pointSelect.selectedOptions[0].textContent;
    if (!pendingRound || pendingRound.course !== course || pendingRound.point !== point || pendingRound.count !== $("roundSize").value) {
      pendingRound = { course, point, count: $("roundSize").value, id: window.makeWorkbenchId() };
    }
    const round = pendingRound;
    const ownerToken = window.workbenchToken();
    generating = true;
    courseSelect.disabled = pointSelect.disabled = $("roundSize").disabled = true;
    updateStart();
    status.textContent = "正在为“" + name + "”生成练习…";
    try {
      const search = new URLSearchParams({
        courseName: course, knowledgePointId: point, count: $("roundSize").value,
        roundId: round.id, forceGenerate: "true", generate: "true",
      });
      if (lastRound?.course === course && lastRound?.point === point) {
        lastRound.items.forEach(item => search.append("excludeExerciseId", item.exerciseId));
      }
      const data = await getJson("/api/v1/exercises/set-demo-data-structures-001?" + search);
      if (ownerToken !== window.workbenchToken()) return;
      const items = (data.exercises || []).filter(item => item.source === "llm" && item.options?.length);
      if (!items.length) {
        if (data.generationFailed) pendingRound = null;
        throw new Error(data.message || "本轮没有生成新题，请重试。");
      }
      pendingRound = null;
      lastRound = { course, point, items };
      const question = "知识点练习 · " + course + " / " + name;
      const reply = "大模型为“" + name + "”生成了 " + items.length + " 道练习。";
      const panel = $("topicPracticePanel");
      $("topicPracticeTitle").textContent = course + " · " + name;
      const questions = $("topicPracticeQuestions");
      questions.replaceChildren();
      renderQuiz(questions, items, { turnId: round.id, showReplyInline: true });
      panel.hidden = false;
      const copy = items.length < round.count ? "本轮有 " + items.length + " 题通过校验，可直接作答或换一组。" : "已生成 " + items.length + " 道练习题。";
      status.textContent = copy;
      if (!panel.closest("[data-screen]").hidden) {
        panel.scrollIntoView({ block: "nearest" });
        questions.querySelector(".opt")?.focus({ preventScroll: true });
      }
      void window.recordConversationTurn("chat-" + round.id, round.id, question, reply, true, "quiz", { items });
    } catch (error) {
      if (ownerToken === window.workbenchToken()) status.textContent = error.message || "出题未完成，请重试。";
    } finally {
      generating = false;
      courseSelect.disabled = pointSelect.disabled = $("roundSize").disabled = false;
      updateStart();
    }
  }

  function renderArchive() {
    if (!catalog.courses.length) {
      archive.innerHTML = ark.notice("先添加课程，再导入知识点或从讲义中确认知识点。");
      return;
    }
    archive.innerHTML = '<label class="field-label">查看课程<select id="archivePointCourse"></select></label><ul id="archivePointList" class="archive-point-list"></ul>';
    const selector = $("archivePointCourse");
    fill(selector, catalog.courses, "选择课程", archiveCourse || catalog.courses[0].courseName, "courseName", "courseName");
    function showPoints() {
      archiveCourse = selector.value;
      const list = $("archivePointList");
      const points = pointsFor(archiveCourse);
      list.innerHTML = points.map(point => '<li><button type="button" data-practice-course="' + escapeHtml(archiveCourse) +
        '" data-practice-point="' + escapeHtml(point.kpId) + '"><span>' + escapeHtml(point.name) + '</span><small>' +
        (point.assessed ? Math.round(point.masteryScore) + "% 掌握" : "待练习") + '</small></button></li>').join("") ||
        '<li class="empty">' + (archiveCourse ? "本课程没有知识点，可导入或在上方生成推荐。" : "请选择课程。") + '</li>';
    }
    selector.onchange = showPoints;
    showPoints();
  }

  ark.loadArchivePoints = async () => {
    const ticket = ++archiveTicket;
    try {
      const data = await getJson("/api/v2/agent/catalog");
      if (ticket !== archiveTicket) return;
      catalog = data;
      renderArchive();
    } catch (error) {
      if (ticket === archiveTicket) archive.innerHTML = ark.notice("知识点读取失败：" + error.message);
    }
  };
  ark.loadTopicPractice = loadPractice;
  ark.openTopicPractice = (course, point) => {
    ark.showPage("practice");
    void loadPractice(course, point, Boolean(point));
  };
  courseSelect.onchange = () => fillPracticePoints();
  pointSelect.onchange = updateSelection;
  $("topicPracticeForm").onsubmit = event => { event.preventDefault(); void generate(); };
})();
