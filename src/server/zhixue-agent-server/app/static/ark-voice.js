(() => {
  const toggle = $("voiceToggle");
  const review = $("voiceReview");
  const draftInput = $("voiceTranscript");
  const status = $("voiceStatus");
  const limit = draftInput.maxLength;
  const messages = {
    "not-allowed": "请在浏览器中允许麦克风，再试一次。",
    "service-not-allowed": "语音识别服务不可用，请继续打字。",
    "audio-capture": "找不到可用的麦克风，请检查设备设置。",
    "network": "浏览器的语音识别服务暂时不可达，可以继续打字。",
    "no-speech": "没有听到清晰的声音，请再录一次。",
    "language-not-supported": "当前浏览器的识别服务暂不支持中文。",
  };
  let active = null;

  function tell(text, error = false) {
    status.textContent = text;
    status.toggleAttribute("data-error", error);
  }

  function draw() {
    const label = active ? (active.stopping ? "正在结束录音" : "停止录音") : "开始录音";
    toggle.setAttribute("aria-label", label);
    toggle.setAttribute("aria-pressed", String(Boolean(active)));
    toggle.title = label;
    toggle.disabled = Boolean(active?.stopping);
  }

  function clearDraft() {
    review.hidden = true;
    draftInput.value = "";
    if (!active) tell("");
  }

  function detach(capture) {
    clearTimeout(capture.timer);
    capture.recognizer.onstart = capture.recognizer.onresult = null;
    capture.recognizer.onerror = capture.recognizer.onend = null;
    active = null;
    draw();
  }

  function finish(capture, error = "") {
    if (active !== capture) return;
    detach(capture);
    const addition = (capture.final || capture.interim).trim();
    if (addition) {
      const combined = [draftInput.value.trim(), addition].filter(Boolean).join("\n");
      draftInput.value = combined.slice(0, limit);
      review.hidden = false;
      tell(combined.length > limit ? "识别稿已达到 4000 字，请检查并精简。" :
        (error || "请核对识别文字，确认后再发送。"), Boolean(error));
      if (!$("chatPage").hidden && !document.hidden) draftInput.focus({ preventScroll: true });
    } else {
      tell(error || "这次没有识别出文字，请再录一次。", true);
    }
  }

  function stop() {
    const capture = active;
    if (!capture || capture.stopping) return;
    capture.stopping = true;
    draw();
    tell("正在整理识别文字…");
    clearTimeout(capture.timer);
    capture.timer = setTimeout(() => {
      finish(capture, "识别等待超时，请检查已有文字或再试一次。");
      try { capture.recognizer.abort(); } catch { /* The service has already stopped. */ }
    }, 6000);
    try {
      capture.recognizer.stop();
    } catch {
      finish(capture, "录音未启动，请检查麦克风后重试。");
      try { capture.recognizer.abort(); } catch { /* The service has already stopped. */ }
    }
  }

  function start() {
    if (!window.isSecureContext) {
      tell("请通过 HTTPS 或 localhost 打开工作台，再使用麦克风。", true);
      return;
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      tell("当前浏览器不支持语音识别，可以继续使用键盘输入。", true);
      return;
    }
    let recognizer;
    try { recognizer = new Recognition(); } catch {
      tell("语音识别暂时无法启动，请稍后再试。", true);
      return;
    }
    const capture = { recognizer, final: "", interim: "", stopping: false };
    active = capture;
    draw();
    tell("正在请求麦克风…");
    recognizer.lang = "zh-CN";
    recognizer.continuous = true;
    recognizer.interimResults = true;
    recognizer.onstart = () => {
      if (active === capture && !capture.stopping) tell("录音中 · 再点击一次停止");
    };
    recognizer.onresult = event => {
      if (active !== capture) return;
      const finals = [], interim = [];
      for (const result of Array.from(event.results)) {
        const text = result[0]?.transcript;
        if (text) (result.isFinal ? finals : interim).push(text);
      }
      capture.final = finals.join("");
      capture.interim = interim.join("");
    };
    recognizer.onend = () => finish(capture);
    recognizer.onerror = event => finish(capture, messages[event.error] || "录音中断，请再试一次。");
    capture.timer = setTimeout(stop, 60000);
    try {
      recognizer.start();
    } catch {
      finish(capture, "无法开始录音，请检查麦克风权限。");
    }
  }

  function reset() {
    if (active) {
      const capture = active;
      detach(capture);
      try { capture.recognizer.abort(); } catch { /* The service has already stopped. */ }
    }
    clearDraft();
  }

  toggle.onclick = () => active ? stop() : start();
  $("voiceDiscard").onclick = () => { clearDraft(); $("input").focus(); };
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  window.addEventListener("pagehide", reset);
  window.ArkVoice = { draft: () => review.hidden ? "" : draftInput.value.trim(),
    clearDraft, isRecording: () => Boolean(active), stop, reset };
})();
