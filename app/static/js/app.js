(() => {
  const state = { project: null };
  const byId = (id) => document.getElementById(id);
  const message = byId("result-message");

  function showMessage(text, isError = false) {
    message.textContent = text;
    message.classList.toggle("error", isError);
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
    const body = await response.json();
    if (!response.ok) {
      const error = body.errors?.[0];
      throw new Error(error?.error_code || "请求失败");
    }
    return body;
  }

  function renderProject(project) {
    state.project = project;
    byId("project-panel").classList.remove("hidden");
    byId("display-project-id").textContent = project.project_id;
    byId("display-project-version").textContent = String(project.project_version);
    byId("display-project-stage").textContent = project.project_stage;
    byId("display-project-status").textContent = project.project_status;
    byId("research-topic").value = project.research_topic || "";
    byId("research-background").value = project.research_background || "";
    byId("research-objective").value = project.research_objective || "";
    byId("research-constraints").value = (project.research_constraints || []).join("\n");
    byId("project-id").value = project.project_id;
  }

  function renderReview(review) {
    byId("review-panel").classList.remove("hidden");
    byId("review-version").textContent = String(review.project_version);
    byId("review-formal-count").textContent = String(review.formal_object_count);
    byId("review-pending-count").textContent = String(review.pending_update_count);
    const latest = review.latest_version_record;
    byId("review-latest-version").textContent = latest
      ? `${latest.change_type}（版本 ${latest.project_version}）`
      : "暂无";
  }

  async function refreshProject(projectId) {
    const [project, review] = await Promise.all([
      requestJson(`/api/projects/${encodeURIComponent(projectId)}`),
      requestJson(`/api/projects/${encodeURIComponent(projectId)}/review`),
    ]);
    renderProject(project);
    renderReview(review);
  }

  byId("resolve-project").addEventListener("click", async () => {
    const sessionId = byId("session-id").value.trim();
    const projectId = byId("project-id").value.trim();
    if (!sessionId) { showMessage("请先填写会话 ID。", true); return; }
    try {
      const resolved = await requestJson("/api/projects/resolve", {
        method: "POST",
        body: JSON.stringify({ session_id: sessionId, project_id: projectId || null }),
      });
      renderProject(resolved.project_context);
      await refreshProject(resolved.project_context.project_id);
      showMessage(resolved.resolution_source === "new_project" ? "已新建项目。" : "已恢复项目。");
    } catch (error) {
      showMessage(error.message === "E200_PROJECT_NOT_FOUND" ? "项目不存在，请检查项目 ID。" : "无法新建或恢复项目。", true);
    }
  });

  byId("profile-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
    const payload = { base_project_version: state.project.project_version };
    const topic = byId("research-topic").value.trim();
    const background = byId("research-background").value.trim();
    const objective = byId("research-objective").value.trim();
    if (topic) payload.research_topic = topic;
    if (background) payload.research_background = background;
    if (objective) payload.research_objective = objective;
    payload.research_constraints = byId("research-constraints").value
      .split("\n").map((value) => value.trim()).filter(Boolean);
    try {
      const saved = await requestJson(`/api/projects/${encodeURIComponent(state.project.project_id)}/profile`, {
        method: "PATCH", body: JSON.stringify(payload),
      });
      renderProject(saved.project_context);
      await refreshProject(saved.project_context.project_id);
      showMessage(saved.applied ? `已保存，项目版本更新为 ${saved.project_version}。` : "内容未变化，版本未递增。");
    } catch (error) {
      if (error.message === "E201_PROJECT_VERSION_CONFLICT") {
        showMessage("项目已被更新，请刷新项目后再提交。", true);
      } else if (error.message === "E200_PROJECT_NOT_FOUND") {
        showMessage("项目不存在，请重新新建或恢复项目。", true);
      } else {
        showMessage("保存失败，请检查填写内容。", true);
      }
    }
  });
})();
