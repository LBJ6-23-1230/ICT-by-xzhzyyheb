(() => {
  const ark = window.Ark;
  const coursePicker = $("knowledgeCourse");
  const library = $("courseLibrary");
  const courseProfile = $("profileCourse");
  let uploadCourse = "";
  let editionTicket = 0;
  let bases = [];
  let libraryTicket = 0;
  let profileTicket = 0;
  let subjectPoints = new Map();
  let radarPoints = [];
  let wrongGroups = [];

  function selectedOptions(element, values, first, preferred) {
    const current = preferred || element.value;
    element.replaceChildren();
    if (first) element.add(new Option(first, ""));
    values.forEach(value => element.add(new Option(value, value)));
    if (values.includes(current)) element.value = current;
    else if (!first || values.length === 1) element.value = values[0] || "";
  }

  function knowledgeBaseFor(course) {
    return bases.find(row => (row.courseName || row.name).toLocaleLowerCase() === course.toLocaleLowerCase());
  }

  window.courseKnowledgeBase = async (course, create = false) => {
    const data = await getJson("/api/v1/knowledge-bases");
    bases = data.knowledgeBases || [];
    const existing = knowledgeBaseFor(course);
    if (existing || !create) return existing;
    const response = await apiFetch("/api/v1/knowledge-bases", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: course, courseName: course })
    });
    const row = await response.json();
    if (response.ok && row.kbId) return row;
    if (response.status === 409 && row.details?.kbId) {
      const updated = await getJson("/api/v1/knowledge-bases");
      const match = (updated.knowledgeBases || []).find(item => item.kbId === row.details.kbId &&
        item.courseName?.toLocaleLowerCase() === course.toLocaleLowerCase());
      if (match) return match;
    }
    throw new Error(row.message || "创建课程资料库失败");
  };

  async function readLibraries() {
    const ticket = ++libraryTicket;
    library.innerHTML = ark.notice("正在读取知识库…");
    try {
      const [storage, catalog] = await Promise.all([getJson("/api/v1/knowledge-bases"), getJson("/api/v2/agent/catalog")]);
      if (ticket !== libraryTicket) return;
      bases = storage.knowledgeBases || [];
      const options = [...new Set([...(catalog.courses || []).map(item => item.courseName),
        ...bases.map(item => item.courseName || item.name)])].sort((a, b) => a.localeCompare(b, "zh-CN"));
      selectedOptions(coursePicker, options, "全部资料库", coursePicker.value);
      await renderLibrary();
    } catch (error) {
      if (ticket === libraryTicket) library.innerHTML = ark.notice("知识库读取失败：" + error.message);
    }
  }
  ark.readLibraries = readLibraries;
  window.refreshLibrary = async () => {
    if (!$("courseLibrary").closest("[data-screen]").hidden) await readLibraries();
  };

  async function renderLibrary() {
    const ticket = ++libraryTicket;
    const selected = coursePicker.value;
    const kb = selected ? knowledgeBaseFor(selected) : null;
    $("createLibrary").disabled = !selected || !!kb;
    if (!selected) {
      library.innerHTML = bases.map(item => '<article class="archive-row"><div><h3>' +
        escapeHtml(item.courseName || item.name) + '</h3><p class="src">' + escapeHtml(item.documentCount || 0) +
        ' 份原始资料 · ' + escapeHtml(item.chunkCount || 0) + ' 段正文</p></div>' +
        '<div class="archive-actions"><button data-select-kb="' + escapeHtml(item.courseName || item.name) +
        '" type="button">打开资料库</button></div></article>').join("") ||
        ark.notice("还没有资料库。录入课程后可创建资料库或直接上传讲义。");
      return;
    }
    if (!kb) {
      library.innerHTML = ark.notice("「" + selected + "」暂无资料库，上传讲义时可自动创建。");
      return;
    }
    library.innerHTML = ark.notice("正在读取讲义…");
    try {
      const data = await getJson("/api/v1/knowledge-bases/" + encodeURIComponent(kb.kbId) + "/documents");
      if (ticket !== libraryTicket) return;
      library.innerHTML = (data.documents || []).map(doc => {
        const state = doc.status === "ready" ? (doc.chunkCount || 0) + " 段正文" :
          doc.status === "failed" ? "解析失败" : "解析中";
        return '<article class="archive-row"><div><h3>' + escapeHtml(doc.fileName) + '</h3><p class="src">' +
          escapeHtml(state) + (doc.tagsConfirmed ? ' · 知识点已确认' : '') +
          '</p></div><div class="archive-actions"><button data-document="' + escapeHtml(doc.documentId) +
          '" type="button">查看资料</button></div></article>';
      }).join("") || ark.notice("这个课程资料库里还没有讲义。");
    } catch (error) {
      if (ticket === libraryTicket) library.innerHTML = ark.notice("资料读取失败：" + error.message);
    }
  }

  async function downloadOriginal(document) {
    const response = await apiFetch("/api/v1/documents/" + encodeURIComponent(document.documentId) + "/download");
    if (!response.ok) throw new Error("这份资料的原文件暂不可下载，可继续查看解析正文。");
    const url = URL.createObjectURL(await response.blob());
    const anchor = window.document.createElement("a");
    anchor.href = url;
    anchor.download = document.fileName || "course-material";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  async function showDocument(id) {
    openModal("课程资料", ark.notice("正在读取资料…"));
    const loading = $("modalBody").firstElementChild;
    try {
      const document = await getJson("/api/v1/documents/" + encodeURIComponent(id));
      if (!loading.isConnected || !$("modal").classList.contains("open")) return;
      $("modalTitle").textContent = document.fileName || "课程资料";
      const points = (document.knowledgePoints || (document.knowledgePointEvidence || []).map(row => row.name)).join("\n");
      const chunks = document.chunks || [];
      const content = chunks.map(chunk =>
        '<div class="evi"><strong>' + escapeHtml(chunk.headingPath || "第 " + chunk.index + " 段") +
        '</strong><div class="document-chunk">' + escapeHtml(chunk.text) + '</div></div>').join("");
      $("modalBody").innerHTML = '<div class="bar panel-actions"><button type="button" id="downloadDoc">下载原文件</button></div>' +
        (document.status === "ready" ? '<form id="documentPointsForm"><label class="field-label">讲义知识点（逐行编辑）' +
          '<textarea name="points" rows="3">' + escapeHtml(points) + '</textarea></label>' +
          '<button type="submit">确认知识点</button> <button type="button" id="extractTerms">用大模型提取知识点</button><div role="status" class="page-status"></div></form>' : '') +
        (document.chunksTruncated ? ark.notice("仅显示前 " + chunks.length + " 段正文。") : "") +
        (content || ark.notice(document.statusMessage || "当前资料暂无可读正文。"));
      $("downloadDoc").onclick = async () => {
        try { await downloadOriginal(document); }
        catch (error) { ark.showNotice(error.message); }
      };
      if ($("documentPointsForm")) {
        const form = $("documentPointsForm");
        let parsedAt = document.parsedAt;
        const extract = $("extractTerms");
        extract.onclick = async () => {
          const message = form.querySelector("[role=status]");
          const save = form.querySelector("[type=submit]");
          extract.disabled = save.disabled = true;
          message.textContent = "正在识别本份讲义中的知识点…";
          try {
            const base = bases.find(row => row.kbId === document.kbId);
            const data = await ark.http("/api/v2/workbench/recommend-points", "POST", {
              courseName: base?.courseName || document.courseName || $("lecturePageCourse").value || coursePicker.value,
              documentId: id
            });
            const names = form.elements.points.value.split("\n").map(s => s.trim()).filter(Boolean);
            form.elements.points.value = [...new Set([...names, ...data.points])].join("\n");
            message.textContent = "已从讲义原文提取 " + data.points.length + " 项，已合并去重。请编辑后确认。";
          } catch (err) { message.textContent = err.message; }
          finally { extract.disabled = save.disabled = false; }
        };
        form.onsubmit = async event => {
          event.preventDefault();
          const button = form.querySelector("button");
          const message = form.querySelector("[role=status]");
          extract.disabled = button.disabled = true;
          try {
            const data = await ark.http("/api/v1/documents/" + encodeURIComponent(id) + "/knowledge-points", "PUT", {
              knowledgePoints: form.elements.points.value.split("\n").map(value => value.trim()).filter(Boolean),
              expectedParsedAt: parsedAt
            });
            parsedAt = data.parsedAt;
            message.textContent = "已确认讲义知识点。";
            void loadProfile();
            void loadCatalog().catch(() => {});
            void window.refreshLibrary();
          } catch (error) {
            message.textContent = error.message;
          } finally {
            extract.disabled = button.disabled = false;
          }
        };
      }
    } catch (error) {
      if (loading.isConnected) loading.textContent = "资料读取失败：" + error.message;
    }
  }

  library.addEventListener("click", event => {
    const target = event.target.closest("button");
    if (target?.dataset.document) void showDocument(target.dataset.document);
    if (target?.dataset.selectKb) {
      coursePicker.value = target.dataset.selectKb;
      void renderLibrary();
    }
  });
  coursePicker.onchange = renderLibrary;
  $("createLibrary").onclick = async () => {
    const selected = coursePicker.value;
    if (!selected) return;
    $("createLibrary").disabled = true;
    try {
      await window.courseKnowledgeBase(selected, true);
      await readLibraries();
      ark.showNotice("资料库已创建。");
    } catch (error) {
      ark.showNotice(error.message);
      $("createLibrary").disabled = false;
    }
  };

  window.lectureCourse = () => uploadCourse || coursePicker.value || $("activeCourse").value;
  function chooseLecture() {
    const available = ark.courses();
    const selected = coursePicker.value || $("activeCourse").value;
    if (selected || available.length === 1) {
      uploadCourse = selected || available[0].courseName;
      $("fileInput").click();
      return;
    }
    if (!available.length) {
      openOnboard();
      ark.showNotice("请先添加一门课程，再上传讲义。");
      return;
    }
    openModal("选择讲义所属课程", '<label class="field-label">课程<select id="lectureCourseSelect">' +
      available.map(row => '<option value="' + escapeHtml(row.courseName) + '">' + escapeHtml(row.courseName) + '</option>').join("") +
      '</select></label><button class="primary" type="button" id="pickLectureFile">选择讲义</button>');
    $("pickLectureFile").onclick = () => {
      uploadCourse = $("lectureCourseSelect").value;
      closeModal();
      $("fileInput").click();
    };
  }
  ark.chooseLecture = chooseLecture;
  $("libraryUpload").onclick = () => ark.showPage("lecture");
  const lecturePicker = $("lecturePageCourse");
  const lecturePick = $("lecturePagePick");
  ark.syncLectureOptions = items => {
    const selected = lecturePicker.value || coursePicker.value || catalogState.course;
    selectedOptions(lecturePicker, items.map(row => row.courseName), "选择已录入的课程", selected);
    lecturePick.disabled = !lecturePicker.value || $("btnUpload").disabled;
    const status = $("lecturePageStatus");
    const empty = "先添加一门课程，再把讲义存入这门课的知识库。";
    if (!items.length) status.textContent = empty;
    else if (status.textContent === empty) status.textContent = "";
  };
  ark.loadLecturePage = async () => {
    const ticket = ++editionTicket;
    lecturePick.disabled = true;
    try {
      const context = await getJson("/api/v2/agent/catalog");
      if (ticket !== editionTicket) return;
      ark.syncLectureOptions(context.courses);
    } catch (error) {
      if (ticket === editionTicket) $("lecturePageStatus").textContent = error.message;
    }
  };
  lecturePicker.onchange = () => { lecturePick.disabled = !lecturePicker.value || $("btnUpload").disabled; };
  lecturePick.onclick = () => {
    uploadCourse = lecturePicker.value;
    if (uploadCourse) $("fileInput").click();
  };
  $("lectureManageCourses").onclick = openOnboard;
  ark.showLectureDocument = showDocument;

  function percent(point) {
    return point?.assessed && point.masteryScore != null && Number.isFinite(Number(point.masteryScore)) ?
      Math.round(Math.min(100, Math.max(0, Number(point.masteryScore)))) : null;
  }

  ark.readProfile = async () => {
    const ticket = ++profileTicket;
    $("subjectRows").innerHTML = ark.notice("正在读取学情…");
    try {
      const [profile, catalog] = await Promise.all([getJson("/api/v2/agent/profile"), getJson("/api/v2/agent/catalog")]);
      if (ticket !== profileTicket) return;
      const courseById = new Map((catalog.points || []).map(point => [point.kpId, point.course]));
      subjectPoints = new Map((catalog.courses || []).map(course => [course.courseName, []]));
      for (const point of profile.mastery || []) {
        const course = point.sourceCourse || courseById.get(point.knowledgePointId) || "未归类";
        if (!subjectPoints.has(course)) subjectPoints.set(course, []);
        subjectPoints.get(course).push(point);
      }
      $("subjectRows").innerHTML = [...subjectPoints.entries()].map(([course, points]) => {
        const scored = points.map(percent).filter(value => value != null);
        const mean = scored.length ? Math.round(scored.reduce((sum, value) => sum + value, 0) / scored.length) : null;
        return '<article class="archive-row"><div><h3>' + escapeHtml(course) + '</h3><p class="src">' +
          scored.length + ' / ' + points.length + ' 个知识点已评估' + (mean == null ? '' : ' · 平均 ' + mean + '%') +
          '</p>' + (mean == null ? '' : '<progress class="subject-progress" aria-label="' + escapeHtml(course) +
            '平均掌握度" value="' + mean + '" max="100"></progress>') +
          '</div><div class="archive-actions"><button type="button" data-radar-course="' + escapeHtml(course) +
          '">查看雷达图</button></div></article>';
      }).join("") || ark.notice("还没有学习范围。先导入课程或加入知识点。");
      selectedOptions(courseProfile, [...subjectPoints.keys()], "", courseProfile.value);
      renderSubject();
    } catch (error) {
      if (ticket === profileTicket) $("subjectRows").innerHTML = ark.notice("学情读取失败：" + error.message);
    }
  };

  function renderSubject() {
    const points = subjectPoints.get(courseProfile.value) || [];
    const scored = points.filter(point => percent(point) != null).sort((a, b) => percent(a) - percent(b));
    radarPoints = scored.slice(0, 8);
    $("masteryRows").innerHTML = points.map(point => {
      const score = percent(point);
      const name = point.knowledgePointName || point.knowledgePointId;
      return '<li><span>' + escapeHtml(name) + '</span>' + (score == null ? '<span></span>' :
        '<progress aria-label="' + escapeHtml(name) + '掌握度" value="' + score + '" max="100"></progress>') +
        '<small>' + (score == null ? "待评估" : score + "%") + '</small>' +
        (courseProfile.value === "未归类" ? '' : '<button type="button" data-practice-course="' +
          escapeHtml(courseProfile.value) + '" data-practice-point="' + escapeHtml(point.knowledgePointId) + '">练习</button>') + '</li>';
    }).join("");
    $("radarWrap").hidden = radarPoints.length < 3;
    $("radarState").textContent = radarPoints.length < 3 ?
      (points.length ? "同科至少三个知识点完成评估后显示雷达图。" : "请选择已录入的学科。") :
      (scored.length > 8 ? "雷达图显示掌握度最低的八项，其余见下方列表。" : "");
    drawRadar();
  }

  function drawRadar() {
    const canvas = $("masteryRadar");
    if (radarPoints.length < 3 || !canvas.clientWidth) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const units = devicePixelRatio || 1;
    canvas.width = Math.round(width * units);
    canvas.height = Math.round(height * units);
    const ctx = canvas.getContext("2d");
    ctx.scale(units, units);
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.min(width * .29, height * .37);
    const coord = (index, scale) => {
      const angle = index * 2 * Math.PI / radarPoints.length - Math.PI / 2;
      return [cx + Math.cos(angle) * radius * scale, cy + Math.sin(angle) * radius * scale];
    };
    const polygon = (scales) => {
      ctx.beginPath();
      scales.forEach((scale, index) => ctx[index ? "lineTo" : "moveTo"](...coord(index, scale)));
      ctx.closePath();
    };
    ctx.strokeStyle = "#ceddda";
    [0.25, 0.5, 0.75, 1].forEach(level => { polygon(radarPoints.map(() => level)); ctx.stroke(); });
    radarPoints.forEach((_, index) => {
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(...coord(index, 1));
      ctx.stroke();
    });
    polygon(radarPoints.map(point => percent(point) / 100));
    ctx.fillStyle = "#2e777437";
    ctx.fill();
    ctx.strokeStyle = "#236663";
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.font = "12px 'Microsoft YaHei',sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#254447";
    radarPoints.forEach((point, index) => {
      const [x, y] = coord(index, 1.24);
      const label = point.knowledgePointName || point.knowledgePointId || "";
      ctx.fillText(label.length > 8 ? label.slice(0, 7) + "…" : label, Math.max(42, Math.min(width - 42, x)), y, 86);
    });
    canvas.setAttribute("aria-label", courseProfile.value + "掌握度雷达图，详细数值见下方列表");
  }

  courseProfile.onchange = renderSubject;
  $("subjectRows").onclick = event => {
    const name = event.target.closest("[data-radar-course]")?.dataset.radarCourse;
    if (name) {
      courseProfile.value = name;
      renderSubject();
      courseProfile.focus();
    }
  };
  new ResizeObserver(drawRadar).observe($("radarWrap"));

  ark.readWrongbook = async () => {
    $("wrongFilter").disabled = false;
    const output = $("wrongList");
    output.innerHTML = ark.notice("正在读取错题…");
    try {
      const data = await getJson("/api/v1/wrong-book");
      wrongGroups = data.courses || [];
      selectedOptions($("wrongFilter"), wrongGroups.map(group => group.courseName), "全部课程", $("wrongFilter").value);
      renderWrongbook();
    } catch (error) {
      output.innerHTML = ark.notice("错题读取失败：" + error.message);
    }
  };

  let batches = [];
  function renderWrongbook() {
    const course = $("wrongFilter").value;
    batches = [];
    const groups = wrongGroups.filter(group => !course || group.courseName === course);
    function launch(items, label) {
      const questions = items.filter(x => x.canAutoGrade);
      if (!questions.length) return "";
      const index = batches.push(questions) - 1;
      return '<button type="button" data-batch="' + index + '">' + label + ' · ' + questions.length + ' 题</button>';
    }
    $("wrongList").innerHTML = groups.map(group => {
      const points = new Map();
      for (const item of group.items) {
        const name = item.knowledgePointName || item.knowledgeGroup || "待归类";
        if (!points.has(name)) points.set(name, []);
        points.get(name).push(item);
      }
      return '<section class="archive-group"><div class="panel-header"><h3>' + escapeHtml(group.courseName) +
        '</h3>' + launch(group.items, "整门刷题") + '</div>' +
        [...points].map(([name, items]) => '<section class="point-group"><div class="bar"><strong>' + escapeHtml(name) +
          '</strong>' + launch(items, "专项刷题") + '</div>' + items.map(item =>
          '<article class="archive-row"><div>' + escapeHtml(item.stem) + '<p class="src">答错 ' + (item.wrongCount || 0) +
          ' 次 · 连续答对 ' + (item.correctCount || 0) + ' / 3</p></div><div class="archive-actions">' +
          '<button data-wrong-action="detail" data-wrong-id="' + escapeHtml(item.exerciseId) + '" type="button">详情 / 移出</button>' +
          (item.canAutoGrade ? '<button data-wrong-action="practice" data-wrong-id="' + escapeHtml(item.exerciseId) +
          '" type="button">重练</button>' : '<span>请核对原题</span>') + '</div></article>').join("") + '</section>').join("") + '</section>';
    }).join("") || ark.notice("还没有错题。练习答错后可自动收录，也可以上传题图。");
  }

  function wrongDetails(item) {
    openModal("错题详情", '<p>' + escapeHtml(item.stem) + '</p><p class="src">' +
      escapeHtml(item.explanation || "暂无解析") + '</p><div class="bar">' +
      (item.canConfirmCorrection && !item.correctedAt ? '<button id="wrongCorrect" type="button">我已核对答案</button>' : '') +
      '<button id="wrongMove" type="button">调整课程</button><button id="wrongRemove" type="button">移出错题本</button></div>');
    const correctButton = $("wrongCorrect");
    if (correctButton) correctButton.onclick = async () => {
      correctButton.disabled = true;
      try {
        const result = await ark.http("/api/v2/workbench/ark/wrongbook/" + encodeURIComponent(item.exerciseId) +
          "/resolve", "POST");
        closeModal();
        ark.showNotice(ark.rewardText(result.rewards) || "已记录订正。");
        void ark.readWrongbook();
      } catch (error) {
        correctButton.disabled = false;
        ark.showNotice(error.message);
      }
    };
    $("wrongRemove").onclick = async () => {
      if (!confirm("移出这道错题？")) return;
      try {
        await ark.http("/api/v2/agent/wrongbook/" + encodeURIComponent(item.exerciseId), "DELETE");
        closeModal();
        void ark.readWrongbook();
        void loadProfile();
      } catch (error) { ark.showNotice(error.message); }
    };
    $("wrongMove").onclick = () => {
      const available = ark.courses();
      if (!available.length) return ark.showNotice("请先录入课程。");
      ark.bindModal("调整错题所属课程", '<form><label class="field-label">课程<select name="course">' +
        available.map(course => '<option value="' + escapeHtml(course.courseName) + '">' + escapeHtml(course.courseName) + '</option>').join("") +
        '</select></label><button class="primary" type="submit">保存</button><div role="status" class="page-status"></div></form>',
        async data => {
          await ark.http("/api/v1/wrong-book/classify", "POST", { exerciseIds: [item.exerciseId], courseName: data.course });
          closeModal();
          void ark.readWrongbook();
        });
    };
  }

  function drill(items) {
    const host = $("wrongList");
    const owner = window.workbenchToken();
    let index = 0, correct = 0;
    $("wrongFilter").disabled = true;
    function leave() {
      $("wrongFilter").disabled = false;
      void ark.readWrongbook();
    }
    function draw() {
      const item = items[index];
      host.innerHTML = '<div class="bar"><button id="exitDrill">返回错题本</button><strong>' +
        escapeHtml(items[0].courseName) + ' · 已答对 ' + correct + ' / ' + index + '</strong></div>';
      $("exitDrill").onclick = leave;
      if (!item) {
        host.insertAdjacentHTML("beforeend", '<h2>本轮完成</h2><p>共练习 ' + index + ' 题，答对 ' + correct +
          ' 题。连续答对三次的题目已自动移出。</p>');
        return;
      }
      host.insertAdjacentHTML("beforeend", '<form class="drill"><progress value="' + index + '" max="' + items.length +
        '"></progress><p>第 ' + (index+1) + ' / ' + items.length + ' 题 · ' + escapeHtml(item.knowledgePointName || "待归类") +
        '</p><h3 tabindex="-1">' + escapeHtml(item.stem) + '</h3>' + item.options.map((opt,i) => {
          const label = typeof opt === "string" ? opt : opt.text || opt.label || "";
          const key = opt.key || label.match(/^\s*([A-Z])[.、：: ]/i)?.[1] || String.fromCharCode(65+i);
          return '<label><input type="radio" name="answer" required value="' + escapeHtml(key) + '"> ' + escapeHtml(label) + '</label>';
        }).join("") + '<p role="status"></p><button class="primary">核对答案</button></form>');
      const form = host.querySelector("form");
      form.querySelector("h3").focus();
      const button = form.querySelector("button"), feedback = form.querySelector("p[role]");
      form.onsubmit = async event => {
        event.preventDefault();
        if (button.disabled || owner !== window.workbenchToken()) return;
        const answer = form.elements.answer.value;
        button.disabled = true;
        form.querySelectorAll("input").forEach(el => el.disabled = true);
        try {
          const result = await ark.http("/api/v1/wrong-book/" + encodeURIComponent(item.exerciseId) + "/attempt", "POST", {answer});
          if (owner !== window.workbenchToken()) return;
          void loadProfile();
          if (!form.isConnected) return;
          if (result.correct) correct++;
          index++;
          feedback.textContent = [result.correct ? "回答正确" : "回答错误", "我的选项 " + answer, "正确答案 " + result.correctAnswer,
            result.explanation, result.removed ? "已连续答对三次，移出错题本" : "连续答对 " + result.correctCount + " 次"].filter(Boolean).join(" · ");
          ark.showRewards(result.rewards);
          button.type = "button";
          button.textContent = index === items.length ? "查看成绩" : "下一题";
          button.onclick = draw;
        } catch (err) {
          feedback.textContent = err.message;
          form.querySelectorAll("input").forEach(el => el.disabled = false);
        } finally { button.disabled = false; }
      };
    }
    draw();
  }
  $("wrongFilter").onchange = renderWrongbook;
  $("wrongList").onclick = event => {
    if (event.target.hasAttribute("data-batch")) return drill(batches[event.target.dataset.batch]);
    const button = event.target.closest("[data-wrong-id]");
    if (!button) return;
    const item = wrongGroups.flatMap(group => group.items).find(row => row.exerciseId === button.dataset.wrongId);
    if (item) (button.dataset.wrongAction === "practice" ? row => drill([row]) : wrongDetails)(item);
  };
})();
