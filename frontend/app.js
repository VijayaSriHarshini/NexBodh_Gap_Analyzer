/* Nexbodh — Private Student Learning Gap Analyzer SPA (Silent Backend Auto-Logout) */

(function () {
  const TOKEN_KEY = "nexbodh_session_token";
  const FIXED_TIMEOUT_SECS = 600; // Backend enforces 10-minute inactivity expiry when Remember Me is unchecked
  const HEARTBEAT_THROTTLE_MS = 25000;

  function getStoredToken() {
    try {
      return sessionStorage.getItem(TOKEN_KEY) || localStorage.getItem(TOKEN_KEY) || "";
    } catch (_) {
      return "";
    }
  }

  function saveStoredToken(token, rememberMe) {
    try {
      sessionStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(TOKEN_KEY);
      if (rememberMe) {
        localStorage.setItem(TOKEN_KEY, token);
      } else {
        sessionStorage.setItem(TOKEN_KEY, token);
      }
    } catch (_) {}
  }

  function clearStoredToken() {
    try {
      sessionStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(TOKEN_KEY);
    } catch (_) {}
  }

  const state = {
    token: getStoredToken(),
    student: null,
    session: null,
    expiresAtMs: 0,
    lastHeartbeatMs: 0,
    sessionCheckTimer: null,
    view: "analyzer",
    curriculum: null,
    report: null,
    resources: [],
    mapFilter: "all",
    simulatedSubjects: {},
    streak: 0,
    activeQuiz: null,
    quizIdx: 0,
    quizAnswers: [],
    quizStartedAt: null,
    universities: [],
    syllabusDraft: null,
    deferredInstallPrompt: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    return String(name || "S")
      .split(/\s+/)
      .slice(0, 2)
      .map((w) => w[0]?.toUpperCase() || "")
      .join("") || "S";
  }

  function syncSessionTimer(sessionInfo) {
    state.session = sessionInfo || { timeout_seconds: FIXED_TIMEOUT_SECS, remaining_seconds: FIXED_TIMEOUT_SECS };
    const rem = Math.max(0, Number(state.session.remaining_seconds ?? FIXED_TIMEOUT_SECS));
    state.expiresAtMs = Date.now() + rem * 1000;
  }

  function startSessionTicker() {
    stopSessionTicker();
    // Silently confirm expiry with backend without showing any countdown UI to the user
    state.sessionCheckTimer = setInterval(() => {
      if (!state.token || !state.expiresAtMs) return;
      if (Date.now() >= state.expiresAtMs) {
        fetch("/api/auth/me", { headers: { Authorization: `Bearer ${state.token}` } })
          .then((res) => {
            if (res.status === 401) {
              performLogout("Your session expired due to inactivity. Please sign in again.");
              return null;
            }
            return res.json();
          })
          .then((data) => {
            if (data?.session) syncSessionTimer(data.session);
          })
          .catch(() => {});
      }
    }, 10000);
  }

  function stopSessionTicker() {
    if (state.sessionCheckTimer) {
      clearInterval(state.sessionCheckTimer);
      state.sessionCheckTimer = null;
    }
  }

  function registerUserActivity() {
    if (!state.token) return;
    const now = Date.now();
    if (now - state.lastHeartbeatMs < HEARTBEAT_THROTTLE_MS) return;
    state.lastHeartbeatMs = now;

    fetch("/api/auth/heartbeat", {
      method: "POST",
      headers: { Authorization: `Bearer ${state.token}` },
    })
      .then((res) => {
        if (res.status === 401) {
          performLogout("Your session expired due to inactivity. Please sign in again.");
          return null;
        }
        return res.json();
      })
      .then((data) => {
        if (data?.session) syncSessionTimer(data.session);
      })
      .catch(() => {});
  }

  let _pwConfirmResolver = null;

  function askPasswordConfirm(title, description, confirmLabel = "Verify & Continue") {
    return new Promise((resolve) => {
      const backdrop = $("#pw-confirm-backdrop");
      const input = $("#pw-confirm-input");
      const errBox = $("#pw-confirm-error");
      const submitBtn = $("#pw-confirm-submit");
      if (!backdrop || !input) {
        resolve(null);
        return;
      }
      $("#pw-confirm-title").textContent = title || "Confirm Password";
      $("#pw-confirm-desc").textContent = description || "Re-enter your account password to continue this sensitive action.";
      submitBtn.textContent = confirmLabel;
      submitBtn.disabled = false;
      input.value = "";
      input.type = "password";
      const toggleBtn = backdrop.querySelector(".pw-toggle-btn");
      if (toggleBtn) toggleBtn.textContent = "Show";
      errBox.textContent = "";
      errBox.classList.add("hidden");
      backdrop.classList.remove("hidden");
      _pwConfirmResolver = resolve;
      setTimeout(() => input.focus(), 40);
    });
  }

  function closePasswordConfirm(result = null) {
    const backdrop = $("#pw-confirm-backdrop");
    if (backdrop) backdrop.classList.add("hidden");
    if (_pwConfirmResolver) {
      const r = _pwConfirmResolver;
      _pwConfirmResolver = null;
      r(result);
    }
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    if (state.token) {
      headers.Authorization = `Bearer ${state.token}`;
    }
    const res = await fetch(path, { ...opts, headers });
    const skipAutoLogout =
      path.startsWith("/api/auth/login") ||
      path.startsWith("/api/auth/register") ||
      path.startsWith("/api/auth/verify-password") ||
      path.startsWith("/api/auth/account");
    if (res.status === 401 && state.token && !skipAutoLogout) {
      let msg = "Your session expired due to inactivity. Please sign in again.";
      try {
        const err = await res.json();
        msg = err.detail || msg;
      } catch (_) {}
      performLogout(msg);
      throw new Error(msg);
    }
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try {
        const err = await res.json();
        msg = err.detail || err.message || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  async function downloadWithAuth(path, fallbackName) {
    try {
      const headers = { Authorization: `Bearer ${state.token}` };
      if (path.startsWith("/api/me/export")) {
        const pw = await askPasswordConfirm(
          "Confirm Data Export",
          "Re-enter your account password to export your private report.",
          "Verify & Export"
        );
        if (!pw) return;
        headers["X-Confirm-Password"] = pw;
      }
      const res = await fetch(path, { headers });
      if (res.status === 401) {
        performLogout("Your session expired due to inactivity. Please sign in again.");
        return;
      }
      if (!res.ok) {
        let msg = "Export failed.";
        try {
          const err = await res.json();
          msg = err.detail || msg;
        } catch (_) {}
        throw new Error(msg);
      }
      const blob = await res.blob();
      const disp = res.headers.get("Content-Disposition") || "";
      const match = disp.match(/filename="([^"]+)"/);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = match ? match[1] : fallbackName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(err.message, true);
    }
  }

  function toast(msg, isError = false) {
    const box = $("#toast-container");
    const el = document.createElement("div");
    el.className = `toast${isError ? " error" : ""}`;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 220);
    }, 3200);
  }

  function statusBadge(status) {
    if (status === "Critical Gap" || status === "At Risk") return `<span class="badge badge-risk">${esc(status)}</span>`;
    if (status === "Needs Review" || status === "Needs Focus") return `<span class="badge badge-warn">${esc(status)}</span>`;
    if (status === "Not Assessed") return `<span class="badge badge-neutral">Not Assessed</span>`;
    return `<span class="badge badge-good">${esc(status)}</span>`;
  }

  function clearWorkspaceDOM() {
    state.activeQuiz = null;
    state.quizIdx = 0;
    state.quizAnswers = [];
    state.streak = 0;
    state.mapFilter = "all";
    state.simulatedSubjects = {};
    $("#practice-streak-val").textContent = "0";
    $("#practice-launcher").classList.remove("hidden");
    $("#quiz-stage").classList.add("hidden");
    $("#quiz-stage").innerHTML = "";
    $("#quiz-summary-stage").classList.add("hidden");
    $("#quiz-summary-stage").innerHTML = "";
    $("#topic-mastery-map").innerHTML = "";
    $("#interactive-checklist").innerHTML = "";
    $("#resources-grid").innerHTML = "";
    $("#student-history-table").innerHTML = "";
    $("#progress-strengths-chips").innerHTML = "";
    $("#csv-upload-result").classList.add("hidden");
    $("#csv-upload-result").textContent = "";
    $("#form-add-score").reset();
    $("#score-date").value = new Date().toISOString().slice(0, 10);
    $("#score-max").value = "20";
    $$("#map-filter-pills .filter-pill").forEach((p) => p.classList.toggle("active", p.dataset.filter === "all"));
    closeTopicDrawer();
  }

  function showAuthScreen(bannerMessage = "") {
    $("#app-workspace").classList.add("hidden");
    $("#syllabus-screen").classList.add("hidden");
    $("#settings-backdrop").classList.add("hidden");
    $("#account-dropdown").classList.add("hidden");
    clearWorkspaceDOM();
    switchAuthTab("login");
    $("#auth-screen").classList.remove("hidden");

    const banner = $("#auth-timeout-banner");
    if (bannerMessage) {
      banner.textContent = bannerMessage;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }
  }

  function showSyllabusScreen(allowBackToWorkspace = false) {
    $("#auth-screen").classList.add("hidden");
    $("#app-workspace").classList.add("hidden");
    $("#settings-backdrop").classList.add("hidden");
    $("#account-dropdown").classList.add("hidden");
    $("#syllabus-screen").classList.remove("hidden");
    $("#syl-choice-stage").classList.remove("hidden");
    $("#syl-confirm-stage").classList.add("hidden");
    $("#syl-back-workspace-btn").classList.toggle("hidden", !allowBackToWorkspace);

    const s = state.student || {};
    $("#syl-web-college").value = s.college_name || "";
    $("#syl-web-reg").value = s.regulation || "";
    if (s.department) $("#syl-web-dept").value = s.department;
    $("#syl-pdf-year").value = String(s.year_of_study || 2);
    $("#syl-pdf-sem").value = String(Math.min(2, Math.max(1, Number(s.semester || 1))));
    $("#syl-web-year").value = String(s.year_of_study || 2);
    $("#syl-web-sem").value = String(Math.min(2, Math.max(1, Number(s.semester || 1))));
    $("#syl-web-affil").value = "";
    $("#syl-web-status").classList.add("hidden");
    $("#syl-web-links").classList.add("hidden");
    $("#syl-pdf-status").classList.add("hidden");
    startSessionTicker();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function showWorkspace() {
    $("#auth-screen").classList.add("hidden");
    $("#syllabus-screen").classList.add("hidden");
    $("#app-workspace").classList.remove("hidden");
    renderAccountChrome();
    startSessionTicker();
  }

  function renderAccountChrome() {
    const s = state.student;
    if (!s) return;
    $("#top-avatar").textContent = initials(s.name);
    $("#top-student-name").textContent = s.name;
    $("#acct-name").textContent = s.name;
    const subParts = [s.email || s.roll_no];
    if (s.program) subParts.push(s.program);
    if (s.college_name) subParts.push(`${s.college_name}${s.regulation ? ` (${s.regulation})` : ""}`);
    $("#acct-email").textContent = subParts.join(" · ");
    const adminTab = $("#tab-admin");
    if (adminTab) adminTab.classList.toggle("hidden", !s.is_admin);
    if (window.NexbodhV4 && typeof window.NexbodhV4.onAuthReady === "function") {
      window.NexbodhV4.onAuthReady(s, state.curriculum, state.report);
    }
  }

  async function performLogout(bannerMessage = "") {
    const tok = state.token;
    stopSessionTicker();
    state.token = "";
    state.student = null;
    state.report = null;
    state.session = null;
    state.syllabusDraft = null;
    state.expiresAtMs = 0;
    clearStoredToken();

    if (tok) {
      fetch("/api/auth/logout", {
        method: "POST",
        headers: { Authorization: `Bearer ${tok}` },
      }).catch(() => {});
    }
    showAuthScreen(bannerMessage);
  }

  function switchAuthTab(tab) {
    const isLogin = tab === "login";
    $("#auth-tab-login").classList.toggle("active", isLogin);
    $("#auth-tab-login").setAttribute("aria-selected", String(isLogin));
    $("#auth-tab-register").classList.toggle("active", !isLogin);
    $("#auth-tab-register").setAttribute("aria-selected", String(!isLogin));
    $("#form-login").classList.toggle("hidden", !isLogin);
    $("#form-register").classList.toggle("hidden", isLogin);
    $("#login-error").classList.add("hidden");
    $("#register-error").classList.add("hidden");
  }

  function switchView(viewName) {
    state.view = viewName;
    $$(".view").forEach((v) => v.classList.remove("active"));
    $(`#view-${viewName}`).classList.add("active");
    $$(".nav-pill").forEach((p) => p.classList.toggle("active", p.dataset.view === viewName));
    window.scrollTo({ top: 0, behavior: "smooth" });
    $("#account-dropdown").classList.add("hidden");

    if (viewName === "plan" && state.report) {
      renderChecklistSection();
      loadResources();
    }
    if (viewName === "practice") populateQuizTopics();
    if (viewName === "progress" && state.report) {
      renderProgressView();
      loadStudentHistory();
    }
    if (window.NexbodhV4 && typeof window.NexbodhV4.onViewChange === "function") {
      window.NexbodhV4.onViewChange(viewName, state.student, state.curriculum, state.report);
    }
  }

  async function loadMyCurriculum() {
    try {
      state.curriculum = state.token ? await api("/api/me/curriculum") : await api("/api/curriculum");
      populateCurriculumSelects();
    } catch (err) {
      toast(`Failed to load syllabus: ${err.message}`, true);
    }
  }

  async function loadUniversities() {
    try {
      const res = await fetch("/api/universities");
      if (!res.ok) return;
      const data = await res.json();
      state.universities = data.universities || [];
      const dl = $("#university-datalist");
      if (dl) {
        dl.innerHTML = state.universities
          .map((u) => `<option value="${esc(u.name)}">${esc(u.short)} — ${esc(u.state)}</option>`)
          .join("");
      }
    } catch (_) {}
  }

  function initPWA() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      const btn = $("#pwa-install-btn");
      if (btn) btn.classList.remove("hidden");
    });
    const installBtn = $("#pwa-install-btn");
    if (installBtn) {
      installBtn.addEventListener("click", async () => {
        if (!state.deferredInstallPrompt) return;
        state.deferredInstallPrompt.prompt();
        try {
          await state.deferredInstallPrompt.userChoice;
        } catch (_) {}
        state.deferredInstallPrompt = null;
        installBtn.classList.add("hidden");
      });
    }
  }

  async function bootstrap() {
    bindEvents();
    initPWA();
    $("#score-date").value = new Date().toISOString().slice(0, 10);
    loadUniversities();

    if (state.token) {
      try {
        const me = await api("/api/auth/me");
        state.student = me.student;
        syncSessionTimer(me.session);
        await loadMyCurriculum();
        state.report = await api("/api/me/report");
        if (state.report.session) syncSessionTimer(state.report.session);
        if (!state.student.syllabus_confirmed) {
          showSyllabusScreen(false);
        } else {
          showWorkspace();
          renderAllActiveViews();
        }
      } catch (_) {
        showAuthScreen("Your previous session expired due to inactivity. Please sign in again.");
      }
    } else {
      try {
        state.curriculum = await api("/api/curriculum");
        populateCurriculumSelects();
      } catch (_) {}
      showAuthScreen();
    }

    fetch("/api/ml/metrics")
      .then((r) => r.json())
      .then((m) => {
        $("#model-accuracy-pill").textContent = `ML ${m.classifier_accuracy}% CV`;
      })
      .catch(() => {});
  }

  function bindEvents() {
    ["mousemove", "keydown", "click", "scroll", "touchstart"].forEach((evt) => {
      window.addEventListener(evt, registerUserActivity, { passive: true });
    });

    $("#auth-tab-login").addEventListener("click", () => switchAuthTab("login"));
    $("#auth-tab-register").addEventListener("click", () => switchAuthTab("register"));
    $("#form-login").addEventListener("submit", handleLogin);
    $("#form-register").addEventListener("submit", handleRegister);

    // Show / Hide password toggles across Sign In, Create Account, Reset & Confirm modals
    $$(".pw-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = document.getElementById(btn.dataset.target);
        if (!input) return;
        const showing = input.type === "text";
        input.type = showing ? "password" : "text";
        btn.textContent = showing ? "Show" : "Hide";
        btn.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      });
    });

    // Step-up password confirmation modal for sensitive actions
    $("#pw-confirm-cancel")?.addEventListener("click", () => closePasswordConfirm(null));
    $("#pw-confirm-close")?.addEventListener("click", () => closePasswordConfirm(null));
    $("#pw-confirm-backdrop")?.addEventListener("click", (e) => {
      if (e.target.id === "pw-confirm-backdrop") closePasswordConfirm(null);
    });
    $("#form-pw-confirm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = $("#pw-confirm-input");
      const errBox = $("#pw-confirm-error");
      const btn = $("#pw-confirm-submit");
      const pw = input.value;
      if (!pw) return;
      const origLabel = btn.textContent;
      errBox.classList.add("hidden");
      btn.disabled = true;
      btn.textContent = "Verifying…";
      try {
        await api("/api/auth/verify-password", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ password: pw }),
        });
        closePasswordConfirm(pw);
      } catch (err) {
        errBox.textContent = err.message || "Incorrect password.";
        errBox.classList.remove("hidden");
        input.select();
      } finally {
        btn.disabled = false;
        btn.textContent = origLabel;
      }
    });

    // Live double-verification password match feedback
    const updatePwMatchHint = () => {
      const p1 = $("#reg-password").value;
      const p2 = $("#reg-password-confirm").value;
      const hint = $("#reg-pw-match-hint");
      if (!p2) {
        hint.classList.add("hidden");
        return;
      }
      hint.classList.remove("hidden");
      if (p1 === p2) {
        hint.textContent = "Passwords match.";
        hint.className = "muted-xs pw-match-ok";
      } else {
        hint.textContent = "Passwords do not match yet.";
        hint.className = "muted-xs pw-match-err";
      }
    };
    $("#reg-password").addEventListener("input", updatePwMatchHint);
    $("#reg-password-confirm").addEventListener("input", updatePwMatchHint);

    // Syllabus Onboarding & Confirmation events
    $("#syl-opt-pdf").addEventListener("click", () => switchSyllabusOption("pdf"));
    $("#syl-opt-web").addEventListener("click", () => switchSyllabusOption("web"));
    $("#syl-not-listed-btn").addEventListener("click", () => {
      const typedCollege = $("#syl-web-college").value.trim();
      if (typedCollege && state.student) {
        state.student.college_name = typedCollege;
      }
      switchSyllabusOption("pdf");
      showSylStatus(
        "#syl-pdf-status",
        `Upload the syllabus PDF for "${typedCollege || "your college"}" below. You can save it to the college list on the next step so future students see it too!`
      );
    });
    $("#syl-logout-btn").addEventListener("click", () => performLogout("You signed out safely."));
    $("#syl-back-workspace-btn").addEventListener("click", () => showWorkspace());

    const sylFi = $("#syl-pdf-input");
    const sylDz = $("#syl-pdf-dropzone");
    $("#syl-pdf-browse-btn").addEventListener("click", () => sylFi.click());
    sylFi.addEventListener("change", () => sylFi.files?.[0] && handleSyllabusPdfUpload(sylFi.files[0]));
    sylDz.addEventListener("dragover", (e) => {
      e.preventDefault();
      sylDz.classList.add("dragover");
    });
    sylDz.addEventListener("dragleave", () => sylDz.classList.remove("dragover"));
    sylDz.addEventListener("drop", (e) => {
      e.preventDefault();
      sylDz.classList.remove("dragover");
      if (e.dataTransfer?.files?.[0]) handleSyllabusPdfUpload(e.dataTransfer.files[0]);
    });

    $("#syl-toggle-paste-btn").addEventListener("click", () => $("#syl-paste-box").classList.toggle("hidden"));
    $("#syl-parse-text-btn").addEventListener("click", handleSyllabusTextParse);
    $("#syl-manual-start-btn").addEventListener("click", () => {
      openSyllabusConfirm({
        source_type: "manual",
        source_filename: "",
        source_url: "",
        college_name: state.student?.college_name || "",
        university_name: "",
        regulation: state.student?.regulation || "",
        department: state.student?.department || "CSE",
        year_of_study: state.student?.year_of_study || 2,
        semester: state.student?.semester || 4,
        subjects: [
          { code: "SUB101", name: "", credits: 4, topics: [{ name: "Unit 1: Introduction", difficulty_level: 1 }] },
        ],
        summary_note: "Manual private syllabus entry — visible only in your account.",
      });
    });

    $("#syl-web-form").addEventListener("submit", handleSyllabusWebLookup);
    $("#syl-web-review-btn").addEventListener("click", () => {
      openSyllabusConfirm({
        source_type: "college_website",
        source_filename: "",
        source_url: $("#syl-web-url").value.trim(),
        college_name: $("#syl-web-college").value.trim(),
        university_name: "",
        regulation: $("#syl-web-reg").value.trim(),
        department: $("#syl-web-dept").value,
        year_of_study: Number($("#syl-web-year").value),
        semester: Number($("#syl-web-sem").value),
        subjects: (state.syllabusDraft?.subjects?.length ? state.syllabusDraft.subjects : [
          { code: "SUB101", name: "", credits: 4, topics: [{ name: "Unit 1: Core Concepts", difficulty_level: 1 }] },
        ]),
        summary_note: "Please confirm your college details and fill in or edit your subjects below.",
      });
    });

    $("#syl-use-default-btn").addEventListener("click", () => confirmUseDefaultSyllabus());
    $("#cfm-skip-default-btn").addEventListener("click", () => confirmUseDefaultSyllabus());
    $("#syl-edit-source-btn").addEventListener("click", () => {
      $("#syl-confirm-stage").classList.add("hidden");
      $("#syl-choice-stage").classList.remove("hidden");
    });
    $("#cfm-add-subject-btn").addEventListener("click", () => {
      if (!state.syllabusDraft) return;
      syncDraftSubjectsFromDOM();
      const idx = state.syllabusDraft.subjects.length + 1;
      state.syllabusDraft.subjects.push({
        code: `SUB${100 + idx}`,
        name: "",
        credits: 4,
        topics: [{ name: "Unit 1: Fundamentals", difficulty_level: 1 }],
      });
      renderDraftSubjectsList();
      updateConfirmButtonState();
    });
    $("#cfm-agree-checkbox").addEventListener("change", updateConfirmButtonState);
    $("#cfm-submit-btn").addEventListener("click", handleConfirmSyllabus);

    $("#brand-home-link").addEventListener("click", (e) => {
      e.preventDefault();
      switchView("analyzer");
    });
    $$(".nav-pill").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));

    $("#account-menu-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      $("#account-dropdown").classList.toggle("hidden");
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".profile-picker-wrap")) {
        $("#account-dropdown").classList.add("hidden");
      }
    });
    $("#dd-logout-btn").addEventListener("click", () => performLogout("You signed out safely."));
    $("#dd-settings-btn").addEventListener("click", openSettingsModal);
    $("#hero-settings-btn").addEventListener("click", openSettingsModal);

    // Settings modal & delete account
    $("#settings-close-btn").addEventListener("click", () => $("#settings-backdrop").classList.add("hidden"));
    $("#settings-cancel-btn").addEventListener("click", () => $("#settings-backdrop").classList.add("hidden"));
    $("#settings-backdrop").addEventListener("click", (e) => {
      if (e.target === $("#settings-backdrop")) $("#settings-backdrop").classList.add("hidden");
    });
    $("#form-settings").addEventListener("submit", handleSaveSettings);
    $("#set-change-syllabus-btn").addEventListener("click", () => {
      $("#settings-backdrop").classList.add("hidden");
      showSyllabusScreen(true);
    });
    $("#btn-show-delete-account").addEventListener("click", () => {
      $("#form-delete-account").classList.toggle("hidden");
      $("#delete-acct-error").classList.add("hidden");
    });
    $("#btn-cancel-delete-account").addEventListener("click", () => {
      $("#form-delete-account").classList.add("hidden");
      $("#delete-acct-password").value = "";
    });
    $("#form-delete-account").addEventListener("submit", handleDeleteAccount);

    // Empty-state onboarding actions
    ["#empty-start-diag-btn", "#card-start-diag-btn", "#btn-unlock-diag", "#btn-plan-start-diag", "#hero-diagnostic-btn"].forEach((sel) => {
      $(sel).addEventListener("click", () => {
        switchView("practice");
        startDiagnosticQuiz();
      });
    });
    $("#card-log-score-btn").addEventListener("click", () => {
      switchView("progress");
      setTimeout(() => $("#score-title").focus(), 180);
    });
    $("#card-import-csv-btn").addEventListener("click", () => {
      switchView("progress");
      setTimeout(() => $("#csv-file-input").click(), 180);
    });

    // Assessed Analyzer actions
    $("#insight-practice-btn").addEventListener("click", launchWeakestTopicQuiz);
    $("#btn-sim-practice").addEventListener("click", launchWeakestTopicQuiz);
    $("#insight-plan-btn").addEventListener("click", () => switchView("plan"));
    $("#insight-add-score-btn").addEventListener("click", () => {
      switchView("progress");
      setTimeout(() => $("#score-title").focus(), 180);
    });
    $("#btn-reset-sim").addEventListener("click", () => {
      state.simulatedSubjects = {};
      renderSimulatorAndRadar();
    });

    // Topic Map filter pills
    $$("#map-filter-pills .filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mapFilter = btn.dataset.filter;
        $$("#map-filter-pills .filter-pill").forEach((p) => p.classList.toggle("active", p === btn));
        renderTopicMasteryMap();
      });
    });

    $("#drawer-close-btn").addEventListener("click", closeTopicDrawer);
    $("#drawer-backdrop").addEventListener("click", closeTopicDrawer);

    // Practice studio
    $("#btn-launch-diagnostic").addEventListener("click", startDiagnosticQuiz);
    $("#btn-launch-adaptive").addEventListener("click", startAdaptiveQuiz);

    // Resources
    ["#res-search-input", "#res-subject-filter", "#res-type-filter", "#res-diff-filter"].forEach((sel) => {
      $(sel).addEventListener(sel.includes("search") ? "input" : "change", () => loadResources());
    });

    // Progress & Report
    $("#score-subject").addEventListener("change", populateScoreTopics);
    $("#form-add-score").addEventListener("submit", handleAddScore);
    $("#trajectory-subject-filter").addEventListener("change", renderTrajectory);
    $("#btn-print-report").addEventListener("click", () => window.print());
    $("#btn-export-csv").addEventListener("click", () => downloadWithAuth("/api/me/export?fmt=csv", "nexbodh_report.csv"));
    $("#btn-export-json").addEventListener("click", () => downloadWithAuth("/api/me/export?fmt=json", "nexbodh_report.json"));

    const dz = $("#csv-dropzone");
    const fi = $("#csv-file-input");
    $("#csv-browse-btn").addEventListener("click", () => fi.click());
    fi.addEventListener("change", () => fi.files?.[0] && uploadCSV(fi.files[0]));
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer?.files?.[0]) uploadCSV(e.dataTransfer.files[0]);
    });
  }

  async function finishAuth(data, welcomeToast) {
    clearWorkspaceDOM();
    state.token = data.token;
    state.student = data.student;
    state.report = data.report;
    state.lastHeartbeatMs = Date.now();
    saveStoredToken(data.token, Boolean(data.session?.remember_me));
    syncSessionTimer(data.session);
    await loadMyCurriculum();
    if (!state.student.syllabus_confirmed && !state.student.is_admin) {
      showSyllabusScreen(false);
      toast("Account created! Now set up and confirm your private syllabus.");
    } else {
      showWorkspace();
      switchView(state.student.is_admin ? "admin" : "analyzer");
      renderAllActiveViews();
      toast(welcomeToast);
    }
  }

  async function parseResponseJson(res) {
    const text = await res.text();
    try {
      return text ? JSON.parse(text) : {};
    } catch (_) {
      return { detail: res.ok ? "" : (text && text.length < 120 ? text : "Server temporarily unavailable. Please try again.") };
    }
  }

  async function handleLogin(e) {
    e.preventDefault();
    const errBox = $("#login-error");
    const btn = $("#btn-login-submit");
    errBox.classList.add("hidden");
    btn.disabled = true;
    btn.textContent = "Signing in…";
    try {
      const rememberMe = Boolean($("#login-remember")?.checked);
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: $("#login-email").value.trim(),
          password: $("#login-password").value,
          remember_me: rememberMe,
        }),
      });
      const data = await parseResponseJson(res);
      if (!res.ok) throw new Error(data.detail || "Could not sign in.");
      $("#form-login").reset();
      await finishAuth(
        data,
        rememberMe
          ? `Welcome back, ${data.student.name}! Staying signed in for 7 days.`
          : `Welcome back, ${data.student.name}!`
      );
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Sign In to My Workspace";
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    const errBox = $("#register-error");
    const btn = $("#btn-register-submit");
    errBox.classList.add("hidden");
    const regPw = $("#reg-password").value;
    const regPwConfirm = $("#reg-password-confirm").value;
    if (regPw !== regPwConfirm) {
      errBox.textContent = "Passwords do not match. Please re-enter carefully.";
      errBox.classList.remove("hidden");
      return;
    }
    btn.disabled = true;
    btn.textContent = "Creating account…";
    try {
      const res = await fetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: $("#reg-name").value.trim(),
          email: $("#reg-email").value.trim(),
          password: regPw,
          confirm_password: regPwConfirm,
          college_name: $("#reg-college").value.trim(),
          regulation: $("#reg-reg").value.trim(),
          program: $("#reg-program")?.value || "B.Tech",
          department: $("#reg-dept").value,
          year_of_study: Number($("#reg-year").value),
          semester: Number($("#reg-sem").value),
          target_score: Number($("#reg-target").value) || 82,
        }),
      });
      const data = await parseResponseJson(res);
      if (!res.ok) throw new Error(data.detail || "Could not create account.");
      $("#form-register").reset();
      $("#reg-pw-match-hint").classList.add("hidden");
      await finishAuth(data, `Welcome to Nexbodh, ${data.student.name}!`);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Continue to Syllabus Setup →";
    }
  }

  // ---- Private Syllabus Onboarding & Confirmation Handlers ----

  function switchSyllabusOption(mode) {
    const isPdf = mode === "pdf";
    $("#syl-opt-pdf").classList.toggle("active", isPdf);
    $("#syl-opt-pdf").setAttribute("aria-selected", String(isPdf));
    $("#syl-opt-web").classList.toggle("active", !isPdf);
    $("#syl-opt-web").setAttribute("aria-selected", String(!isPdf));
    $("#syl-panel-pdf").classList.toggle("hidden", !isPdf);
    $("#syl-web-form").classList.toggle("hidden", isPdf);
  }

  function showSylStatus(elSel, msg, kind = "info") {
    const box = $(elSel);
    box.className = `syl-status-box${kind === "warn" ? " warn" : kind === "error" ? " error" : ""}`;
    box.textContent = msg;
    box.classList.remove("hidden");
  }

  async function handleSyllabusPdfUpload(file) {
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      showSylStatus("#syl-pdf-status", "Please choose a valid .pdf syllabus file.", "error");
      return;
    }
    const pdfYr = Number($("#syl-pdf-year").value) || 2;
    const pdfSm = Number($("#syl-pdf-sem").value) || 1;
    showSylStatus("#syl-pdf-status", `Parsing "${file.name}" for Year ${pdfYr} · Sem ${pdfSm} (${pdfYr}-${pdfSm})…`);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("year_of_study", String(pdfYr));
    fd.append("semester", String(pdfSm));
    try {
      const parsed = await api("/api/me/syllabus/parse-pdf", { method: "POST", body: fd });
      if (parsed.warning) {
        showSylStatus("#syl-pdf-status", parsed.warning, "warn");
      } else {
        showSylStatus("#syl-pdf-status", `Extracted ${parsed.total_subjects} subjects and ${parsed.total_topics} topics privately. Opening confirmation…`);
      }
      openSyllabusConfirm({
        source_type: "pdf_upload",
        source_filename: parsed.source_filename || file.name,
        source_url: "",
        college_name: parsed.college_name || state.student?.college_name || "",
        university_name: "",
        regulation: parsed.regulation || state.student?.regulation || "",
        department: parsed.department || state.student?.department || "CSE",
        year_of_study: parsed.year_of_study || pdfYr,
        semester: parsed.semester || pdfSm,
        subjects: (parsed.subjects && parsed.subjects.length)
          ? parsed.subjects
          : ((parsed.detected_sections && parsed.detected_sections.length) ? [] : [{ code: "SUB101", name: "", credits: 4, topics: [{ name: "Unit 1: Core Concepts", difficulty_level: 1 }] }]),
        detected_sections: parsed.detected_sections || [],
        matched_section: parsed.matched_section || "",
        text_preview: parsed.text_preview || "",
        has_warning: Boolean(parsed.warning),
        warning_text: parsed.warning || "",
        summary_note: `Source: PDF (${file.name}) · ${parsed.page_count || 1} page(s).${parsed.used_section_slice ? ` Filtered to Year ${parsed.year_of_study} · Sem ${parsed.semester} (${parsed.matched_section}).` : ""}`,
      });
    } catch (err) {
      showSylStatus("#syl-pdf-status", err.message, "error");
    } finally {
      $("#syl-pdf-input").value = "";
    }
  }

  async function handleSyllabusTextParse() {
    const raw = $("#syl-paste-text").value.trim();
    if (raw.length < 20) {
      showSylStatus("#syl-pdf-status", "Please paste at least a short syllabus excerpt (course code or UNIT lines).", "warn");
      return;
    }
    try {
      const parsed = await api("/api/me/syllabus/parse-text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: raw, default_subject_name: "Course Syllabus", year_of_study: Number($("#syl-pdf-year").value) || 2, semester: Number($("#syl-pdf-sem").value) || 1 }),
      });
      openSyllabusConfirm({
        source_type: "manual",
        source_filename: "",
        source_url: "",
        college_name: parsed.college_name || state.student?.college_name || "",
        university_name: "",
        regulation: parsed.regulation || state.student?.regulation || "",
        department: parsed.department || state.student?.department || "CSE",
        year_of_study: parsed.year_of_study || state.student?.year_of_study || 2,
        semester: parsed.semester || state.student?.semester || 4,
        subjects: (parsed.subjects && parsed.subjects.length)
          ? parsed.subjects
          : [{ code: "SUB101", name: "", credits: 4, topics: [{ name: "Unit 1: Core Concepts", difficulty_level: 1 }] }],
        detected_sections: parsed.detected_sections || [],
        matched_section: parsed.matched_section || "",
        has_warning: Boolean(parsed.warning),
        warning_text: parsed.warning || "",
        summary_note: `Parsed from pasted text (${parsed.total_subjects} subjects shown).${parsed.used_section_slice ? ` Filtered to ${parsed.matched_section}.` : ""}`,
      });
    } catch (err) {
      showSylStatus("#syl-pdf-status", err.message, "error");
    }
  }

  async function handleSyllabusWebLookup(e, overrideUrl = "") {
    if (e) e.preventDefault();
    const college = $("#syl-web-college").value.trim();
    if (!college) {
      showSylStatus("#syl-web-status", "Please enter your college or university name.", "error");
      return;
    }
    const btn = $("#syl-web-fetch-btn");
    btn.disabled = true;
    btn.textContent = "Searching official website…";
    showSylStatus("#syl-web-status", `Looking up syllabus for ${college} (Year ${$("#syl-web-year").value}, Sem ${$("#syl-web-sem").value})…`);
    $("#syl-web-links").classList.add("hidden");
    try {
      const res = await api("/api/me/syllabus/lookup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          college_name: college,
          affiliating_university: $("#syl-web-affil").value.trim(),
          program: $("#syl-web-program")?.value || "B.Tech",
          department: $("#syl-web-dept").value,
          year_of_study: Number($("#syl-web-year").value),
          semester: Number($("#syl-web-sem").value),
          regulation: $("#syl-web-reg").value.trim(),
          syllabus_url: overrideUrl || $("#syl-web-url").value.trim(),
        }),
      });
      state.syllabusDraft = res;
      if (res.college_name) $("#syl-web-college").value = res.college_name;
      if (res.regulation && !$("#syl-web-reg").value.trim()) $("#syl-web-reg").value = res.regulation;

      const isSuccess = res.subjects && res.subjects.length > 0;
      showSylStatus("#syl-web-status", res.message || "Lookup complete.", isSuccess ? "info" : "warn");

      const linksBox = $("#syl-web-links");
      const linkItems = [];
      if (res.portal_url) {
        linkItems.push(`
          <div class="syl-link-row">
            <div>
              <strong>Official Syllabus Portal</strong>
              <div class="muted-xs">${esc(res.portal_url)}</div>
            </div>
            <div style="display:flex;gap:8px;">
              <a href="${esc(res.portal_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">Open Portal ↗</a>
            </div>
          </div>
        `);
      }
      (res.candidate_links || []).forEach((lnk) => {
        linkItems.push(`
          <div class="syl-link-row">
            <div style="min-width:0;flex:1;">
              <div style="font-weight:600;font-size:13px;">${esc(lnk.label)}</div>
              <div class="muted-xs" style="word-break:break-all;">${esc(lnk.url)}</div>
            </div>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn btn-primary btn-sm btn-try-cand-url" data-url="${esc(lnk.url)}">Parse Link</button>
              <a href="${esc(lnk.url)}" target="_blank" rel="noopener noreferrer" class="btn btn-ghost btn-sm">Open ↗</a>
            </div>
          </div>
        `);
      });
      if (linkItems.length) {
        linksBox.innerHTML = linkItems.join("");
        linksBox.classList.remove("hidden");
        linksBox.querySelectorAll(".btn-try-cand-url").forEach((b) => {
          b.addEventListener("click", () => handleSyllabusWebLookup(null, b.dataset.url));
        });
      }

      if (isSuccess) {
        const isComm = res.source_type === "community_catalog";
        openSyllabusConfirm({
          source_type: isComm ? "community_catalog" : "college_website",
          source_filename: res.source_filename || "",
          source_url: res.source_url || "",
          college_name: res.college_name || college,
          university_name: res.university_name || $("#syl-web-affil").value.trim(),
          regulation: res.regulation || $("#syl-web-reg").value.trim(),
          department: res.department || $("#syl-web-dept").value,
          year_of_study: res.year_of_study || Number($("#syl-web-year").value),
          semester: Math.min(2, Math.max(1, Number(res.semester || $("#syl-web-sem").value))),
          subjects: res.subjects,
          text_preview: res.text_preview || "",
          summary_note: isComm
            ? `Source: Saved College Directory (${res.college_name}) · Please confirm details before proceeding.`
            : `Source: Official Website (${res.source_url || res.portal_url}) · Please verify college details & subjects carefully.`,
        });
      }
    } catch (err) {
      showSylStatus("#syl-web-status", err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Look Up Syllabus from Website →";
    }
  }

  function openSyllabusConfirm(draft) {
    state.syllabusDraft = {
      source_type: draft.source_type || "manual",
      source_filename: draft.source_filename || "",
      source_url: draft.source_url || "",
      university_name: draft.university_name || "",
      subjects: (draft.subjects || []).map((s) => ({
        code: s.code || "",
        name: s.name || "",
        credits: Number(s.credits || 4),
        topics: (s.topics || []).map((t) => ({
          name: typeof t === "string" ? t : (t.name || ""),
          difficulty_level: Number(t.difficulty_level || 2),
          prerequisites: t.prerequisites || "",
          key_concepts: t.key_concepts || (typeof t === "string" ? t : (t.name || "")),
        })),
      })),
    };
    $("#cfm-college").value = draft.college_name || "";
    $("#cfm-reg").value = draft.regulation || "";
    $("#cfm-dept").value = draft.department || "CSE";
    $("#cfm-year").value = String(draft.year_of_study || 2);
    $("#cfm-sem").value = String(Math.min(2, Math.max(1, Number(draft.semester || 1))));
    $("#cfm-source-summary").textContent = draft.summary_note || "Your account and scores always stay private.";
    const warnNote = $("#cfm-warn-note");
    if (draft.warning_text) {
      warnNote.textContent = draft.warning_text;
      warnNote.classList.remove("hidden");
    } else {
      warnNote.textContent = "";
      warnNote.classList.add("hidden");
    }
    const secBar = $("#cfm-detected-sections");
    const secPills = $("#cfm-sec-pills");
    const detSecs = draft.detected_sections || [];
    if (detSecs.length > 0) {
      secPills.innerHTML = detSecs.map((sec) => `<button type="button" class="sec-pill${sec.key === draft.matched_section ? " active" : ""}" data-key="${esc(sec.key)}">${esc(sec.label)} · ${sec.total_subjects} subj</button>`).join("");
      secBar.classList.remove("hidden");
      secPills.querySelectorAll(".sec-pill").forEach((pill) => {
        pill.addEventListener("click", () => {
          const chosen = detSecs.find((x) => x.key === pill.dataset.key);
          if (!chosen) return;
          $("#cfm-year").value = String(chosen.year_of_study);
          $("#cfm-sem").value = String(chosen.semester);
          state.syllabusDraft.subjects = (chosen.subjects || []).map((s) => ({
            code: s.code || "",
            name: s.name || "",
            credits: Number(s.credits || 4),
            topics: (s.topics || []).map((t) => ({ name: typeof t === "string" ? t : (t.name || ""), difficulty_level: Number(t.difficulty_level || 2), prerequisites: t.prerequisites || "", key_concepts: t.key_concepts || "" })),
          }));
          secPills.querySelectorAll(".sec-pill").forEach((x) => x.classList.toggle("active", x === pill));
          warnNote.classList.add("hidden");
          renderDraftSubjectsList();
          updateConfirmButtonState();
        });
      });
    } else {
      secPills.innerHTML = "";
      secBar.classList.add("hidden");
    }
    const prevDetails = $("#cfm-preview-details");
    const rawPre = $("#cfm-raw-preview");
    if (draft.text_preview) {
      rawPre.textContent = draft.text_preview;
      prevDetails.classList.remove("hidden");
      prevDetails.open = Boolean(draft.has_warning);
    } else {
      rawPre.textContent = "";
      prevDetails.classList.add("hidden");
    }
    $("#cfm-share-checkbox").checked = true;
    $("#cfm-agree-checkbox").checked = false;
    $("#cfm-error").classList.add("hidden");

    renderDraftSubjectsList();
    updateConfirmButtonState();
    $("#syl-choice-stage").classList.add("hidden");
    $("#syl-confirm-stage").classList.remove("hidden");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function syncDraftSubjectsFromDOM() {
    if (!state.syllabusDraft) return;
    const cards = $$("#cfm-subjects-list .cfm-subject-card");
    if (!cards.length) return;
    state.syllabusDraft.subjects = cards.map((card) => {
      const code = card.querySelector(".cfm-code-input").value.trim() || "SUB";
      const name = card.querySelector(".cfm-name-input").value.trim();
      const topicsRaw = card.querySelector(".cfm-topics-input").value;
      const topicNames = topicsRaw.split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean);
      const topics = topicNames.map((tn, i) => ({
        name: tn.slice(0, 95),
        difficulty_level: i < Math.ceil(topicNames.length / 3) ? 1 : (i < Math.ceil((2 * topicNames.length) / 3) ? 2 : 3),
        prerequisites: "",
        key_concepts: tn.slice(0, 120),
      }));
      return { code, name, credits: 4, topics };
    });
  }

  function renderDraftSubjectsList() {
    const list = $("#cfm-subjects-list");
    const subjs = state.syllabusDraft?.subjects || [];
    $("#cfm-subject-count").textContent = String(subjs.length);
    if (!subjs.length) {
      list.innerHTML = `<div class="muted-xs" style="padding:10px;text-align:center;">No subjects yet — click "+ Add Subject" above.</div>`;
      return;
    }
    list.innerHTML = subjs.map((s, idx) => {
      const topicsList = (s.topics || []).filter((t) => t && t.name);
      const topicStr = topicsList.map((t) => t.name).join(", ");
      const ytPills = topicsList.map((t) => {
        const ytUrl = t.youtube_url || `https://www.youtube.com/results?search_query=${encodeURIComponent(`${t.name} ${s.name || s.code} lecture tutorial`)}`;
        return `<a href="${esc(ytUrl)}" target="_blank" rel="noopener noreferrer" class="btn-yt" title="Watch YouTube lecture for ${esc(t.name)}">▶ ${esc(t.name.length > 34 ? t.name.slice(0, 32) + "…" : t.name)}</a>`;
      }).join("");
      return `
        <div class="cfm-subject-card" data-idx="${idx}">
          <div class="cfm-subject-top">
            <input type="text" class="input cfm-code-input" value="${esc(s.code)}" placeholder="Code (e.g. CS401)" />
            <input type="text" class="input cfm-name-input" value="${esc(s.name)}" placeholder="Subject name (e.g. Operating Systems)" />
            <button type="button" class="btn btn-ghost btn-sm danger-text cfm-remove-subj" data-idx="${idx}" aria-label="Remove subject">Remove</button>
          </div>
          <input type="text" class="input cfm-topics-input" value="${esc(topicStr)}" placeholder="Topics / Units (comma-separated, e.g. Processes, CPU Scheduling, Deadlocks)" />
          ${ytPills ? `<div class="cfm-yt-links">${ytPills}</div>` : ""}
        </div>
      `;
    }).join("");
    list.querySelectorAll(".cfm-remove-subj").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncDraftSubjectsFromDOM();
        state.syllabusDraft.subjects.splice(Number(btn.dataset.idx), 1);
        renderDraftSubjectsList();
        updateConfirmButtonState();
      });
    });
  }

  function updateConfirmButtonState() {
    const agreed = $("#cfm-agree-checkbox").checked;
    const count = state.syllabusDraft?.subjects?.length || 0;
    $("#cfm-submit-btn").disabled = !(agreed && count > 0);
  }

  async function handleConfirmSyllabus() {
    const errBox = $("#cfm-error");
    errBox.classList.add("hidden");
    syncDraftSubjectsFromDOM();
    const college = $("#cfm-college").value.trim();
    if (!college) {
      errBox.textContent = "Please confirm your College / University name before proceeding.";
      errBox.classList.remove("hidden");
      return;
    }
    const validSubjects = (state.syllabusDraft?.subjects || []).filter((s) => s.name && s.name.trim().length >= 2);
    if (!validSubjects.length) {
      errBox.textContent = "Please enter a name for at least one subject.";
      errBox.classList.remove("hidden");
      return;
    }
    if (!$("#cfm-agree-checkbox").checked) {
      errBox.textContent = "Please tick the confirmation box to confirm your college details and syllabus.";
      errBox.classList.remove("hidden");
      return;
    }

    let confirmPw = "";
    if (state.student?.syllabus_confirmed) {
      const pw = await askPasswordConfirm(
        "Confirm Syllabus Replacement",
        "Replacing your existing confirmed syllabus updates your subjects, topics, and study plan. Re-enter your password to continue.",
        "Verify & Save Syllabus"
      );
      if (!pw) return;
      confirmPw = pw;
    }

    const btn = $("#cfm-submit-btn");
    btn.disabled = true;
    btn.textContent = "Saving private syllabus…";
    try {
      const data = await api("/api/me/syllabus/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirmed: true,
          use_default: false,
          share_college_directory: $("#cfm-share-checkbox").checked,
          college_name: college,
          university_name: state.syllabusDraft?.university_name || "",
          regulation: $("#cfm-reg").value.trim(),
          program: $("#cfm-program")?.value || state.student?.program || "B.Tech",
          department: $("#cfm-dept").value.trim() || "CSE",
          year_of_study: Number($("#cfm-year").value),
          semester: Number($("#cfm-sem").value),
          source_type: state.syllabusDraft?.source_type || "manual",
          source_url: state.syllabusDraft?.source_url || "",
          source_filename: state.syllabusDraft?.source_filename || "",
          subjects: validSubjects,
          current_password: confirmPw || undefined,
        }),
      });
      state.student = data.student;
      state.curriculum = data.curriculum;
      state.report = data.report;
      if (data.session) syncSessionTimer(data.session);
      loadUniversities();
      populateCurriculumSelects();
      showWorkspace();
      switchView("analyzer");
      renderAllActiveViews();
      toast(`Confirmed syllabus for ${college} (${validSubjects.length} subjects)!`);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      btn.textContent = "Confirm & Open My Private Workspace →";
      updateConfirmButtonState();
    }
  }

  async function confirmUseDefaultSyllabus() {
    let confirmPw = "";
    if (state.student?.syllabus_confirmed) {
      const pw = await askPasswordConfirm(
        "Confirm Syllabus Switch",
        "Re-enter your password to switch back to the default Core CS curriculum.",
        "Verify & Switch"
      );
      if (!pw) return;
      confirmPw = pw;
    }
    try {
      const data = await api("/api/me/syllabus/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirmed: true,
          use_default: true,
          college_name: state.student?.college_name || $("#syl-web-college").value.trim(),
          regulation: state.student?.regulation || $("#syl-web-reg").value.trim(),
          department: state.student?.department || "CSE",
          year_of_study: state.student?.year_of_study || 2,
          semester: state.student?.semester || 4,
          source_type: "default",
          subjects: [],
          current_password: confirmPw || undefined,
        }),
      });
      state.student = data.student;
      state.curriculum = data.curriculum;
      state.report = data.report;
      if (data.session) syncSessionTimer(data.session);
      populateCurriculumSelects();
      showWorkspace();
      switchView("analyzer");
      renderAllActiveViews();
      toast("Ready! You can upload your private syllabus anytime in Profile Settings.");
    } catch (err) {
      toast(err.message, true);
    }
  }

  function openSettingsModal() {
    $("#account-dropdown").classList.add("hidden");
    if (!state.student) return;
    $("#set-name").value = state.student.name;
    if ($("#set-program")) {
      $("#set-program").value = state.student.program || "B.Tech";
      if (window.NexbodhV4?.applyProgramOptions) {
        window.NexbodhV4.applyProgramOptions("set-program", "set-dept", "set-year", state.student.department);
      }
    }
    $("#set-dept").value = state.student.department;
    $("#set-college").value = state.student.college_name || "";
    $("#set-reg").value = state.student.regulation || "";
    $("#set-year").value = String(state.student.year_of_study || 2);
    $("#set-sem").value = String(Math.min(2, Math.max(1, Number(state.student.semester || 1))));
    $("#set-target").value = state.student.target_score;
    $("#set-att").value = state.student.attendance_pct;
    const syl = state.curriculum?.syllabus;
    $("#set-syllabus-summary").textContent = syl
      ? `${syl.college_name || "Custom College"} · ${syl.program || state.student.program || "B.Tech"} · Year ${syl.year_of_study} Sem ${syl.semester}${syl.regulation ? ` (${syl.regulation})` : ""} · ${syl.source_type === "pdf_upload" ? "Private PDF" : syl.source_type === "college_website" ? "College Website" : "Manual"}`
      : "Default Core CS Curriculum";
    $("#form-delete-account").classList.add("hidden");
    $("#delete-acct-password").value = "";
    $("#delete-acct-error").classList.add("hidden");
    $("#settings-backdrop").classList.remove("hidden");
  }

  async function handleSaveSettings(e) {
    e.preventDefault();
    const pw = await askPasswordConfirm(
      "Confirm Profile Settings",
      "Re-enter your account password to save changes to your profile settings.",
      "Verify & Save"
    );
    if (!pw) return;
    try {
      const data = await api("/api/auth/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: $("#set-name").value.trim(),
          program: $("#set-program")?.value || "B.Tech",
          department: $("#set-dept").value,
          college_name: $("#set-college").value.trim(),
          regulation: $("#set-reg").value.trim(),
          year_of_study: Number($("#set-year").value),
          semester: Number($("#set-sem").value),
          target_score: Number($("#set-target").value) || 82,
          attendance_pct: Number($("#set-att").value) || 80,
          current_password: pw,
        }),
      });
      state.student = data.student;
      state.report = data.report;
      if (data.session) syncSessionTimer(data.session);
      renderAccountChrome();
      renderAllActiveViews();
      $("#settings-backdrop").classList.add("hidden");
      toast("Profile settings updated!");
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function handleDeleteAccount(e) {
    e.preventDefault();
    const errBox = $("#delete-acct-error");
    const pw = $("#delete-acct-password").value;
    errBox.classList.add("hidden");
    const btn = $("#btn-confirm-delete-account");
    btn.disabled = true;
    btn.textContent = "Deleting…";
    try {
      await api("/api/auth/account", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pw }),
      });
      stopSessionTicker();
      state.token = "";
      state.student = null;
      state.report = null;
      state.session = null;
      state.syllabusDraft = null;
      clearStoredToken();
      showAuthScreen("Your account, private syllabus, and all scores were permanently deleted.");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Permanently Delete";
    }
  }

  function populateCurriculumSelects() {
    const subjects = state.curriculum?.subjects || [];
    $("#score-subject").innerHTML = subjects
      .map((s) => `<option value="${s.id}">${esc(s.code)} — ${esc(s.name)}</option>`)
      .join("");
    $("#res-subject-filter").innerHTML =
      `<option value="">All Subjects</option>` +
      subjects.map((s) => `<option value="${s.id}">${esc(s.short_name)} — ${esc(s.name)}</option>`).join("");
    $("#trajectory-subject-filter").innerHTML =
      `<option value="all">All Subjects</option>` +
      subjects.map((s) => `<option value="${esc(s.short_name)}">${esc(s.short_name)} · ${esc(s.name)}</option>`).join("");
    populateScoreTopics();
  }

  function populateScoreTopics() {
    const sid = Number($("#score-subject").value);
    const subj = state.curriculum?.subjects?.find((s) => s.id === sid);
    $("#score-topic").innerHTML = (subj?.topics || [])
      .map((t) => `<option value="${t.id}">${esc(t.name)}</option>`)
      .join("");
  }

  function renderAllActiveViews() {
    renderAnalyzer();
    populateQuizTopics();
    if (state.view === "plan") {
      renderChecklistSection();
      loadResources();
    }
    if (state.view === "progress") {
      renderProgressView();
      loadStudentHistory();
    }
  }

  // ------------------------------------------------------------------
  // VIEW 1: GAP ANALYZER (Empty-state aware — NO fake topic map!)
  // ------------------------------------------------------------------
  function renderAnalyzer() {
    const r = state.report;
    if (!r) return;
    const s = r.student;
    const sm = r.summary;

    if (!sm.has_assessments) {
      const firstName = s.name.split(/\s+/)[0] || "there";
      $("#empty-welcome-title").textContent = `Welcome, ${firstName}! Let's discover your real learning gaps.`;
      $("#analyzer-empty-state").classList.remove("hidden");
      $("#analyzer-data-view").classList.add("hidden");
      return;
    }

    $("#analyzer-empty-state").classList.add("hidden");
    $("#analyzer-data-view").classList.remove("hidden");

    EVCharts.renderReadinessRing($("#analyzer-readiness-ring"), sm.overall_avg, 122, 11);
    $("#student-identity-line").textContent = `${s.name} · ${s.department} Sem ${s.semester} · Target ${s.target_score}%`;
    const headline =
      sm.overall_avg >= 76
        ? "Strong momentum overall"
        : sm.overall_avg >= 58
        ? "Focused gaps to close"
        : "Foundations need a reset";
    $("#readiness-headline").textContent = headline;
    $("#readiness-subtext").textContent = `${sm.critical_gaps_count} critical gap${sm.critical_gaps_count === 1 ? "" : "s"} · ${sm.weak_topics_count} topic${sm.weak_topics_count === 1 ? "" : "s"} below 74%`;

    $("#analyzer-mini-stats").innerHTML = `
      <div class="mini-stat"><span class="mini-stat-val">${sm.predicted_next_score != null ? `${sm.predicted_next_score}%` : "—"}</span><span class="mini-stat-lbl">Next-Quiz Forecast</span></div>
      <div class="mini-stat"><span class="mini-stat-val">${sm.strong_topics_count}</span><span class="mini-stat-lbl">Strong Topics</span></div>
      <div class="mini-stat"><span class="mini-stat-val">${sm.study_plan_total ? `${sm.study_plan_completed}/${sm.study_plan_total}` : "0"}</span><span class="mini-stat-lbl">Plan Completed</span></div>
    `;

    $("#analyzer-ai-summary").textContent = r.ai_summary;
    $("#insight-practice-btn").textContent = sm.weak_topics_count > 0 ? "Practice Weakest Topic" : "Practice Any Topic";

    // Only show Radar + What-If Simulator once >= 3 subjects have real assessments!
    if (sm.subjects_assessed_count >= 3) {
      $("#radar-sim-section").classList.remove("hidden");
      $("#radar-locked-banner").classList.add("hidden");
      renderSimulatorAndRadar();
    } else {
      $("#radar-sim-section").classList.add("hidden");
      $("#radar-locked-banner").classList.remove("hidden");
      const need = 3 - sm.subjects_assessed_count;
      $("#radar-locked-text").textContent = `You've assessed ${sm.subjects_assessed_count} subject${sm.subjects_assessed_count === 1 ? "" : "s"} so far. Assess ${need} more subject${need === 1 ? "" : "s"} to unlock the full Subject Mastery Radar & What-If Simulator.`;
    }

    renderTopicMasteryMap();
  }

  function renderSimulatorAndRadar() {
    const r = state.report;
    if (!r) return;
    const activeSubjects = r.subjects.filter((s) => s.has_data);
    if (activeSubjects.length < 3) return;

    activeSubjects.forEach((s) => {
      if (state.simulatedSubjects[s.short_name] == null) {
        state.simulatedSubjects[s.short_name] = s.avg_score;
      }
    });

    EVCharts.renderRadar($("#analyzer-radar-chart"), activeSubjects, state.simulatedSubjects, r.student.target_score);

    const sliderTargets = [...activeSubjects].sort((a, b) => a.avg_score - b.avg_score).slice(0, 4);
    $("#sim-sliders-container").innerHTML = sliderTargets
      .map((s) => {
        const simVal = state.simulatedSubjects[s.short_name] ?? s.avg_score;
        const delta = simVal - s.avg_score;
        return `
        <div class="sim-row">
          <div class="sim-row-top">
            <span style="font-weight:600;color:#141E24;">${esc(s.short_name)} <span style="font-weight:400;color:#6B7880;font-size:12px;">· ${esc(s.name)}</span></span>
            <span class="mono" style="font-weight:700;font-size:12.5px;color:${delta > 0.5 ? "#2563EB" : "#46545D"};">
              <span id="sim-lbl-${esc(s.short_name)}">${Math.round(simVal)}%</span>
              ${delta > 0.5 ? `<span style="font-size:11px;">(+${Math.round(delta)})</span>` : ""}
            </span>
          </div>
          <input type="range" class="sim-range whatif-slider" data-subj="${esc(s.short_name)}" min="20" max="98" value="${Math.round(simVal)}" />
        </div>`;
      })
      .join("");

    const updateSimOutcome = () => {
      const baseVals = activeSubjects.map((s) => s.avg_score);
      const simVals = activeSubjects.map((s) => state.simulatedSubjects[s.short_name] ?? s.avg_score);
      const baseAvg = baseVals.reduce((a, b) => a + b, 0) / baseVals.length;
      const projAvg = simVals.reduce((a, b) => a + b, 0) / simVals.length;
      const delta = projAvg - baseAvg;
      $("#sim-base-val").textContent = `${baseAvg.toFixed(1)}%`;
      $("#sim-proj-val").textContent = `${projAvg.toFixed(1)}%`;
      $("#sim-delta-badge").textContent = `${delta >= 0 ? "+" : ""}${delta.toFixed(1)}%`;
      $("#sim-delta-badge").className = `badge ${delta > 0.2 ? "badge-good" : "badge-neutral"}`;
    };
    updateSimOutcome();

    $$(".whatif-slider").forEach((inp) => {
      inp.addEventListener("input", () => {
        const key = inp.dataset.subj;
        state.simulatedSubjects[key] = Number(inp.value);
        $(`#sim-lbl-${key}`).textContent = `${inp.value}%`;
        EVCharts.renderRadar($("#analyzer-radar-chart"), activeSubjects, state.simulatedSubjects, r.student.target_score);
        updateSimOutcome();
      });
    });
  }

  function renderTopicMasteryMap() {
    const r = state.report;
    if (!r) return;
    let list = [...(r.all_topic_gaps || [])];

    if (state.mapFilter === "critical") list = list.filter((t) => t.mastery_score < 56);
    if (state.mapFilter === "review") list = list.filter((t) => t.mastery_score >= 56 && t.mastery_score < 74);
    if (state.mapFilter === "strong") list = list.filter((t) => t.mastery_score >= 74);

    if (!list.length) {
      $("#topic-mastery-map").innerHTML = `<div style="grid-column:1/-1;padding:18px;color:#6B7880;text-align:center;">No assessed topics in this filter band.</div>`;
      return;
    }

    $("#topic-mastery-map").innerHTML = list
      .map((t) => {
        const tier = t.mastery_score < 56 ? "critical" : t.mastery_score < 74 ? "review" : "strong";
        const barCol = tier === "critical" ? "#C44230" : tier === "review" ? "#D98A1C" : "#1F8A5B";
        return `
          <button class="topic-tile ${tier}" data-tid="${t.topic_id}">
            <div class="tile-top">
              <span class="badge badge-neutral">${esc(t.subject_short)}</span>
              <span class="tile-score" style="color:${barCol};">${t.mastery_score}%</span>
            </div>
            <div class="tile-name">${esc(t.topic_name)}</div>
            <div class="tile-bar"><div class="tile-bar-fill" style="width:${Math.min(100, t.mastery_score)}%;background:${barCol};"></div></div>
            <div class="tile-foot">
              <span>${esc(t.status)}</span>
              <span>Click to inspect →</span>
            </div>
          </button>`;
      })
      .join("");

    $$("#topic-mastery-map .topic-tile").forEach((btn) => {
      btn.addEventListener("click", () => openTopicDrawer(Number(btn.dataset.tid)));
    });
  }

  function openTopicDrawer(topicId) {
    const t = state.report?.all_topic_gaps?.find((x) => x.topic_id === topicId);
    if (!t) return;

    $("#drw-subject-badge").textContent = `${t.subject_short} · ${t.subject_name}`;
    $("#drw-title").textContent = t.topic_name;
    $("#drawer-backdrop").classList.remove("hidden");
    $("#topic-drawer").classList.remove("hidden");

    const matchedRes = state.report?.recommendations?.find((rec) => rec.topic_id === topicId);
    const barCol = t.mastery_score < 56 ? "#C44230" : t.mastery_score < 74 ? "#D98A1C" : "#1F8A5B";

    $("#drawer-body").innerHTML = `
      <div class="drawer-section" style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <div class="muted-xs">Current Mastery</div>
          <div class="mono" style="font-size:28px;font-weight:700;color:${barCol};">${t.mastery_score}%</div>
        </div>
        <div style="text-align:right;">
          ${statusBadge(t.status)}
          <div class="muted-xs" style="margin-top:6px;">${t.attempts} attempt${t.attempts === 1 ? "" : "s"} · Urgency ${t.urgency_score}</div>
        </div>
      </div>

      <div class="drawer-section">
        <div class="field-label">Quick Update My Confidence</div>
        <p class="muted-xs" style="margin-bottom:10px;">Just revised this topic? Slide to log a quick self-check update.</p>
        <div style="display:flex;justify-content:space-between;margin-bottom:5px;font-size:13px;">
          <span>New Self-Rating</span>
          <strong class="mono" id="drw-rate-val" style="color:#0D5C54;">${Math.round(t.mastery_score)}%</strong>
        </div>
        <input id="drw-rate-slider" type="range" class="sim-range teal-thumb" min="10" max="100" value="${Math.round(t.mastery_score)}" />
        <button id="drw-save-rate-btn" class="btn btn-primary btn-sm btn-full mt-12">Save Self-Check &amp; Recalculate</button>
      </div>

      <div class="drawer-section">
        <div class="field-label">What to Focus On</div>
        <div style="font-size:13px;color:#46545D;margin-bottom:8px;"><strong>Prerequisite:</strong> ${esc(t.prerequisites)}</div>
        <div style="font-size:13px;color:#46545D;"><strong>Key Concepts:</strong> ${esc(t.key_concepts)}</div>
      </div>

      <div class="drawer-section">
        <div class="field-label">YouTube Lecture</div>
        <a href="${esc(t.youtube_url || `https://www.youtube.com/results?search_query=${encodeURIComponent(`${t.topic_name} ${t.subject_name} lecture tutorial`)}`)}" target="_blank" rel="noopener noreferrer" class="btn-yt btn-yt-lg">▶ Watch YouTube Lecture ↗</a>
      </div>

      ${matchedRes && matchedRes.provider !== "YouTube" ? `
      <div class="drawer-section">
        <div class="field-label">Top Matched Free Resource</div>
        <div style="font-weight:700;font-size:14px;">${esc(matchedRes.title)}</div>
        <div class="muted-xs" style="margin:3px 0 8px;">${esc(matchedRes.provider)} · ${esc(matchedRes.resource_type)} · ${matchedRes.duration_mins} min</div>
        <a href="${esc(matchedRes.url)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">Open Resource ↗</a>
      </div>` : ""}

      <button id="drw-practice-btn" class="btn btn-amber btn-full">Practice ${esc(t.topic_name)} Now →</button>
    `;

    const slider = $("#drw-rate-slider");
    slider.addEventListener("input", () => {
      $("#drw-rate-val").textContent = `${slider.value}%`;
    });
    $("#drw-save-rate-btn").addEventListener("click", async () => {
      try {
        const updated = await api(`/api/me/topics/${topicId}/self-rate`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mastery_pct: Number(slider.value) }),
        });
        state.report = updated;
        if (updated.session) syncSessionTimer(updated.session);
        state.simulatedSubjects = {};
        renderAllActiveViews();
        closeTopicDrawer();
        toast(`Updated ${t.topic_name} to ${slider.value}%!`);
      } catch (err) {
        toast(err.message, true);
      }
    });
    $("#drw-practice-btn").addEventListener("click", () => {
      closeTopicDrawer();
      switchView("practice");
      setTimeout(() => {
        populateQuizTopics();
        $("#quiz-topic-select").value = String(topicId);
        startAdaptiveQuiz();
      }, 120);
    });
  }

  function closeTopicDrawer() {
    $("#drawer-backdrop").classList.add("hidden");
    $("#topic-drawer").classList.add("hidden");
  }

  // ------------------------------------------------------------------
  // VIEW 2: DIAGNOSTIC & ADAPTIVE PRACTICE
  // ------------------------------------------------------------------
  function populateQuizTopics() {
    const sel = $("#quiz-topic-select");
    const weak = state.report?.weak_topics || [];
    const all = state.curriculum?.topics || [];
    let html = weak[0]
      ? `<option value="">Auto-pick my #1 gap (${esc(weak[0].subject_short)}: ${esc(weak[0].topic_name)})</option>`
      : `<option value="">Starter foundational topic (auto-picked)</option>`;
    if (weak.length) {
      html += `<optgroup label="My Weak Topics">` +
        weak.map((t) => `<option value="${t.topic_id}">${esc(t.subject_short)} · ${esc(t.topic_name)} (${t.mastery_score}%)</option>`).join("") +
        `</optgroup>`;
    }
    html += `<optgroup label="All Engineering Topics">` +
      all.map((t) => {
        const subj = state.curriculum.subjects.find((s) => s.id === t.subject_id);
        return `<option value="${t.id}">${esc(subj?.short_name || "")} · ${esc(t.name)}</option>`;
      }).join("") + `</optgroup>`;
    sel.innerHTML = html;
  }

  function launchWeakestTopicQuiz() {
    const weakest = state.report?.weak_topics?.[0];
    switchView("practice");
    setTimeout(() => {
      populateQuizTopics();
      if (weakest) $("#quiz-topic-select").value = String(weakest.topic_id);
      startAdaptiveQuiz();
    }, 100);
  }

  async function startDiagnosticQuiz() {
    try {
      const qz = await api("/api/practice/diagnostic");
      state.activeQuiz = qz;
      state.quizIdx = 0;
      state.quizAnswers = [];
      state.quizStartedAt = Date.now();
      $("#practice-launcher").classList.add("hidden");
      $("#quiz-summary-stage").classList.add("hidden");
      $("#quiz-stage").classList.remove("hidden");
      renderQuizQuestion();
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function startAdaptiveQuiz() {
    const params = new URLSearchParams({
      difficulty: $("#quiz-difficulty-select").value,
      count: $("#quiz-count-select").value,
    });
    if ($("#quiz-topic-select").value) params.set("topic_id", $("#quiz-topic-select").value);
    try {
      const qz = await api(`/api/practice/generate?${params.toString()}`);
      qz.mode = "adaptive";
      state.activeQuiz = qz;
      state.quizIdx = 0;
      state.quizAnswers = [];
      state.quizStartedAt = Date.now();
      $("#practice-launcher").classList.add("hidden");
      $("#quiz-summary-stage").classList.add("hidden");
      $("#quiz-stage").classList.remove("hidden");
      renderQuizQuestion();
    } catch (err) {
      toast(err.message, true);
    }
  }

  function resetQuizStage() {
    state.activeQuiz = null;
    $("#practice-launcher").classList.remove("hidden");
    $("#quiz-stage").classList.add("hidden");
    $("#quiz-summary-stage").classList.add("hidden");
  }

  function renderQuizQuestion() {
    const qz = state.activeQuiz;
    const i = state.quizIdx;
    const q = qz.questions[i];
    const progress = ((i + 1) / qz.total_questions) * 100;
    const ans = state.quizAnswers[i];
    const isLast = i === qz.total_questions - 1;

    const opts = q.options
      .map((opt, oi) => {
        let cls = "quiz-opt";
        if (ans !== undefined) {
          if (oi === q.correct_index) cls += " correct";
          else if (oi === ans) cls += " wrong";
        }
        return `<button class="${cls}" data-oi="${oi}" ${ans !== undefined ? "disabled" : ""}><span class="opt-key">${String.fromCharCode(65 + oi)}</span><span>${esc(opt)}</span></button>`;
      })
      .join("");

    $("#quiz-stage").innerHTML = `
      <div class="card quiz-shell">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <span class="badge ${qz.mode === "diagnostic" ? "badge-amber" : "badge-accent"}">${qz.mode === "diagnostic" ? "Full Diagnostic" : "Adaptive Drill"} · ${esc(q.subject_short)}</span>
            <span class="badge badge-neutral">${esc(q.topic_name)}</span>
          </div>
          <span class="mono muted-xs">${i + 1} / ${qz.total_questions}</span>
        </div>
        <div class="quiz-progress-bar"><div class="quiz-progress-fill" style="width:${progress}%"></div></div>
        <div class="quiz-prompt">${esc(q.prompt)}</div>
        <div class="quiz-options">${opts}</div>
        <div id="quiz-hint-slot"></div>
        ${ans !== undefined ? `<div class="quiz-feedback ${ans === q.correct_index ? "good" : "bad"}"><strong>${ans === q.correct_index ? "Correct!" : "Good try!"}</strong> ${esc(q.explanation)}</div>` : ""}
        <div class="setup-footer">
          <div style="display:flex;gap:8px;">
            <button id="btn-q-hint" class="btn btn-ghost btn-sm">Hint</button>
            <button id="btn-q-exit" class="btn btn-ghost btn-sm">Exit</button>
          </div>
          ${ans !== undefined ? `<button id="btn-q-next" class="btn btn-primary">${isLast ? "Finish & Unlock My Results" : "Next Question →"}</button>` : `<span class="muted-xs">Pick an option to check immediately</span>`}
        </div>
      </div>`;

    $$("#quiz-stage .quiz-opt").forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = Number(btn.dataset.oi);
        state.quizAnswers[i] = chosen;
        if (chosen === q.correct_index) state.streak += 1;
        else state.streak = 0;
        $("#practice-streak-val").textContent = String(state.streak);
        renderQuizQuestion();
      });
    });

    $("#btn-q-hint").addEventListener("click", () => {
      $("#quiz-hint-slot").innerHTML = `<div class="quiz-hint-box"><strong>Hint:</strong> ${esc(q.hint)}</div>`;
    });
    $("#btn-q-exit").addEventListener("click", resetQuizStage);
    const next = $("#btn-q-next");
    if (next) {
      next.addEventListener("click", () => {
        if (isLast) finishQuiz();
        else {
          state.quizIdx += 1;
          renderQuizQuestion();
        }
      });
    }
  }

  async function finishQuiz() {
    const qz = state.activeQuiz;
    const elapsed = Math.max(12, Math.round((Date.now() - state.quizStartedAt) / 1000));
    const correct = qz.questions.reduce((acc, q, i) => acc + (state.quizAnswers[i] === q.correct_index ? 1 : 0), 0);

    try {
      let pct = Math.round((correct / qz.total_questions) * 100);
      if (qz.mode === "diagnostic") {
        const res = await api("/api/practice/diagnostic/submit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            time_spent_secs: elapsed,
            answers: qz.questions.map((q, i) => ({
              subject_id: q.subject_id,
              topic_id: q.topic_id,
              correct: state.quizAnswers[i] === q.correct_index,
            })),
          }),
        });
        state.report = res.report;
        if (res.report.session) syncSessionTimer(res.report.session);
        pct = res.percentage;
      } else {
        const res = await api("/api/practice/submit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            topic_id: qz.topic_id,
            difficulty: qz.adaptive_difficulty,
            total_questions: qz.total_questions,
            correct_answers: correct,
            time_spent_secs: elapsed,
          }),
        });
        state.report = res.report;
        if (res.report.session) syncSessionTimer(res.report.session);
        pct = res.percentage;
      }

      state.simulatedSubjects = {};
      renderAllActiveViews();

      $("#quiz-stage").classList.add("hidden");
      $("#quiz-summary-stage").classList.remove("hidden");
      const col = pct >= 75 ? "#1F8A5B" : pct >= 55 ? "#D98A1C" : "#C44230";

      $("#quiz-summary-stage").innerHTML = `
        <div class="card quiz-shell" style="text-align:center;">
          <span class="badge badge-good">Your Gap Map Is Now Unlocked</span>
          <div class="mono" style="font-size:46px;font-weight:700;color:${col};margin:10px 0 4px;">${pct}%</div>
          <p style="color:#46545D;font-size:15px;">You got <strong>${correct} out of ${qz.total_questions}</strong> right in ${elapsed}s.</p>
          <div style="display:flex;justify-content:center;gap:10px;margin-top:22px;flex-wrap:wrap;">
            <button id="btn-sum-retry" class="btn btn-secondary">Take Another Quiz</button>
            <button id="btn-sum-map" class="btn btn-primary">Open My Gap Map →</button>
          </div>
        </div>`;

      $("#btn-sum-retry").addEventListener("click", resetQuizStage);
      $("#btn-sum-map").addEventListener("click", () => {
        resetQuizStage();
        switchView("analyzer");
      });
      toast("Your real mastery map has been updated!");
    } catch (err) {
      toast(err.message, true);
    }
  }

  // ------------------------------------------------------------------
  // VIEW 3: STUDY PLAN & RESOURCES
  // ------------------------------------------------------------------
  function renderChecklistSection() {
    const sm = state.report?.summary;
    const plan = state.report?.study_plan || [];

    if (!sm?.has_assessments || !plan.length) {
      $("#plan-checklist-card").classList.add("hidden");
      $("#plan-empty-banner").classList.toggle("hidden", Boolean(sm?.has_assessments));
      $("#plan-subtitle").textContent = sm?.has_assessments
        ? "No weak topics below 74% right now — explore resources below to push even further."
        : "Complete your first diagnostic quiz or log scores to unlock your personalized recovery plan.";
      return;
    }

    $("#plan-empty-banner").classList.add("hidden");
    $("#plan-checklist-card").classList.remove("hidden");
    $("#plan-subtitle").textContent = "Check off your weekly recovery steps and explore free engineering resources matched to your gaps.";

    const done = plan.filter((p) => p.completed).length;
    const pct = (done / plan.length) * 100;

    EVCharts.renderReadinessRing($("#plan-progress-ring"), pct, 56, 6);
    const label = document.createElement("span");
    label.className = "muted-xs";
    label.innerHTML = `<strong class="mono" style="color:#141E24;">${done}/${plan.length}</strong> done`;
    $("#plan-progress-ring").appendChild(label);

    $("#interactive-checklist").innerHTML = plan
      .map(
        (p) => `
      <div class="check-card${p.completed ? " done" : ""}">
        <button class="check-box" data-tid="${p.topic_id}" data-done="${p.completed ? "1" : "0"}" aria-label="Toggle ${esc(p.topic_name)} complete">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><polyline points="20 6 9 17 4 12"/></svg>
        </button>
        <div style="flex:1;">
          <div class="check-title">${esc(p.subject_short)}: ${esc(p.topic_name)}</div>
          <div class="check-desc">${esc(p.action)} <span class="mono">(~${p.estimated_mins} min)</span></div>
          ${p.youtube_url ? `<div style="margin-top:6px;"><a href="${esc(p.youtube_url)}" target="_blank" rel="noopener noreferrer" class="btn-yt">▶ YouTube Lecture ↗</a></div>` : ""}
        </div>
      </div>`
      )
      .join("");

    $$("#interactive-checklist .check-box").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const tid = Number(btn.dataset.tid);
        const nextDone = btn.dataset.done !== "1";
        try {
          await api(`/api/me/checklist/${tid}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ completed: nextDone }),
          });
          const item = state.report.study_plan.find((x) => x.topic_id === tid);
          if (item) item.completed = nextDone;
          state.report.summary.study_plan_completed = state.report.study_plan.filter((x) => x.completed).length;
          renderChecklistSection();
          renderAnalyzer();
          toast(nextDone ? "Marked complete!" : "Moved back to active plan.");
        } catch (err) {
          toast(err.message, true);
        }
      });
    });
  }

  async function loadResources() {
    const params = new URLSearchParams();
    if ($("#res-subject-filter").value) params.set("subject_id", $("#res-subject-filter").value);
    if ($("#res-type-filter").value) params.set("resource_type", $("#res-type-filter").value);
    if ($("#res-diff-filter").value) params.set("difficulty", $("#res-diff-filter").value);
    if ($("#res-search-input").value.trim()) params.set("search", $("#res-search-input").value.trim());

    try {
      const data = await api(`/api/me/resources?${params.toString()}`);
      state.resources = data.resources;
      renderResources();
    } catch (err) {
      toast(err.message, true);
    }
  }

  function renderResources() {
    const grid = $("#resources-grid");
    if (!state.resources.length) {
      grid.innerHTML = `<div class="card muted-xs" style="grid-column:1/-1;text-align:center;">No resources match those filters.</div>`;
      return;
    }

    grid.innerHTML = state.resources
      .map((res) => {
        const done = res.progress_status === "completed";
        const saved = res.progress_status === "bookmarked";
        const diffCls = res.difficulty === "Foundational" ? "badge-good" : res.difficulty === "Intermediate" ? "badge-warn" : "badge-neutral";
        const fitBadge = res.match_score != null
          ? `<span class="resource-match">${res.match_score}% fit</span>`
          : `<span class="badge badge-accent">Starter Guide</span>`;
        return `
          <article class="resource-card${done ? " completed" : ""}">
            <div class="resource-top">
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <span class="badge badge-neutral">${esc(res.subject_short)}</span>
                <span class="badge ${diffCls}">${esc(res.difficulty)}</span>
              </div>
              ${fitBadge}
            </div>
            <div>
              <h3 class="resource-title">${esc(res.title)}</h3>
              <div class="resource-provider">${esc(res.provider)} · ${esc(res.resource_type)} · ${res.duration_mins} min</div>
            </div>
            <p class="resource-summary">${esc(res.summary)}</p>
            <div class="resource-reason">${esc(res.reason)}</div>
            <div class="resource-actions">
              ${res.is_external_search
                ? `<span class="muted-xs">Free YouTube lecture search</span>`
                : `<div style="display:flex;gap:6px;">
                     <button class="btn btn-sm ${saved ? "btn-primary" : "btn-secondary"} btn-res-stat" data-rid="${res.id}" data-stat="${saved ? "" : "bookmarked"}">${saved ? "Saved" : "Save"}</button>
                     <button class="btn btn-sm ${done ? "btn-primary" : "btn-ghost"} btn-res-stat" data-rid="${res.id}" data-stat="${done ? "" : "completed"}">${done ? "✓ Done" : "Done"}</button>
                   </div>`}
              <a href="${esc(res.url)}" target="_blank" rel="noopener noreferrer" class="${res.provider === "YouTube" ? "btn-yt" : "btn btn-sm btn-secondary"}">${res.provider === "YouTube" ? "▶ YouTube ↗" : "Open ↗"}</a>
            </div>
          </article>`;
      })
      .join("");

    $$("#resources-grid .btn-res-stat").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/me/resources/${btn.dataset.rid}/status`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: btn.dataset.stat || null }),
          });
          await loadResources();
        } catch (err) {
          toast(err.message, true);
        }
      });
    });
  }

  // ------------------------------------------------------------------
  // VIEW 4: PROGRESS & REPORT (truthful dashes for new users!)
  // ------------------------------------------------------------------
  function renderProgressView() {
    const r = state.report;
    if (!r) return;
    const sm = r.summary;
    const s = r.student;

    $("#progress-subtitle").textContent = `${s.name} (${s.department} Sem ${s.semester}) · Target ${s.target_score}%`;
    $("#progress-kpis").innerHTML = `
      <div class="kpi-card"><div class="kpi-label">Overall Mastery</div><div class="kpi-value">${sm.overall_avg != null ? `${sm.overall_avg}%` : "—"}</div><div class="kpi-foot">${sm.total_assessments} assessment${sm.total_assessments === 1 ? "" : "s"} logged</div></div>
      <div class="kpi-card"><div class="kpi-label">ML Next Forecast</div><div class="kpi-value">${sm.predicted_next_score != null ? `${sm.predicted_next_score}%` : "—"}</div><div class="kpi-foot">${statusBadge(sm.risk_tier)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Target Gap</div><div class="kpi-value">${sm.target_gap != null ? `${sm.target_gap}%` : "—"}</div><div class="kpi-foot">To reach ${sm.target_score}%</div></div>
      <div class="kpi-card"><div class="kpi-label">Resources Finished</div><div class="kpi-value">${sm.completed_resources_count}</div><div class="kpi-foot">${sm.bookmarked_resources_count} saved for later</div></div>
    `;

    $("#progress-strengths-chips").innerHTML = r.strong_topics.length
      ? r.strong_topics.slice(0, 8).map((t) => `<span class="strength-chip">${esc(t.subject_short)} · ${esc(t.topic_name)} <span class="mono">${t.mastery_score}%</span></span>`).join("")
      : `<span class="muted-xs">${sm.has_assessments ? "Build topics above 74% to collect strengths here!" : "Complete your first quiz to discover your strong topics."}</span>`;

    renderTrajectory();
  }

  function renderTrajectory() {
    const r = state.report;
    if (!r) return;
    const f = $("#trajectory-subject-filter").value;
    const pts = f === "all" ? r.timeline : r.timeline.filter((p) => p.subject_short === f);
    EVCharts.renderTrajectoryLine($("#progress-trajectory-chart"), pts, r.student.target_score);
  }

  async function loadStudentHistory() {
    const data = await api("/api/scores?limit=40");
    if (!data.scores.length) {
      $("#student-history-table").innerHTML = `<tbody><tr><td style="padding:18px;color:#6B7880;">No scores logged yet. Add a quiz score above or take the 6-question diagnostic!</td></tr></tbody>`;
      return;
    }
    const head = `<thead><tr><th>Date</th><th>Subject / Topic</th><th>Assessment</th><th>Score</th><th class="no-print"></th></tr></thead>`;
    const rows = data.scores
      .map(
        (r) => `
      <tr>
        <td class="mono" style="white-space:nowrap;font-size:12px;color:#6B7880;">${esc(r.taken_date)}</td>
        <td><span class="badge badge-neutral">${esc(r.subject_short)}</span> ${esc(r.topic_name)}</td>
        <td style="font-size:12.5px;color:#46545D;">${esc(r.assessment_title)}</td>
        <td class="mono" style="white-space:nowrap;font-weight:700;color:${r.percentage < 56 ? "#C44230" : r.percentage < 74 ? "#B86E10" : "#1F8A5B"};">${r.score}/${r.max_score} (${r.percentage}%)</td>
        <td class="no-print" style="text-align:right;"><button class="btn btn-danger-ghost btn-del-sc" data-id="${r.id}">Remove</button></td>
      </tr>`
      )
      .join("");
    $("#student-history-table").innerHTML = head + `<tbody>${rows}</tbody>`;
    $$("#student-history-table .btn-del-sc").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/scores/${btn.dataset.id}`, { method: "DELETE" });
          state.simulatedSubjects = {};
          state.report = await api("/api/me/report");
          renderAllActiveViews();
          toast("Removed score & updated gap analysis.");
        } catch (err) {
          toast(err.message, true);
        }
      });
    });
  }

  async function handleAddScore(e) {
    e.preventDefault();
    const btn = $("#btn-save-score");
    const scoreVal = Number($("#score-val").value);
    const maxVal = Number($("#score-max").value);
    if (scoreVal > maxVal) {
      toast("Marks got cannot exceed Out Of marks.", true);
      return;
    }
    btn.disabled = true;
    btn.textContent = "Saving…";
    try {
      const res = await api("/api/scores", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject_id: Number($("#score-subject").value),
          topic_id: Number($("#score-topic").value),
          assessment_title: $("#score-title").value.trim(),
          assessment_type: $("#score-type").value,
          score: scoreVal,
          max_score: maxVal,
          taken_date: $("#score-date").value,
        }),
      });
      $("#score-title").value = "";
      $("#score-val").value = "";
      state.simulatedSubjects = {};
      state.report = await api("/api/me/report");
      if (state.report.session) syncSessionTimer(state.report.session);
      renderAllActiveViews();
      toast(`Saved ${res.percentage}%! Your gap map is refreshed.`);
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Save Score & Refresh Gaps";
    }
  }

  async function uploadCSV(file) {
    const fd = new FormData();
    fd.append("file", file);
    const box = $("#csv-upload-result");
    try {
      const res = await api("/api/scores/upload", { method: "POST", body: fd });
      box.className = "upload-result";
      box.innerHTML = `Imported <strong>${res.inserted_scores}</strong> scores privately into your account.` +
        (res.error_count ? ` (${res.error_count} skipped)` : "");
      box.classList.remove("hidden");
      state.simulatedSubjects = {};
      state.report = await api("/api/me/report");
      renderAllActiveViews();
      toast(`Imported ${res.inserted_scores} scores!`);
    } catch (err) {
      box.className = "upload-result error";
      box.textContent = err.message;
      box.classList.remove("hidden");
    } finally {
      $("#csv-file-input").value = "";
    }
  }

  window.NexbodhBridge = {
    api: (url, opts) => api(url, opts),
    toast: (msg, isErr) => toast(msg, isErr),
    switchView: (v) => switchView(v),
    askPasswordConfirm: (title, desc, label) => askPasswordConfirm(title, desc, label),
    getToken: () => state.token,
    getStudent: () => state.student,
    getCurriculum: () => state.curriculum,
    getReport: () => state.report,
  };

  document.addEventListener("DOMContentLoaded", bootstrap);
})();
