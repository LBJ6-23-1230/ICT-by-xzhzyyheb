(() => {
  const ark = window.Ark;
  const float = $("studyButler");
  const toggle = $("butlerToggle");
  const panel = $("butlerPanel");
  const askForm = $("butlerAsk");
  const input = $("butlerMessage");
  const draftForm = $("butlerDraftForm");
  const draftField = $("butlerDraftField");
  const output = $("butlerResult");
  const status = $("butlerStatus");
  const facts = $("butlerFacts");
  const source = $("butlerSource");
  const viewCourse = $("butlerViewCourse");
  const endpoint = "/api/v2/workbench/butler";
  const positionKey = "ark.web.butler-position";
  const buttonSize = 54;
  const margin = 12;
  const gap = 10;
  const clamp = (value, min, max) => Math.max(min, Math.min(value, Math.max(min, max)));
  let dock = { side: "right", vertical: 0.83 };
  let drag = null;
  let ignoreClick = 0;
  let busy = false;
  let draft = null;

  try {
    const saved = JSON.parse(localStorage.getItem(positionKey));
    if (["left", "right"].includes(saved?.side) && Number.isFinite(saved?.vertical)) dock = saved;
  } catch { /* The default dock also works with storage disabled. */ }

  function positionPanel() {
    if (panel.hidden) return;
    const anchor = toggle.getBoundingClientRect();
    const bounds = panel.getBoundingClientRect();
    const available = innerWidth - margin * 2;
    const sideBySide = available >= bounds.width + buttonSize + gap;
    const nextX = anchor.left < innerWidth / 2 ? anchor.right + gap : anchor.left - bounds.width - gap;
    const nextY = !sideBySide && anchor.top < innerHeight / 2 ? anchor.bottom + gap :
      anchor.top - bounds.height - (sideBySide ? -buttonSize : gap);
    panel.style.left = clamp(nextX, margin, innerWidth - bounds.width - margin) + "px";
    panel.style.top = clamp(nextY, margin, innerHeight - bounds.height - margin) + "px";
  }

  function place(x, y) {
    float.style.setProperty("--butler-x", clamp(x, margin, innerWidth - buttonSize - margin) + "px");
    float.style.setProperty("--butler-y", clamp(y, margin, innerHeight - buttonSize - margin) + "px");
    positionPanel();
  }

  function positionDock() {
    const x = dock.side === "left" ? margin : innerWidth - buttonSize - margin;
    place(x, dock.vertical * (innerHeight - buttonSize));
  }

  function saveDock(side, top) {
    dock = { side, vertical: clamp(top / Math.max(innerHeight - buttonSize, 1), 0, 1) };
    try { localStorage.setItem(positionKey, JSON.stringify(dock)); } catch { /* Position still applies in this tab. */ }
    positionDock();
  }

  function reveal(open, restoreFocus = false) {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) {
      positionPanel();
      (draft ? draftField.querySelector("input, select") || $("butlerContinue") : input).focus({ preventScroll: true });
    } else if (restoreFocus) {
      toggle.focus({ preventScroll: true });
    }
  }

  toggle.addEventListener("click", event => {
    if (event.detail && performance.now() < ignoreClick) return;
    reveal(panel.hidden, true);
  });
  toggle.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    const box = toggle.getBoundingClientRect();
    drag = { pointer: event.pointerId, x: event.clientX, y: event.clientY, left: box.left, top: box.top };
    toggle.setPointerCapture(event.pointerId);
  });
  toggle.addEventListener("pointermove", event => {
    if (!drag || event.pointerId !== drag.pointer) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 7) return;
    drag.moved = true;
    float.dataset.dragging = "";
    place(drag.left + dx, drag.top + dy);
  });
  function finishDrag(event) {
    if (!drag || event.pointerId !== drag.pointer) return;
    if (drag.moved) {
      ignoreClick = performance.now() + 250;
      const bounds = toggle.getBoundingClientRect();
      saveDock(bounds.left + buttonSize / 2 < innerWidth / 2 ? "left" : "right", bounds.top);
    }
    drag = null;
    delete float.dataset.dragging;
  }
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    toggle.addEventListener(event, finishDrag);
  }
  toggle.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const top = toggle.getBoundingClientRect().top;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      saveDock(event.key === "ArrowLeft" ? "left" : "right", top);
    } else {
      saveDock(dock.side, top + (event.key === "ArrowUp" ? -36 : 36));
    }
  });
  $("butlerClose").onclick = () => reveal(false, true);
  document.addEventListener("pointerdown", event => {
    if (!panel.hidden && !float.contains(event.target)) reveal(false);
  });
  float.addEventListener("keydown", event => {
    if (event.key !== "Escape" || panel.hidden) return;
    event.preventDefault();
    event.stopPropagation();
    reveal(false, true);
  });
  window.addEventListener("resize", positionDock);
  new ResizeObserver(positionPanel).observe(panel);
  positionDock();

  function addFact(label, value) {
    const title = document.createElement("dt");
    title.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    facts.append(title, detail);
  }

  function showDraft(nextDraft) {
    draft = nextDraft || null;
    draftField.replaceChildren();
    draftForm.hidden = !draft;
    if (!draft) return;
    $("butlerContinue").textContent = draft.kind === "confirm" ? "确认保存" : "继续";
    if (draft.kind === "confirm") return;
    const label = document.createElement("label");
    label.className = "field-label";
    let control;
    if (draft.kind === "choose_course") {
      label.textContent = "选择课程";
      control = document.createElement("select");
      control.add(new Option("请选择", ""));
      for (const name of draft.choices) control.add(new Option(name, name));
      control.name = "courseName";
    } else {
      control = document.createElement("input");
      if (draft.kind === "need_date") {
        label.textContent = "考试日期";
        control.type = "date";
        control.name = "examDate";
      } else if (draft.kind === "need_year") {
        label.textContent = "考试年份";
        control.type = "number";
        control.name = "year";
        control.inputMode = "numeric";
        control.min = "1000";
        control.max = "9999";
        control.placeholder = "例如 " + new Date().getFullYear();
      } else {
        label.textContent = "课程名";
        control.name = "courseName";
        control.maxLength = 60;
      }
    }
    control.required = true;
    label.append(control);
    draftField.append(label);
  }

  function showResult(result) {
    output.hidden = false;
    output.dataset.status = result.status;
    status.textContent = result.message;
    facts.replaceChildren();
    const record = result.course || result.draft;
    if (record?.courseName) addFact("课程", record.courseName);
    if (record?.previousDate) addFact("原考试日期", record.previousDate);
    if (record?.examDate) addFact(record.previousDate ? "新考试日期" : "考试日期", record.examDate);
    if (result.rewards?.length) {
      const reward = ark.rewardText?.(result.rewards);
      if (reward) addFact("方舟币", reward);
    }
    facts.hidden = !facts.childElementCount;
    const labels = { agentarts: "AgentArts", text_model: "文本模型", local_rules: "本地快捷识别" };
    const sourceLabel = labels[result.source];
    source.hidden = !sourceLabel;
    source.textContent = sourceLabel ? "识别来源 · " + sourceLabel : "";
    if (result.runId) {
      source.textContent += " · 运行 " + result.runId;
      source.title = [result.workflowName, result.platformRunId].filter(Boolean).join(" · ") || result.runId;
    } else {
      source.removeAttribute("title");
    }
    viewCourse.hidden = !result.course;
    showDraft(result.draft);
    positionPanel();
  }

  function setBusy(value) {
    busy = value;
    panel.setAttribute("aria-busy", String(value));
    input.readOnly = value;
    for (const control of askForm.querySelectorAll("button")) control.disabled = value;
    for (const control of draftForm.querySelectorAll("button, input, select")) control.disabled = value;
    $("butlerSend").textContent = value ? "处理中…" : "发送";
  }

  async function submit(data, fresh) {
    if (busy) return;
    setBusy(true);
    try {
      const result = await ark.http(endpoint, "POST", data);
      if (fresh) input.value = "";
      showResult(result);
      if (result.status === "saved") {
        ark.suggestCourses(result.recommendCourses, true);
        const refreshes = [loadCatalog(), window.loadPlan?.()];
        if (!$("arkScene").closest("[data-screen]").hidden) refreshes.push(ark.loadArk?.());
        const refreshed = await Promise.allSettled(refreshes);
        if (refreshed[0].status === "rejected") ark.showNotice("课程已保存，课程列表暂未刷新。");
      }
    } catch (error) {
      output.hidden = false;
      output.dataset.status = "error";
      status.textContent = error.message;
      facts.hidden = source.hidden = viewCourse.hidden = true;
    } finally {
      setBusy(false);
      positionPanel();
      if (!panel.hidden && draft && output.dataset.status !== "error") {
        (draftField.querySelector("input, select") || $("butlerContinue")).focus({ preventScroll: true });
      }
    }
  }

  askForm.onsubmit = event => {
    event.preventDefault();
    const message = input.value.trim();
    if (message) void submit({ message }, true);
  };
  input.addEventListener("keydown", event => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!busy && input.value.trim()) askForm.requestSubmit();
  });
  draftForm.onsubmit = event => {
    event.preventDefault();
    if (!draft) return;
    const fields = Object.fromEntries(new FormData(draftForm));
    if (fields.year) fields.year = Number(fields.year);
    void submit({ draftId: draft.id, ...fields, decision: "confirm" }, false);
  };
  $("butlerCancel").onclick = () => {
    if (draft) void submit({ draftId: draft.id, decision: "cancel" }, false);
  };
  viewCourse.onclick = () => {
    reveal(false);
    ark.showPage("courses", $("scopeChip"));
  };
  askForm.addEventListener("click", event => {
    const example = event.target.closest("[data-butler-example]")?.dataset.butlerExample;
    if (!example) return;
    input.value = example === "course" ? "帮我加一门数据结构" : "帮我记录数据结构的考试日期，";
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  });
})();
