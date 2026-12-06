(() => {
  const ark = window.Ark;
  const gate = $("authGate");
  const workspace = $("signedInWorkspace");
  const login = $("authForm");
  const recovery = $("authRecovery");
  const recoveryDialog = $("authRecoveryDialog");
  const recoveryHeading = $("authRecoveryHeading");
  const recoveryBack = $("authRecoveryBack");
  const phoneRecovery = $("authPhoneRecovery");
  const recoveryAvailability = $("authRecoveryAvailability");
  const recoveryOrigin = $("authRecoveryOrigin");
  const smsAvailability = $("authSmsAvailability");
  const smsFields = $("authSmsFields");
  const localGuestDialog = $("authLocalGuestDialog");
  const webAuth = "/api/v2/workbench/auth";
  const huaweiAuth = webAuth + "/huawei";
  const signInControls = [$("authSubmit"), $("authSwitch"), recovery, $("authPasskey"), $("authFace"),
    $("authPhone"), $("authFaceVerify"), $("authRecoveryCode"), phoneRecovery.querySelector('button[type="submit"]')];
  const recoveryViews = {
    methods: { element: $("authRecoveryOptions"), title: "其他方式登录" },
    face: { element: $("authFaceRecovery"), title: "人脸登录", opener: $("authFace") },
    phone: { element: phoneRecovery, title: "手机号验证修改密码", opener: $("authPhone") },
  };
  let registering = false;
  let user = null;
  let recoveryView = "methods";
  let deviceRequest = null;

  function enter(record) {
    user = record;
    gate.hidden = true;
    workspace.hidden = false;
    ark.showPage("chat", $("newChat"), false);
    ark.loadWorkspace();
  }

  function finishLogin(response) {
    if (!response.token || !response.user) throw new Error("请使用网页账号名登录，或选择其他找回方式。");
    sessionStorage.setItem("ark.web.token", response.token);
    login.reset();
    recoveryDialog.close();
    enter(response.user);
  }

  function setMode(register) {
    registering = register;
    $("authHeading").textContent = register ? "注册账号" : "登录工作台";
    $("authAccountLabel").textContent = register ? "账号名" : "账号名或已绑定手机号";
    $("authAccount").placeholder = register ? "3 至 32 位字母、数字、点、横线或下划线" : "";
    $("authNickname").required = register;
    $("authNicknameRow").hidden = !register;
    // 注册只收"账号名 + 昵称 + 密码"：后端走 web_accounts.register，不会绑定手机号。
    // 手机号在「个人中心 → 绑定或更换手机号」里走短信验证，不在这里强制。
    if ($("authPhoneRow")) $("authPhoneRow").hidden = true;
    if ($("authPhone")) $("authPhone").required = false;
    $("authPassword").autocomplete = register ? "new-password" : "current-password";
    $("authSubmit").textContent = register ? "创建账号并登录" : "登录";
    $("authSwitch").textContent = register ? "返回登录" : "注册";
    $("authStatus").textContent = "";
    recovery.hidden = register;
  }

  $("authSwitch").onclick = () => setMode(!registering);
  $("authLocalGuest").onclick = () => localGuestDialog.showModal();
  $("authLocalGuestClose").onclick = () => localGuestDialog.close();
  $("authHuaweiForm").onsubmit = event => {
    if ($("authHuawei").disabled) event.preventDefault();
    else $("authHuawei").disabled = true;
  };
  login.onsubmit = async event => {
    event.preventDefault();
    const account = { loginName: $("authAccount").value, password: $("authPassword").value };
    if (registering) account.nickname = $("authNickname").value;
    // 不发 phone、也不发 seedDemoData：
    // 按团队约定，账号名注册只建空号（学习数据为空），手机号在个人中心单独绑定；
    // 演示数据请用游客身份 demo-user，或注册后手动建课程。
    void signIn($("authStatus"), registering ? "正在创建账号…" : "正在登录…", async () => {
      const response = await ark.http("/api/v1/auth/" + (registering ? "register" : "login"), "POST", account);
      finishLogin(response);
      return "";
    });
  };

  async function usePasskey(intent, passwordValue, { preferDevice = false, signal } = {}) {
    if (location.hostname === "127.0.0.1") {
      throw new Error("本机预览请改用 localhost，再使用通行密钥。");
    }
    const registration = intent === "register";
    const parse = registration ? window.PublicKeyCredential?.parseCreationOptionsFromJSON
      : window.PublicKeyCredential?.parseRequestOptionsFromJSON;
    if (!window.isSecureContext || !navigator.credentials || !parse) {
      throw new Error("请在正式 HTTPS 网址使用支持通行密钥的浏览器。");
    }
    if (preferDevice && window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable &&
        !await window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable()) {
      throw new Error("本设备尚未启用系统验证。请在系统设置中配置人脸，或使用其他通行密钥。");
    }
    const options = registration ? "registration-options" : "authentication-options";
    const request = await ark.http(`${webAuth}/passkeys/${options}`, "POST",
      registration ? { password: passwordValue, platform: preferDevice } : {});
    let credential;
    try {
      const publicKey = parse.call(window.PublicKeyCredential, request.publicKey);
      if (preferDevice) publicKey.hints = ["client-device"];
      credential = await navigator.credentials[registration ? "create" : "get"]({ publicKey, signal });
    } catch (error) {
      if (error.name === "NotAllowedError" || error.name === "AbortError") {
        throw new Error("设备验证已取消、超时或未找到可用密钥，请重试或选择其他方式。");
      }
      if (error.name === "InvalidStateError") throw new Error("此设备上的通行密钥已绑定。");
      throw new Error("设备验证暂不可用，请检查浏览器和系统的登录设置。");
    }
    if (!credential) throw new Error("设备验证已取消，请重试。");
    signal?.throwIfAborted();
    if (preferDevice && !registration && credential.authenticatorAttachment === "cross-platform") {
      throw new Error("请选择此设备进行验证，或返回「通行密钥登录」使用其他设备。");
    }
    return ark.http(`${webAuth}/passkeys/${intent}`, "POST", {
      flowId: request.flowId, credential: credential.toJSON(),
    });
  }

  async function showProgress(controls, output, message, task) {
    controls.forEach(control => { control.disabled = true; });
    output.textContent = message;
    try { output.textContent = await task(); }
    catch (error) { output.textContent = error.message; }
    finally { controls.forEach(control => { control.disabled = false; }); }
  }

  function signIn(output, message, task) {
    if (!signInControls[0].disabled) return showProgress(signInControls, output, message, task);
  }

  async function refreshRecoveryAvailability() {
    const status = await getJson(`${webAuth}/status`).catch(() => null);
    if (!recoveryDialog.open) return;
    recoveryOrigin.hidden = true;
    smsFields.disabled = smsFields.hidden = !status?.smsReady;
    smsAvailability.textContent = status?.smsReady ? "请使用此前在个人中心验证绑定的手机号。"
      : "短信找回暂未开放，请返回选择通行密钥或设备人脸验证。";
    if (!status) {
      recoveryAvailability.textContent = "暂时无法检查找回服务，请稍后重试。";
      return;
    }
    if (status.origin && status.origin !== location.origin) {
      recoveryOrigin.href = new URL("/demo", status.origin).href;
      recoveryOrigin.hidden = false;
    }
    if (!status.passkeyReady && !status.smsReady) {
      recoveryAvailability.textContent = "请从正式 HTTPS 地址使用账号找回。";
    } else if (!status.passkeyReady) {
      recoveryAvailability.textContent = "通行密钥和人脸验证需要使用正式域名。";
    } else recoveryAvailability.textContent = "";
  }

  function setRecoveryView(view) {
    recoveryView = view;
    for (const [key, entry] of Object.entries(recoveryViews)) entry.element.hidden = key !== view;
    recoveryHeading.textContent = recoveryViews[view].title;
    recoveryBack.hidden = view === "methods";
    recoveryDialog.scrollTop = 0;
  }

  recovery.onclick = () => {
    setRecoveryView("methods");
    recoveryAvailability.textContent = "";
    recoveryOrigin.hidden = true;
    smsFields.disabled = smsFields.hidden = true;
    smsAvailability.textContent = "正在检查短信服务…";
    recoveryDialog.showModal();
    recoveryHeading.focus();
    void refreshRecoveryAvailability();
  };
  $("authRecoveryClose").onclick = () => recoveryDialog.close();
  recoveryDialog.addEventListener("close", () => {
    deviceRequest?.abort();
    phoneRecovery.reset();
    for (const id of ["authPasskeyStatus", "authFaceStatus", "authRecoveryStatus"]) $(id).textContent = "";
  });
  $("authFace").onclick = () => {
    setRecoveryView("face");
    recoveryHeading.focus();
  };
  $("authPhone").onclick = () => {
    setRecoveryView("phone");
    recoveryHeading.focus();
  };
  recoveryBack.onclick = () => {
    deviceRequest?.abort();
    const opener = recoveryViews[recoveryView].opener;
    setRecoveryView("methods");
    (opener?.disabled ? recoveryHeading : opener)?.focus();
  };

  function deviceLogin(status, preferDevice = false) {
    return signIn(status, "正在打开设备验证…", async () => {
      const controller = new AbortController();
      deviceRequest = controller;
      try {
        const response = await usePasskey("login", undefined, { preferDevice, signal: controller.signal });
        if (!controller.signal.aborted && recoveryDialog.open) finishLogin(response);
      } catch (error) {
        if (!controller.signal.aborted) throw error;
      } finally {
        deviceRequest = null;
      }
      return "";
    });
  }

  $("authPasskey").onclick = () => deviceLogin($("authPasskeyStatus"));
  $("authFaceVerify").onclick = () => deviceLogin($("authFaceStatus"), true);

  $("authRecoveryCode").onclick = () => {
    if (!phoneRecovery.elements.phone.reportValidity()) return;
    void signIn($("authRecoveryStatus"), "正在请求验证码…", async () => {
      const data = await ark.http(`${webAuth}/phone-recovery/code`, "POST", { phone: phoneRecovery.elements.phone.value });
      if (recoveryDialog.open && recoveryView === "phone") phoneRecovery.elements.code.focus();
      return `若该手机号已绑定，请查收短信。${data.resendAfterSeconds} 秒后可重新获取。`;
    });
  };

  phoneRecovery.onsubmit = event => {
    event.preventDefault();
    void signIn($("authRecoveryStatus"), "正在重置密码…", async () => {
      const { phone, code, newPassword, confirmPassword } = Object.fromEntries(new FormData(phoneRecovery));
      if (newPassword !== confirmPassword) throw new Error("两次输入的新密码不一致。");
      const result = await ark.http(`${webAuth}/phone-recovery/reset`, "POST", { phone, code, newPassword });
      finishLogin(result);
      ark.showNotice(result.user.loginName ? "密码已重置。你的账号名为「" + result.user.loginName + "」。"
        : "密码已重置。下次可使用已绑定手机号登录。");
      return "";
    });
  };

  function avatar(record) {
    const image = String(record.avatar || "");
    const valid = /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/i.test(image);
    return '<div class="account-avatar">' + (valid ? '<img alt="" src="' + escapeHtml(image) + '">' :
      '<span aria-hidden="true">' + escapeHtml((record.nickname || "方").slice(0, 1)) + '</span>') + '</div>';
  }

  const actions = [
    ["nickname", "修改昵称"], ["avatar", "修改头像"], ["phone", "绑定或更换手机号"],
    ["password", "修改密码"], ["passkeys", "通行密钥"], ["logout", "退出登录"], ["close", "注销账号"]
  ];
  ark.loadAccountPanel = async () => {
    const box = $("accountPanel");
    try {
      user = (await getJson("/api/v1/auth/me")).user;
      box.innerHTML = '<div class="account-identity">' + avatar(user) + '<div><strong>' +
        escapeHtml(user.nickname || "我的账号") + '</strong><p class="src">' +
        escapeHtml([user.loginName, user.phoneMasked || "手机号未绑定"].filter(Boolean).join(" · ")) +
        '</p></div></div><div class="account-links">' + actions.map(([id, title]) =>
          '<button type="button" data-account-action="' + id + '">' + title + ' <span aria-hidden="true">›</span></button>'
        ).join("") + '</div>';
    } catch (error) { box.textContent = error.message; }
  };

  async function logout() {
    if (ark.working()) return ark.showNotice("请等待当前回复结束后再退出。");
    try {
      await ark.http("/api/v1/auth/logout", "POST");
      sessionStorage.removeItem("ark.web.token");
      location.reload();
    } catch (error) { ark.showNotice(error.message); }
  }

  const label = (name, field) => '<label class="field-label">' + name + field + '</label>';
  const password = (name, attr) => '<input name="' + name + '" type="password" autocomplete="' + attr +
    '" minlength="6" maxlength="72" required>';

  function sheet(box, fields, button, submit, danger = false) {
    box.innerHTML = '<form>' + fields + '<div class="panel-actions"><button type="submit" class="' +
      (danger ? "account-danger" : "primary") + '">' + button + '</button></div><p class="page-status" role="status"></p></form>';
    const form = box.querySelector("form");
    form.onsubmit = async event => {
      event.preventDefault();
      const output = form.lastElementChild;
      const control = form.querySelector('button[type="submit"]');
      control.disabled = true;
      output.textContent = "正在保存…";
      try { output.textContent = await submit(Object.fromEntries(new FormData(form)), form); }
      catch (error) { output.textContent = error.message; }
      finally { control.disabled = false; }
    };
    return form;
  }

  function managePasskeys(box) {
    const form = sheet(box, '<p>想用人脸登录时，请先在系统设置中录入人脸，再绑定此设备。</p>' +
      label("当前密码", password("password", "current-password")) +
      '<label><input type="checkbox" name="platform"> 绑定此设备，用系统人脸、指纹或 PIN 验证</label>',
    "绑定通行密钥", async data => {
      await usePasskey("register", data.password, { preferDevice: data.platform === "on" });
      form.reset();
      await refreshKeys();
      return "通行密钥已绑定。";
    });
    const list = document.createElement("ul");
    list.className = "record-list account-passkeys";
    list.setAttribute("aria-label", "已绑定通行密钥");
    box.append(list);
    const output = form.lastElementChild;

    async function refreshKeys() {
      try {
        const { passkeys } = await getJson(`${webAuth}/passkeys`);
        const keys = passkeys.map(key => {
          const row = document.createElement("li");
          row.className = "record-row";
          const name = document.createElement("span");
          name.textContent = "绑定于 " + new Date(key.createdAt).toLocaleString();
          const remove = document.createElement("button");
          remove.type = "button";
          remove.textContent = "移除";
          remove.setAttribute("aria-label", "移除" + name.textContent + "的通行密钥");
          remove.onclick = () => {
            if (!form.elements.password.reportValidity()) return;
            void showProgress([remove], output, "正在移除…", async () => {
              await ark.http(`${webAuth}/passkeys/${encodeURIComponent(key.id)}`, "DELETE", { password: form.elements.password.value });
              form.reset();
              await refreshKeys();
              return "通行密钥已移除。";
            });
          };
          row.append(name, remove);
          return row;
        });
        list.replaceChildren(...keys);
        list.hidden = !keys.length;
      } catch (error) { output.textContent = error.message; }
    }
    void refreshKeys();
  }

  function accountPage(action) {
    if (!user) return;
    if (action === "logout") return void logout();
    const title = actions.find(([key]) => key === action)?.[1];
    if (!title) return;
    $("accountHeading").textContent = title;
    const box = $("accountSettings");
    if (action === "nickname") {
      sheet(box, label("新昵称", '<input name="nickname" maxlength="16" value="' + escapeHtml(user.nickname) + '" required>'),
        "保存昵称", async data => {
          user = (await ark.http("/api/v1/auth/me", "PUT", { nickname: data.nickname })).user;
          return "昵称已更新。";
        });
    } else if (action === "avatar") {
      sheet(box, avatar(user) + label("选择头像", '<input name="avatar" type="file" accept="image/jpeg,image/png,image/webp" required>'),
        "保存头像", async data => {
          if (!data.avatar.size || data.avatar.size > 8 * 1024 * 1024) throw new Error("请选择一张不超过 8 MB 的图片。");
          const image = await imageToBase64(data.avatar, 384);
          user = (await ark.http("/api/v1/auth/me", "PUT", { avatar: "data:image/jpeg;base64," + image })).user;
          box.querySelector(".account-avatar").outerHTML = avatar(user);
          return "头像已更新。";
        });
    } else if (action === "password") {
      sheet(box, label("当前密码", password("oldPassword", "current-password")) +
        label("新密码", password("newPassword", "new-password")) + label("再次输入新密码", password("repeatPassword", "new-password")),
        "保存新密码", async (data, form) => {
          if (data.newPassword !== data.repeatPassword) throw new Error("两次输入的新密码不一致。");
          await ark.http("/api/v1/auth/change-password", "POST", { oldPassword: data.oldPassword, newPassword: data.newPassword });
          form.reset();
          return "密码已修改。";
        });
    } else if (action === "passkeys") {
      managePasskeys(box);
    } else if (action === "phone") {
      const form = sheet(box, ark.notice(user.phoneMasked ? "当前绑定 " + user.phoneMasked : "当前账号还没有绑定手机号。") +
        label("要绑定的手机号", '<input name="phone" type="tel" autocomplete="tel" required maxlength="28">') +
        label("当前密码", password("password", "current-password")) +
        '<button type="button" id="sendPhoneCode">发送短信验证码</button><p id="phoneCodeStatus" class="page-status" role="status"></p>' +
        label("短信验证码", '<input name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" required>'),
        "确认绑定", async (data, form) => {
          user = (await ark.http("/api/v2/workbench/account/phone", "POST", { phone: data.phone, code: data.code })).user;
          form.reset();
          return "已绑定 " + user.phoneMasked + "。";
        });
      $("sendPhoneCode").onclick = async event => {
        if (!form.elements.phone.reportValidity() || !form.elements.password.reportValidity()) return;
        const output = form.querySelector("#phoneCodeStatus");
        const button = event.currentTarget;
        button.disabled = true;
        output.textContent = "正在请求发送…";
        try {
          const response = await ark.http("/api/v2/workbench/account/phone-code", "POST", {
            phone: form.elements.phone.value, password: form.elements.password.value
          });
          output.textContent = "验证码已请求发送至 " + response.phoneMasked + "。";
          form.elements.code.focus();
        } catch (error) { output.textContent = error.message; }
        finally { button.disabled = false; }
      };
    } else if (action === "close") {
      sheet(box, '<p>注销后将停用账号，并结束该账号的所有登录会话。</p>' +
        label("当前密码", password("password", "current-password")) +
        '<label><input type="checkbox" name="confirmed" required> 我确认注销这个账号</label>',
        "确认注销账号", async data => {
          if (ark.working()) throw new Error("请等待当前回复结束后再注销。");
          await ark.http("/api/v2/workbench/account", "DELETE", { password: data.password });
          sessionStorage.removeItem("ark.web.token");
          sessionStorage.setItem("ark.web.login-notice", "账号已注销。");
          location.reload();
          return "";
        }, true);
    }
    ark.showPage("account", $("personalChip"));
  }

  $("backToPersonal").onclick = () => ark.showPage("personal", $("personalChip"));
  $("accountPanel").onclick = event => {
    const action = event.target.closest("[data-account-action]")?.dataset.accountAction;
    if (action) accountPage(action);
  };

  async function showHuaweiAvailability() {
    const status = await getJson(huaweiAuth + "/status").catch(() => null);
    const button = $("authHuawei");
    const link = $("authHuaweiOrigin");
    button.disabled = !status?.ready;
    link.hidden = !status?.origin || status.origin === location.origin;
    if (!link.hidden) link.href = new URL("/demo", status.origin).href;
    if (!$("authHuaweiStatus").textContent && !status?.ready) {
      $("authHuaweiStatus").textContent = link.hidden ? "华为账号登录暂未开通。" : "请从正式 HTTPS 地址登录。";
    }
  }

  async function handleHuaweiReturn() {
    const current = new URL(location.href);
    const outcome = current.searchParams.get("huawei");
    if (!outcome) return false;
    current.searchParams.delete("huawei");
    history.replaceState(history.state, "", current.pathname + current.search);
    const status = $("authHuaweiStatus");
    if (outcome !== "ready") {
      status.textContent = outcome === "cancelled" ? "已取消华为账号授权。"
        : outcome === "unavailable" ? "华为账号登录暂不可用，请稍后重试。" : "华为授权未完成，请重试。";
      return false;
    }
    status.textContent = "正在完成华为账号登录…";
    try {
      const response = await fetch(huaweiAuth + "/finish", { method: "POST" });
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || "华为账号登录失败，请重试。");
      finishLogin(result);
      return true;
    } catch (error) {
      status.textContent = error.message;
      return false;
    }
  }

  async function boot() {
    if (["localhost", "127.0.0.1"].includes(location.hostname) &&
        new URLSearchParams(location.search).get("guest") === "local") {
      const status = await getJson("/api/status").catch(() => null);
      if (!status?.auth?.localGuest) {
        $("authStatus").textContent = "本机服务尚未启用游客模式，请按「本地游客体验」中的命令启动。";
        return;
      }
      window.workbenchLocalGuest = true;
      window.workbenchToken = () => null;
      $("localGuestReturn").hidden = false;
      $("personalChip").hidden = true;
      $("arkRankChip").hidden = true;
      const chatMode = $("localChatMode");
      chatMode.setAttribute("aria-pressed", "true");
      chatMode.textContent = "回答来源 · 本地规则";
      chatMode.disabled = true;
      enter(null);
      return;
    }
    if (await handleHuaweiReturn()) return;
    void showHuaweiAvailability();
    const note = sessionStorage.getItem("ark.web.login-notice");
    sessionStorage.removeItem("ark.web.login-notice");
    if (!window.workbenchToken()) {
      $("authStatus").textContent = note || "";
      return;
    }
    $("authStatus").textContent = "正在恢复登录…";
    const response = await apiFetch("/api/v1/auth/me").catch(() => null);
    if (response?.ok) enter((await response.json()).user);
    else if (response?.status === 401) {
      sessionStorage.removeItem("ark.web.token");
      $("authStatus").textContent = "登录已失效，请重新登录。";
    } else $("authStatus").textContent = "连接后端失败，请刷新重试。";
  }
  window.invalidateWorkbenchSession = () => {
    if (!workspace.hidden) {
      sessionStorage.removeItem("ark.web.token");
      sessionStorage.setItem("ark.web.login-notice", "登录已失效，请重新登录。");
      location.reload();
    }
  };
  void boot();
})();
