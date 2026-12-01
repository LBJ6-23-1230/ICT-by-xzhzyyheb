(() => {
  const ark = window.Ark;
  const gate = $("authGate");
  const workspace = $("signedInWorkspace");
  const login = $("authForm");
  let registering = false;
  let user = null;

  function enter(record) {
    user = record;
    gate.hidden = true;
    workspace.hidden = false;
    ark.showPage("chat", $("newChat"), false);
    ark.loadWorkspace();
  }

  function setMode(register) {
    registering = register;
    $("authHeading").textContent = register ? "注册空白账号" : "登录工作台";
    $("authAccountLabel").textContent = register ? "账号名" : "账号名或已绑定手机号";
    $("authAccount").placeholder = register ? "3 至 32 位字母、数字、点、横线或下划线" : "";
    $("authNickname").required = register;
    $("authNicknameRow").hidden = !register;
    // 后端 /api/v1/auth/register 强制要求手机号（_PHONE_REQUIRED=True），
    // 原表单没有入口，注册必然报"手机号不能为空"。补一个只在注册时显示的字段。
    if ($("authPhoneRow")) $("authPhoneRow").hidden = !register;
    if ($("authPhone")) $("authPhone").required = register;
    $("authPassword").autocomplete = register ? "new-password" : "current-password";
    $("authSubmit").textContent = register ? "创建账号并登录" : "登录";
    $("authSwitch").textContent = register ? "返回登录" : "注册空白账号";
    $("authStatus").textContent = "";
  }

  $("authSwitch").onclick = () => setMode(!registering);
  login.onsubmit = async event => {
    event.preventDefault();
    const account = { loginName: $("authAccount").value, password: $("authPassword").value };
    if (registering) account.nickname = $("authNickname").value;
    if (registering && $("authPhone")) account.phone = $("authPhone").value.trim();
    // 注册时顺带写入演示数据（课程/知识点/错题），否则新号进来是一片空白，
    // 演示时还得手动建课程。后端只在"真的新建账号"时生效。
    if (registering) account.seedDemoData = true;
    $("authSubmit").disabled = $("authSwitch").disabled = true;
    $("authStatus").textContent = registering ? "正在创建账号…" : "正在登录…";
    try {
      const response = await ark.http("/api/v1/auth/" + (registering ? "register" : "login"), "POST", account);
      if (!response.token || !response.user) throw new Error("该手机号关联多个旧账号，请使用网页账号名登录。");
      sessionStorage.setItem("ark.web.token", response.token);
      login.reset();
      enter(response.user);
    } catch (error) {
      $("authStatus").textContent = error.message;
    } finally {
      $("authSubmit").disabled = $("authSwitch").disabled = false;
    }
  };

  function avatar(record) {
    const image = String(record.avatar || "");
    const valid = /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/i.test(image);
    return '<div class="account-avatar">' + (valid ? '<img alt="" src="' + escapeHtml(image) + '">' :
      '<span aria-hidden="true">' + escapeHtml((record.nickname || "方").slice(0, 1)) + '</span>') + '</div>';
  }

  const actions = [
    ["nickname", "修改昵称"], ["avatar", "修改头像"], ["phone", "绑定或更换手机号"],
    ["password", "修改密码"], ["logout", "退出登录"], ["close", "注销账号"]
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

  async function boot() {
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
