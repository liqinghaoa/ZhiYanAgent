(() => {
  const CLIENT_REQUEST_TIMEOUT_MS = 12 * 60 * 1000;
  const state = { project: null, activeRequest: null, backgroundRun: null, tasks: [], selectedContext: new Set(), selectedPendingUpdates: new Set(), pendingSourceTaskId: null, thinkingRow: null, chatSending: false, pendingComposerDraft: "", lastRequestWasCancelled: false, memoryTab: "project", memoryItems: [], versionHistory: [], ag03Mapping: null, ag03MappingConfirmed: false };
  const demoAgents = {
    ag01: { title: "AG01 研究洞察", buttonId: "run-ag01-demo", stateId: "ag01-demo-call-state" },
    ag02: { title: "AG02 实验设计", buttonId: "run-ag02", stateId: "ag02-call-state" },
    ag03: { title: "AG03 结果验证", buttonId: "run-ag03", stateId: "ag03-call-state" },
    ag04: { title: "AG04 学术产出", buttonId: "run-ag04", stateId: "ag04-call-state" },
  };
  const specialistPatterns = {
    ag01: /研究|文献|方法比较|研究空白|创新|证据|洞察|核验来源|research[_ ]?gap/i,
    ag02: /设计|制定|生成|规划|假设|实验方案|评价指标|统计计划|实验矩阵|experiment/i,
    ag03: /分析|验证|判断|解读|比较|对比|消融|统计检验|支持假设|实验结果|result/i,
    ag04: /撰写|整理|生成|起草|改写|论文|提纲|章节|图表说明|引用核查|学术产出|结果与讨论|academic/i,
  };
  const explanationPattern = /什么意思|什么是|解释(?:一下)?|如何理解|为何|为什么|含义|区别是什么|怎么理解/i;
  const agentWaitHints = {
    AG01: "通常约 5-10 分钟，请耐心等待。",
    AG02: "通常约 7-12 分钟，请耐心等待。",
    AG03: "通常约 5-10 分钟，请耐心等待。",
    AG04: "通常约 7-12 分钟，请耐心等待。",
    "AG01 研究洞察": "通常约 5-10 分钟，请耐心等待。",
    "AG02 实验设计": "通常约 7-12 分钟，请耐心等待。",
    "AG03 结果验证": "通常约 5-10 分钟，请耐心等待。",
    "AG04 学术产出": "通常约 7-12 分钟，请耐心等待。",
    "Spark Ultra": "通常在 1 分钟内完成。",
  };
  const defaultAgentEstimateSeconds = { ag01: 450, ag02: 570, ag03: 450, ag04: 570 };
  const durationHistoryStoragePrefix = "zhiyan-agent-duration-seconds:";

  function shouldRunSpecialist(agentKey, prompt) {
    if (/重新运行|再次运行|重新生成|执行\s*AG0[1-4]|调用\s*AG0[1-4]/i.test(prompt)) return true;
    if (explanationPattern.test(prompt)) return false;
    return Boolean(specialistPatterns[agentKey]?.test(prompt));
  }
  // P049：按"命中词长度加权"给某 Agent 的任务特征打分——具体长词（结果与讨论/实验矩阵）
  // 比泛词（生成/研究/设计）更能说明任务归属。
  function scoreAgentTask(key, prompt) {
    const pattern = specialistPatterns[key];
    if (!pattern) return 0;
    const matches = String(prompt).match(new RegExp(pattern.source, "gi"));
    return matches ? matches.reduce((total, matched) => total + matched.length, 0) : 0;
  }
  // P049：跨 Agent 任务识别——命中"非当前会话 Agent"的任务特征时返回该 Agent key。
  // 解释类问题不触发（优先保证轻量问答）；仅当其他 Agent 特征不弱于当前 Agent 时才提示切换。
  function detectCrossAgentTask(agentKey, prompt) {
    const explicit = String(prompt).match(/执行\s*(AG0[1-4])|调用\s*(AG0[1-4])/i);
    if (explicit) {
      const requested = (explicit[1] || explicit[2] || "").toLowerCase();
      return requested && requested !== agentKey ? requested : null;
    }
    if (explanationPattern.test(prompt)) return null;
    const currentScore = scoreAgentTask(agentKey, prompt);
    let bestKey = null;
    let bestScore = 0;
    Object.keys(specialistPatterns).forEach((key) => {
      if (key === agentKey) return;
      const score = scoreAgentTask(key, prompt);
      if (score > bestScore) { bestScore = score; bestKey = key; }
    });
    if (bestScore > 0 && bestScore >= currentScore) return bestKey;
    return null;
  }
  // P049：切换确认弹窗——"切换到 AGxx 并运行 / 仍然直接问答"，返回 "switch" | "answer"。
  function confirmCrossAgentTask(agentKey) {
    return new Promise((resolve) => {
      const label = agentLabels[agentKey] || agentKey.toUpperCase();
      const backdrop = document.createElement("div");
      backdrop.className = "modal-backdrop evidence-panel-backdrop";
      const panel = document.createElement("div");
      panel.className = "profile-modal cross-agent-panel";
      const heading = document.createElement("h2");
      heading.textContent = "检测到其他 Agent 的任务";
      const description = document.createElement("p");
      description.textContent = `这条输入看起来是「${label}」的任务，是否切换到 ${label} 并运行工作流？`;
      const note = document.createElement("p");
      note.className = "guide-hint";
      note.textContent = "切换后将产出结构化产物与待确认建议；选择直接问答则按普通对话回答，不产生工作流产物与项目知识。";
      const actions = document.createElement("div");
      actions.className = "cross-agent-actions";
      const switchButton = document.createElement("button");
      switchButton.type = "button";
      switchButton.textContent = `切换到 ${label} 并运行`;
      switchButton.addEventListener("click", () => { backdrop.remove(); resolve("switch"); });
      const answerButton = document.createElement("button");
      answerButton.type = "button";
      answerButton.className = "secondary-button";
      answerButton.textContent = "仍然直接问答";
      answerButton.addEventListener("click", () => { backdrop.remove(); resolve("answer"); });
      backdrop.addEventListener("click", (event) => { if (event.target === backdrop) { backdrop.remove(); resolve("answer"); } });
      actions.append(switchButton, answerButton);
      panel.append(heading, description, note, actions);
      backdrop.append(panel);
      document.body.append(backdrop);
    });
  }
  const byId = (id) => document.getElementById(id);
  const message = byId("result-message");

  let messageToastTimer = null;

  // P055：清空顶部提示（切换会话入口与新消息触发时调用）。
  function clearMessageToast() {
    if (messageToastTimer) { window.clearTimeout(messageToastTimer); messageToastTimer = null; }
    message.classList.remove("toast-fading");
    message.textContent = "";
  }

  function showMessage(text, isError = false) {
    // P055：toast 自动清除——普通提示 5 秒、错误 12 秒；新消息先清旧 timer，连续触发以最后一条为准。
    if (messageToastTimer) { window.clearTimeout(messageToastTimer); messageToastTimer = null; }
    message.classList.remove("toast-fading");
    message.textContent = text;
    message.classList.toggle("error", isError);
    messageToastTimer = window.setTimeout(() => {
      message.classList.add("toast-fading");
      messageToastTimer = window.setTimeout(() => {
        message.textContent = "";
        message.classList.remove("toast-fading", "error");
        messageToastTimer = null;
      }, 300);
    }, isError ? 12000 : 5000);
  }

  function formatElapsed(seconds) {
    const value = Math.max(0, Math.floor(Number(seconds) || 0));
    return `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
  }

  function estimateRunDuration(agentKey) {
    const fallback = defaultAgentEstimateSeconds[agentKey] || 300;
    try {
      const history = JSON.parse(localStorage.getItem(durationHistoryStoragePrefix + agentKey) || "[]")
        .filter((value) => Number.isFinite(value) && value >= 15 && value <= 7200)
        .slice(-5)
        .sort((left, right) => left - right);
      if (!history.length) return { seconds: fallback, source: "经验预估" };
      return { seconds: history[Math.floor(history.length / 2)], source: "近期真实运行" };
    } catch (_error) {
      return { seconds: fallback, source: "经验预估" };
    }
  }

  function runStartedAt(run) {
    const raw = String(run?.started_at || run?.created_at || "").trim();
    // P008：服务端序列化的是不带时区后缀的 naive UTC 时间戳；Date.parse 会把
    // 无后缀字符串按浏览器本地时区解析，在 UTC+8 环境下"已等待"会抬高 8 小时
    // （表现为从 480:00 起跳、预估分支恒为负）。无时区后缀时补 "Z" 统一按 UTC 解析。
    const normalized = raw && !/(?:Z|z|[+-]\d{2}:?\d{2})$/.test(raw) ? raw + "Z" : raw;
    const timestamp = Date.parse(normalized);
    return Number.isFinite(timestamp) ? timestamp : Date.now();
  }

  function rememberRunDuration(run, startedAt) {
    if (!run || !["success", "partial_success", "need_user_input"].includes(run.status)) return;
    const seconds = Math.round((Date.now() - startedAt) / 1000);
    if (seconds < 15 || seconds > 7200) return;
    try {
      const key = durationHistoryStoragePrefix + run.agent_key;
      const history = JSON.parse(localStorage.getItem(key) || "[]").filter((value) => Number.isFinite(value));
      localStorage.setItem(key, JSON.stringify([...history, seconds].slice(-5)));
    } catch (_error) {
      // Estimation is an optional browser-local convenience and must not block a run.
    }
  }

  async function requestJson(url, options = {}) {
    let response;
    try {
      response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      const networkError = new Error("NETWORK_ERROR");
      networkError.code = "NETWORK_ERROR";
      throw networkError;
    }
    let body;
    try {
      body = await response.json();
    } catch (_error) {
      const parseError = new Error("INVALID_RESPONSE");
      parseError.code = "INVALID_RESPONSE";
      throw parseError;
    }
    if (!response.ok) {
      const error = body?.errors?.[0];
      const mapped = new Error(error?.error_code || `HTTP_${response.status}`);
      mapped.code = mapped.message;
      mapped.httpStatus = response.status;
      throw mapped;
    }
    return body;
  }

  function setActiveRequest(label) {
    if (state.activeRequest) return null;
    const controller = new AbortController();
    const activeRequest = { controller, timeoutId: null, label, timedOut: false, cancelledByUser: false };
    activeRequest.timeoutId = window.setTimeout(() => {
      activeRequest.timedOut = true;
      controller.abort();
    }, CLIENT_REQUEST_TIMEOUT_MS);
    state.activeRequest = activeRequest;
    byId("active-request").classList.remove("hidden");
    byId("active-request-status").textContent = `${label}正在处理，${agentWaitHints[label] || "请耐心等待。"} 页面最多等待 12 分钟。`;
    byId("cancel-active-request").disabled = false;
    updateResearchInsightAvailability();
    updateDemoAgentAvailability();
    return controller.signal;
  }

  function clearActiveRequest() {
    if (!state.activeRequest) return;
    window.clearTimeout(state.activeRequest.timeoutId);
    state.activeRequest = null;
    byId("active-request").classList.add("hidden");
    byId("cancel-active-request").disabled = true;
    updateResearchInsightAvailability();
    updateDemoAgentAvailability();
  }

  function restoreComposerDraft() {
    const draft = state.pendingComposerDraft;
    if (!draft) return;
    const input = byId("chat-input");
    input.value = draft;
    input.dispatchEvent(new Event("input"));
    input.focus();
  }

  async function cancelActiveRequest() {
    const active = state.activeRequest;
    if (!active) return;
    active.cancelledByUser = true;
    restoreComposerDraft();
    // P053：方案 B——ESC 升级为"真取消"：尝试取消服务端运行，成功则结果丢弃、不回填。
    let cancelledOnServer = false;
    if (active.runId && chatState.chatId) {
      try {
        const result = await requestJson(`/api/chat/chats/${encodeURIComponent(chatState.chatId)}/runs/${encodeURIComponent(active.runId)}/cancel`, { method: "POST" });
        cancelledOnServer = result?.run?.status === "cancelled";
      } catch (_error) {
        cancelledOnServer = false; // 任务已完成或端点异常：回退为"结果保留"行为
      }
    }
    active.cancelSuppressed = cancelledOnServer;
    showMessage(
      cancelledOnServer
        ? "任务已取消，结果将丢弃（不会回填对话，也不会写入项目知识）。"
        : "已停止本页等待；平台任务可能已完成，结果将保留并可在稍后恢复。",
      cancelledOnServer
    );
    active.controller.abort();
  }

  function requestErrorMessage(error, fallback) {
    const code = error?.code || error?.message;
    const messages = {
      E101_MISSING_REQUIRED_FIELD: "研究洞察需要先补充研究主题和研究背景。",
      E102_SCHEMA_VALIDATION_FAILED: "服务返回内容未通过结构校验，请稍后重试。",
      E200_PROJECT_NOT_FOUND: "项目不存在，请重新新建或恢复项目。",
      E201_PROJECT_VERSION_CONFLICT: "项目已被更新，请刷新项目后再提交。",
      E203_OBJECT_STATUS_NOT_ALLOWED: "该阶段所需对象尚未确认，请先处理待确认更新。",
      E301_WORKFLOW_TIMEOUT: "服务端工作流超时，页面未将其标记为成功。",
      E302_SUBFLOW_FAILED: "专业 Agent 调用失败，未产生可确认写入。",
      E500_INTERNAL_ERROR: "服务暂时不可用，请稍后重试。",
      NETWORK_ERROR: "网络连接失败，请检查连接后重试。",
      INVALID_RESPONSE: "服务返回了无法识别的内容，请稍后重试。",
    };
    return messages[code] || fallback;
  }

  async function runAgentRequest(label, url, options) {
    const signal = setActiveRequest(label);
    if (!signal) {
      showMessage("已有调用正在处理，请等待完成或取消当前调用。", true);
      return null;
    }
    state.lastRequestWasCancelled = false;
    if (typeof startThinking === "function") startThinking(label);
    try {
      const response = await requestJson(url, { ...options, signal });
      state.pendingComposerDraft = "";
      return response;
    } catch (error) {
      if (error?.name === "AbortError") {
        const timedOut = state.activeRequest?.timedOut;
        const cancelledByUser = state.activeRequest?.cancelledByUser;
        state.lastRequestWasCancelled = Boolean(cancelledByUser);
        if (timedOut) showMessage("页面等待已超过 12 分钟；请刷新回顾后确认服务端状态。", true);
        else if (!cancelledByUser) showMessage("本次页面等待已取消；请刷新回顾后确认服务端状态。", true);
      } else {
        showMessage(requestErrorMessage(error, `${label}请求未完成，请稍后重试。`), true);
      }
      return null;
    } finally {
      if (typeof stopThinking === "function") stopThinking();
      clearActiveRequest();
      if (state.chatSending) { state.chatSending = false; setSendLoading(false); }
    }
  }

  function renderProject(project) {
    state.project = project;
    byId("project-panel").classList.remove("hidden");
    byId("display-project-id").textContent = project.project_id;
    byId("display-project-version").textContent = String(project.project_version);
    byId("display-project-stage").textContent = project.project_stage;
    byId("display-project-status").textContent = project.project_status;
    byId("page-project-name").textContent = project.project_name || "项目详情";
    byId("page-project-subtitle").textContent = `${project.owner_display_name || "当前用户"}｜版本 ${project.project_version}｜${project.project_status || "active"}`;
    byId("research-topic").value = project.research_topic || "";
    byId("research-background").value = project.research_background || "";
    byId("research-objective").value = project.research_objective || "";
    byId("research-constraints").value = (project.research_constraints || []).join("\n");
    byId("project-profile-topic").value = project.research_topic || "";
    byId("project-profile-background").value = project.research_background || "";
    byId("project-profile-objective").value = project.research_objective || "";
    byId("project-profile-constraints").value = (project.research_constraints || []).join("\n");
    byId("project-id").value = project.project_id;
    renderMemoryContext(project, null);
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
      ? `${latest.change_type_label || latest.change_type}（版本 ${latest.project_version}）`
      : "暂无";
    const formatCounts = (counts) => {
      if (!counts || !Object.keys(counts).length) return "暂无";
      return Object.entries(counts).map(([key, value]) => `${key}：${value}`).join("；");
    };
    byId("review-collection-counts").textContent = formatCounts(review.object_counts_by_collection);
    byId("review-confirmation-counts").textContent = formatCounts(review.object_counts_by_confirmation_status);
    renderMemoryContext(state.project, review);
  }

  function projectProfileMemoryItems(project) {
    if (!project) return [];
    return [
      { id: "project-profile", label: "项目基础资料", detail: project.research_topic ? `研究主题：${project.research_topic}` : "尚未填写研究主题" },
      { id: "project-background", label: "研究背景", detail: project.research_background ? "已填写，可作为本次任务背景" : "尚未填写研究背景" },
      { id: "project-objective", label: "研究目标", detail: project.research_objective ? "已填写，可作为本次任务背景" : "尚未填写研究目标" },
      { id: "project-constraints", label: "研究约束", detail: project.research_constraints?.length ? `${project.research_constraints.length} 项约束` : "暂无约束" },
    ];
  }

  function renderSelectableMemoryItems(items, emptyText, options = {}) {
    const container = byId("memory-items");
    container.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("p"); empty.className = "empty-state"; empty.textContent = emptyText; container.append(empty); renderContextSelection(); return;
    }
    // P036：全选/取消全选头部（"已确认知识"列表；items 即可引用对象——已作废项由
    // 后端可引用白名单过滤，天然不在其中）。支持半选态（indeterminate）。
    let masterBox = null;
    const itemRefs = items.map((entry) => String(entry.ref || entry.id || ""));
    if (options.withSelectAll) {
      const header = document.createElement("label");
      header.className = "memory-select-all";
      masterBox = document.createElement("input");
      masterBox.type = "checkbox";
      masterBox.setAttribute("aria-label", "全选当前列表");
      const headerLabel = document.createElement("span");
      headerLabel.textContent = `全选当前列表（${itemRefs.length} 项）`;
      header.append(masterBox, headerLabel);
      container.append(header);
      masterBox.addEventListener("change", () => {
        const turnOn = masterBox.checked || masterBox.indeterminate;
        itemRefs.forEach((ref) => { if (turnOn) state.selectedContext.add(ref); else state.selectedContext.delete(ref); });
        container.querySelectorAll("input[type=checkbox]").forEach((cb) => { if (cb !== masterBox) cb.checked = turnOn; });
        renderContextSelection();
        updateMemoryApplyButton(); // 与单项勾选同一刷新链路（P028）
      });
    }
    const syncMaster = () => {
      if (!masterBox) return;
      const selected = itemRefs.filter((ref) => state.selectedContext.has(ref)).length;
      masterBox.checked = itemRefs.length > 0 && selected === itemRefs.length;
      masterBox.indeterminate = selected > 0 && selected < itemRefs.length;
    };
    syncMaster();
    items.forEach((entry) => {
      const label = document.createElement("label");
      label.className = "memory-item";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      const reference = entry.ref || entry.id;
      checkbox.value = reference;
      checkbox.checked = state.selectedContext.has(reference);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) state.selectedContext.add(reference);
        else state.selectedContext.delete(reference);
        renderContextSelection();
        updateMemoryApplyButton(); // P028：勾选瞬间刷新"应用 N 项资料"文案与禁用态
        syncMaster(); // P036：单项变化同步全选框的勾选/半选态
      });
      const copy = document.createElement("span");
      const title = document.createElement("strong");
      title.textContent = entry.label;
      const detail = document.createElement("small");
      detail.textContent = entry.detail || entry.status || "";
      copy.append(title, detail);
      // P017：已确认知识条目提供"作废"入口；项目资料（project- 前缀）不适用。
      if (typeof options.onDeprecate === "function" && !String(reference).startsWith("project-")) {
        const deprecate = document.createElement("button");
        deprecate.type = "button";
        deprecate.className = "item-deprecate-button";
        deprecate.textContent = "作废";
        deprecate.addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          options.onDeprecate(entry);
        });
        copy.append(deprecate);
      }
      label.append(checkbox, copy);
      container.append(label);
    });
    // P047：批量作废入口——复用 P036 勾选状态，一次调用仅产生一个项目版本。
    if (options.withBulkDeprecate) {
      const actions = document.createElement("div");
      actions.className = "memory-bulk-actions";
      const bulkButton = document.createElement("button");
      bulkButton.type = "button";
      bulkButton.className = "memory-bulk-deprecate";
      bulkButton.id = "memory-bulk-deprecate";
      bulkButton.addEventListener("click", async () => {
        const project = state.project;
        const objectIds = [...state.selectedContext].filter((ref) => !String(ref).startsWith("project-"));
        if (!project || !objectIds.length) { showMessage("请先勾选要作废的知识条目。", true); return; }
        if (!window.confirm(`将作废选中的 ${objectIds.length} 个对象；项目版本将递增一次，历史版本仍保留。确定继续？`)) return;
        bulkButton.disabled = true;
        try {
          const result = await requestJson(
            `/api/projects/${encodeURIComponent(project.project_id)}/objects/deprecate-batch`,
            { method: "POST", body: JSON.stringify({ object_ids: objectIds }) }
          );
          const deprecated = Array.isArray(result?.deprecated) ? result.deprecated : [];
          const skipped = Array.isArray(result?.skipped) ? result.skipped : [];
          if (typeof result?.project_version === "number") project.project_version = result.project_version;
          deprecated.forEach((id) => state.selectedContext.delete(id));
          showMessage(
            deprecated.length
              ? `已作废 ${deprecated.length} 个对象${skipped.length ? `，跳过 ${skipped.length} 个已作废项` : ""}；项目版本 → ${result.project_version}。`
              : "所选对象均已处于作废状态，未产生新版本。"
          );
          await refreshWorkspaceData(project.project_id);
        } catch (error) {
          showMessage(menuActionErrorText(error), true);
        } finally {
          syncBulkDeprecateButton();
        }
      });
      actions.append(bulkButton);
      container.append(actions);
      syncBulkDeprecateButton();
    }
    renderContextSelection();
  }

  // P047：批量作废按钮的文案与禁用态随勾选数量同步。
  function syncBulkDeprecateButton() {
    const bulkButton = byId("memory-bulk-deprecate");
    if (!bulkButton) return;
    const count = [...state.selectedContext].filter((ref) => !String(ref).startsWith("project-")).length;
    bulkButton.textContent = count ? `作废选中 ${count} 项` : "作废选中项";
    bulkButton.disabled = count === 0;
  }

  // P045：ISO 时间 → 本地时区 YYYY-MM-DD HH:mm（无时区后缀按 UTC 补 Z，与 P008 同口径）。
  function formatLocalDateTime(value) {
    if (!value) return "";
    const raw = String(value);
    const normalized = /(?:Z|z|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : raw + "Z";
    const timestamp = Date.parse(normalized);
    if (!Number.isFinite(timestamp)) return raw;
    const date = new Date(timestamp);
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function renderVersionHistory(items) {
    const container = byId("memory-items");
    container.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("p"); empty.className = "empty-state"; empty.textContent = "尚无已确认写入产生的版本记录。"; container.append(empty); return;
    }
    items.forEach((item) => {
      const details = document.createElement("details"); details.className = "memory-version-item";
      const summary = document.createElement("summary");
      // P045：优先展示中文变更类型标签。
      summary.textContent = `版本 ${item.project_version} · ${item.change_type_label || item.change_type || "已确认更新"}`;
      const description = document.createElement("p"); description.textContent = item.change_summary || "未提供变更摘要。";
      const meta = document.createElement("small");
      // P045：受影响对象以中文摘要聚合展示，来源与时间本地化。
      const objectsText = item.changed_object_labels
        ? `对象：${item.changed_object_labels}`
        : (Array.isArray(item.changed_object_ids) && item.changed_object_ids.length ? `对象：${item.changed_object_ids.join("、")}` : "仅项目资料变更");
      meta.textContent = `${objectsText}｜来源：${item.source_agent_label || item.source_agent || "用户"}｜${formatLocalDateTime(item.created_at)}`;
      details.append(summary, description, meta);
      // P045：原始对象 ID 收进审计折叠（保留完整可追溯）。
      const rawIds = Array.isArray(item.changed_object_ids) && item.changed_object_ids.length ? item.changed_object_ids.join("、") : "";
      if (rawIds) {
        const raw = document.createElement("details");
        raw.className = "memory-version-raw";
        const rawSummary = document.createElement("summary");
        rawSummary.textContent = "查看原始对象 ID（审计）";
        const rawBody = document.createElement("small");
        rawBody.textContent = rawIds;
        raw.append(rawSummary, rawBody);
        details.append(raw);
      }
      container.append(details);
    });
  }

  function renderActiveMemoryTab() {
    const tab = state.memoryTab;
    // P022：项目资料不再进入 selectedContext，这里清理历史遗留的 project-* 引用。
    stripProjectScopedRefs();
    const hasProject = Boolean(state.project);
    const subtitle = byId("memory-drawer-subtitle");
    const note = byId("memory-note");
    const apply = byId("memory-apply");
    const pending = byId("pending-review-visible");
    document.querySelectorAll("[data-memory-tab]").forEach((button) => button.classList.toggle("active", button.dataset.memoryTab === tab));
    if (!hasProject) {
      renderSelectableMemoryItems([], "非项目对话不使用 ProjectMemory。");
      subtitle.textContent = "非项目对话仅使用本次输入，不读取或写入项目资料。";
      note.textContent = "如需引用正式项目知识，请在项目内新建对应 Agent 对话。";
      apply.disabled = true;
      apply.textContent = "应用到本条消息";
      pending.classList.add("hidden");
      return;
    }
    if (tab === "history") {
      renderVersionHistory(state.versionHistory);
      subtitle.textContent = "查看每次用户确认写入后的变更记录。";
      note.textContent = "历史版本仅用于审计，不会作为本条消息上下文。";
      apply.disabled = true;
      apply.textContent = "应用到本条消息";
      pending.classList.add("hidden");
      return;
    }
    pending.classList.remove("hidden");
    updateMemoryApplyButton();
    if (tab === "knowledge") {
      renderSelectableMemoryItems(
        state.memoryItems.filter((item) => !String(item.ref || "").startsWith("project-")),
        "当前没有可引用的已确认知识。",
        { onDeprecate: deprecateKnowledgeObject, withSelectAll: true, withBulkDeprecate: true }
      );
      subtitle.textContent = "仅显示经用户或专家确认的正式项目对象。";
      note.textContent = "勾选后仅应用到下一条消息；待确认建议不会自动加入。";
      return;
    }
    renderReadonlyProfileItems(projectProfileMemoryItems(state.project));
    renderMemoryProfileEditRow();
    subtitle.textContent = "本项目资料自动作为所有 Agent 运行的背景上下文；如需精确控制引用范围，请在“已确认知识”中勾选。";
    note.textContent = "项目资料始终生效，无需勾选；正式对象的引用范围请在“已确认知识”中选择。";
  }

  // P020：项目资料 tab 顶部提供"编辑项目资料"入口，复用既有项目资料弹窗与保存链路。
  function renderMemoryProfileEditRow() {
    const container = byId("memory-items");
    const row = document.createElement("div");
    row.className = "memory-profile-edit-row";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "memory-profile-edit-button";
    button.textContent = "编辑项目资料";
    button.addEventListener("click", () => openProjectProfile());
    row.append(button);
    container.insertBefore(row, container.firstChild);
  }

  // P022：项目资料是项目级背景、始终生效——只读展示，不提供勾选（精确引用控制交给"已确认知识"）。
  function renderReadonlyProfileItems(items) {
    const container = byId("memory-items");
    container.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "尚未填写项目资料。";
      container.append(empty);
      renderContextSelection();
      return;
    }
    items.forEach((entry) => {
      const row = document.createElement("div");
      row.className = "memory-item readonly";
      const copy = document.createElement("span");
      const title = document.createElement("strong");
      title.textContent = entry.label;
      const detail = document.createElement("small");
      detail.textContent = entry.detail || "";
      const badge = document.createElement("em");
      badge.className = "memory-always-badge";
      badge.textContent = "始终生效";
      copy.append(title, detail, badge);
      // P024：每个资料窗格提供单独编辑入口，复用既有弹窗与 PATCH 保存链路。
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "item-edit-button";
      edit.textContent = "编辑";
      edit.setAttribute("aria-label", `编辑${entry.label}`);
      edit.addEventListener("click", () => openProjectProfile(PROFILE_FIELD_INPUTS[entry.id] || "project-profile-topic"));
      row.append(copy, edit);
      container.append(row);
    });
    renderContextSelection();
  }

  // P022：清理历史遗留的 project-* 引用——项目资料不再经 context_refs 传递。
  function stripProjectScopedRefs() {
    [...state.selectedContext].forEach((ref) => {
      if (String(ref).startsWith("project-")) state.selectedContext.delete(ref);
    });
  }

  // P022：发送链路的统一引用收集——永不携带 project-* 前缀引用。
  function selectedContextRefs() {
    return [...state.selectedContext].filter((ref) => !String(ref).startsWith("project-"));
  }

  // P017：作废一条已确认知识。二次确认；成功后从可引用集合移除该引用并刷新列表。
  async function deprecateKnowledgeObject(entry) {
    const project = state.project;
    const objectId = String(entry?.ref || "");
    if (!project || !objectId) return;
    if (!window.confirm(`作废后“${objectId}”将从可引用列表移除，历史版本仍保留。确定作废？`)) return;
    try {
      const result = await requestJson(
        `/api/projects/${encodeURIComponent(project.project_id)}/objects/${encodeURIComponent(objectId)}/deprecate`,
        { method: "POST" }
      );
      state.selectedContext.delete(objectId);
      if (result && typeof result.project_version === "number") project.project_version = result.project_version;
      showMessage(result?.already_deprecated ? "该知识已处于作废状态。" : "知识已作废，相关引用已移除，历史版本保留。");
      await refreshWorkspaceData(project.project_id);
    } catch (error) {
      showMessage(menuActionErrorText(error), true);
    }
  }

  function renderMemoryContext(project, review) {
    if (project) renderActiveMemoryTab();
  }

  function renderContextSelection() {
    const count = state.selectedContext.size;
    byId("selected-context-count").textContent = `${count} 项`;
    const container = byId("context-selection");
    container.replaceChildren();
    if (!count) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "尚未选择资料；运行时仍会遵循 Agent 的最低输入要求。";
      container.append(empty);
      return;
    }
    [...state.selectedContext].forEach((value) => {
      const chip = document.createElement("span");
      chip.className = "context-chip";
      chip.textContent = value.replace(/^collection:/, "已确认 ");
      container.append(chip);
    });
  }

  function updateMemoryApplyButton() {
    // P018："应用到本条消息"随选中状态禁用并显示数量；非项目对话与历史版本保持禁用。
    const apply = byId("memory-apply");
    syncBulkDeprecateButton(); // P047：批量作废按钮同步（存在时）
    if (!apply) return;
    if (!state.project || state.memoryTab === "history") {
      apply.disabled = true;
      apply.textContent = "应用到本条消息";
      return;
    }
    const count = state.selectedContext.size;
    apply.disabled = count === 0;
    apply.textContent = count ? `应用 ${count} 项资料` : "应用到本条消息";
  }

  function renderMemoryItems(items) {
    state.memoryItems = items;
    renderActiveMemoryTab();
  }

  async function refreshWorkspaceData(projectId) {
    try {
      const [memory, tasks, versions] = await Promise.all([
        requestJson(`/api/projects/${encodeURIComponent(projectId)}/memory-items`),
        requestJson(`/api/projects/${encodeURIComponent(projectId)}/tasks`),
        requestJson(`/api/projects/${encodeURIComponent(projectId)}/version-history`),
      ]);
      state.versionHistory = versions.items || [];
      renderMemoryItems(memory.items || []);
      state.tasks = (tasks.tasks || []).map((task) => ({ id: task.task_id, agentKey: task.agent_key, title: task.result?.agent_title || task.agent_key.toUpperCase(), status: task.status, prompt: task.task_prompt, context: task.context_refs || [], summary: task.result_summary || "暂无摘要。" }));
      const selectedTask = chatState?.taskId ? state.tasks.find((task) => task.id === chatState.taskId) : null;
      if (selectedTask) { chatState.agentKey = selectedTask.agentKey; byId("chat-title").textContent = localStorage.getItem("zhiyan-chat-task-title:" + selectedTask.id) || selectedTask.title; }
      renderTaskList();
      renderTaskTimeline();
      if (typeof renderExistingTaskMessages === "function") renderExistingTaskMessages();
    } catch (_error) {
      // Dev mode may not have a current user; local fallback remains visible.
    }
  }

  async function createWorkspaceTask(agentKey, prompt, sourceTaskId = null) {
    if (!state.project) return null;
    try {
      const body = { agent_key: agentKey, task_prompt: prompt || "固定模板任务", context_refs: selectedContextRefs() };
      if (sourceTaskId) body.source_task_id = sourceTaskId;
      const response = await requestJson(`/api/projects/${encodeURIComponent(state.project.project_id)}/tasks`, { method: "POST", body: JSON.stringify(body) });
      return response.task || null;
    } catch (_error) {
      return null;
    }
  }

  async function saveWorkspaceTaskResult(task, result) {
    if (!task || !state.project) return;
    try {
      await requestJson(`/api/projects/${encodeURIComponent(state.project.project_id)}/tasks/${encodeURIComponent(task.task_id)}/result`, { method: "PATCH", body: JSON.stringify({ result }) });
    } catch (_error) {
      // The Agent result remains visible even if task persistence is temporarily unavailable.
    }
  }

  function recordTask(agentKey, result, prompt) {
    const labels = { ag01: "AG01 · 研究洞察", ag02: "AG02 · 实验设计", ag03: "AG03 · 结果验证", ag04: "AG04 · 学术产出" };
    const task = { id: `${agentKey}-${Date.now()}`, agentKey, title: result.agent_title || labels[agentKey], status: result.response_status || result.call_state || "not_called", prompt: prompt || "固定模板任务", context: [...state.selectedContext], summary: result.summary_text || "暂无摘要。" };
    state.tasks.unshift(task);
    renderTaskList();
    renderTaskTimeline();
  }

  function renderTaskTimeline() {
    const timeline = byId("task-timeline");
    timeline.replaceChildren();
    if (!state.tasks.length) { const empty = document.createElement("div"); empty.className = "timeline-empty"; empty.textContent = "运行 Agent 后，结果会按任务卡显示在这里。"; timeline.append(empty); return; }
    state.tasks.forEach((task) => {
      const card = document.createElement("article"); card.className = "task-card"; card.dataset.taskId = task.id;
      const title = document.createElement("h3"); title.textContent = task.title;
      const meta = document.createElement("p"); meta.className = "task-card-meta"; meta.textContent = `状态：${task.status}｜上下文：${task.context.length} 项`;
      const text = document.createElement("p"); text.className = "summary-text"; text.textContent = task.summary;
      const actions = document.createElement("div"); actions.className = "task-card-actions";
      ["ag01", "ag02", "ag03", "ag04"].forEach((target) => { if (target === task.agentKey) return; const button = document.createElement("button"); button.type = "button"; button.className = "secondary-button task-transfer"; button.textContent = `交给 ${target.toUpperCase()}`; button.addEventListener("click", () => transferTask(task, target)); actions.append(button); });
      card.append(title, meta, text, actions); timeline.append(card);
    });
  }

  function renderTaskList() {
    const list = byId("task-list"); list.replaceChildren();
    if (!state.tasks.length) { const empty = document.createElement("p"); empty.className = "empty-state"; empty.textContent = "还没有任务。选择一个 Agent 开始。"; list.append(empty); return; }
    state.tasks.slice(0, 12).forEach((task) => { const item = document.createElement("button"); item.type = "button"; item.className = "task-list-item"; item.textContent = `${task.title} · ${task.status}`; item.addEventListener("click", () => byId("task-timeline").querySelector(`[data-task-id="${task.id}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" })); list.append(item); });
  }

  function transferTask(task, target) {
    byId("agent-selector").value = target;
    state.pendingSourceTaskId = task.id.startsWith("TSK-") ? task.id : null;
    byId("task-prompt").value = `基于“${task.title}”的结果继续完成下一项工作。\n\n原任务摘要：${task.summary}`;
    state.selectedContext = new Set(task.context);
    document.querySelectorAll("#memory-items input[type=checkbox]").forEach((input) => { input.checked = state.selectedContext.has(input.value); });
    renderContextSelection();
    byId("task-composer").scrollIntoView({ behavior: "smooth", block: "center" });
    byId("task-prompt").focus();
    showMessage(`已准备将结果交给 ${target.toUpperCase()}；请检查上下文后提交。`);
  }

  function updateResearchInsightAvailability() {
    const ready = Boolean(
      state.project && state.project.research_topic && state.project.research_topic.trim()
        && state.project.research_background && state.project.research_background.trim()
    );
    byId("run-ag01").disabled = !ready || Boolean(state.activeRequest);
    if (state.activeRequest) {
      byId("ag01-call-state").textContent = "当前有调用正在处理；其余 Agent 操作已暂时锁定。";
      return;
    }
    byId("ag01-call-state").textContent = ready
      ? "研究资料已满足本轮调用前置条件。"
      : "请先填写研究主题和研究背景。";
  }

  function updateDemoAgentAvailability() {
    Object.values(demoAgents).forEach((agent) => {
      const ready = Boolean(state.project) && !state.activeRequest;
      byId(agent.buttonId).disabled = !ready;
      if (state.activeRequest) {
        byId(agent.stateId).textContent = "当前有调用正在处理；其余 Agent 操作已暂时锁定。";
        return;
      }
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
      renderVisiblePendingUpdates(pendingUpdates);
      return;
    }
    pendingUpdates.forEach((update) => {
      const item = document.createElement("li");
      item.className = "pending-update-item";
      const details = document.createElement("p");
      details.textContent = `${update.display_label || update.target_collection}｜${update.target_object_id}｜${update.display_summary || update.reason}｜来源：${update.source_agent}`;
      item.append(details);
      const actions = byId("pending-update-actions-template").content.cloneNode(true);
      const confirmButton = actions.querySelector(".pending-confirm");
      const rejectButton = actions.querySelector(".pending-reject");
      confirmButton.addEventListener("click", () => handlePendingDecision(update, "confirm", item));
      rejectButton.addEventListener("click", () => handlePendingDecision(update, "reject", item));
      item.append(actions);
      list.append(item);
    });
    renderVisiblePendingUpdates(pendingUpdates);
  }

  function renderVisiblePendingUpdates(pendingUpdates) {
    const list = byId("pending-review-list");
    if (!list) return;
    // P046："全部纳入"需要当前可见建议列表。
    state.visiblePendingUpdates = Array.isArray(pendingUpdates) ? pendingUpdates : [];
    const availableIds = new Set(pendingUpdates.map((update) => update.update_id));
    state.selectedPendingUpdates = new Set(
      [...state.selectedPendingUpdates].filter((updateId) => availableIds.has(updateId))
    );
    list.replaceChildren();
    if (!pendingUpdates.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "当前没有待确认建议。";
      list.append(empty);
      updatePendingSelectionControls();
      return;
    }
    pendingUpdates.forEach((update) => {
      const row = document.createElement("div");
      row.className = "pending-review-row";
      const header = document.createElement("div");
      header.className = "pending-review-header";
      const identity = document.createElement("div");
      identity.className = "pending-review-identity";
      const kind = document.createElement("span");
      kind.className = "pending-review-kind";
      kind.textContent = update.display_label || "待确认建议";
      const objectId = document.createElement("code");
      objectId.textContent = update.target_object_id;
      identity.append(kind, objectId);
      const selection = document.createElement("label");
      selection.className = "pending-review-select";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = state.selectedPendingUpdates.has(update.update_id);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) state.selectedPendingUpdates.add(update.update_id);
        else state.selectedPendingUpdates.delete(update.update_id);
        updatePendingSelectionControls();
      });
      const selectionText = document.createElement("span");
      selectionText.textContent = "纳入本次确认";
      selection.append(checkbox, selectionText);
      const detail = document.createElement("p");
      detail.textContent = update.display_summary || update.reason;
      const actions = document.createElement("div");
      actions.className = "pending-review-actions";
      const source = document.createElement("span");
      source.className = "pending-review-source";
      const sourceKey = String(update.source_agent || "").match(/^AG0[1-4]/)?.[0].toLowerCase();
      source.textContent = `来源：${agentLabels[sourceKey] || "专业 Agent"}`;
      const reject = document.createElement("button");
      reject.type = "button";
      reject.className = "secondary-button";
      reject.textContent = "拒绝";
      reject.addEventListener("click", () => handlePendingDecision(update, "reject", row));
      actions.append(source, reject);
      header.append(identity, selection);
      row.append(header, detail, actions);
      list.append(row);
    });
    updatePendingSelectionControls();
  }

  function updatePendingSelectionControls() {
    const count = byId("pending-selection-count");
    const button = byId("confirm-selected-pending");
    const selected = state.selectedPendingUpdates.size;
    count.textContent = selected ? `已选择 ${selected} 条` : "未选择";
    button.disabled = !selected;
    button.textContent = selected ? `确认选中 ${selected} 条建议` : "确认选中建议";
    // P046："全部纳入"一键勾选当前全部待处理建议（复用 confirm-batch，不新增后端接口）。
    const items = Array.isArray(state.visiblePendingUpdates) ? state.visiblePendingUpdates : [];
    let selectAll = byId("pending-select-all");
    if (!selectAll && button.parentNode) {
      selectAll = document.createElement("button");
      selectAll.type = "button";
      selectAll.id = "pending-select-all";
      selectAll.className = "secondary-button";
      selectAll.addEventListener("click", () => {
        const visible = Array.isArray(state.visiblePendingUpdates) ? state.visiblePendingUpdates : [];
        if (!visible.length) return;
        const allSelected = state.selectedPendingUpdates.size === visible.length;
        state.selectedPendingUpdates.clear();
        if (!allSelected) visible.forEach((update) => state.selectedPendingUpdates.add(update.update_id));
        document.querySelectorAll("#pending-review-list input[type=checkbox]").forEach((checkbox) => {
          checkbox.checked = !allSelected;
        });
        updatePendingSelectionControls();
      });
      button.parentNode.insertBefore(selectAll, button);
    }
    if (selectAll) {
      const allSelected = items.length > 0 && state.selectedPendingUpdates.size === items.length;
      selectAll.textContent = allSelected ? "取消全选" : `全部纳入（${items.length}）`;
      selectAll.disabled = items.length === 0;
    }
  }

  async function confirmSelectedPendingUpdates() {
    if (!state.project || !state.selectedPendingUpdates.size) return;
    const updateIds = [...state.selectedPendingUpdates];
    if (!window.confirm(`确认将选中的 ${updateIds.length} 条建议写入正式项目知识？此操作会使项目版本递增一次。`)) return;
    const button = byId("confirm-selected-pending");
    button.disabled = true;
    try {
      const result = await requestJson(
        `/api/projects/${encodeURIComponent(state.project.project_id)}/pending-updates/confirm-batch`,
        { method: "POST", body: JSON.stringify({ update_ids: updateIds }) }
      );
      state.selectedPendingUpdates.clear();
      await refreshProject(state.project.project_id);
      await refreshPendingUpdates(state.project.project_id);
      showMessage(`已确认写入 ${result.confirmed_count} 条建议，项目版本更新为 ${result.project_version}。`);
    } catch (error) {
      showMessage(
        error.message === "E201_PROJECT_VERSION_CONFLICT"
          ? "该批建议基于旧版本生成，通常仍可确认；若仍失败请刷新后重试，或重新运行该 Agent 生成新建议。"
          : "批量确认未完成，请检查所选建议。",
        true
      );
      updatePendingSelectionControls();
    }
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
    renderExecutionSummary(byId("insight-execution-summary"), result);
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
    renderDemoArtifacts(byId("insight-artifacts"), result.artifacts || []);
    renderDemoEvidence(byId("insight-evidence"), result.evidence || []);
  }

  function renderExecutionSummary(container, result) {
    const callState = result.call_state || "not_called";
    const responseStatus = result.response_status || result.preparation_status || "—";
    const checks = result.correlation_checks;
    const checkText = checks && typeof checks === "object"
      ? (Object.keys(checks).length ? Object.entries(checks).map(([key, value]) => `${key}：${value}`).join("；") : "未执行")
      : "未提供";
    const values = {
      "call-state": callState,
      "response-status": responseStatus,
      "http-status": Number.isInteger(result.http_status) ? String(result.http_status) : "—",
      correlation: checkText,
      elapsed: Number.isFinite(result.elapsed_ms) ? `${result.elapsed_ms} ms` : "—",
      trace: result.trace_persisted === true ? "已记录（仅服务端）" : "未生成",
    };
    Object.entries(values).forEach(([key, value]) => {
      const node = container.querySelector(`[data-execution="${key}"]`);
      if (node) node.textContent = value;
    });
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

  const presentationLabels = {
    question: "研究问题", scope: "适用范围", motivation: "提出理由", title: "标题",
    evidence_summary: "证据摘要", authors: "作者", year: "年份", venue_or_publisher: "来源",
    doi: "DOI", url: "公开链接", verification_status: "核验状态", access_status: "访问状态",
    method_name: "方法", method_family: "方法类别", core_method: "核心做法",
    research_task: "研究任务", data_or_setting: "数据与设置", evaluation_setting: "评价设置",
    reported_strengths: "报告优势", reported_limitations: "报告局限", finding: "比较发现",
    confidence_status: "证据状态", status_text: "研究现状", scope_note: "证据边界",
    limitation_text: "局限", limitation_type: "局限类型", gap_title: "研究空白", gap_statement: "空白说明",
    gap_type: "空白类别", novelty_status: "创新性状态", verification_required: "需要后续核验",
    proposed_idea: "候选创新", existing_gap: "对应空白", expected_contribution: "预期贡献",
    feasibility: "可行性", risks: "风险", novelty_warning: "创新性提醒",
    verification_requirements: "后续核验要求", review_outcome: "审查结论",
    review_rationale: "审查依据", risk_assessment: "风险评估", evidence_boundary: "证据边界",
    human_review_required: "需要人工复核", cannot_conclude: "当前不能确认",
    hypothesis_id: "假设编号", statement: "研究假设", independent_variables: "自变量",
    dependent_variables: "因变量", control_variables: "控制变量", expected_direction: "预期方向",
    falsification_condition: "证伪条件", experiment_plan_id: "实验方案编号", experiments: "实验分组",
    experiment_id: "实验编号", experiment_name: "实验名称", experiment_type: "实验类型",
    retained_components: "保留组件", removed_components: "移除组件", changed_factor: "变化因素",
    controlled_factors: "控制因素", hypothesis_ids: "关联假设", comparison_targets: "比较对象",
    expected_interpretation: "预期解读", evaluation_metric_id: "评价指标编号", metric_name: "评价指标",
    metric_definition: "指标定义", statistical_plan: "统计计划", statistical_method: "统计方法",
    dataset: "数据集", dataset_name: "数据集", sample_size: "样本量", implementation_notes: "实施说明",
  };
  const presentationHiddenKeys = new Set([
    "schema_version", "created_at", "created_by", "version", "object_status", "confirmation_status",
    "content_nature", "source_id", "source_evidence_id", "source_evidence_ids", "evidence_ids",
    "claim_ids", "research_question_ids", "source_gap_ids", "affected_question_ids", "supports_claim_ids",
    "research_question_id", "innovation_id", "evidence_id", "claim_id", "gap_id", "review_id",
    "method_key", "status_key", "limitation_key", "file_id", "page", "relation", "relevance_score",
  ]);
  const presentationPriorityKeys = [
    "title", "question", "method_name", "status_text", "gap_title", "proposed_idea", "finding",
    "limitation_text", "evidence_summary", "review_outcome", "core_method", "content",
  ];

  // P039：同构对象列表检测——全部为对象且共享至少 2 个可展示键。
  function isHomogeneousObjectList(items) {
    if (!Array.isArray(items) || items.length < 2) return false;
    const objects = items.filter((item) => item && typeof item === "object" && !Array.isArray(item));
    if (objects.length !== items.length) return false;
    const first = Object.keys(objects[0]).filter((key) => !presentationHiddenKeys.has(key));
    if (first.length < 2) return false;
    return objects.every((item) => first.some((key) => key in item));
  }

  // P039：同构对象列表渲染为"标题 + 数量徽标 + 表格"；列取多数对象共有、可展示的
  // 键（优先 presentationPriorityKeys，最多 6 列）；key-value 类关键列加粗突出。
  function renderObjectTableGroup(container, title, items) {
    const group = document.createElement("div");
    group.className = "artifact-table-group";
    const heading = document.createElement("h4");
    heading.className = "artifact-group-heading";
    const headingText = document.createElement("span");
    headingText.textContent = title || "明细";
    const badge = document.createElement("span");
    badge.className = "count-badge";
    badge.textContent = `${items.length} 条`;
    heading.append(headingText, badge);
    group.append(heading);
    const objects = items.filter((item) => item && typeof item === "object" && !Array.isArray(item));
    const keyCount = new Map();
    objects.forEach((item) => Object.keys(item).forEach((key) => {
      if (!presentationHiddenKeys.has(key) && hasPresentableValue(item[key])) keyCount.set(key, (keyCount.get(key) || 0) + 1);
    }));
    let columns = [...keyCount.keys()].filter((key) => keyCount.get(key) >= Math.max(2, Math.ceil(objects.length * 0.5)));
    columns.sort((a, b) => {
      const pa = presentationPriorityKeys.includes(a) ? presentationPriorityKeys.indexOf(a) : 99;
      const pb = presentationPriorityKeys.includes(b) ? presentationPriorityKeys.indexOf(b) : 99;
      return pa - pb;
    });
    columns = columns.slice(0, 6);
    if (columns.length >= 2) {
      const table = document.createElement("table");
      table.className = "artifact-table";
      const thead = document.createElement("thead");
      const headRow = document.createElement("tr");
      columns.forEach((key) => { const th = document.createElement("th"); th.textContent = presentationLabels[key] || humanizeKey(key); headRow.append(th); });
      thead.append(headRow);
      table.append(thead);
      const tbody = document.createElement("tbody");
      objects.forEach((item) => {
        const tr = document.createElement("tr");
        columns.forEach((key) => {
          const td = document.createElement("td");
          const cell = item[key];
          td.textContent = hasPresentableValue(cell) ? formatReadableValue(cell) : "—";
          if (key === "value" || key === "statement") td.classList.add("artifact-key-cell");
          tr.append(td);
        });
        tbody.append(tr);
      });
      table.append(tbody);
      group.append(table);
    } else {
      objects.forEach((item) => {
        const details = document.createElement("details");
        details.className = "artifact-group";
        const summary = document.createElement("summary");
        summary.textContent = presentationPriorityKeys.map((key) => item[key]).find((v) => hasPresentableValue(v)) || "明细对象";
        const nested = document.createElement("div");
        appendReadableRecord(nested, item, 1);
        details.append(summary, nested);
        group.append(details);
      });
    }
    // 其余字段分组折叠：每个对象未入列的键放进逐行折叠，供需要时展开。
    const omitted = objects.filter((item) => Object.keys(item).some((key) => !columns.includes(key) && hasPresentableValue(item[key]) && !presentationHiddenKeys.has(key)));
    if (omitted.length && columns.length >= 2) {
      const rest = document.createElement("details");
      rest.className = "artifact-group";
      const restSummary = document.createElement("summary");
      restSummary.textContent = `其余字段（${omitted.length} 个对象）`;
      const restBox = document.createElement("div");
      omitted.forEach((item) => {
        const row = document.createElement("div");
        row.className = "readable-artifact-row";
        const filtered = Object.fromEntries(Object.entries(item).filter(([key]) => !columns.includes(key)));
        appendReadableRecord(row, filtered, 1);
        restBox.append(row);
      });
      rest.append(restSummary, restBox);
      group.append(rest);
    }
    container.append(group);
  }

  // P039：结构化数据分组渲染——对象数组走表格组，长文本走 Markdown+公式渲染，
  // 子对象走折叠组，标量走键值行。
  function renderStructuredGroups(container, value, depth) {
    if (depth > 1) { appendReadableValue(container, value, depth); return; }
    if (Array.isArray(value)) {
      if (isHomogeneousObjectList(value)) { renderObjectTableGroup(container, "", value); return; }
      appendReadableValue(container, value, depth);
      return;
    }
    if (value && typeof value === "object") {
      Object.entries(value).forEach(([key, item]) => {
        const label = presentationLabels[key] || humanizeKey(key);
        if (Array.isArray(item) && isHomogeneousObjectList(item)) {
          renderObjectTableGroup(container, label, item);
        } else if (typeof item === "string" && item.trim().length > 40) {
          const section = document.createElement("div");
          section.className = "artifact-text-group";
          const h4 = document.createElement("h4");
          h4.className = "artifact-group-heading";
          h4.append(Object.assign(document.createElement("span"), { textContent: label }));
          const body = document.createElement("div");
          body.className = "typed-content artifact-md";
          body.innerHTML = renderRichMarkdown(item);
          section.append(h4, body);
          container.append(section);
        } else if (item && typeof item === "object") {
          const group = document.createElement("details");
          group.className = "artifact-group";
          const summary = document.createElement("summary");
          summary.textContent = label;
          const nested = document.createElement("div");
          appendReadableValue(nested, item, depth + 1);
          group.append(summary, nested);
          container.append(group);
        } else if (hasPresentableValue(item)) {
          const row = document.createElement("div");
          row.className = "readable-artifact-field";
          const strong = document.createElement("strong");
          strong.textContent = label;
          const span = document.createElement("span");
          span.textContent = formatReadableValue(item);
          row.append(strong, span);
          container.append(row);
        }
      });
      return;
    }
    appendReadableValue(container, value, depth);
  }

  // P039：每张产物卡片保留"查看原始 JSON"折叠入口（等宽字体 + 复制按钮）。
  function renderArtifactRawJson(container, artifact) {
    const details = document.createElement("details");
    details.className = "artifact-raw-json";
    const summary = document.createElement("summary");
    summary.textContent = "查看原始 JSON";
    const pre = document.createElement("pre");
    pre.className = "artifact-raw-json-code";
    pre.textContent = JSON.stringify(artifact, null, 2);
    const copy = buildCopyButton(() => pre.textContent);
    copy.classList.add("artifact-json-copy");
    details.append(summary, pre, copy);
    container.append(details);
  }

  // P039：主要产出按 artifact_type 分组，组标题带类型与数量徽标。
  function renderArtifactsByType(container, artifacts) {
    const groups = new Map();
    (artifacts || []).forEach((artifact) => {
      if (!artifact || typeof artifact !== "object") return;
      const type = artifact.artifact_type || "other";
      if (!groups.has(type)) groups.set(type, []);
      groups.get(type).push(artifact);
    });
    groups.forEach((items, type) => {
      const section = document.createElement("div");
      section.className = "artifact-type-group";
      const heading = document.createElement("h4");
      heading.className = "artifact-group-heading";
      const name = document.createElement("span");
      name.textContent = humanizeKey(type);
      const badge = document.createElement("span");
      badge.className = "count-badge";
      badge.textContent = `${items.length} 份`;
      heading.append(name, badge);
      section.append(heading);
      items.forEach((artifact) => {
        const details = document.createElement("details");
        const title = document.createElement("summary");
        title.textContent = artifact.title || humanizeKey(type);
        const summary = document.createElement("p");
        summary.textContent = artifact.summary || "暂无摘要。";
        details.append(title, summary, readableArtifactContent(artifact));
        section.append(details);
        renderTraceabilityRow(section, artifact); // P056：溯源徽标行移到折叠外（OBJ-* 可点击，折叠时也可见）
      });
      container.append(section);
    });
  }

  function readableArtifactContent(artifact) {
    const container = document.createElement("div");
    container.className = "readable-artifact-content";
    let value = artifact.content;
    if (typeof value === "string") {
      try { value = JSON.parse(value); } catch (_error) { /* Plain text is already suitable for display. */ }
    }
    if (value === null || value === undefined) value = artifact.structured_data || {};
    renderStructuredGroups(container, value, 0);
    renderArtifactRawJson(container, artifact); // P039：原始 JSON 折叠入口
    if (!container.childNodes.length) {
      const empty = document.createElement("p");
      empty.textContent = "该产物未提供可展示正文。";
      container.append(empty);
    }
    return container;
  }

  function appendReadableValue(container, value, depth) {
    if (depth > 3) return;
    if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
      const text = document.createElement("p");
      const formatted = formatReadableValue(value);
      if (typeof value === "string" && /\$[^$\n]+?\$/.test(value)) {
        // P038：产物卡片文本字段同样渲染公式（KaTeX 本地托管）。
        text.innerHTML = renderRichMarkdown(formatted);
      } else {
        text.textContent = formatted;
      }
      container.append(text);
      return;
    }
    if (Array.isArray(value)) {
      const list = document.createElement("div");
      list.className = "readable-artifact-list";
      value.slice(0, 12).forEach((item) => {
        const row = document.createElement("article");
        row.className = "readable-artifact-row";
        appendReadableRecord(row, item, depth + 1);
        list.append(row);
      });
      if (value.length > 12) {
        const more = document.createElement("p");
        more.className = "subtle";
        more.textContent = `其余 ${value.length - 12} 项未在当前视图展开。`;
        list.append(more);
      }
      container.append(list);
      return;
    }
    if (value && typeof value === "object") appendReadableRecord(container, value, depth + 1);
  }

  function appendReadableRecord(container, record, depth) {
    if (record === null || record === undefined) return;
    if (typeof record !== "object" || Array.isArray(record)) {
      appendReadableValue(container, record, depth + 1);
      return;
    }
    const entries = Object.entries(record).filter(([key, value]) => !presentationHiddenKeys.has(key) && hasPresentableValue(value));
    const ordered = [
      ...presentationPriorityKeys.filter((key) => entries.some(([entryKey]) => entryKey === key)),
      ...entries.map(([key]) => key).filter((key) => !presentationPriorityKeys.includes(key)),
    ];
    ordered.slice(0, 10).forEach((key) => {
      const value = record[key];
      if (!hasPresentableValue(value) || presentationHiddenKeys.has(key)) return;
      const row = document.createElement("div");
      row.className = "readable-artifact-field";
      const label = document.createElement("strong");
      label.textContent = presentationLabels[key] || humanizeKey(key);
      if (key.includes("_to_")) {
        const text = document.createElement("span");
        text.textContent = `已建立 ${Array.isArray(value) ? value.length : Object.keys(value || {}).length} 条可追溯关联。`;
        row.append(label, text);
      } else if (Array.isArray(value) || (value && typeof value === "object")) {
        row.classList.add("readable-artifact-section");
        const nested = document.createElement("div");
        appendReadableValue(nested, value, depth + 1);
        row.append(label, nested);
      } else {
        const text = document.createElement("span");
        text.textContent = formatReadableValue(value);
        row.append(label, text);
      }
      container.append(row);
    });
  }

  function hasPresentableValue(value) {
    if (value === null || value === undefined) return false;
    if (typeof value === "string") return Boolean(value.trim());
    if (Array.isArray(value)) return value.some((entry) => hasPresentableValue(entry));
    if (typeof value === "object") {
      return Object.entries(value)
        .filter(([key]) => !presentationHiddenKeys.has(key))
        .some(([, entry]) => hasPresentableValue(entry));
    }
    return true;
  }

  function formatReadableValue(value) {
    if (Array.isArray(value)) return value.filter((item) => hasPresentableValue(item)).slice(0, 6).map((item) => formatReadableValue(item)).join("；");
    if (value && typeof value === "object") {
      return Object.entries(value).filter(([key, item]) => !presentationHiddenKeys.has(key) && hasPresentableValue(item)).slice(0, 4).map(([key, item]) => `${presentationLabels[key] || humanizeKey(key)}：${formatReadableValue(item)}`).join("；");
    }
    return String(value);
  }

  function humanizeKey(key) {
    return String(key).replace(/_/g, " ").replace(/\b\w/g, (char) => char.toUpperCase());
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
        evidence.file_id ? `文件：${evidence.file_id}` : "",
        Number.isInteger(evidence.page) ? `页码：${evidence.page}` : "",
        evidence.section ? `位置：${evidence.section}` : "",
        evidence.source_id ? `来源：${evidence.source_id}` : "",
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
    renderExecutionSummary(card.querySelector(".demo-execution-summary"), result);
    card.querySelector(".demo-artifact-count").textContent = String(result.artifact_count || 0);
    card.querySelector(".demo-evidence-count").textContent = String(result.evidence_count || 0);
    card.querySelector(".demo-memory-update-count").textContent = String(result.memory_update_count || 0);
    card.querySelector(".demo-pending-count").textContent = String(result.new_pending_count || 0);
    renderDemoArtifacts(card.querySelector(".demo-artifacts"), result.artifacts || []);
    renderDemoEvidence(card.querySelector(".demo-evidence"), result.evidence || []);
    const audit = card.querySelector(".demo-citation-audit");
    const citationArtifact = (result.artifacts || []).find((artifact) => artifact.artifact_type === "citation_audit");
    audit.classList.remove("verified");
    if (agentKey !== "ag04") {
      audit.textContent = "本 Agent 不负责引用审计。";
    } else if (!citationArtifact) {
      audit.textContent = "未返回引用核验产物；不得视为已核验。";
    } else {
      const structured = citationArtifact.structured_data || {};
      const status = structured.verification_status || structured.status || structured.citation_status;
      const verified = ["verified", "verified_metadata", "passed"].includes(status);
      audit.textContent = verified
        ? "仅元数据状态已明确标记为已核验；仍需人工逐项复核引用与原文支持关系。"
        : "引用审计已返回，但状态未达到明确已核验；请人工逐项核对。";
      if (verified) audit.classList.add("verified");
    }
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
    await refreshWorkspaceData(projectId);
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

  function resetProjectProfileForm() {
    const form = byId("project-profile-visible-form");
    form.reset();
    ["project-profile-topic", "project-profile-background", "project-profile-objective", "project-profile-constraints"].forEach((id) => { byId(id).value = ""; });
  }
  function closeProjectProfile() { resetProjectProfileForm(); byId("project-profile-modal").classList.add("hidden"); }
  function closeNewProjectModal() {
    byId("new-project-form").reset();
    byId("new-project-modal").classList.add("hidden");
  }
  function openNewProjectModal() {
    closeNewProjectModal();
    byId("new-project-modal").classList.remove("hidden");
    byId("new-project-name").focus();
  }
  // P024：资料条目 id → 弹窗输入框 id 的映射，供单字段编辑聚焦。
  const PROFILE_FIELD_INPUTS = {
    "project-profile": "project-profile-topic",
    "project-background": "project-profile-background",
    "project-objective": "project-profile-objective",
    "project-constraints": "project-profile-constraints",
  };
  // P024：预填当前项目值——单字段编辑时其余字段保持原值，保存只产生目标字段的变化。
  function fillProjectProfileForm(project) {
    if (!project) return;
    byId("project-profile-topic").value = project.research_topic || "";
    byId("project-profile-background").value = project.research_background || "";
    byId("project-profile-objective").value = project.research_objective || "";
    byId("project-profile-constraints").value = (project.research_constraints || []).join("\n");
  }
  function openProjectProfile(focusInputId = "project-profile-topic") {
    if (!state.project) { showMessage("请先选择或新建项目。", true); return; }
    fillProjectProfileForm(state.project);
    byId("project-profile-modal").classList.remove("hidden");
    byId(focusInputId).focus();
  }
  byId("project-info-trigger").addEventListener("click", openProjectProfile);
  byId("project-profile-close").addEventListener("click", closeProjectProfile);
  byId("project-profile-cancel").addEventListener("click", closeProjectProfile);
  byId("project-profile-modal").addEventListener("click", (event) => { if (event.target.id === "project-profile-modal") closeProjectProfile(); });
  byId("project-profile-visible-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.project) return;
    const topic = byId("project-profile-topic").value.trim();
    const background = byId("project-profile-background").value.trim();
    if (!topic || !background) { showMessage("请至少填写研究主题和研究背景。", true); return; }
    const payload = {
      base_project_version: state.project.project_version,
      research_topic: topic,
      research_background: background,
      research_objective: byId("project-profile-objective").value.trim() || null,
      research_constraints: byId("project-profile-constraints").value.split("\n").map((value) => value.trim()).filter(Boolean),
    };
    const saveButton = byId("project-profile-save"); const originalSaveLabel = saveButton.textContent; saveButton.disabled = true; saveButton.textContent = "保存中…";
    try {
      const saved = await requestJson(`/api/projects/${encodeURIComponent(state.project.project_id)}/profile`, { method: "PATCH", body: JSON.stringify(payload) });
      renderProject(saved.project_context);
      await refreshProject(saved.project_context.project_id);
      await refreshPendingUpdates(saved.project_context.project_id);
      closeProjectProfile();
      showMessage(saved.applied ? `已保存项目资料，版本更新为 ${saved.project_version}。` : "内容未变化，版本未递增。");
    } catch (error) {
      showMessage(error.message === "E201_PROJECT_VERSION_CONFLICT" ? "项目已被更新，请刷新后再保存。" : "项目资料保存失败，请稍后重试。", true);
    } finally { saveButton.disabled = false; saveButton.textContent = originalSaveLabel; }
  });
  byId("new-project-close").addEventListener("click", closeNewProjectModal);
  byId("new-project-cancel").addEventListener("click", closeNewProjectModal);
  byId("new-project-modal").addEventListener("click", (event) => { if (event.target.id === "new-project-modal") closeNewProjectModal(); });
  byId("new-project-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = byId("new-project-name").value.trim();
    if (!name) { showMessage("请填写项目名称。", true); return; }
    const createButton = byId("new-project-create");
    createButton.disabled = true;
    createButton.textContent = "创建中…";
    try {
      const created = await requestJson("/api/projects/", { method: "POST", body: JSON.stringify({ project_name: name }) });
      closeNewProjectModal();
      window.location.assign(`/project/${encodeURIComponent(created.project_context.project_id)}`);
    } catch (_error) {
      showMessage("项目创建失败，请稍后重试。", true);
    } finally {
      createButton.disabled = false;
      createButton.textContent = "创建项目";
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

  byId("cancel-active-request").addEventListener("click", cancelActiveRequest);

  byId("run-ag01").addEventListener("click", async () => {
    if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
    const userQuery = byId("research-insight-query").value.trim();
    if (!userQuery) { showMessage("请先填写研究洞察问题。", true); return; }
    const workspaceTask = chatState.taskId ? { task_id: chatState.taskId } : await createWorkspaceTask("ag01", userQuery, state.pendingSourceTaskId);
    state.pendingSourceTaskId = null;
    byId("ag01-call-state").textContent = "正在调用 AG01…";
    const result = await runAgentRequest(
      "AG01",
      `/api/projects/${encodeURIComponent(state.project.project_id)}/research-insight`,
      {
        method: "POST",
        body: JSON.stringify({
          session_id: byId("session-id").value.trim(),
          user_query: userQuery,
          requested_language: "zh-CN",
          context_refs: selectedContextRefs(),
        }),
      }
    );
    if (!result) return;
    await saveWorkspaceTaskResult(workspaceTask, result);
    renderInsightResult(result);
    const reply = result.summary_text || "研究洞察任务已处理。";
    appendChatAssistant(reply, "AG01 · 研究洞察", result);
    await persistChatMessage("assistant", reply, result).catch(() => null);
    recordTask("ag01", result, userQuery);
    await refreshProject(state.project.project_id);
    await refreshPendingUpdates(state.project.project_id);
    showMessage(result.response_status === "partial_success" ? "研究洞察部分完成。" : "研究洞察请求已处理。", result.call_state === "failed");
  });

  Object.entries(demoAgents).forEach(([agentKey, agent]) => {
    byId(agent.buttonId).addEventListener("click", async () => {
      if (!state.project) { showMessage("请先新建或恢复项目。", true); return; }
      byId(agent.stateId).textContent = `正在调用 ${agent.title}…`;
      const workspaceTask = chatState.taskId ? { task_id: chatState.taskId } : await createWorkspaceTask(agentKey, byId("task-prompt").value.trim() || "固定模板任务", state.pendingSourceTaskId);
      state.pendingSourceTaskId = null;
      const result = await runAgentRequest(
        agent.title,
        `/api/projects/${encodeURIComponent(state.project.project_id)}/demo-agents/${agentKey}`,
        {
          method: "POST",
          body: JSON.stringify({ session_id: byId("session-id").value.trim(), requested_language: "zh-CN", context_refs: selectedContextRefs() }),
        }
      );
      if (!result) return;
      await saveWorkspaceTaskResult(workspaceTask, result);
      renderDemoResult(agentKey, result);
      const reply = result.summary_text || (agent.title + "任务已处理。");
      appendChatAssistant(reply, agent.title, result);
      await persistChatMessage("assistant", reply, result).catch(() => null);
      recordTask(agentKey, result, "固定模板任务");
      await refreshProject(state.project.project_id);
      await refreshPendingUpdates(state.project.project_id);
      showMessage(result.response_status === "partial_success" ? `${agent.title}部分完成。` : `${agent.title}请求已处理。`, result.call_state === "failed");
    });
  });

  async function runProjectLinkedSpecialist(agentKey, prompt) {
    const agent = demoAgents[agentKey];
    if (!agent || !state.project) return;
    byId(agent.stateId).textContent = `正在调用 ${agent.title}…`;
    const result = await runAgentRequest(
      agent.title,
      `/api/projects/${encodeURIComponent(state.project.project_id)}/agent-runs/${agentKey}`,
      {
        method: "POST",
        body: JSON.stringify({
          session_id: byId("session-id").value.trim(),
          user_query: prompt,
          requested_language: "zh-CN",
          context_refs: selectedContextRefs(),
        }),
      }
    );
    if (!result) return;
    const workspaceTask = chatState.taskId ? { task_id: chatState.taskId } : null;
    await saveWorkspaceTaskResult(workspaceTask, result);
    renderDemoResult(agentKey, result);
    const reply = result.summary_text || `${agent.title}任务已处理。`;
    appendChatAssistant(reply, agent.title, result);
    await persistChatMessage("assistant", reply, result).catch(() => null);
    recordTask(agentKey, result, prompt);
    await refreshProject(state.project.project_id);
    await refreshPendingUpdates(state.project.project_id);
    showMessage(
      result.response_status === "partial_success" ? `${agent.title}部分完成。` : `${agent.title}请求已处理。`,
      result.call_state === "failed" || result.call_state === "blocked"
    );
  }

  byId("run-selected-agent").addEventListener("click", () => {
    if (!state.project) { showMessage("请先新建或恢复项目。", true); state.chatSending = false; setSendLoading(false); return; }
    const agentKey = byId("agent-selector").value;
    const prompt = byId("task-prompt").value.trim();
    if (agentKey === "ag01") {
      if (!prompt) { showMessage("请先填写本次任务说明。", true); state.chatSending = false; setSendLoading(false); return; }
      byId("research-insight-query").value = prompt;
      if (byId("run-ag01").disabled) { showMessage("请先补充研究主题和研究背景。", true); state.chatSending = false; setSendLoading(false); return; }
      byId("run-ag01").click();
      return;
    }
    if (!prompt) { showMessage("请先填写本次任务说明。", true); state.chatSending = false; setSendLoading(false); return; }
    void runProjectLinkedSpecialist(agentKey, prompt);
  });

  byId("new-task-button").addEventListener("click", () => {
    byId("task-prompt").value = "";
    byId("task-composer").scrollIntoView({ behavior: "smooth", block: "center" });
    byId("task-prompt").focus();
  });
  byId("scroll-to-memory").addEventListener("click", () => byId("memory-sidebar").scrollIntoView({ behavior: "smooth", block: "center" }));
  byId("agent-selector").addEventListener("change", () => {
    const hints = { ag01: "AG01 可根据本次任务说明进行研究洞察。", ag02: "AG02 根据本次任务说明和已确认研究对象生成实验设计。", ag03: "AG03 根据本次任务说明、已确认实验方案和结构化结果开展验证。", ag04: "AG04 根据本次任务说明、已确认洞察和验证结果生成学术材料。" };
    byId("composer-help").textContent = hints[byId("agent-selector").value];
  });

  const projectPathMatch = window.location.pathname.match(/^\/project\/([^/]+)$/);
  if (projectPathMatch) {
    byId("project-session-panel").classList.add("hidden");
    const projectId = decodeURIComponent(projectPathMatch[1]);
    refreshProject(projectId).then(async () => { updateChatHeader(); await refreshPendingUpdates(projectId); await loadChatHistory(); }).catch(() => showMessage("项目加载失败或无权访问。", true));
  }

  const agentLabels = { ag01: "AG01 · 研究洞察", ag02: "AG02 · 实验设计", ag03: "AG03 · 结果验证", ag04: "AG04 · 学术产出" };
  const initialSearch = new URLSearchParams(window.location.search);
  const chatState = { agentKey: "ag01", projectId: projectPathMatch ? decodeURIComponent(projectPathMatch[1]) : null, taskId: initialSearch.get("task"), chatId: initialSearch.get("chat"), nonProjectId: null };
  const chatMessages = byId("chat-messages");
  const chatInput = byId("chat-input");
  let pendingAttachments = [];
  let runRecoveryTimer = null;
  let composerDraftTimer = null;

  // P043：草稿存储键——按当前对话/任务/项目定位，刷新后按同一键恢复。
  function composerDraftKey() {
    const scope = chatState.chatId || chatState.taskId || chatState.projectId || "default";
    return `zhiyan-composer-draft:${scope}`;
  }
  // P043：草稿持久化（文字 + 附件引用 + 上下文引用）；immediate=true 时立即写入。
  function saveComposerDraft(immediate = false) {
    if (!chatState.chatId && !chatState.taskId && !chatState.projectId) return;
    const write = () => {
      try {
        const payload = {
          text: String(chatInput.value || ""),
          attachments: pendingAttachments
            .filter((item) => item && item.file_id)
            .map((item) => ({ file_id: item.file_id, name: item.name || "", mime_type: item.mime_type || "", parse_status: item.parse_status || "parsed", parsed: item.parsed || null })),
          context_refs: [...state.selectedContext],
          saved_at: new Date().toISOString(),
        };
        window.localStorage.setItem(composerDraftKey(), JSON.stringify(payload));
      } catch (_error) { /* 存储不可用时静默降级为纯内存草稿 */ }
    };
    window.clearTimeout(composerDraftTimer);
    if (immediate) { write(); return; }
    composerDraftTimer = window.setTimeout(write, 400);
  }
  // P043：发送成功/手动清空后移除草稿存储。
  function clearComposerDraft() {
    try { window.localStorage.removeItem(composerDraftKey()); } catch (_error) { /* noop */ }
  }
  // P043：页面/会话加载时恢复草稿；附件项校验 file_id 有效性，失效项移除并提示。
  async function restoreComposerDraft() {
    let draft = null;
    try {
      const raw = window.localStorage.getItem(composerDraftKey());
      if (raw) draft = JSON.parse(raw);
    } catch (_error) { draft = null; }
    if (!draft || typeof draft !== "object") return;
    if (typeof draft.text === "string" && draft.text && !chatInput.value) {
      chatInput.value = draft.text;
      chatInput.style.height = "auto";
      chatInput.style.height = Math.min(chatInput.scrollHeight, 180) + "px";
    }
    if (Array.isArray(draft.context_refs) && draft.context_refs.length) {
      draft.context_refs.forEach((ref) => { if (typeof ref === "string") state.selectedContext.add(ref); });
      renderContextSelection();
      updateMemoryApplyButton();
    }
    const draftAttachments = Array.isArray(draft.attachments) ? draft.attachments.filter((item) => item && item.file_id) : [];
    if (draftAttachments.length && !chatState.projectId) {
      showMessage("草稿中的附件需要项目环境，暂未恢复。", true);
    } else if (draftAttachments.length) {
      try {
        const body = await requestJson(`/api/projects/${encodeURIComponent(chatState.projectId)}/files`);
        const fileMap = new Map((body?.files || []).map((file) => [file.file_id, file]));
        const valid = draftAttachments.filter((item) => fileMap.has(item.file_id));
        const removedCount = draftAttachments.length - valid.length;
        // P058b：按 file_id 回填 parsed（表格解析数据）——旧草稿无 parsed，从文件接口重取，
        // 否则 AG03 表格解析拿不到内容，恢复后重发仍 need_user_input。
        pendingAttachments = valid.map((item) => {
          const fileInfo = fileMap.get(item.file_id) || {};
          return {
            file_id: item.file_id,
            name: item.name || fileInfo.file_name || item.file_id,
            mime_type: item.mime_type || fileInfo.mime_type || "",
            parse_status: fileInfo.parse_status || item.parse_status || "parsed",
            parsed: fileInfo.parsed || item.parsed || null,
          };
        });
        if (removedCount > 0) showMessage(`部分附件已不可用，已移除 ${removedCount} 项。`, true);
      } catch (_error) {
        pendingAttachments = draftAttachments.map((item) => ({ file_id: item.file_id, name: item.name || item.file_id, mime_type: "", parse_status: "parsed" }));
      }
      pendingAttachments.forEach((item) => registerAttachmentForMappingInference(item, item));
    }
    renderAttachmentChips();
    updateSendButtonState();
  }
  async function readPendingAttachments() {
    // P043：附件在"选择时"已完成上传（草稿可持久化 + 发送免重复上传），这里直接引用 file_id。
    const ready = pendingAttachments.filter((item) => item && item.file_id && item.parse_status !== "failed");
    const failedCount = pendingAttachments.filter((item) => item && item.parse_status === "failed").length;
    if (failedCount > 0) showMessage(`有 ${failedCount} 个附件上传失败，本次发送将跳过；可移除后重试。`, true);
    return ready.map((item) => ({
      file_id: item.file_id,
      name: item.name || item.file_id,
      mime_type: item.mime_type || "",
      parse_status: item.parse_status || "parsed",
      parsed: item.parsed || null, // P058：AG03 表格解析依赖 parsed（缺失会导致 need_user_input）
    }));
  }

  // P050：AG03 结果字段映射的同义词表（与后端 _parse_result_mapping 的别名保持兼容）。
  const AG03_MAPPING_SYNONYMS = {
    experiment_id_column: ["experiment_id", "exp_id", "experiment", "实验编号", "实验id", "实验"],
    metric_name_column: ["metric_id", "metric_name", "metric", "指标"],
    value_column: ["value", "数值", "score", "值"],
    case_id_column: ["case_id", "sample", "样本", "病例"],
  };
  // P030：可选列（命中则附加映射；未命中不影响四列推断成功）。
  const AG03_OPTIONAL_MAPPING_SYNONYMS = {
    demo_only_column: ["demo_only", "demo", "演示数据", "演示标记"],
    method_id_column: ["method_id", "method", "方法"],
  };
  const AG03_MAPPING_LABELS = {
    experiment_id_column: "实验 ID",
    metric_name_column: "指标",
    value_column: "数值",
    case_id_column: "样本",
    demo_only_column: "演示标记",
    method_id_column: "方法",
  };

  // P050：按同义词表从表头列名推断四列映射；任一类未命中即视为推断失败。
  // P030：可选列（demo_only/method_id）命中则附加进映射。
  function inferMappingFromColumns(columns) {
    if (!Array.isArray(columns) || !columns.length) return null;
    const normalized = new Map();
    columns.forEach((column) => normalized.set(String(column).trim().toLowerCase(), String(column)));
    const mapping = {};
    for (const [targetKey, synonyms] of Object.entries(AG03_MAPPING_SYNONYMS)) {
      const hit = synonyms.map((item) => item.toLowerCase()).find((synonym) => normalized.has(synonym));
      if (!hit) return null;
      mapping[targetKey] = normalized.get(hit);
    }
    for (const [targetKey, synonyms] of Object.entries(AG03_OPTIONAL_MAPPING_SYNONYMS)) {
      const hit = synonyms.map((item) => item.toLowerCase()).find((synonym) => normalized.has(synonym));
      if (hit) mapping[targetKey] = normalized.get(hit);
    }
    return mapping;
  }
  // P050：映射对象 → 手写映射段文本（与后端解析格式完全一致）。
  function formatMappingSegment(mapping) {
    return Object.entries(AG03_MAPPING_LABELS)
      .filter(([key]) => mapping && mapping[key])
      .map(([key, label]) => `${label}=${mapping[key]}`)
      .join("；");
  }
  // P050：提示条渲染——成功展示待确认映射，失败给出格式指引。
  function renderMappingSuggestion() {
    const composer = byId("chat-composer");
    if (!composer) return;
    let holder = byId("mapping-suggestion");
    const suggestion = state.ag03Mapping;
    if (!suggestion) {
      if (holder) holder.remove();
      return;
    }
    if (!holder) {
      holder = document.createElement("div");
      holder.id = "mapping-suggestion";
      holder.className = "mapping-suggestion";
      const chips = byId("composer-context-chips");
      if (chips && chips.parentNode === composer) chips.after(holder);
      else composer.prepend(holder);
    }
    holder.replaceChildren();
    holder.classList.toggle("failed", Boolean(suggestion.failed));
    const text = document.createElement("div");
    if (suggestion.failed) {
      text.textContent = "未能自动识别字段映射，请按「结果字段映射：实验 ID=列名；指标=列名；数值=列名；样本=列名」格式填写。";
      holder.append(text);
      return;
    }
    text.textContent = `已识别字段映射：${formatMappingSegment(suggestion.mapping)}（来自 ${suggestion.fileName || "附件"}）`;
    const actions = document.createElement("div");
    actions.className = "mapping-actions";
    const confirmButton = document.createElement("button");
    confirmButton.type = "button";
    confirmButton.textContent = state.ag03MappingConfirmed ? "已启用（点击取消）" : "确认使用";
    confirmButton.addEventListener("click", () => {
      state.ag03MappingConfirmed = !state.ag03MappingConfirmed;
      renderMappingSuggestion();
      showMessage(state.ag03MappingConfirmed ? "发送时将自动附加字段映射段（等效手写映射）。" : "已取消自动附加字段映射。");
    });
    const modifyButton = document.createElement("button");
    modifyButton.type = "button";
    modifyButton.textContent = "修改";
    modifyButton.addEventListener("click", () => {
      const edited = window.prompt("按「实验 ID=列名；指标=列名；数值=列名；样本=列名」修改映射：", formatMappingSegment(suggestion.mapping));
      if (edited === null) return;
      const parsed = {};
      edited.split(/[；;，,\n]+/).forEach((part) => {
        const match = part.match(/^\s*([^=:：]+?)\s*[=:：]\s*(.+?)\s*$/);
        if (!match) return;
        const key = Object.entries(AG03_MAPPING_LABELS).find(([, label]) => label === match[1].trim() || label.replace(/\s/g, "") === match[1].replace(/\s/g, ""));
        if (key) parsed[key[0]] = match[2].trim();
      });
      if (Object.keys(parsed).length < 4) { showMessage("映射需包含实验 ID、指标、数值、样本四项，请检查后重试。", true); return; }
      state.ag03Mapping = { mapping: parsed, columns: suggestion.columns, fileId: suggestion.fileId, fileName: suggestion.fileName };
      state.ag03MappingConfirmed = true;
      renderMappingSuggestion();
      showMessage("映射已更新并启用。");
    });
    const ignoreButton = document.createElement("button");
    ignoreButton.type = "button";
    ignoreButton.textContent = "忽略";
    ignoreButton.addEventListener("click", () => {
      state.ag03Mapping = null;
      state.ag03MappingConfirmed = false;
      renderMappingSuggestion();
    });
    actions.append(confirmButton, modifyButton, ignoreButton);
    holder.append(text, actions);
  }
  // P050：附件解析完成后的推断主入口（由 registerAttachmentForMappingInference 调用）。
  function inferResultMappingFromAttachment(attachment, fileInfo) {
    const parsed = (fileInfo && fileInfo.parsed) || (attachment && attachment.parsed) || null;
    const tables = parsed && Array.isArray(parsed.tables) ? parsed.tables : null;
    const columns = tables && tables[0] && Array.isArray(tables[0].columns) ? tables[0].columns : null;
    if (!columns) return;
    const mapping = inferMappingFromColumns(columns);
    state.ag03Mapping = mapping
      ? { mapping, columns, fileId: attachment.file_id, fileName: attachment.name }
      : { failed: true, columns, fileId: attachment.file_id, fileName: attachment.name };
    state.ag03MappingConfirmed = false;
    renderMappingSuggestion();
  }
  // P050：映射推断入口（选择即上传后调用；占位声明保证加载顺序安全）。
  function registerAttachmentForMappingInference(attachment, fileInfo) {
    if (typeof inferResultMappingFromAttachment === "function") {
      inferResultMappingFromAttachment(attachment, fileInfo);
    }
  }
  async function openProjectChat(projectId, task = null) {
    clearMessageToast(); // P055：切换会话清空残留提示
    chatState.projectId = projectId;
    chatState.taskId = task?.task_id || null;
    chatState.chatId = null;
    chatState.nonProjectId = null;
    if (task) {
      const key = "zhiyan-chat-task-title:" + task.task_id;
      byId("chat-title").textContent = localStorage.getItem(key) || compactChatTitle(task.agent_key, task.task_prompt);
      chatState.agentKey = task.agent_key;
    }
    history.pushState({}, "", "/project/" + encodeURIComponent(projectId) + (chatState.taskId ? "?task=" + encodeURIComponent(chatState.taskId) : ""));
    chatMessages.replaceChildren();
    try { await refreshProject(projectId); await refreshPendingUpdates(projectId); updateChatHeader(); await loadChatHistory(); } catch (_error) { showMessage("项目加载失败或无权访问。", true); }
  }
  window.addEventListener("popstate", () => {
    const match = window.location.pathname.match(/^\/project\/([^/]+)$/);
    // P007：本地切换引入 pushState 后，后退/前进按 URL 恢复对应视图（含 ?chat=）。
    const chatId = new URLSearchParams(window.location.search).get("chat");
    if (chatId) {
      const localChat = getNonProjectChats().find((chat) => chat.id === chatId);
      if (localChat && !match) { openNonProjectChat(localChat); return; }
      openChatById(chatId, match ? decodeURIComponent(match[1]) : null);
      return;
    }
    if (match) { openProjectChat(decodeURIComponent(match[1])); return; }
    if (!state.activeRequest && !state.backgroundRun) startBlankChat(null);
  });
  function setSendLoading(loading) {
    const button = byId("send-message");
    if (!button) return;
    button.classList.toggle("loading", Boolean(loading));
    button.disabled = Boolean(loading);
    button.setAttribute("aria-label", loading ? "任务执行中，暂不能再次发送" : "发送");
    button.title = loading ? "任务执行中" : "发送";
    const icon = byId("send-icon");
    if (icon) { icon.textContent = "↑"; icon.classList.toggle("hidden", Boolean(loading)); }
    byId("send-spinner")?.classList.toggle("hidden", !loading);
    byId("chat-composer")?.classList.toggle("is-waiting", Boolean(loading));
    if (!loading) updateSendButtonState();
    chatInput.readOnly = Boolean(loading);
    byId("attach-button").disabled = Boolean(loading);
    byId("memory-button").disabled = Boolean(loading);
  }

  // P021：无正文时发送按钮置灰并给出明确提示，替代原先"点了没反应"的静默拦截。
  function updateSendButtonState() {
    const button = byId("send-message");
    if (!button) return;
    if (state.chatSending) {
      button.disabled = true;
      button.setAttribute("aria-label", "任务执行中，暂不能再次发送");
      button.title = "任务执行中";
      return;
    }
    const hasText = Boolean(chatInput.value.trim());
    button.disabled = !hasText;
    button.setAttribute("aria-label", hasText ? "发送" : "请先输入内容");
    button.title = hasText ? "发送" : "请先输入内容（附件与勾选资料不能替代任务指令）";
  }

  function compactChatTitle(agentKey, prompt) {
    const firstPrompt = String(prompt || "").trim().replace(/\s+/g, " ").slice(0, 5);
    const shortLabels = { ag01: "研究洞察", ag02: "实验设计", ag03: "结果验证", ag04: "学术产出" };
    return `${shortLabels[agentKey] || String(agentKey || "").toUpperCase()}-${firstPrompt || "新任务"}`;
  }
  // P038：KaTeX 公式渲染——在 renderMarkdown 之前用占位符摘出 $$...$$ / $...$，
  // 渲染后还原为 katex HTML。throwOnError=false，渲染失败或非公式文本（如价格
  // "$100 和 $200"）按原文保留；KaTeX 未加载完成时同样降级为原文。
  function looksLikeLatex(tex) {
    return /[\\^_{}]|\bfrac\b|\bsum\b|\bint\b/.test(tex);
  }
  function renderRichMarkdown(value) {
    const source = String(value || "");
    const stash = [];
    const stashFormula = (tex, display) => { stash.push({ tex, display }); return `\uE000${stash.length - 1}\uE001`; };
    const withPlaceholders = source
      // P038 补充：LaTeX 方括号/圆括号定界符（\[...\] 块级、\(...\)) 行内），支持跨行 cases/aligned。
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => stashFormula(tex, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, tex) => stashFormula(tex, false))
      // $ 与 $$ 定界符：允许跨行（多行公式按配对 $ 摘取，非公式内容由 looksLikeLatex 拦下）。
      .replace(/\$\$([^$]+?)\$\$/g, (_, tex) => stashFormula(tex, true))
      .replace(/\$([^$]+?)\$/g, (_, tex) => stashFormula(tex, false));
    let html = renderMarkdown(withPlaceholders);
    if (!stash.length) return html;
    stash.forEach((item, index) => {
      const placeholder = `\uE000${index}\uE001`;
      let replacement = null;
      if (looksLikeLatex(item.tex) && window.katex) {
        try {
          replacement = window.katex.renderToString(item.tex, { throwOnError: false, displayMode: item.display, output: "html" });
        } catch (_error) {
          replacement = null;
        }
      }
      html = html.split(placeholder).join(replacement || escapeHtml(`$${item.tex}$`));
    });
    return html;
  }
  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  }
  function renderInlineMarkdown(value) {
    return escapeHtml(value)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_]+)__/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(/_([^_]+)_/g, "<em>$1</em>");
  }
  // P048：表格行解析——首尾 | 可省略，单元格以 | 分隔；不足 2 列视为非表格行。
  function parseMarkdownTableRow(line) {
    const trimmed = String(line).trim();
    if (!trimmed.includes("|")) return null;
    const body = trimmed.replace(/^\|/, "").replace(/\|$/, "");
    if (!body.trim()) return null;
    const cells = body.split("|").map((cell) => cell.trim());
    return cells.length >= 2 ? cells : null;
  }
  // P048：分隔行校验（|---|:--:|---:|）并解析对齐；不合法返回 null。
  function parseMarkdownTableAlignments(cells) {
    if (!Array.isArray(cells) || !cells.length) return null;
    const alignments = [];
    for (const cell of cells) {
      // GFM 允许 1+ 个连字符（:-:、:--:、---: 均合法）。
      if (!/^:?-+:?$/.test(cell)) return null;
      if (cell.startsWith(":") && cell.endsWith(":")) alignments.push("center");
      else if (cell.endsWith(":")) alignments.push("right");
      else alignments.push("left");
    }
    return alignments;
  }
  // P048：GFM 表格渲染；单元格内容走 renderInlineMarkdown 保持转义安全。
  function renderMarkdownTable(header, alignments, rows) {
    const alignAttr = (index) => ` style="text-align:${alignments[index] || "left"}"`;
    const head = `<thead><tr>${header.map((cell, index) => `<th${alignAttr(index)}>${renderInlineMarkdown(cell)}</th>`).join("")}</tr></thead>`;
    const body = rows.length
      ? `<tbody>${rows.map((row) => `<tr>${header.map((_, index) => `<td${alignAttr(index)}>${renderInlineMarkdown(row[index] || "")}</td>`).join("")}</tr>`).join("")}</tbody>`
      : "";
    return `<table>${head}${body}</table>`;
  }
  function renderMarkdown(value) {
    const lines = String(value || "—").replace(/\r\n?/g, "\n").split("\n");
    const blocks = [];
    let paragraph = [];
    let listType = null;
    let listItems = [];
    let codeLines = null;
    const flushParagraph = () => { if (paragraph.length) { blocks.push(`<p>${paragraph.map(renderInlineMarkdown).join("<br>")}</p>`); paragraph = []; } };
    const flushList = () => { if (listItems.length) { blocks.push(`<${listType}>${listItems.map((item) => `<li>${renderInlineMarkdown(item)}</li>`).join("")}</${listType}>`); listItems = []; listType = null; } };
    const flushCode = () => { if (codeLines) { blocks.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`); codeLines = null; } };
    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index];
      if (/^\s*```/.test(line)) { if (codeLines) flushCode(); else { flushParagraph(); flushList(); codeLines = []; } continue; }
      if (codeLines) { codeLines.push(line); continue; }
      const heading = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*\s*$/);
      if (heading) { flushParagraph(); flushList(); const level = heading[1].length; blocks.push(`<h${level}>${renderInlineMarkdown(heading[2])}</h${level}>`); continue; }
      // P048：当前行为表头且下一行为合法分隔行才按表格渲染；否则回落段落（孤立 | 不误判）。
      const headerCells = parseMarkdownTableRow(line);
      if (headerCells && index + 1 < lines.length) {
        const separatorCells = parseMarkdownTableRow(lines[index + 1]);
        // 列数必须与表头一致（GFM 要求），同时避免把普通文本行误判为分隔行。
        const alignments = separatorCells && separatorCells.length === headerCells.length ? parseMarkdownTableAlignments(separatorCells) : null;
        if (alignments) {
          flushParagraph(); flushList();
          const rows = [];
          let cursor = index + 2;
          while (cursor < lines.length) {
            const rowCells = parseMarkdownTableRow(lines[cursor]);
            if (!rowCells) break;
            rows.push(rowCells);
            cursor += 1;
          }
          blocks.push(renderMarkdownTable(headerCells, alignments, rows));
          index = cursor - 1;
          continue;
        }
      }
      // P048：引用块（连续 > 行合并）
      const quote = line.match(/^\s*>\s?(.*)$/);
      if (quote) {
        flushParagraph(); flushList();
        const quoteLines = [quote[1]];
        let cursor = index + 1;
        while (cursor < lines.length) {
          const next = lines[cursor].match(/^\s*>\s?(.*)$/);
          if (!next) break;
          quoteLines.push(next[1]);
          cursor += 1;
        }
        blocks.push(`<blockquote>${quoteLines.map((item) => renderInlineMarkdown(item)).join("<br>")}</blockquote>`);
        index = cursor - 1;
        continue;
      }
      const unordered = line.match(/^\s*[-*+]\s+(.+)$/);
      const ordered = line.match(/^\s*\d+[.)]\s+(.+)$/);
      if (unordered || ordered) { flushParagraph(); const type = unordered ? "ul" : "ol"; if (listType && listType !== type) flushList(); listType = type; listItems.push((unordered || ordered)[1]); continue; }
      if (!line.trim()) { flushParagraph(); flushList(); continue; }
      flushList(); paragraph.push(line);
    }
    flushParagraph(); flushList(); flushCode();
    return blocks.join("") || "<p>—</p>";
  }
  function buildCopyButton(getText) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "message-copy-button";
    button.textContent = "复制";
    button.setAttribute("aria-label", "复制消息内容");
    button.addEventListener("click", async (event) => {
      event.stopPropagation();
      const text = String(getText() || "");
      if (!text) return;
      try {
        if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
        else {
          // 非安全上下文（或旧浏览器）的降级路径。
          const helper = document.createElement("textarea");
          helper.value = text;
          helper.style.position = "fixed";
          helper.style.opacity = "0";
          document.body.append(helper);
          helper.select();
          document.execCommand("copy");
          helper.remove();
        }
        button.textContent = "已复制";
        button.classList.add("copied");
      } catch (_error) {
        button.textContent = "复制失败";
      }
      window.setTimeout(() => { button.textContent = "复制"; button.classList.remove("copied"); }, 1600);
    });
    return button;
  }
  // P027：历史 content 曾把附件名拼进正文尾巴；有结构化附件数据时剥掉尾巴避免重复展示。
  function stripAttachmentTail(text) {
    return String(text || "").replace(/\n\n附件：[^\n]*$/, "");
  }
  // P035：终态元信息行——"耗时 xx · 完成于 HH:MM"（本地时区；无时区后缀按 UTC 补 Z，
  // 解析规则与 P008 的 runStartedAt 保持同一套）。
  function appendRunTimingLine(container, runTiming) {
    if (!container || !runTiming || typeof runTiming !== "object") return;
    const completedRaw = String(runTiming.completed_at || "");
    if (!completedRaw) return;
    const normalizedCompleted = /(?:Z|z|[+-]\d{2}:?\d{2})$/.test(completedRaw) ? completedRaw : completedRaw + "Z";
    const completed = Date.parse(normalizedCompleted);
    if (!Number.isFinite(completed)) return;
    const startedAt = runStartedAt(runTiming);
    const elapsed = Number.isFinite(startedAt) ? Math.max(0, Math.round((completed - startedAt) / 1000)) : null;
    const clock = new Date(completed);
    const hhmm = `${String(clock.getHours()).padStart(2, "0")}:${String(clock.getMinutes()).padStart(2, "0")}`;
    const line = document.createElement("div");
    line.className = "message-run-timing";
    line.textContent = elapsed !== null ? `耗时 ${formatElapsed(elapsed)} · 完成于 ${hhmm}` : `完成于 ${hhmm}`;
    container.append(line);
  }
  function appendChatMessage(role, content, meta = "", attachments = null) {
    byId("chat-welcome")?.remove();
    const row = document.createElement("div"); row.className = "chat-message " + role;
    if (role === "assistant") { const avatar = document.createElement("div"); avatar.className = "message-avatar"; avatar.textContent = "智"; row.append(avatar); }
    const bubble = document.createElement("div"); bubble.className = "message-bubble"; bubble.textContent = content || "—";
    if (role === "user" && Array.isArray(attachments) && attachments.length) {
      // P013：发送后在用户气泡内保留附件卡片（图标+文件名）。
      const list = document.createElement("div"); list.className = "message-attachments";
      attachments.forEach((item) => { const card = document.createElement("span"); card.className = "message-attachment"; card.textContent = "📎 " + String(item.name || item.file_name || "附件"); list.append(card); });
      bubble.append(list);
    }
    if (meta) { const small = document.createElement("div"); small.className = "message-meta"; small.textContent = meta; bubble.append(small); }
    if (role === "user") bubble.append(buildCopyButton(() => content || ""));
    row.append(bubble); chatMessages.append(row); chatMessages.scrollTop = chatMessages.scrollHeight;
  }
  function appendChatAssistant(summary, title, result, options = {}) {
    byId("chat-welcome")?.remove();
    const row = document.createElement("div"); row.className = "chat-message assistant";
    const avatar = document.createElement("div"); avatar.className = "message-avatar"; avatar.textContent = "智";
    const bubble = document.createElement("div"); bubble.className = "message-bubble";
    const content = document.createElement("div"); content.className = "typed-content"; bubble.append(content);
    const meta = document.createElement("div"); meta.className = "message-meta";
    // F4：重试产生的运行在 meta 上标注"重试 #N"（attempt_no 由运行记录带出）。
    const retryTag = Number.isInteger(result?.attempt_no) && result.attempt_no > 1 ? ` · 重试 #${result.attempt_no}` : "";
    meta.textContent = title + " · " + (result?.response_status || result?.call_state || "已处理") + retryTag;
    bubble.append(meta);
    appendVisibleAgentResult(bubble, result, options.runId || ""); // P051：历史渲染用消息记录 agent_run_id 兜底
    if (options.runTiming) appendRunTimingLine(bubble, options.runTiming); // P035：终态耗时与完成时间
    // F4：失败/需输入终态提供一键重试（复用既有 retry 端点与等待渲染链路）。
    if (result?.run_id && ["failed", "need_user_input", "cancelled"].includes(String(result.response_status || result.call_state)) && chatState.chatId) {
      const actions = document.createElement("div");
      actions.className = "message-actions";
      const retryButton = document.createElement("button");
      retryButton.type = "button";
      retryButton.className = "message-retry-button";
      retryButton.textContent = "重试";
      retryButton.setAttribute("aria-label", "一键重试本次运行");
      retryButton.addEventListener("click", async () => {
        retryButton.disabled = true;
        retryButton.textContent = "重试中…";
        try {
          const body = await requestJson(`/api/chat/chats/${encodeURIComponent(chatState.chatId)}/runs/${encodeURIComponent(result.run_id)}/retry`, { method: "POST" });
          if (body?.run) {
            showMessage(`已发起重试（第 ${body.run.attempt_no} 次尝试），完成后会自动恢复对话。`);
            startBackgroundRunWait(body.run);
          } else if (body?.summary_text) {
            appendChatAssistant(body.summary_text, agentLabels[chatState.agentKey] || "Agent", body);
          } else {
            showMessage("重试未发起，请稍后再试。", true);
          }
        } catch (error) {
          showMessage(error.message === "run_not_retryable" ? "该运行当前状态不可重试。" : "重试发起失败，请稍后重试。", true);
        } finally {
          retryButton.disabled = false;
          retryButton.textContent = "重试";
        }
      });
      actions.append(retryButton);
      bubble.append(actions);
    }
    const text = String(summary || "—");
    // P012：气泡末尾复制按钮；只复制消息正文，不含 meta 与产物面板。
    bubble.append(buildCopyButton(() => text));
    row.append(avatar, bubble); chatMessages.append(row);
    if (options.animate === false) {
      content.innerHTML = renderRichMarkdown(text);
      chatMessages.scrollTop = chatMessages.scrollHeight;
      return;
    }
    let index = 0;
    const step = () => { content.innerHTML = renderRichMarkdown(text.slice(0, index)); index += Math.max(1, Math.ceil(text.length / 120)); if (index <= text.length) window.setTimeout(step, 16); else content.innerHTML = renderRichMarkdown(text); chatMessages.scrollTop = chatMessages.scrollHeight; };
    step();
  }

  function sparkFailureLabel(result) {
    const labels = {
      configuration_missing: "Spark 配置未完成",
      timeout: "Spark 请求超时",
      transport_error: "Spark 网络请求失败",
      http_non_2xx: "Spark 网关返回非 2xx",
      outer_json_invalid: "Spark 返回格式无效",
      response_missing: "Spark 未返回可用内容",
    };
    const category = labels[result?.failure_category] || "通用解释服务暂时不可用";
    return Number.isInteger(result?.http_status) ? `${category}（HTTP ${result.http_status}）` : category;
  }

  // F3：递归收集产物里的 OBJ-*/FILE-* 引用 ID（不依赖固定键名，与结构化数据形态解耦）。
  function collectReferenceIds(value, acc = new Set(), depth = 0) {
    if (depth > 6) return acc;
    if (Array.isArray(value)) { value.forEach((item) => collectReferenceIds(item, acc, depth + 1)); }
    else if (value && typeof value === "object") { Object.values(value).forEach((item) => collectReferenceIds(item, acc, depth + 1)); }
    else if (typeof value === "string" && /^(OBJ|FILE)-[A-Za-z0-9-]{1,48}$/.test(value)) { acc.add(value); }
    return acc;
  }
  // F3：产物卡片底部的溯源行——OBJ-* 为可点击徽标（打开证据面板），FILE-* 为来源标识。
  function renderTraceabilityRow(container, artifact) {
    const ids = [...collectReferenceIds(artifact)];
    const objectIds = ids.filter((id) => id.startsWith("OBJ-"));
    const fileIds = ids.filter((id) => id.startsWith("FILE-"));
    if (!objectIds.length && !fileIds.length) return;
    const row = document.createElement("div");
    row.className = "traceability-row";
    const label = document.createElement("span");
    label.className = "traceability-label";
    label.textContent = "溯源：";
    row.append(label);
    objectIds.forEach((id) => {
      const badge = document.createElement("button");
      badge.type = "button";
      badge.className = "evidence-badge";
      badge.textContent = id;
      badge.setAttribute("aria-label", `查看 ${id} 的证据详情`);
      badge.addEventListener("click", () => openEvidencePanel(state.project?.project_id || chatState.projectId, id));
      row.append(badge);
    });
    fileIds.forEach((id) => {
      const badge = document.createElement("span");
      badge.className = "evidence-badge file";
      badge.textContent = id;
      badge.title = "来源文件标识（详见证据清单）";
      row.append(badge);
    });
    container.append(row);
  }
  // F3：证据溯源面板——对象详情、状态提示（未确认/已作废）、上游对象（可继续点击）、来源文件与页码。
  async function openEvidencePanel(projectId, objectId) {
    if (!projectId) { showMessage("仅项目内对话支持溯源查询。", true); return; }
    let body;
    try {
      body = await requestJson(`/api/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(objectId)}`);
    } catch (error) {
      showMessage(error.message === "object_not_found" ? "未找到该对象（可能不属于当前项目）。" : "溯源查询失败，请稍后重试。", true);
      return;
    }
    const entry = body.object || {};
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop evidence-panel-backdrop";
    const panel = document.createElement("div");
    panel.className = "profile-modal evidence-panel";
    const header = document.createElement("div");
    header.className = "profile-modal-header";
    const headingBox = document.createElement("div");
    const heading = document.createElement("h2");
    heading.textContent = entry.object_id || objectId;
    const statusText = {
      user_confirmed: "已确认", expert_confirmed: "专家确认", validated: "已验证", partially_supported: "部分支持",
      proposed: "待确认建议", pending: "待确认", rejected: "已拒绝", deprecated: "已作废",
    }[entry.confirmation_status || entry.object_status] || entry.confirmation_status || entry.object_status || "-";
    const statusLine = document.createElement("p");
    statusLine.textContent = `状态：${statusText}｜类型：${entry.object_type || "-"}｜集合：${entry.object_collection || "-"}`;
    headingBox.append(heading, statusLine);
    const close = document.createElement("button");
    close.type = "button";
    close.className = "icon-button";
    close.textContent = "×";
    close.setAttribute("aria-label", "关闭溯源面板");
    close.addEventListener("click", () => backdrop.remove());
    header.append(headingBox, close);
    panel.append(header);
    const confirmedStatuses = ["user_confirmed", "expert_confirmed", "validated", "partially_supported"];
    if (entry.object_status === "deprecated") {
      const warn = document.createElement("p");
      warn.className = "evidence-panel-warning";
      warn.textContent = "该对象已作废：此处仅供历史追溯，它不能作为上下文引用。";
      panel.append(warn);
    } else if (!confirmedStatuses.includes(entry.confirmation_status)) {
      const warn = document.createElement("p");
      warn.className = "evidence-panel-warning";
      warn.textContent = "该对象尚未经用户确认：以下内容仅供追溯，未进入过任何运行的上下文。";
      panel.append(warn);
    }
    const detailsBox = document.createElement("pre");
    detailsBox.className = "evidence-panel-json";
    detailsBox.textContent = JSON.stringify(entry.object_json || {}, null, 2).slice(0, 8000);
    panel.append(detailsBox);
    const files = body.files || [];
    if (files.length) {
      const title = document.createElement("h3");
      title.textContent = "来源文件与页码";
      panel.append(title);
      const pages = body.pages || [];
      files.forEach((file) => {
        const line = document.createElement("p");
        line.className = "evidence-panel-file";
        line.textContent = `📄 ${file.name || file.file_id}${pages.length ? `（页码：${pages.join("、")}）` : ""}`;
        panel.append(line);
      });
    }
    const sources = body.source_objects || [];
    if (sources.length) {
      const title = document.createElement("h3");
      title.textContent = "上游来源对象（点击继续追溯）";
      panel.append(title);
      const row = document.createElement("div");
      row.className = "traceability-row";
      sources.forEach((source) => {
        const badge = document.createElement("button");
        badge.type = "button";
        badge.className = "evidence-badge";
        badge.textContent = source.object_id;
        badge.title = `状态：${source.object_status}/${source.confirmation_status}`;
        badge.addEventListener("click", () => { backdrop.remove(); openEvidencePanel(projectId, source.object_id); });
        row.append(badge);
      });
      panel.append(row);
    }
    backdrop.append(panel);
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) backdrop.remove(); });
    document.body.append(backdrop);
  }
  function appendVisibleAgentResult(bubble, result, fallbackRunId = "") {
    if (!result || (!result.call_state && !result.execution_mode)) return;
    const panel = document.createElement("section");
    panel.className = "chat-agent-result";
    const facts = document.createElement("div");
    facts.className = "chat-result-facts";
    [
      `状态 ${result.response_status || result.call_state || "—"}`,
      result.execution_mode === "standalone_result_validation" ? (result.save_to_project ? "建议已暂存到项目" : "未写入项目") : "",
      Number.isInteger(result.http_status) ? `HTTP ${result.http_status}` : "",
      Number.isFinite(result.elapsed_ms) ? `耗时 ${Math.round(result.elapsed_ms / 1000)} 秒` : "",
      Number.isInteger(result.new_pending_count) ? `待确认 ${result.new_pending_count}` : "",
    ].filter(Boolean).forEach((value) => {
      const item = document.createElement("span");
      item.textContent = value;
      facts.append(item);
    });
    panel.append(facts);

    // F2：产物区提供"导出 Markdown"入口（只读端点，文件名含 agent_key 与 run_id 尾段）。
    // P051：历史渲染路径的 display_result 不含 run_id，改用消息记录携带的 agent_run_id 兜底。
    const exportRunId = String(result.run_id || fallbackRunId || "").trim();
    if (exportRunId && Array.isArray(result.artifacts) && result.artifacts.length) {
      const exportRow = document.createElement("div");
      exportRow.className = "chat-result-export-row";
      const exportButton = document.createElement("button");
      exportButton.type = "button";
      exportButton.className = "chat-result-export-button";
      exportButton.textContent = "导出 Markdown";
      exportButton.setAttribute("aria-label", "导出本次运行产物为 Markdown 文档");
      exportButton.addEventListener("click", () => {
        const runTail = String(exportRunId).split("-").pop();
        const agentKey = String(result.agent_key || "agent").toUpperCase();
        window.open(`/api/runs/${encodeURIComponent(exportRunId)}/export.md`, "_blank");
        showMessage(`正在导出 ${agentKey}-${runTail}.md（如未自动下载请检查浏览器拦截）。`);
      });
      exportRow.append(exportButton);
      panel.append(exportRow);
    }
    // P057：从运行请求快照取来源 FILE-* 展示溯源徽章（数据贯通：agent_runs.context_refs_json）。
    if (exportRunId && chatState.chatId) {
      requestJson(`/api/chat/chats/${encodeURIComponent(chatState.chatId)}/runs/${encodeURIComponent(exportRunId)}`).then((runBody) => {
        const fileIds = Array.isArray(runBody?.source_file_ids) ? runBody.source_file_ids : [];
        if (!fileIds.length) return;
        const row = document.createElement("div");
        row.className = "traceability-row";
        const label = document.createElement("span");
        label.className = "traceability-label";
        label.textContent = "来源文件：";
        row.append(label);
        fileIds.forEach((id) => {
          const badge = document.createElement("span");
          badge.className = "evidence-badge file";
          badge.textContent = id;
          badge.title = "本次运行引用的上传文件标识";
          row.append(badge);
        });
        panel.append(row);
      }).catch(() => null);
    }

    const appendGroup = (heading, items, renderItem) => {
      if (!Array.isArray(items) || !items.length) return;
      const group = document.createElement("div");
      group.className = "chat-result-group";
      const title = document.createElement("h4");
      title.textContent = heading;
      group.append(title);
      items.forEach((entry) => group.append(renderItem(entry)));
      panel.append(group);
    };
    if (Array.isArray(result.artifacts) && result.artifacts.length) {
      // P039：主要产出按 artifact_type 分组（组标题带类型与数量徽标），替代原逐条平铺。
      const group = document.createElement("div");
      group.className = "chat-result-group";
      const title = document.createElement("h4");
      title.textContent = "主要产出";
      group.append(title);
      renderArtifactsByType(group, result.artifacts);
      panel.append(group);
    }
    appendGroup("证据", result.evidence, (evidence) => {
      const details = document.createElement("details");
      const title = document.createElement("summary");
      title.textContent = evidence.title || "未命名证据";
      const citation = document.createElement("p");
      citation.textContent = [
        Array.isArray(evidence.authors) ? evidence.authors.join(", ") : "",
        evidence.year || "",
        evidence.doi ? `DOI: ${evidence.doi}` : "",
        evidence.url || "",
      ].filter(Boolean).join("｜");
      const summary = document.createElement("p");
      summary.textContent = evidence.evidence_summary || "未提供证据摘要。";
      // P056：补来源元信息（FILE-* + 页码）与溯源徽章行——聊天卡片此前缺失，导致无法从证据直达溯源面板。
      const meta = document.createElement("p");
      meta.className = "chat-result-evidence-meta";
      meta.textContent = [
        evidence.file_id ? `文件：${evidence.file_id}` : "",
        Number.isInteger(evidence.page) ? `页码：${evidence.page}` : "",
        evidence.source_id ? `来源：${evidence.source_id}` : "",
        evidence.verification_status ? `核验：${evidence.verification_status}` : "",
      ].filter(Boolean).join("｜");
      details.append(title, citation, summary, meta);
      renderTraceabilityRow(details, evidence);
      return details;
    });
    appendGroup("警告", result.warnings, (warning) => {
      const item = document.createElement("p");
      item.className = "chat-result-message";
      item.textContent = `${warning.warning_code}：${warning.message}`;
      return item;
    });
    appendGroup("错误", result.errors, (error) => {
      const item = document.createElement("p");
      item.className = "chat-result-message error";
      item.textContent = `${error.error_code}：${error.message}`;
      return item;
    });
    appendGroup("还需补充", result.questions, (question) => {
      const item = document.createElement("p");
      item.className = "chat-result-message";
      item.textContent = `${question.label || question.field || "输入项"}：${question.placeholder || "请补充后继续。"}`;
      return item;
    });
    if (result.new_pending_count > 0) {
      const review = document.createElement("button");
      review.type = "button";
      review.className = "review-pending-button";
      review.textContent = `审阅 ${result.new_pending_count} 条待确认建议`;
      review.addEventListener("click", openMemoryDrawer);
      panel.append(review);
    }
    bubble.append(panel);
  }
  const NONPROJECT_CHATS_KEY = "zhiyan-nonproject-chats";
  // P007：侧边栏数据的内存缓存。点击切换时只更新高亮与消息区（本地切换），
  // 列表数据走"缓存优先渲染 + 后台静默刷新"，避免整页重拉与列表重建闪烁。
  const sidebarData = { projects: [], serverChats: [], tasksByProject: {}, loaded: false };
  function applyActiveHighlight() {
    const holder = byId("project-conversations");
    holder.querySelectorAll(".conversation-item.active, .conversation-group-title.current-project").forEach((node) => node.classList.remove("active", "current-project"));
    holder.querySelectorAll(".conversation-group[data-project-id]").forEach((group) => {
      const isCurrent = group.dataset.projectId === chatState.projectId;
      const title = group.querySelector(".conversation-group-title");
      if (title) title.classList.toggle("current-project", isCurrent);
      group.querySelectorAll(".conversation-item").forEach((item) => {
        const matchTask = item.dataset.taskId && item.dataset.taskId === chatState.taskId;
        const matchChat = item.dataset.chatId && item.dataset.chatId === chatState.chatId;
        item.classList.toggle("active", isCurrent && Boolean(matchTask || matchChat));
      });
    });
    document.querySelectorAll("#nonproject-conversations .conversation-item").forEach((item) => {
      const matchServer = item.dataset.chatId && item.dataset.chatId === chatState.chatId;
      const matchLocal = item.dataset.nonProjectId && item.dataset.nonProjectId === chatState.nonProjectId;
      item.classList.toggle("active", Boolean(matchServer || matchLocal));
    });
  }
  function openChatById(chatId, projectId = null) {
    clearMessageToast(); // P055：切换会话清空残留提示
    // P007：服务端 Chat 的本地切换入口（替代 window.location.assign 整页导航）。
    // 兼作 popstate 与首次进入 ?chat= URL 的恢复逻辑。
    chatState.chatId = chatId;
    chatState.taskId = null;
    chatState.nonProjectId = null;
    if (projectId) chatState.projectId = projectId;
    const known = sidebarData.serverChats.find((chat) => chat.chat_id === chatId);
    if (known) { chatState.agentKey = known.agent_key || chatState.agentKey; byId("chat-title").textContent = known.title; }
    chatMessages.replaceChildren();
    updateChatHeader();
    applyActiveHighlight();
    requestJson(`/api/chat/chats/${encodeURIComponent(chatId)}`).then((body) => {
      const chat = body.chat;
      chatState.agentKey = chat.agent_key;
      chatState.projectId = chat.project_id || null;
      byId("chat-title").textContent = chat.title;
      updateChatHeader();
      applyActiveHighlight();
      if (chat.project_id) return refreshProject(chat.project_id).then(() => loadChatHistory());
      state.project = null;
      updateChatHeader();
      return loadChatHistory();
    }).catch(() => startBlankChat(null));
  }
  async function openProjectServerChat(project, chat) {
    // P007：项目内服务端 Chat 的本地切换（替代整页跳转）。
    chatState.projectId = project.project_id;
    chatState.taskId = null;
    chatState.chatId = chat.chat_id;
    chatState.nonProjectId = null;
    chatState.agentKey = chat.agent_key || chatState.agentKey;
    history.pushState({}, "", "/project/" + encodeURIComponent(project.project_id) + "?chat=" + encodeURIComponent(chat.chat_id));
    byId("chat-title").textContent = chat.title;
    chatMessages.replaceChildren();
    updateChatHeader();
    applyActiveHighlight();
    try {
      if (!state.project || state.project.project_id !== project.project_id) await refreshProject(project.project_id);
      await loadChatHistory();
    } catch (_error) { showMessage("对话加载失败，请刷新后重试。", true); }
  }
  function getNonProjectChats() { try { const value = JSON.parse(localStorage.getItem(NONPROJECT_CHATS_KEY) || "[]"); return Array.isArray(value) ? value : []; } catch (_error) { return []; } }
  function saveNonProjectChats(chats) { localStorage.setItem(NONPROJECT_CHATS_KEY, JSON.stringify(chats)); }
  function renderNonProjectChats() {
    const holder = byId("nonproject-conversations"); holder.replaceChildren();
    getNonProjectChats().forEach((chat) => {
      const item = document.createElement("div"); item.className = "conversation-item" + (chat.id === chatState.nonProjectId ? " active" : "");
      const label = document.createElement("span"); label.className = "conversation-label"; label.textContent = chat.title; item.append(label);
      item.addEventListener("click", () => openNonProjectChat(chat));
      const menu = document.createElement("button"); menu.type = "button"; menu.textContent = "⋯"; menu.className = "menu-trigger chat-menu-trigger";
      menu.addEventListener("click", (event) => { event.stopPropagation(); openItemMenu(menu, [
        { label: "重命名", action: () => { const next = window.prompt("请输入新的 Chat 名称", chat.title); if (next?.trim()) { chat.title = next.trim(); saveNonProjectChats(getNonProjectChats().map((entry) => entry.id === chat.id ? chat : entry)); if (chatState.nonProjectId === chat.id) byId("chat-title").textContent = chat.title; renderNonProjectChats(); } } },
        { label: "删除 Chat", danger: true, action: () => { if (!window.confirm("确定删除这个 Chat 吗？")) return; saveNonProjectChats(getNonProjectChats().filter((entry) => entry.id !== chat.id)); if (chatState.nonProjectId === chat.id) startBlankChat(null); else renderNonProjectChats(); } },
      ]); }); item.append(menu); holder.append(item);
    });
  }
  async function loadServerChats() {
    try {
      const body = await requestJson("/api/chat/chats");
      sidebarData.serverChats = body.chats || [];
      renderServerNonProjectChats();
    } catch (_error) {}
  }
  function renderServerNonProjectChats() {
    const holder = byId("nonproject-conversations");
    const chats = sidebarData.serverChats.filter((chat) => !chat.project_id);
    holder.replaceChildren();
    chats.forEach((chat) => {
      const item = document.createElement("div");
      item.className = "conversation-item" + (chatState.chatId === chat.chat_id ? " active" : "");
      item.dataset.chatId = chat.chat_id;
      item.tabIndex = 0;
      const label = document.createElement("span");
      label.className = "conversation-label";
      label.textContent = chat.title;
      item.append(label);
      item.addEventListener("click", () => { openChatById(chat.chat_id, null); });
        const edit = document.createElement("button");
        edit.type = "button";
        edit.textContent = "⋯";
        edit.className = "menu-trigger chat-menu-trigger";
        edit.title = "Chat 操作";
        edit.addEventListener("click", (event) => {
          event.stopPropagation();
          openItemMenu(edit, [
            {
              label: "重命名",
              action: async () => {
                const next = window.prompt("请输入新的 Chat 名称", chat.title);
                if (!next?.trim()) return;
                await requestJson("/api/chat/chats/" + encodeURIComponent(chat.chat_id), {
                  method: "PATCH", body: JSON.stringify({ title: next.trim() }),
                });
                if (chatState.chatId === chat.chat_id) byId("chat-title").textContent = next.trim().slice(0, 12);
                await loadServerChats();
              },
            },
            {
              label: "删除 Chat",
              danger: true,
              action: async () => {
                if (!window.confirm("确定删除这个 Chat 吗？")) return;
                await requestJson("/api/chat/chats/" + encodeURIComponent(chat.chat_id), { method: "DELETE" });
                if (chatState.chatId === chat.chat_id) startBlankChat(null);
                await loadServerChats();
              },
            },
          ]);
        });
        item.append(edit);
        holder.append(item);
      });
      if (!chats.length) holder.innerHTML = '<p class="sidebar-empty">暂无非项目对话</p>';
    applyActiveHighlight();
  }
  function openNonProjectChat(chat) {
    clearMessageToast(); // P055：切换会话清空残留提示
    state.project = null; chatState.projectId = null; chatState.taskId = null; chatState.chatId = chat.chatId || null; chatState.nonProjectId = chat.id; chatState.agentKey = chat.agentKey || "ag01";
    history.pushState({}, "", "/?chat=" + encodeURIComponent(chat.id)); byId("chat-title").textContent = chat.title; updateChatHeader(); chatMessages.replaceChildren();
    if (!(chat.messages || []).length) restoreWelcome();
    else chat.messages.forEach((entry) => entry.role === "assistant" ? appendChatAssistant(entry.content, agentLabels[chatState.agentKey], entry.displayResult || { response_status: "success" }, { animate: false, runTiming: entry.displayResult?.run_timing, runId: entry.agent_run_id }) : appendChatMessage("user", stripAttachmentTail(entry.content), "", entry.attachments || null));
    renderNonProjectChats();
    applyActiveHighlight();
  }
  function createNonProjectChat(firstMessage) {
    const chat = { id: "NPC-" + Date.now() + "-" + Math.random().toString(16).slice(2), title: firstMessage.slice(0, 28) || "新对话", agentKey: chatState.agentKey, messages: [] };
    saveNonProjectChats([chat, ...getNonProjectChats()]); chatState.nonProjectId = chat.id; history.replaceState({}, "", "/?chat=" + encodeURIComponent(chat.id)); byId("chat-title").textContent = chat.title; renderNonProjectChats(); return chat;
  }
  async function ensureServerChat() {
    if (chatState.chatId) return chatState.chatId;
    const body = await requestJson("/api/chat/chats", { method: "POST", body: JSON.stringify({ agent_key: chatState.agentKey, project_id: state.project?.project_id || null, title: compactChatTitle(chatState.agentKey, chatInput.value || "新对话") }) });
    chatState.chatId = body.chat.chat_id;
    chatState.nonProjectId = null;
    history.replaceState({}, "", state.project ? "/project/" + encodeURIComponent(state.project.project_id) + "?chat=" + encodeURIComponent(chatState.chatId) : "/?chat=" + encodeURIComponent(chatState.chatId));
    byId("chat-title").textContent = body.chat.title;
    await Promise.all([loadServerChats(), loadEditableProjectSidebar()]);
    return chatState.chatId;
  }
  async function persistChatMessage(role, content, displayResult = null, attachments = null) {
    if (chatState.chatId) return;
    const attachmentMeta = (Array.isArray(attachments) && attachments.length)
      ? attachments.map((item) => ({ name: String(item?.name || item?.file_name || "附件") }))
      : null;
    if (!chatState.projectId && chatState.nonProjectId) {
      const chats = getNonProjectChats(); const chat = chats.find((entry) => entry.id === chatState.nonProjectId);
      if (chat) { chat.messages = [...(chat.messages || []), { role, content, displayResult, attachments: attachmentMeta || [], agentRunId: displayResult?.run_id || null }].slice(-200); saveNonProjectChats(chats); } // P051：本地消息留存 run_id
      return;
    }
    if (!chatState.projectId || !chatState.taskId) return;
    const body = { role, content };
    if (displayResult && role === "assistant") body.display_result = displayResult;
    if (attachmentMeta && role === "user") body.attachments = attachmentMeta; // P027：随消息持久化附件元数据
    await requestJson(`/api/projects/${encodeURIComponent(chatState.projectId)}/tasks/${encodeURIComponent(chatState.taskId)}/messages`, { method: "POST", body: JSON.stringify(body) });
  }
  async function loadChatHistory() {
    void restoreComposerDraft(); // P043：恢复未发送草稿（文字/附件引用/上下文引用），覆盖所有打开会话的路径
    if (chatState.chatId) {
      const body = await requestJson(`/api/chat/chats/${encodeURIComponent(chatState.chatId)}/messages`);
      chatMessages.replaceChildren();
      if (!(body.messages || []).length) { restoreWelcome(); return; }
      (body.messages || []).forEach((entry) => entry.role === "assistant"
        ? appendChatAssistant(entry.content, agentLabels[entry.source_type] || agentLabels[chatState.agentKey], entry.display_result || { response_status: "success" }, { animate: false, runTiming: entry.display_result?.run_timing, runId: entry.agent_run_id })
        : appendChatMessage("user", stripAttachmentTail(entry.content), "", entry.attachments || entry.display_result?.attachments || null));
      recoverRunningChatRun();
      return;
    }
    if (!chatState.projectId || !chatState.taskId) { restoreWelcome(); return; }
    const body = await requestJson(`/api/projects/${encodeURIComponent(chatState.projectId)}/tasks/${encodeURIComponent(chatState.taskId)}/messages`);
    chatMessages.replaceChildren();
    if (!(body.messages || []).length) { restoreWelcome(); return; }
    (body.messages || []).forEach((entry) => entry.role === "assistant"
      ? appendChatAssistant(entry.content, agentLabels[chatState.agentKey], entry.display_result || { response_status: "success" }, { animate: false, runTiming: entry.display_result?.run_timing, runId: entry.agent_run_id })
      : appendChatMessage("user", stripAttachmentTail(entry.content), "", entry.attachments || entry.display_result?.attachments || null));
  }
  function renderBackgroundRunWait() {
    const backgroundRun = state.backgroundRun;
    if (!backgroundRun?.detail) return;
    const elapsed = Math.floor((Date.now() - backgroundRun.startedAt) / 1000);
    const remaining = backgroundRun.estimate.seconds - elapsed;
    const statusText = backgroundRun.status === "queued" ? "正在排队" : "正在执行";
    const retryTag = Number.isInteger(backgroundRun.attemptNo) && backgroundRun.attemptNo > 1 ? `（重试 #${backgroundRun.attemptNo}）` : "";
    const estimateText = remaining > 0
      ? `预计还需约 ${formatElapsed(remaining)}`
      : "已超过预计时长，仍在等待结果";
    backgroundRun.title.textContent = `${backgroundRun.label} ${statusText}${retryTag}`;
    backgroundRun.detail.textContent = `已等待 ${formatElapsed(elapsed)} · ${estimateText} · ${backgroundRun.estimate.source}`;
  }

  function startBackgroundRunWait(run) {
    if (state.backgroundRun?.runId === run.run_id) {
      state.backgroundRun.status = run.status;
      renderBackgroundRunWait();
      return;
    }
    stopBackgroundRunWait();
    const row = document.createElement("div");
    row.className = "chat-message assistant background-run-row";
    const avatar = document.createElement("div");
    avatar.className = "message-avatar";
    avatar.textContent = "智";
    const bubble = document.createElement("div");
    bubble.className = "message-bubble background-run-bubble";
    const indicator = document.createElement("button");
    indicator.type = "button";
    indicator.className = "run-waiting-indicator";
    indicator.disabled = true;
    indicator.setAttribute("aria-label", "任务正在执行");
    const spinner = document.createElement("span");
    spinner.className = "run-waiting-spinner";
    indicator.append(spinner);
    const copy = document.createElement("div");
    const title = document.createElement("strong");
    const detail = document.createElement("p");
    // F1：过程输出区（可折叠，收到首个增量帧时展开并自动滚动）。
    const streamDetails = document.createElement("details");
    streamDetails.className = "run-stream-details";
    streamDetails.hidden = true;
    const streamSummary = document.createElement("summary");
    streamSummary.textContent = "过程输出";
    const streamBox = document.createElement("pre");
    streamBox.className = "run-stream-box";
    streamDetails.append(streamSummary, streamBox);
    copy.append(title, detail, streamDetails);
    bubble.append(indicator, copy);
    row.append(avatar, bubble);
    chatMessages.append(row);
    chatMessages.scrollTop = chatMessages.scrollHeight;
    state.backgroundRun = {
      runId: run.run_id,
      chatId: chatState.chatId,
      agentKey: run.agent_key,
      label: agentLabels[run.agent_key] || "Agent",
      status: run.status,
      startedAt: runStartedAt(run),
      attemptNo: Number.isInteger(run.attempt_no) ? run.attempt_no : 1,
      estimate: estimateRunDuration(run.agent_key),
      row,
      title,
      detail,
      streamDetails,
      streamBox,
      intervalId: window.setInterval(renderBackgroundRunWait, 1000),
    };
    setSendLoading(true);
    renderBackgroundRunWait();
  }

  function stopBackgroundRunWait(finalRun = null) {
    const backgroundRun = state.backgroundRun;
    if (!backgroundRun) return;
    window.clearInterval(backgroundRun.intervalId);
    backgroundRun.row.remove();
    if (finalRun) rememberRunDuration(finalRun, backgroundRun.startedAt);
    state.backgroundRun = null;
    setSendLoading(false);
  }

  // F1：把一次过程文本增量渲染进等待卡片的"过程输出"区（自动展开与滚动）。
  function appendStreamDelta(text) {
    const backgroundRun = state.backgroundRun;
    if (!backgroundRun?.streamDetails || !backgroundRun.streamBox) return;
    backgroundRun.streamDetails.hidden = false;
    backgroundRun.streamDetails.open = true;
    backgroundRun.streamBox.textContent += text;
    backgroundRun.streamBox.scrollTop = backgroundRun.streamBox.scrollHeight;
  }

  // F1：specialist 流式运行——fetch + ReadableStream 增量读取 SSE；delta 渲染进
  // "过程输出"区，final 帧交回既有终态渲染链路。流中断时运行已落库，轮询兜底恢复。
  async function runSpecialistStream(prompt, attachments) {
    const label = agentLabels[chatState.agentKey] || "Agent";
    const signal = setActiveRequest(label);
    if (!signal) {
      showMessage("已有调用正在处理，请等待完成或取消当前调用。", true);
      return null;
    }
    state.lastRequestWasCancelled = false;
    // P042：等待指示统一由"后台运行卡片"承担（含 F1 过程输出区），不再叠加 thinking 气泡。
    let finalFrame = null;
    try {
      const response = await fetch(`/api/chat/chats/${encodeURIComponent(chatState.chatId)}/run/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: prompt, context_refs: selectedContextRefs(), attachments, execution_target: "specialist" }),
        signal,
      });
      if (!response.ok || !response.body) {
        const errorBody = await response.json().catch(() => ({}));
        const mapped = new Error(errorBody?.errors?.[0]?.error_code || `HTTP_${response.status}`);
        mapped.code = mapped.message;
        throw mapped;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let index;
        while ((index = buffer.indexOf("\n\n")) >= 0) {
          const raw = buffer.slice(0, index).trim();
          buffer = buffer.slice(index + 2);
          if (!raw.startsWith("data:")) continue;
          let frame;
          try { frame = JSON.parse(raw.slice(5).trim()); } catch (_error) { continue; }
          if (frame.type === "start") {
            if (state.activeRequest && frame.run_id) state.activeRequest.runId = frame.run_id; // P053：ESC 真取消需要 runId
            startBackgroundRunWait({ run_id: frame.run_id, agent_key: frame.agent_key, status: "running", started_at: new Date().toISOString(), attempt_no: frame.attempt_no || 1 });
          } else if (frame.type === "delta") {
            appendStreamDelta(frame.text || "");
          } else if (frame.type === "final") {
            finalFrame = frame;
          }
        }
      }
      stopBackgroundRunWait();
      state.pendingComposerDraft = "";
      return finalFrame?.payload || null;
    } catch (error) {
      if (error?.name === "AbortError") {
        state.lastRequestWasCancelled = Boolean(state.activeRequest?.cancelledByUser);
        if (state.activeRequest?.cancelSuppressed) {
          // P053：服务端取消成功——结果丢弃，不启动恢复轮询、不回填。
          showMessage("任务已取消，结果已丢弃。", true);
          stopBackgroundRunWait();
          return null;
        }
        showMessage("本次页面等待已取消；运行仍在后台继续，稍后刷新即可恢复。", true);
      } else {
        showMessage("流式执行中断；运行仍在后台继续，正在恢复对话状态。", true);
      }
      stopBackgroundRunWait();
      recoverRunningChatRun({ refreshWhenSettled: true });
      return null;
    } finally {
      if (typeof stopThinking === "function") stopThinking();
      clearActiveRequest();
      if (state.chatSending) { state.chatSending = false; setSendLoading(false); }
    }
  }

  async function pollBackgroundRun() {
    const backgroundRun = state.backgroundRun;
    if (!backgroundRun || backgroundRun.chatId !== chatState.chatId) return;
    try {
      const body = await requestJson(`/api/chat/chats/${encodeURIComponent(backgroundRun.chatId)}/runs`);
      const run = (body.runs || []).find((item) => item.run_id === backgroundRun.runId);
      if (!run) {
        stopBackgroundRunWait();
        showMessage("未能读取本次运行状态，请刷新页面后在运行记录中核对。", true);
        return;
      }
      if (run.status === "cancelled") {
        // P053：轮询发现运行已被用户取消——显示取消态，不回填结果。
        stopBackgroundRunWait();
        showMessage("任务已取消，结果已丢弃。", true);
        return;
      }
      if (run.status === "queued" || run.status === "running") {
        backgroundRun.status = run.status;
        renderBackgroundRunWait();
        runRecoveryTimer = window.setTimeout(() => { void pollBackgroundRun(); }, 3000);
        return;
      }
      stopBackgroundRunWait(run);
      await loadChatHistory();
      if (state.project) await Promise.all([refreshPendingUpdates(state.project.project_id), refreshProject(state.project.project_id)]);
      showMessage(`${agentLabels[run.agent_key] || "Agent"}已结束，状态：${run.status}。`, run.status === "failed" || run.status === "blocked");
    } catch (_error) {
      runRecoveryTimer = window.setTimeout(() => { void pollBackgroundRun(); }, 3000);
    }
  }

  function recoverRunningChatRun(options = {}) {
    if (runRecoveryTimer) { window.clearTimeout(runRecoveryTimer); runRecoveryTimer = null; }
    if (!chatState.chatId) { stopBackgroundRunWait(); return; }
    requestJson(`/api/chat/chats/${encodeURIComponent(chatState.chatId)}/runs`).then((body) => {
      const running = (body.runs || []).find((run) => run.status === "queued" || run.status === "running");
      if (!running) {
        const shouldRefreshCompletedRun = Boolean(state.backgroundRun) || Boolean(options.refreshWhenSettled);
        stopBackgroundRunWait();
        if (shouldRefreshCompletedRun) void loadChatHistory();
        return;
      }
      startBackgroundRunWait(running);
      showMessage(`${agentLabels[running.agent_key] || "Agent"}正在执行；完成后会自动恢复本次对话。`);
      runRecoveryTimer = window.setTimeout(() => { void pollBackgroundRun(); }, 3000);
    }).catch(() => null);
  }
  function renderExistingTaskMessages() {
    if (chatState.taskId) return;
    if (!chatMessages || !state.tasks.length || chatMessages.querySelector(".chat-message")) return;
    const visibleTasks = (chatState.taskId ? state.tasks.filter((task) => task.id === chatState.taskId) : state.tasks)
      .filter((task) => task.status !== "draft" && task.summary && task.summary !== "暂无摘要。");
    [...visibleTasks].reverse().forEach((task) => appendChatAssistant(task.summary, agentLabels[task.agentKey] || task.agentKey.toUpperCase(), { response_status: task.status }, { animate: false }));
  }
  function updateChatHeader() {
    byId("chat-agent").textContent = agentLabels[chatState.agentKey];
    byId("agent-picker").textContent = agentLabels[chatState.agentKey] + " ▾";
    byId("chat-project").textContent = state.project ? "项目：" + (state.project.project_name || state.project.project_id) : "非项目对话";
    byId("project-info-trigger").classList.toggle("hidden", !state.project);
    if (state.project && byId("chat-title").textContent === "新对话") byId("chat-title").textContent = agentLabels[chatState.agentKey];
    updateStandaloneAg03Panel();
  }
  async function loadStandaloneAg03Projects() {
    const select = byId("standalone-ag03-project");
    if (!select || !byId("standalone-ag03-save-toggle").checked) return;
    select.replaceChildren();
    const placeholder = document.createElement("option"); placeholder.value = ""; placeholder.textContent = "选择保存目标项目"; select.append(placeholder);
    try {
      const body = await requestJson("/api/projects/");
      (body.projects || []).forEach((project) => {
        const option = document.createElement("option");
        option.value = project.project_id;
        option.textContent = project.project_name || "未命名项目";
        select.append(option);
      });
      if (!(body.projects || []).length) placeholder.textContent = "当前没有可保存的项目";
    } catch (_error) {
      placeholder.textContent = "项目列表暂时不可用";
    }
  }
  function updateStandaloneAg03Panel() {
    const panel = byId("standalone-ag03-panel");
    if (!panel || typeof chatState === "undefined") return;
    const show = !state.project && chatState.agentKey === "ag03";
    panel.classList.toggle("hidden", !show);
    updateStandaloneAg03Mode();
  }
  function updateStandaloneAg03Mode() {
    const mode = byId("standalone-ag03-analysis-mode")?.value || "descriptive";
    const hypothesisRequired = byId("standalone-ag03-hypothesis-required");
    const descriptionRequired = byId("standalone-ag03-description-required");
    const note = byId("standalone-ag03-mode-note");
    const isHypothesisValidation = mode === "hypothesis_validation";
    if (hypothesisRequired) hypothesisRequired.textContent = isHypothesisValidation ? "*" : "（选填）";
    if (descriptionRequired) descriptionRequired.textContent = isHypothesisValidation ? "*" : "（选填）";
    if (note) note.textContent = isHypothesisValidation
      ? "假设验证会将本次明确填写的假设和实验说明作为临时请求上下文，不会自动写入项目。"
      : "描述性分析只汇总本次数据，不会判断研究假设。";
  }
  function standaloneAg03Body(prompt) {
    const rawResults = byId("standalone-ag03-results").value.trim();
    if (!rawResults) throw new Error("请填写至少一条结构化结果。");
    let structuredResults;
    try { structuredResults = JSON.parse(rawResults); } catch (_error) { throw new Error("结构化结果必须是有效 JSON 数组。"); }
    if (!Array.isArray(structuredResults) || !structuredResults.length) throw new Error("结构化结果必须是非空 JSON 数组。");
    const invalidRow = structuredResults.find((row) => !row || typeof row !== "object" || Array.isArray(row)
      || !String(row.experiment_id || "").trim() || !String(row.metric_name || "").trim()
      || !Number.isFinite(Number(row.value)));
    if (invalidRow) throw new Error("每条结果必须包含 experiment_id、metric_name 和有限 value。");
    const saveToProject = byId("standalone-ag03-save-toggle").checked;
    const targetProjectId = byId("standalone-ag03-project").value;
    if (saveToProject && !targetProjectId) throw new Error("请选择要暂存建议的目标项目。");
    const analysisMode = byId("standalone-ag03-analysis-mode").value;
    const hypothesis = byId("standalone-ag03-hypothesis").value.trim() || null;
    const experimentDescription = byId("standalone-ag03-description").value.trim() || null;
    if (analysisMode === "hypothesis_validation" && !hypothesis) throw new Error("假设验证需要填写待验证假设。");
    if (analysisMode === "hypothesis_validation" && !experimentDescription) throw new Error("假设验证需要填写实验或比较说明。");
    return {
      session_id: "web-standalone-ag03-" + Date.now(),
      user_query: prompt,
      analysis_mode: analysisMode,
      hypothesis,
      experiment_description: experimentDescription,
      structured_results: structuredResults,
      save_to_project: saveToProject,
      target_project_id: saveToProject ? targetProjectId : null,
      requested_language: "zh-CN",
    };
  }
  function renderComposerContext() {
    const holder = byId("composer-context-chips");
    holder.replaceChildren();
    // P014：chip 带 × 单删；删除动作同步抽屉勾选与按钮状态。
    [...state.selectedContext].forEach((ref) => {
      const chip = document.createElement("span"); chip.className = "context-chip";
      const label = document.createElement("span"); label.className = "chip-label"; label.textContent = ref.replace(/^collection:/, "已确认 ");
      const remove = document.createElement("button"); remove.type = "button"; remove.className = "chip-remove"; remove.textContent = "×"; remove.setAttribute("aria-label", "移除引用 " + ref);
      remove.addEventListener("click", () => {
        state.selectedContext.delete(ref);
        document.querySelectorAll("#memory-items input[type=checkbox]").forEach((input) => { if (input.value === ref) input.checked = false; });
        renderContextSelection();
        updateMemoryApplyButton();
        renderComposerContext();
      });
      chip.append(label, remove);
      holder.append(chip);
    });
    renderAttachmentChips(holder);
    // P026："全部清除"固定在输入框右上角（绝对定位），chips 行内只保留单 chip 与其 ×。
    const composer = byId("chat-composer");
    let clearAll = byId("context-clear-all");
    if (!clearAll && composer) {
      clearAll = document.createElement("button");
      clearAll.type = "button";
      clearAll.id = "context-clear-all";
      clearAll.className = "context-clear-all";
      clearAll.textContent = "全部清除";
      clearAll.addEventListener("click", () => {
        state.selectedContext.clear();
        document.querySelectorAll("#memory-items input[type=checkbox]").forEach((input) => { input.checked = false; });
        renderContextSelection();
        updateMemoryApplyButton();
        renderComposerContext();
        showMessage("已清除本条消息的全部资料引用。");
      });
      composer.append(clearAll);
    }
    if (clearAll) clearAll.classList.toggle("hidden", !state.selectedContext.size);
  }
  function renderAttachmentChips(holder = byId("composer-context-chips")) {
    if (!holder) return;
    // P013：待发送附件预览条（文件名 + 移除 ×）。只重建附件 chips，不影响上下文 chips。
    // P043：附件在选中时即上传，chips 展示上传/失败状态。
    holder.querySelectorAll(".attachment-chip").forEach((node) => node.remove());
    pendingAttachments.forEach((file, index) => {
      const chip = document.createElement("span"); chip.className = "context-chip attachment-chip";
      if (file.parse_status === "failed") chip.classList.add("attachment-chip-failed");
      const statusSuffix = file.parse_status === "uploading" ? "（上传中…）" : (file.parse_status === "failed" ? "（上传失败）" : "");
      const label = document.createElement("span"); label.className = "chip-label"; label.textContent = "附件：" + (file.name || "未命名") + statusSuffix;
      const remove = document.createElement("button"); remove.type = "button"; remove.className = "chip-remove"; remove.textContent = "×"; remove.setAttribute("aria-label", "移除附件 " + (file.name || "未命名"));
      remove.addEventListener("click", () => {
        pendingAttachments.splice(index, 1);
        renderAttachmentChips();
        saveComposerDraft(true); // P043：移除附件即时同步草稿
        showMessage(pendingAttachments.length ? `已移除附件，剩余 ${pendingAttachments.length} 个。` : "已移除全部待发送附件。");
      });
      chip.append(label, remove);
      holder.append(chip);
    });
  }
  function syncAttachmentInputFiles() {
    const input = byId("attachment-input");
    if (!input || typeof DataTransfer === "undefined") return;
    const transfer = new DataTransfer();
    pendingAttachments.forEach((file) => transfer.items.add(file));
    input.files = transfer.files;
  }
  function menuActionErrorText(error) {
    // P003：不再把菜单操作失败吞成通用文案——透出后端错误码/详情/HTTP 状态，
    // 为部署版定因（如删除项目的 DELETE 失败）提供可读线索。
    const code = error?.code || error?.message;
    const parts = [];
    if (code) parts.push(String(code));
    if (error?.detail && error.detail !== code) parts.push(String(error.detail));
    if (Number.isInteger(error?.httpStatus)) parts.push(`HTTP ${error.httpStatus}`);
    return parts.length ? `操作失败：${parts.join("｜")}` : "操作失败，请稍后重试。";
  }
  let activeItemMenu = null;
  function openItemMenu(anchor, items) {
    activeItemMenu?.remove();
    const menu = document.createElement("div"); menu.className = "item-menu";
    items.forEach((item) => { const button = document.createElement("button"); button.type = "button"; button.textContent = item.label; if (item.danger) button.classList.add("danger"); button.addEventListener("click", async () => { menu.remove(); activeItemMenu = null; try { await item.action(); } catch (error) { showMessage(menuActionErrorText(error), true); } }); menu.append(button); });
    document.body.append(menu); const rect = anchor.getBoundingClientRect(); menu.style.left = Math.max(8, rect.right - 150) + "px"; menu.style.top = rect.bottom + 4 + "px"; activeItemMenu = menu;
    window.setTimeout(() => document.addEventListener("click", () => { menu.remove(); activeItemMenu = null; }, { once: true }), 0);
  }
  async function loadProjectSidebar() {
    try {
      const body = await requestJson("/api/projects/"); const holder = byId("project-conversations"); holder.replaceChildren();
      (body.projects || []).forEach((project) => {
        const group = document.createElement("div"); group.className = "conversation-group";
        const title = document.createElement("div"); title.className = "conversation-group-title"; title.textContent = "▾ " + (project.project_name || "未命名项目"); group.append(title);
        const link = document.createElement("button"); link.type = "button"; link.className = "conversation-item"; link.textContent = project.project_name || "打开项目"; link.addEventListener("click", () => openProjectChat(project.project_id)); group.append(link);
        if (chatState.projectId === project.project_id) { title.classList.add("current-project"); link.classList.add("active"); }
        holder.append(group);
      });
      if (!(body.projects || []).length) holder.innerHTML = '<p class="sidebar-empty">暂无项目</p>';
    } catch (_error) { byId("project-conversations").innerHTML = '<p class="sidebar-empty">暂无项目</p>'; }
  }
  async function fetchSidebarData() {
    // P007：拉取侧边栏全量数据并写入缓存，随后重渲染。
    const body = await requestJson("/api/projects/");
    sidebarData.projects = body.projects || [];
    sidebarData.serverChats = (await requestJson("/api/chat/chats").catch(() => ({ chats: [] }))).chats || [];
    const taskEntries = await Promise.all(sidebarData.projects.map(async (project) => {
      try {
        const tasks = await requestJson("/api/projects/" + encodeURIComponent(project.project_id) + "/tasks");
        return [project.project_id, tasks.tasks || []];
      } catch (_error) { return [project.project_id, []]; }
    }));
    sidebarData.tasksByProject = Object.fromEntries(taskEntries);
    sidebarData.loaded = true;
    renderEditableSidebar();
  }
  function renderEditableSidebar() {
    const holder = byId("project-conversations"); holder.replaceChildren();
    for (const project of sidebarData.projects) {
      const group = document.createElement("div"); group.className = "conversation-group"; group.dataset.projectId = project.project_id;
      const title = document.createElement("div"); title.className = "conversation-group-title";
      const titleLabel = document.createElement("span"); titleLabel.className = "project-title-label"; titleLabel.textContent = "▾ " + (project.project_name || "未命名项目"); title.append(titleLabel);
      title.addEventListener("click", () => openProjectChat(project.project_id));
      const rename = document.createElement("button"); rename.type = "button"; rename.className = "menu-trigger"; rename.textContent = "⋯"; rename.title = "项目操作";
      rename.addEventListener("click", (event) => { event.stopPropagation(); openItemMenu(rename, [{ label: "重命名", action: async () => { const next = window.prompt("请输入新的项目名称", project.project_name || ""); if (next && next.trim() && next.trim() !== project.project_name) { await requestJson("/api/projects/" + encodeURIComponent(project.project_id) + "/name", { method: "PATCH", body: JSON.stringify({ project_name: next.trim() }) }); showMessage("项目名称已更新。"); project.project_name = next.trim(); renderEditableSidebar(); } } }, { label: "删除项目", danger: true, action: async () => { if (window.confirm("删除项目后其中的任务和资料也会被删除，确定继续吗？")) { await requestJson("/api/projects/" + encodeURIComponent(project.project_id), { method: "DELETE" }); showMessage("项目已删除。"); sidebarData.projects = sidebarData.projects.filter((entry) => entry.project_id !== project.project_id); delete sidebarData.tasksByProject[project.project_id]; if (chatState.projectId === project.project_id) window.location.assign("/"); else renderEditableSidebar(); } } }]); });
      const add = document.createElement("button"); add.type = "button"; add.className = "project-add-trigger"; add.textContent = "+"; add.title = "新建 Chat";
      add.addEventListener("click", (event) => { event.stopPropagation(); startBlankChat(project.project_id); });
      title.append(add, rename); group.append(title);
      (sidebarData.tasksByProject[project.project_id] || []).forEach((task) => {
        const item = document.createElement("div"); item.className = "conversation-item"; item.dataset.taskId = task.task_id; item.tabIndex = 0; const key = "zhiyan-chat-task-title:" + task.task_id; const label = localStorage.getItem(key) || compactChatTitle(task.agent_key, task.task_prompt); const labelNode = document.createElement("span"); labelNode.className = "conversation-label"; labelNode.textContent = label; item.append(labelNode); item.addEventListener("click", () => openProjectChat(project.project_id, task));
        const edit = document.createElement("button"); edit.type = "button"; edit.textContent = "⋯"; edit.className = "menu-trigger chat-menu-trigger"; edit.addEventListener("click", (event) => { event.stopPropagation(); openItemMenu(edit, [{ label: "重命名", action: () => { const next = window.prompt("请输入新的 Chat 名称", label); if (next && next.trim()) { const compactName = next.trim().slice(0, 12); localStorage.setItem(key, compactName); labelNode.textContent = compactName; if (chatState.taskId === task.task_id) byId("chat-title").textContent = compactName; } } }, { label: "删除 Chat", danger: true, action: async () => { if (!window.confirm("确定删除这个 Chat 吗？")) return; try { await requestJson("/api/projects/" + encodeURIComponent(project.project_id) + "/tasks/" + encodeURIComponent(task.task_id), { method: "DELETE" }); sidebarData.tasksByProject[project.project_id] = (sidebarData.tasksByProject[project.project_id] || []).filter((entry) => entry.task_id !== task.task_id); item.remove(); if (chatState.taskId === task.task_id) startBlankChat(chatState.projectId || null); /* P059：删除当前会话时清空聊天区，避免残留 */ applyActiveHighlight(); showMessage("Chat 已删除。"); } catch (_error) { showMessage("Chat 删除失败。", true); } } }]); }); item.append(edit); group.append(item);
      });
      sidebarData.serverChats.filter((chat) => chat.project_id === project.project_id).forEach((chat) => {
        const item = document.createElement("div"); item.className = "conversation-item"; item.dataset.chatId = chat.chat_id; item.tabIndex = 0;
        const labelNode = document.createElement("span"); labelNode.className = "conversation-label"; labelNode.textContent = chat.title; item.append(labelNode);
        // P007：点击改为本地切换，不再 window.location.assign 整页导航。
        item.addEventListener("click", () => { openProjectServerChat(project, chat); });
        const edit = document.createElement("button"); edit.type = "button"; edit.textContent = "⋯"; edit.className = "menu-trigger chat-menu-trigger";
        edit.addEventListener("click", (event) => { event.stopPropagation(); openItemMenu(edit, [{ label: "重命名", action: async () => { const next = window.prompt("请输入新的 Chat 名称", chat.title); if (next?.trim()) { await requestJson("/api/chat/chats/" + encodeURIComponent(chat.chat_id), { method: "PATCH", body: JSON.stringify({ title: next.trim() }) }); chat.title = next.trim(); labelNode.textContent = chat.title; if (chatState.chatId === chat.chat_id) byId("chat-title").textContent = chat.title; } } }, { label: "删除 Chat", danger: true, action: async () => { if (window.confirm("确定删除这个 Chat 吗？")) { await requestJson("/api/chat/chats/" + encodeURIComponent(chat.chat_id), { method: "DELETE" }); sidebarData.serverChats = sidebarData.serverChats.filter((entry) => entry.chat_id !== chat.chat_id); if (chatState.chatId === chat.chat_id) startBlankChat(null); /* P059：删除当前会话时清空聊天区 */ renderEditableSidebar(); renderServerNonProjectChats(); } } }]); });
        item.append(edit); group.append(item);
      });
      holder.append(group);
    }
    if (!sidebarData.projects.length) holder.innerHTML = '<p class="sidebar-empty">暂无项目</p>';
    applyActiveHighlight();
  }
  async function loadEditableProjectSidebar() {
    // P007：缓存优先——命中则立即渲染并后台静默刷新；未命中才同步拉取。
    if (sidebarData.loaded) {
      renderEditableSidebar();
      void fetchSidebarData().catch(() => null);
      return;
    }
    try { await fetchSidebarData(); } catch (_error) {}
  }
  function openMemoryDrawer() { const drawer = byId("memory-sidebar"); renderActiveMemoryTab(); drawer.classList.add("open"); drawer.setAttribute("aria-hidden", "false"); byId("drawer-backdrop").classList.remove("hidden"); }
  function closeMemoryDrawer() {
    const drawer = byId("memory-sidebar");
    // P016：先把焦点移出抽屉再声明 aria-hidden，避免浏览器拦截"隐藏元素的后代
    // 持焦点"（Chrome 120+ 的 Blocked aria-hidden 警告，焦点落在 button#memory-apply 上）。
    // 优先把焦点还给打开抽屉的按钮；按钮处于禁用态（任务运行中）时退化为 blur()。
    if (drawer.contains(document.activeElement)) {
      const trigger = byId("memory-button");
      if (trigger && !trigger.disabled) trigger.focus();
      else document.activeElement.blur();
    }
    drawer.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
    byId("drawer-backdrop").classList.add("hidden");
  }
  const welcomeTemplate = byId("chat-welcome")?.cloneNode(true);
  function bindWelcomeCards() {
    document.querySelectorAll("#chat-welcome [data-starter]").forEach((button) => button.addEventListener("click", () => chooseWelcomeAgent(button.dataset.agent || "ag01", button.dataset.starter)));
  }
  function restoreWelcome() {
    chatMessages.replaceChildren(welcomeTemplate?.cloneNode(true));
    bindWelcomeCards();
  }
  function startBlankChat(projectId = null) {
    clearMessageToast(); // P055：切换会话清空残留提示
    chatState.projectId = projectId;
    chatState.taskId = null;
    chatState.chatId = null;
    chatState.nonProjectId = null;
    if (!projectId) state.project = null;
    chatState.agentKey = "ag01";
    history.pushState({}, "", projectId ? "/project/" + encodeURIComponent(projectId) : "/");
    restoreWelcome();
    updateChatHeader();
    chatInput.value = "";
    chatInput.focus();
    updateSendButtonState();
    if (projectId && (!state.project || state.project.project_id !== projectId)) refreshProject(projectId).then(() => refreshPendingUpdates(projectId)).catch(() => showMessage("项目加载失败或无权访问。", true));
  }
  async function chooseWelcomeAgent(agentKey, starter) {
    chatState.agentKey = agentKey;
    updateChatHeader();
    chatInput.value = starter || "";
    chatInput.dispatchEvent(new Event("input"));
    chatInput.focus();
  }
  byId("memory-trigger").addEventListener("click", openMemoryDrawer); byId("memory-button").addEventListener("click", openMemoryDrawer); byId("memory-close").addEventListener("click", closeMemoryDrawer); byId("memory-cancel").addEventListener("click", closeMemoryDrawer); byId("drawer-backdrop").addEventListener("click", closeMemoryDrawer);
  document.querySelectorAll("[data-memory-tab]").forEach((button) => button.addEventListener("click", () => { state.memoryTab = button.dataset.memoryTab || "project"; renderActiveMemoryTab(); }));
  byId("memory-apply").addEventListener("click", () => { renderComposerContext(); closeMemoryDrawer(); showMessage(state.selectedContext.size ? ("已应用 " + state.selectedContext.size + " 项资料。") : "已清除本条消息的资料选择。"); });
  byId("standalone-ag03-save-toggle").addEventListener("change", async () => {
    const enabled = byId("standalone-ag03-save-toggle").checked;
    const select = byId("standalone-ag03-project");
    select.disabled = !enabled;
    if (enabled) await loadStandaloneAg03Projects();
    else { select.replaceChildren(); const option = document.createElement("option"); option.value = ""; option.textContent = "先勾选保存到项目"; select.append(option); }
  });
  byId("standalone-ag03-analysis-mode").addEventListener("change", updateStandaloneAg03Mode);
  byId("confirm-selected-pending").addEventListener("click", () => { void confirmSelectedPendingUpdates(); });
  byId("sidebar-toggle").addEventListener("click", () => {
    const sidebar = byId("app-sidebar");
    const collapsed = sidebar.classList.toggle("collapsed");
    const toggle = byId("sidebar-toggle");
    toggle.setAttribute("aria-label", collapsed ? "展开侧栏" : "收起侧栏");
    toggle.textContent = collapsed ? "☰" : "‹";
  });
  bindWelcomeCards();
  byId("new-chat").addEventListener("click", () => startBlankChat(null));
  byId("new-project-link").addEventListener("click", openNewProjectModal);
  function startThinking(label) {
    if (!chatMessages || state.thinkingRow) return;
    const row = document.createElement("div"); row.className = "chat-message assistant thinking-row";
    const avatar = document.createElement("div"); avatar.className = "message-avatar"; avatar.textContent = "智";
    const bubble = document.createElement("div"); bubble.className = "message-bubble thinking-bubble";
    [0, 1, 2].forEach(() => { const dot = document.createElement("span"); bubble.append(dot); });
    const detail = document.createElement("em"); bubble.append(detail);
    const startedAt = Date.now();
    const updateElapsed = () => {
      const elapsed = Math.floor((Date.now() - startedAt) / 1000);
      const minutes = String(Math.floor(elapsed / 60)).padStart(2, "0");
      const seconds = String(elapsed % 60).padStart(2, "0");
      detail.textContent = `${label}正在处理中 · 已等待 ${minutes}:${seconds} · ${agentWaitHints[label] || "请耐心等待。"}`;
    };
    updateElapsed();
    const intervalId = window.setInterval(updateElapsed, 1000);
    row.append(avatar, bubble); chatMessages.append(row); chatMessages.scrollTop = chatMessages.scrollHeight;
    state.thinkingRow = { row, intervalId };
  }
  function stopThinking() {
    if (!state.thinkingRow) return;
    window.clearInterval(state.thinkingRow.intervalId);
    state.thinkingRow.row.remove();
    state.thinkingRow = null;
  }
  byId("logout").addEventListener("click", () => byId("logout-modal").classList.remove("hidden"));
  // P040：使用指南入口——占位骨架模态，后续填充正式文档。
  byId("guide-button").addEventListener("click", openGuideModal);

  // P040 升级：使用指南弹窗——读取本地托管文档渲染全文，目录自动生成并支持章节跳转；
  // 文档加载失败时降级为原占位骨架。
  const GUIDE_DOC_URL = "/static/guide/USER_GUIDE_zh-CN.md";
  function renderGuideFallback(panel) {
    const sections = [
      ["快速开始", "新建项目 → 填写项目资料 → 上传文献 → 在对应 Agent 中用自然语言描述任务。"],
      ["三案例演示流程", "案例 A：研究洞察 → 实验设计 → 结果验证 → 学术产出；案例 B/C 的分步操作说明。"],
      ["ProjectMemory 与证据链", "待确认建议 → 用户确认 → 项目知识 → 可引用/可作废；每条结论可溯源到 FILE-* 与页码。"],
      ["常见问题", "Agent 与 Spark 的路由分工、公式渲染、产物导出与失败重试等使用问题。"],
    ];
    sections.forEach(([title, hint]) => {
      const section = document.createElement("section");
      section.className = "guide-section";
      const h3 = document.createElement("h3");
      h3.textContent = title;
      const placeholder = document.createElement("p");
      placeholder.className = "guide-placeholder";
      placeholder.textContent = "内容建设中";
      const hintLine = document.createElement("p");
      hintLine.className = "guide-hint";
      hintLine.textContent = hint;
      section.append(h3, placeholder, hintLine);
      panel.append(section);
    });
  }
  function openGuideModal() {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop evidence-panel-backdrop";
    backdrop.id = "guide-modal";
    const panel = document.createElement("div");
    panel.className = "profile-modal guide-panel";
    const header = document.createElement("div");
    header.className = "profile-modal-header";
    const headingBox = document.createElement("div");
    const heading = document.createElement("h2");
    heading.textContent = "使用指南";
    const subtitle = document.createElement("p");
    subtitle.textContent = "智研工坊 · 从上传文献到论文产出的完整流程";
    headingBox.append(heading, subtitle);
    const close = document.createElement("button");
    close.type = "button";
    close.className = "icon-button";
    close.textContent = "×";
    close.setAttribute("aria-label", "关闭使用指南");
    close.addEventListener("click", () => backdrop.remove());
    header.append(headingBox, close);
    panel.append(header);
    const body = document.createElement("div");
    body.className = "guide-body";
    const nav = document.createElement("nav");
    nav.className = "guide-nav";
    nav.setAttribute("aria-label", "指南目录");
    const content = document.createElement("div");
    content.className = "guide-content typed-content";
    const loading = document.createElement("p");
    loading.className = "guide-hint";
    loading.textContent = "正在加载指南内容…";
    content.append(loading);
    body.append(nav, content);
    panel.append(body);
    backdrop.append(panel);
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) backdrop.remove(); });
    document.body.append(backdrop);
    fetch(GUIDE_DOC_URL)
      .then((response) => { if (!response.ok) throw new Error("HTTP " + response.status); return response.text(); })
      .then((markdown) => {
        content.innerHTML = renderRichMarkdown(markdown);
        const headings = content.querySelectorAll("h1, h2");
        const navList = document.createElement("ol");
        navList.className = "guide-nav-list";
        headings.forEach((heading, index) => {
          heading.id = "guide-sec-" + index;
          const item = document.createElement("li");
          const link = document.createElement("a");
          link.href = "#guide-sec-" + index;
          link.textContent = heading.textContent;
          link.addEventListener("click", (event) => {
            event.preventDefault();
            nav.querySelectorAll(".guide-nav-active").forEach((node) => node.classList.remove("guide-nav-active"));
            item.classList.add("guide-nav-active");
            heading.scrollIntoView({ behavior: "smooth", block: "start" });
          });
          item.append(link);
          navList.append(item);
        });
        nav.append(navList);
        loading.remove();
      })
      .catch((_error) => {
        content.innerHTML = "";
        nav.innerHTML = "";
        renderGuideFallback(panel);
      });
  }
  byId("logout-cancel").addEventListener("click", () => byId("logout-modal").classList.add("hidden"));
  byId("logout-confirm").addEventListener("click", async () => { document.body.classList.add("signed-out"); await requestJson("/api/auth/logout", { method: "POST" }).catch(() => null); window.setTimeout(() => window.location.assign("/login"), 220); });
  byId("attach-button").addEventListener("click", () => byId("attachment-input").click());
  // P043：选择即上传——文件选中后立即换取 file_id（草稿可持久化、发送免重复上传）。
  byId("attachment-input").addEventListener("change", async () => {
    const files = [...(byId("attachment-input").files || [])];
    byId("attachment-input").value = ""; // 允许再次选择同一文件
    if (!files.length) { showMessage("已取消附件选择。"); return; }
    if (!chatState.projectId) { showMessage("请先创建或打开项目，再上传研究文件。", true); return; }
    for (const file of files) {
      const placeholder = { file_id: "", name: file.name, mime_type: file.type || "", parse_status: "uploading" };
      pendingAttachments.push(placeholder);
      renderAttachmentChips();
      try {
        const form = new FormData();
        form.append("file", file, file.name);
        form.append("purpose", "project_material");
        const response = await fetch(`/api/projects/${encodeURIComponent(chatState.projectId)}/files`, { method: "POST", body: form });
        let body = {};
        try { body = await response.json(); } catch (_error) { /* 使用下方稳定文案 */ }
        if (!response.ok || !body.file) throw new Error(body.message || body.error || "文件上传失败。");
        Object.assign(placeholder, {
          file_id: body.file.file_id,
          name: body.file.file_name || file.name,
          mime_type: body.file.mime_type || file.type || "",
          parse_status: body.file.parse_status || "parsed",
          parsed: body.file.parsed || null,
        });
        registerAttachmentForMappingInference(placeholder, body.file); // P050：附件解析完成后尝试推断 AG03 字段映射
        showMessage(`已上传附件：${placeholder.name}`);
      } catch (error) {
        placeholder.parse_status = "failed";
        showMessage(`${file.name} 上传失败：${error.message || "请重试"}`, true);
      }
      renderAttachmentChips();
      updateSendButtonState();
    }
    saveComposerDraft(true);
  });
  byId("scroll-to-memory").addEventListener("click", openMemoryDrawer);
  chatInput.addEventListener("input", () => {
    chatInput.style.height = "auto";
    chatInput.style.height = Math.min(chatInput.scrollHeight, 180) + "px";
    updateSendButtonState();
    saveComposerDraft(); // P043：输入内容 debounce 持久化
  });
  // P021：页面初始无正文时发送按钮即为置灰状态。
  updateSendButtonState();
  chatInput.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); byId("chat-composer").requestSubmit(); } });
  byId("send-message").addEventListener("click", (event) => {
    if (!state.activeRequest) return;
    event.preventDefault();
    cancelActiveRequest();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !state.activeRequest) return;
    event.preventDefault();
    cancelActiveRequest();
  });
  byId("chat-composer").addEventListener("submit", async (event) => {
    event.preventDefault();
    let prompt = chatInput.value.trim();
    if (!prompt) {
      // P021：不再静默返回——附件与勾选资料不能替代任务指令正文。
      showMessage("请先输入内容（附件与勾选资料不能替代任务指令）", true);
      updateSendButtonState();
      return;
    }
    if (state.chatSending || state.backgroundRun) return;
    // P050：AG03 已确认的字段映射自动附加（等效手写映射段；不覆盖用户已有的映射段）。
    if (chatState.agentKey === "ag03" && state.ag03MappingConfirmed && state.ag03Mapping?.mapping && !/结果字段映射\s*[：:]/.test(prompt)) { // P060：仅匹配真实映射段（避免 demo_only 文案里的"字段映射"误触发）
      prompt += `\n\n结果字段映射：${formatMappingSegment(state.ag03Mapping.mapping)}`;
    }
    let standaloneRequest = null;
    if (!state.project && chatState.agentKey === "ag03") {
      try { standaloneRequest = standaloneAg03Body(prompt); }
      catch (error) { showMessage(error.message || "请检查 AG03 独立验证输入。", true); return; }
    }
    state.pendingComposerDraft = prompt;
    state.chatSending = true; setSendLoading(true);
    let attachments = [];
    try { attachments = await readPendingAttachments(); } catch (error) { showMessage(error.message || "附件上传失败，请确认文件格式后重试。", true); state.chatSending = false; setSendLoading(false); return; }
    const displayPrompt = attachments.length ? `${prompt}\n\n附件：${attachments.map((item) => item.name).join("、")}` : prompt;
    // An independent AG03 run does not write AgentTrace or ProjectMemory, but
    // it is still a user-visible conversation.  Create its ordinary server
    // Chat before invoking AG03 so a refresh can restore the visible exchange.
    try { await ensureServerChat(); } catch (_error) { showMessage("Chat 创建失败，请稍后重试。", true); state.chatSending = false; setSendLoading(false); return; }
    if (state.project && !chatState.taskId && !chatState.chatId) {
      const task = await createWorkspaceTask(chatState.agentKey, prompt);
      if (!task?.task_id) { showMessage("Chat 创建失败，请稍后重试。", true); state.chatSending = false; setSendLoading(false); return; }
      chatState.taskId = task.task_id;
      history.replaceState({}, "", "/project/" + encodeURIComponent(state.project.project_id) + "?task=" + encodeURIComponent(task.task_id));
      await loadEditableProjectSidebar();
    }
    appendChatMessage("user", prompt, "", attachments.length ? attachments : null); chatInput.value = ""; chatInput.style.height = "auto"; updateSendButtonState();
    try { await persistChatMessage("user", displayPrompt, null, attachments); } catch (_error) { showMessage("消息保存失败，请稍后重试。", true); }
    byId("task-prompt").value = prompt; byId("agent-selector").value = chatState.agentKey;
    pendingAttachments = []; byId("attachment-input").value = ""; renderAttachmentChips(); clearComposerDraft();
    // P050：附件已随消息送出，映射提示随之收起（避免对下一批无关附件误用）。
    state.ag03Mapping = null;
    state.ag03MappingConfirmed = false;
    renderMappingSuggestion();
    if (standaloneRequest) {
      standaloneRequest.chat_id = chatState.chatId;
      const body = await runAgentRequest("AG03 独立验证", "/api/projects/standalone-agent-runs/ag03", { method: "POST", body: JSON.stringify(standaloneRequest) });
      if (body) {
        const content = body.summary_text || "AG03 独立结果验证已处理。";
        appendChatAssistant(content, "AG03 独立验证", body);
        await persistChatMessage("assistant", content, body);
        byId("standalone-ag03-results").value = "";
        byId("standalone-ag03-hypothesis").value = "";
        byId("standalone-ag03-description").value = "";
        if (!body.save_to_project) showMessage("独立结果验证已完成；本次未写入项目。", false);
      } else if (!state.lastRequestWasCancelled) {
        const content = "AG03 独立结果验证未完成，请检查输入后重试。";
        appendChatMessage("assistant", content, "AG03 独立验证");
        await persistChatMessage("assistant", content).catch(() => null);
      }
      return;
    }
    const specialist = shouldRunSpecialist(chatState.agentKey, prompt);
    const target = specialist ? "specialist" : "spark";
    // F1：specialist 走流式端点（增量过程输出）；Spark 保持同步 /run（行为不变）。
    let body;
    if (specialist) {
      body = await runSpecialistStream(prompt, attachments);
    } else {
      // P049：跨 Agent 任务识别——命中其他 Agent 特征时给出切换确认，不做静默降级。
      const crossAgent = detectCrossAgentTask(chatState.agentKey, prompt);
      if (crossAgent) {
        const decision = await confirmCrossAgentTask(crossAgent);
        if (decision === "switch" && state.project) {
          // 复用项目内"指定 Agent 运行"既有链路（自带渲染、落库与待确认卡片刷新）。
          chatState.agentKey = crossAgent;
          byId("agent-selector").value = crossAgent;
          updateChatHeader();
          await runProjectLinkedSpecialist(crossAgent, prompt);
          state.chatSending = false; setSendLoading(false);
          return;
        }
        if (decision === "switch" && !state.project) {
          showMessage(`「${agentLabels[crossAgent] || crossAgent}」需要项目环境；当前为非项目对话，已按问答处理。`, true);
        }
      }
      body = await runAgentRequest("Spark Ultra", `/api/chat/chats/${encodeURIComponent(chatState.chatId)}/run`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: prompt, context_refs: selectedContextRefs(), attachments, execution_target: target }) });
    }
    if (body) {
      if (target === "spark") {
        if (body.error) {
          const failureText = sparkFailureLabel(body);
          showMessage(`${failureText}，请稍后重试。`, true);
          // Keep failures visible in the conversation instead of hiding them only
          // in the transient status banner.  The backend allow-lists the category
          // and status; no provider response body is rendered or persisted here.
          appendChatMessage("assistant", `${failureText}。`, "Spark Ultra · 未完成");
        } else {
          const content = body.content;
          if (typeof content !== "string" || !content.trim()) {
            showMessage("Spark 未返回可用内容，请查看请求状态后重试。", true);
          } else {
            appendChatAssistant(content, "Spark Ultra", { response_status: "success" }, { runTiming: body.run_timing });
          }
        }
      } else {
        const content = body.summary_text || "专业 Agent 已返回结构化结果。";
        appendChatAssistant(content, agentLabels[chatState.agentKey], body, { runTiming: body.run_timing || body.display_result?.run_timing });
        if (body.response_status === "queued") recoverRunningChatRun({ refreshWhenSettled: true });
        if (state.project) { await refreshPendingUpdates(state.project.project_id); await refreshProject(state.project.project_id); }
      }
    } else if (!state.lastRequestWasCancelled) {
      const content = "消息处理失败，请稍后重试。";
      appendChatMessage("assistant", content, target === "spark" ? "Spark Ultra" : agentLabels[chatState.agentKey]);
    }
  });
  const savedTitle = localStorage.getItem("zhiyan-chat-title:" + (chatState.projectId || "default"));
  if (savedTitle) byId("chat-title").textContent = savedTitle;
  const pendingAgent = sessionStorage.getItem("zhiyan-pending-agent");
  if (pendingAgent && agentLabels[pendingAgent]) { chatState.agentKey = pendingAgent; sessionStorage.removeItem("zhiyan-pending-agent"); }
  loadEditableProjectSidebar(); renderNonProjectChats(); loadServerChats(); updateChatHeader(); renderComposerContext(); renderExistingTaskMessages();
  if (chatState.chatId) {
    // P007：首次进入 ?chat= URL 的恢复逻辑与本地切换共用 openChatById。
    openChatById(chatState.chatId);
  } else if (chatState.nonProjectId) {
    const initialChat = getNonProjectChats().find((chat) => chat.id === chatState.nonProjectId);
    if (initialChat) openNonProjectChat(initialChat); else startBlankChat(null);
  }
})();
