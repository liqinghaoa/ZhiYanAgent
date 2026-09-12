(() => {
  const form = document.querySelector("form");
  const message = document.getElementById("auth-message");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const username = String(data.get("username") || "").trim();
    const password = String(data.get("password") || "");
    if (form.id === "register-form" && password !== String(data.get("password_confirm") || "")) {
      message.textContent = "两次输入的密码不一致。";
      message.classList.add("error");
      return;
    }
    const button = form.querySelector("button");
    button.disabled = true;
    message.textContent = "正在处理…";
    message.classList.remove("error");
    try {
      const response = await fetch(`/api/auth/${form.id === "register-form" ? "register" : "login"}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!response.ok) throw new Error(response.status === 409 ? "用户名已存在。" : "用户名或密码错误。 ");
      window.location.assign("/");
    } catch (error) {
      message.textContent = error.message;
      message.classList.add("error");
      button.disabled = false;
    }
  });
})();
