(() => {
  const ark = window.Ark;
  const input = $("photoInput");
  const preview = $("wrongPhotoPreview");
  const pick = $("chooseWrongPhoto");
  const form = $("wrongPhotoForm");
  const submit = $("confirmWrongPhoto");
  const stem = $("reviewStem");
  const fields = form.querySelectorAll("input, textarea");
  let objectUrl = "";
  let draftId = window.makeWorkbenchId();
  let revision = 0;
  let reading = false;
  let saving = false;
  let saved = false;

  const putValue = (id, value) => { $(id).value = value || ""; };
  function updateActions() {
    const locked = reading || saving || saved;
    pick.disabled = saving;
    fields.forEach(field => { field.disabled = locked; });
    submit.disabled = locked || stem.value.trim().length < 4;
  }
  function resetForImage(file) {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(file);
    preview.src = objectUrl;
    preview.hidden = false;
    form.reset();
    draftId = window.makeWorkbenchId();
    saved = false;
    $("wrongPhotoOutcome").hidden = true;
    $("photoSaveStatus").textContent = "";
  }
  function openPhoto(choose = false) {
    ark.showPage("photo", $("btnPhoto"));
    $("reviewCourses").replaceChildren(...ark.courses().map(course => new Option(course.courseName)));
    if (choose) input.click();
  }
  ark.openPhoto = openPhoto;
  $("btnPhoto").onclick = $("pagePhoto").onclick = () => openPhoto(true);
  $("openWrongFromPhoto").onclick = () => ark.showPage("wrong", $("wrongChip"));
  pick.onclick = () => input.click();
  stem.addEventListener("input", updateActions);

  input.onchange = async () => {
    const file = input.files[0];
    input.value = "";
    if (!file || saving) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || !file.size || file.size > 10 * 1024 * 1024) {
      $("photoReadStatus").textContent = "请选择一张不超过 10 MB 的 JPEG、PNG 或 WebP 图片。";
      return;
    }
    const version = ++revision;
    resetForImage(file);
    reading = true;
    updateActions();
    $("photoReadStatus").textContent = "视觉模型正在识别题图…";
    try {
      const imageBase64 = await imageToBase64(file);
      const result = await ark.http("/api/v2/workbench/wrong-photo/recognize", "POST", { imageBase64 });
      if (version !== revision) return;
      if (!result.readable) {
        $("photoReadStatus").textContent = result.reason || "未识别到完整题目，可重拍或手动填写。";
        return;
      }
      putValue("reviewStem", result.stem);
      putValue("reviewOptions", (result.options || []).join("\n"));
      putValue("reviewPoint", result.knowledgePointGuess);
      putValue("reviewAnswer", result.studentAnswer);
      putValue("reviewNote", result.errorTypeGuess);
      $("photoReadStatus").textContent = (result.confidence < .5 ? "识别把握较低，" : "题图识别完成，") + "请校对右侧内容。";
    } catch (error) {
      if (version === revision) $("photoReadStatus").textContent = error.message;
    } finally {
      if (version === revision) {
        reading = false;
        updateActions();
      }
    }
  };

  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    saving = true;
    updateActions();
    $("photoSaveStatus").textContent = "正在根据确认后的题目生成解析…";
    try {
      const result = await ark.http("/api/v2/workbench/wrong-photo/confirm", "POST", {
        draftId, stem: stem.value,
        options: $("reviewOptions").value.split("\n").map(text => text.trim()).filter(Boolean),
        courseName: $("reviewCourse").value, knowledgePoint: $("reviewPoint").value,
        myAnswer: $("reviewAnswer").value, note: $("reviewNote").value
      });
      const item = result.item;
      saved = true;
      $("photoSaveStatus").textContent = "已生成解析并加入错题本。可继续选择新的题图。";
      $("wrongPhotoSolution").textContent =
        ["参考答案  " + item.answerKey, item.explanation].filter(Boolean).join("\n\n");
      $("wrongPhotoOutcome").hidden = false;
      if (!form.closest("[data-screen]").hidden) $("wrongPhotoOutcome").scrollIntoView({ block: "nearest" });
      void loadProfile();
    } catch (error) {
      $("photoSaveStatus").textContent = error.message;
    } finally {
      saving = false;
      updateActions();
    }
  };
  updateActions();
  window.addEventListener("pagehide", () => { if (objectUrl) URL.revokeObjectURL(objectUrl); });
})();
