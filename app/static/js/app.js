(() => {
  const state = { project: null };
  const demoAgents = {
    ag01: { title: "AG01 研究洞察", buttonId: "run-ag01-demo", stateId: "ag01-demo-call-state" },
    ag02: { title: "AG02 实验设计", buttonId: "run-ag02", stateId: "ag02-call-state" },
    ag03: { title: "AG03 结果验证", buttonId: "run-ag03", stateId: "ag03-call-state" },
    ag04: { title: "AG04 学术产出", buttonId: "run-ag04", stateId: "ag04-call-state" },
  };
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
    updateDemoAgentAvailability();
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

  function updateDemoAgentAvailability() {
    Object.values(demoAgents).forEach((agent) => {
      const ready = Boolean(state.project);
      byId(agent.buttonId).disabled = !ready;
      byId(agent.stateId).textContent = ready
        ? "固定 Demo 模板已就绪；点击后才会发起一次调用。"
        : "请先新建或恢复项目。";
    });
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

  function artifactOutput(artifact) {
    if (artifact.content !== null && artifact.content !== undefined) {
      return typeof artifact.content === "string"
        ? artifact.content
        : JSON.stringify(artifact.content, null, 2);
    }
    if (artifact.structured_data && Object.keys(artifact.structured_data).length) {
      return JSON.stringify(artifact.structured_data, null, 2);
    }
    return "该产物未提供可展示正文。";
  }

  function renderDemoArtifacts(container, artifacts) {
    container.replaceChildren();
    if (!artifacts.length) {
      const empty = document.createElement("p");
      empty.textContent = "本次未返回可展示产物。";
      container.append(empty);
      return;
    }
    artifacts.forEach((artifact) => {
      const card = document.createElement("article");
      card.className = "demo-artifact";
      const title = document.createElement("h5");
      title.textContent = `${artifact.artifact_type}｜${artifact.title}`;
      const summary = document.createElement("p");
      summary.textContent = artifact.summary || "暂无摘要。";
      const output = document.createElement("pre");
      output.className = "demo-artifact-output";
      output.textContent = artifactOutput(artifact);
      card.append(title, summary, output);
      container.append(card);
    });
  }

  function renderDemoEvidence(container, evidenceItems) {
    container.replaceChildren();
    if (!evidenceItems.length) {
      const empty = document.createElement("p");
      empty.textContent = "本次未返回可展示的可靠证据。";
      container.append(empty);
      return;
    }
    evidenceItems.forEach((evidence) => {
      const card = document.createElement("article");
      card.className = "demo-artifact";
      const title = document.createElement("h5");
      title.textContent = evidence.title || "未命名证据";
      const citation = document.createElement("p");
      const citationParts = [
        Array.isArray(evidence.authors) && evidence.authors.length ? evidence.authors.join(", ") : "",
        evidence.year || "",
        evidence.venue_or_publisher || "",
        evidence.doi ? `DOI: ${evidence.doi}` : "",
        evidence.url || "",
      ].filter(Boolean);
      citation.textContent = citationParts.join("｜");
      const summary = document.createElement("p");
      summary.textContent = evidence.evidence_summary || "未提供证据摘要。";
      const status = document.createElement("p");
      status.className = "subtle";
      status.textContent = [
        evidence.section ? `位置：${evidence.section}` : "",
        evidence.evidence_level ? `级别：${evidence.evidence_level}` : "",
        evidence.verification_status ? `核验：${evidence.verification_status}` : "",
        evidence.access_status ? `访问：${evidence.access_status}` : "",
      ].filter(Boolean).join("｜");
      card.append(title, citation, summary, status);
      container.append(card);
    });
  }

  function renderDemoResult(agentKey, result) {
    const agent = demoAgents[agentKey];
    const panel = byId("demo-results-panel");
    panel.classList.remove("hidden");
    const container = byId("demo-agent-results");
    const existing = container.querySelector(`[data-agent-key="${agentKey}"]`);
    const card = existing || byId("demo-agent-result-template").content.firstElementChild.cloneNode(true);
    card.dataset.agentKey = agentKey;
    card.querySelector(".demo-result-title").textContent = result.agent_title || agent.title;
    const labels = {
      success: "已完成",
      partial_success: "部分完成",
      need_user_input: "需要补充输入",
      blocked: "受控阻断",
      failed: "调用失败",
      not_called: "尚未调用",
    };
    card.querySelector(".demo-result-status").textContent = labels[result.response_status || result.call_state] || "调用未完成";
    const executionModes = {
      project_linked: "项目链路调用",
      fixed_gate_fixture: "固定 Gate 夹具调用",
    };
    const mode = card.querySelector(".demo-execution-mode");
    const modeLabel = executionModes[result.execution_mode] || (result.execution_mode === "project_linked" ? "项目链路调用" : "");
    const missing = Array.isArray(result.missing_collections) && result.missing_collections.length
      ? `；缺少前置对象：${result.missing_collections.join("、")}`
      : "";
    mode.textContent = modeLabel ? `${modeLabel}${missing}` : missing.replace(/^；/, "");
    const failure = card.querySelector(".demo-failure-category");
    failure.textContent = result.failure_category
      ? `失败类别：${result.failure_category}${Number.isInteger(result.http_status) ? `（HTTP ${result.http_status}）` : ""}`
      : (Number.isInteger(result.http_status) ? `HTTP ${result.http_status}` : "");
    card.querySelector(".demo-result-summary").textContent = result.summary_text || "暂无可展示摘要。";
    card.querySelector(".demo-artifact-count").textContent = String(result.artifact_count || 0);
    card.querySelector(".demo-evidence-count").textContent = String(result.evidence_count || 0);
    card.querySelector(".demo-memory-update-count").textContent = String(result.memory_update_count || 0);
    card.querySelector(".demo-pending-count").textContent = String(result.new_pending_count || 0);
    renderDemoArtifacts(card.querySelector(".demo-artifacts"), result.artifacts || []);
    renderDemoEvidence(card.querySelector(".demo-evidence"), result.evidence || []);
    const renderWithin = (selector, items, formatter) => {
      const list = card.querySelector(selector);
      list.replaceChildren();
      if (!items.length) {
        const item = document.createElement("li");
        item.textContent = "暂无";
        list.append(item);
      } else {
        items.forEach((entry) => {
          const item = document.createElement("li");
          item.textContent = formatter(entry);
          list.append(item);
        });
      }
    };
    renderWithin(".demo-warnings", result.warnings || [], (warning) => `${warning.warning_code}：${warning.message}`);
    renderWithin(".demo-errors", result.errors || [], (error) => `${error.error_code}：${error.message}`);
    if (!existing) container.append(card);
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

  byId("load-fixed-demo").addEventListener("click", () => {
    if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
    byId("research-topic").value = "脱敏腹部 MRI 骨骼肌分割固定 Demo";
    byId("research-background").value = "固定 Demo 使用脱敏结构化输入，展示研究洞察、实验设计、结果验证与学术产出的可复核协作链路。";
    byId("research-objective").value = "比较注意力增强模块在固定脱敏图像分割任务上的表现，并形成可复现实验与学术表达草稿。";
    byId("research-constraints").value = "仅使用脱敏演示数据\n关键比较需可复现\nAI 产出必须人工复核";
    showMessage("已填充固定 Demo 项目资料；请点击“保存研究信息”确认写入项目头信息。");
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

  Object.entries(demoAgents).forEach(([agentKey, agent]) => {
    byId(agent.buttonId).addEventListener("click", async () => {
      if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
      const button = byId(agent.buttonId);
      button.disabled = true;
      byId(agent.stateId).textContent = `正在调用 ${agent.title}…`;
      try {
        const result = await requestJson(
          `/api/projects/${encodeURIComponent(state.project.project_id)}/demo-agents/${agentKey}`,
          {
            method: "POST",
            body: JSON.stringify({ session_id: byId("session-id").value.trim(), requested_language: "zh-CN" }),
          }
        );
        renderDemoResult(agentKey, result);
        await refreshProject(state.project.project_id);
        await refreshPendingUpdates(state.project.project_id);
        showMessage(result.response_status === "partial_success" ? `${agent.title}部分完成。` : `${agent.title}请求已处理。`, result.call_state === "failed");
      } catch (error) {
        showMessage(`${agent.title}请求未完成，请检查固定 Demo 配置后再显式调用。`, true);
      } finally {
        updateDemoAgentAvailability();
      }
    });
  });
})();
