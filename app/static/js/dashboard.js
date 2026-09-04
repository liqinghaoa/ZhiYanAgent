(() => {
  const list = document.getElementById("project-list");
  const message = document.getElementById("dashboard-message");
  const form = document.getElementById("new-project-form");
  const text = (value, fallback = "—") => value === null || value === undefined || value === "" ? fallback : String(value);
  const show = (value, error = false) => { message.textContent = value; message.classList.toggle("error", error); };
  async function json(url, options) {
    const response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body?.errors?.[0]?.error_code || body?.error || "请求失败");
    return body;
  }
  function render(projects) {
    list.replaceChildren();
    document.getElementById("project-count").textContent = projects.length ? `共 ${projects.length} 个项目` : "还没有项目";
    if (!projects.length) { const empty = document.createElement("p"); empty.className = "empty-state"; empty.textContent = "创建第一个研究项目，开始整理研究资料。"; list.append(empty); return; }
    projects.forEach((project) => {
      const card = document.getElementById("project-card-template").content.firstElementChild.cloneNode(true);
      card.querySelector(".project-card-title").textContent = text(project.project_name, "未命名项目");
      card.querySelector(".project-card-meta").textContent = `版本 ${text(project.project_version)}｜阶段 ${text(project.project_stage)}｜${text(project.updated_at)}`;
      card.querySelector(".project-card-open").href = `/project/${encodeURIComponent(project.project_id)}`;
      card.querySelector(".project-card-rename").addEventListener("click", async () => {
        const nextName = window.prompt("请输入新的项目名称", project.project_name || "");
        if (!nextName || nextName.trim() === project.project_name) return;
        try {
          await json(`/api/projects/${encodeURIComponent(project.project_id)}/name`, { method: "PATCH", body: JSON.stringify({ project_name: nextName.trim() }) });
          show("项目名称已更新。"); await load();
        } catch (_error) { show("项目名称更新失败，请稍后重试。", true); }
      });
      list.append(card);
    });
  }
  async function load() { try { render((await json("/api/projects/")).projects || []); } catch (error) { show(error.message === "authentication_required" ? "登录已失效，请重新登录。" : "项目列表加载失败，请刷新重试。", true); } }
  document.getElementById("new-project").addEventListener("click", () => { form.classList.remove("hidden"); document.getElementById("new-project-name").focus(); });
  document.getElementById("cancel-new-project").addEventListener("click", () => form.classList.add("hidden"));
  form.addEventListener("submit", async (event) => { event.preventDefault(); const button = form.querySelector("button[type=submit]"); button.disabled = true; try { const result = await json("/api/projects/", { method: "POST", body: JSON.stringify({ project_name: document.getElementById("new-project-name").value }) }); window.location.assign(`/project/${encodeURIComponent(result.project_context.project_id)}`); } catch (_error) { show("项目创建失败，请稍后重试。", true); button.disabled = false; } });
  const logoutModal = document.getElementById("logout-modal");
  document.getElementById("logout").addEventListener("click", () => logoutModal.classList.remove("hidden"));
  document.getElementById("logout-cancel").addEventListener("click", () => logoutModal.classList.add("hidden"));
  document.getElementById("logout-confirm").addEventListener("click", async () => { document.body.classList.add("signed-out"); await fetch("/api/auth/logout", { method: "POST" }); window.setTimeout(() => window.location.assign("/login"), 220); });
  load();
})();
