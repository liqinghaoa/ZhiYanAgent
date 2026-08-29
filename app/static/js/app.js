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
    updateResearchInsightAvailability();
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

  function updateResearchInsightAvailability() {
    const ready = Boolean(
      state.project && state.project.research_topic && state.project.research_topic.trim()
        && state.project.research_background && state.project.research_background.trim()
    );
    byId("run-ag01").disabled = !ready;
    byId("ag01-call-state").textContent = ready
      ? "研究资料已满足本轮调用前置条件。"
      : "请先填写研究主题和研究背景。";
  }

  function renderSafeList(elementId, items, formatter) {
    const element = byId(elementId);
    element.replaceChildren();
    if (!items.length) {
      const item = document.createElement("li");
      item.textContent = "暂无";
      element.append(item);
      return;
    }
    items.forEach((entry) => {
      const item = document.createElement("li");
      item.textContent = formatter(entry);
      element.append(item);
    });
  }

  function renderPendingUpdates(pendingUpdates) {
    byId("pending-updates-panel").classList.remove("hidden");
    byId("pending-updates-count").textContent = pendingUpdates.length
      ? `当前有 ${pendingUpdates.length} 条待确认更新。`
      : "当前无待确认更新。";
    const list = byId("pending-updates-list");
    list.replaceChildren();
    if (!pendingUpdates.length) {
      const item = document.createElement("li");
      item.textContent = "暂无";
      list.append(item);
      return;
    }
    pendingUpdates.forEach((update) => {
      const item = document.createElement("li");
      item.className = "pending-update-item";
      const details = document.createElement("p");
      details.textContent = `${update.update_id}｜${update.target_collection}｜${update.source_agent}｜${update.created_at}｜${update.reason}`;
      item.append(details);
      const actions = byId("pending-update-actions-template").content.cloneNode(true);
      const confirmButton = actions.querySelector(".pending-confirm");
      const rejectButton = actions.querySelector(".pending-reject");
      confirmButton.addEventListener("click", () => handlePendingDecision(update, "confirm", item));
      rejectButton.addEventListener("click", () => handlePendingDecision(update, "reject", item));
      item.append(actions);
      list.append(item);
    });
  }

  function renderInsightResult(result) {
    byId("insight-result-panel").classList.remove("hidden");
    const stateLabels = {
      success: "研究洞察已完成",
      partial_success: "研究洞察部分完成",
      need_user_input: "需要补充研究信息",
      blocked: "研究洞察已受控阻断",
      failed: "研究洞察调用失败",
      not_called: "尚未调用研究洞察",
    };
    byId("insight-result-status").textContent = stateLabels[result.response_status || result.preparation_status || result.call_state]
      || "研究洞察未完成";
    byId("insight-summary").textContent = result.summary_text || "暂无可展示的研究洞察摘要。";
    byId("insight-artifact-count").textContent = String(result.artifact_count || 0);
    byId("insight-evidence-count").textContent = String(result.evidence_count || 0);
    byId("insight-memory-update-count").textContent = String(result.memory_update_count || 0);
    byId("insight-new-pending-count").textContent = String(result.new_pending_count || 0);
    byId("ai-generated-notice").textContent = result.ai_generated_notice || byId("ai-generated-notice").textContent;
    renderSafeList("insight-warnings", result.warnings || [], (warning) =>
      `${warning.warning_code}：${warning.message}`
    );
    renderSafeList("insight-errors", result.errors || [], (error) =>
      `${error.error_code}：${error.message}`
    );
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
      await refreshPendingUpdates(resolved.project_context.project_id);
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
      await refreshPendingUpdates(saved.project_context.project_id);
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

  async function refreshPendingUpdates(projectId) {
    const body = await requestJson(`/api/projects/${encodeURIComponent(projectId)}/pending-updates`);
    renderPendingUpdates(body.pending_updates || []);
  }

  async function handlePendingDecision(update, action, item) {
    if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
    const buttons = item.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    showMessage(action === "confirm" ? "正在确认写入…" : "正在拒绝建议…");
    try {
      const result = await requestJson(
        `/api/projects/${encodeURIComponent(state.project.project_id)}/pending-updates/${encodeURIComponent(update.update_id)}/${action}`,
        { method: "POST", body: JSON.stringify({}) }
      );
      await refreshProject(state.project.project_id);
      await refreshPendingUpdates(state.project.project_id);
      if (action === "confirm") {
        showMessage(`已写入正式项目知识，项目版本更新为 ${result.project_version}。`);
      } else {
        showMessage("已拒绝，未写入正式项目知识。");
      }
    } catch (error) {
      const messages = {
        E200_PROJECT_NOT_FOUND: "项目不存在，请重新恢复项目。",
        E201_PROJECT_VERSION_CONFLICT: "项目版本已变化，请刷新后再处理。",
        E202_OBJECT_NOT_FOUND: "待确认更新不存在或不属于当前项目。",
        E203_OBJECT_STATUS_NOT_ALLOWED: "该建议已处理，请刷新待确认列表。",
        E501_OUT_OF_SCOPE: "该建议不支持通过当前页面确认。",
      };
      showMessage(messages[error.message] || "处理未完成，请刷新页面后重试。", true);
      buttons.forEach((button) => { button.disabled = false; });
    }
  }

  byId("run-ag01").addEventListener("click", async () => {
    if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
    const userQuery = byId("research-insight-query").value.trim();
    if (!userQuery) { showMessage("请先填写研究洞察问题。", true); return; }
    const button = byId("run-ag01");
    button.disabled = true;
    byId("ag01-call-state").textContent = "正在调用 AG01…";
    try {
      const result = await requestJson(
        `/api/projects/${encodeURIComponent(state.project.project_id)}/research-insight`,
        {
          method: "POST",
          body: JSON.stringify({
            session_id: byId("session-id").value.trim(),
            user_query: userQuery,
            requested_language: "zh-CN",
          }),
        }
      );
      renderInsightResult(result);
      await refreshProject(state.project.project_id);
      await refreshPendingUpdates(state.project.project_id);
      showMessage(result.response_status === "partial_success" ? "研究洞察部分完成。" : "研究洞察请求已处理。", result.call_state === "failed");
    } catch (error) {
      showMessage("研究洞察请求未完成，请检查项目资料后重试。", true);
    } finally {
      updateResearchInsightAvailability();
    }
  });
})();
