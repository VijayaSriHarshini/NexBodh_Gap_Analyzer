/* Nexbodh v4 Modules: Multi-Course Catalog, Daily Learning Streaks, AI Short Notes, AI Personal Tutor, Admin Dashboard */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const esc = (s) => String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

  const bridge = () => window.NexbodhBridge || {};
  const api = (url, opts) => bridge().api(url, opts);
  const toast = (msg, isErr = false) => bridge().toast?.(msg, isErr);

  let courseCatalog = [];
  let activeNoteId = null;
  let adminUsersCache = [];

  // -------------------------------------------------------------------
  // 1. Multi-Course Dynamic Specialization & Year Caps (B.Tech/BCA/BBA/B.Com/MCA)
  // -------------------------------------------------------------------
  async function loadCourseCatalog() {
    try {
      const res = await fetch("/api/courses");
      if (!res.ok) return;
      const data = await res.json();
      courseCatalog = data.programs || [];
      bindProgramSelect("reg-program", "reg-dept", "reg-year");
      bindProgramSelect("syl-web-program", "syl-web-dept", "syl-web-year");
      bindProgramSelect("set-program", "set-dept", "set-year");
      bindProgramYearOnly("cfm-program", "cfm-year");
    } catch (_) {}
  }

  function findProgram(code) {
    return courseCatalog.find((p) => p.code.toLowerCase() === String(code || "").toLowerCase()) || courseCatalog[0];
  }

  function applyProgramOptions(progId, deptId, yearId, preferredDept = "") {
    const progEl = $(`#${progId}`);
    if (!progEl || !courseCatalog.length) return;
    const info = findProgram(progEl.value);
    if (!info) return;

    const deptEl = deptId ? $(`#${deptId}`) : null;
    if (deptEl && deptEl.tagName === "SELECT") {
      const current = preferredDept || deptEl.value;
      deptEl.innerHTML = info.specializations
        .map((sp) => `<option value="${esc(sp.value)}">${esc(sp.label)}</option>`)
        .join("");
      if (info.specializations.some((sp) => sp.value === current)) {
        deptEl.value = current;
      }
    }

    const yearEl = yearId ? $(`#${yearId}`) : null;
    if (yearEl) {
      const prevYear = Number(yearEl.value) || 1;
      const maxY = Number(info.max_years) || 4;
      let opts = "";
      for (let y = 1; y <= maxY; y++) {
        opts += `<option value="${y}">Year ${y}</option>`;
      }
      yearEl.innerHTML = opts;
      yearEl.value = String(Math.min(prevYear, maxY));
    }
  }

  function bindProgramSelect(progId, deptId, yearId) {
    const progEl = $(`#${progId}`);
    if (!progEl || progEl.dataset.v4Bound) return;
    progEl.dataset.v4Bound = "1";
    progEl.addEventListener("change", () => applyProgramOptions(progId, deptId, yearId));
    applyProgramOptions(progId, deptId, yearId);
  }

  function bindProgramYearOnly(progId, yearId) {
    const progEl = $(`#${progId}`);
    if (!progEl || progEl.dataset.v4Bound) return;
    progEl.dataset.v4Bound = "1";
    progEl.addEventListener("change", () => applyProgramOptions(progId, null, yearId));
  }

  // -------------------------------------------------------------------
  // 2. Daily Learning Streaks (IST Asia/Kolkata)
  // -------------------------------------------------------------------
  function renderStreak(data) {
    if (!data) return;
    const pill = $("#top-streak-pill");
    const cnt = $("#top-streak-count");
    if (cnt) cnt.textContent = `${data.current_streak || 0}d`;
    if (pill) {
      pill.classList.toggle("active-today", Boolean(data.active_today));
      pill.title = `${data.current_streak || 0} day streak · Best ${data.longest_streak || 0}d · Today: ${data.today_actions || 0} actions (IST)`;
    }
    const elCur = $("#streak-current");
    const elLong = $("#streak-longest");
    const elTot = $("#streak-total-days");
    if (elCur) elCur.textContent = String(data.current_streak || 0);
    if (elLong) elLong.textContent = String(data.longest_streak || 0);
    if (elTot) elTot.textContent = String(data.total_active_days || 0);

    const strip = $("#streak-days-strip");
    if (strip && Array.isArray(data.days_30)) {
      strip.innerHTML = data.days_30.map((d) => {
        let lvl = "";
        if (d.count >= 4) lvl = "lvl-3";
        else if (d.count >= 2) lvl = "lvl-2";
        else if (d.count >= 1) lvl = "lvl-1";
        return `<div class="streak-day ${lvl}${d.is_today ? " today" : ""}" title="${esc(d.label)}: ${d.count} action(s)">${esc(d.weekday)}</div>`;
      }).join("");
    }
  }

  async function refreshStreak() {
    if (!bridge().getToken?.()) return;
    try {
      const data = await api("/api/me/streak");
      renderStreak(data);
    } catch (_) {}
  }

  // -------------------------------------------------------------------
  // 3. AI Exam Short Notes Generator (Gemini API only)
  // -------------------------------------------------------------------
  function populateSubjectHelpers(curriculum) {
    const subs = (curriculum && curriculum.subjects) || [];
    const dl = $("#notes-subjects-list");
    if (dl) {
      dl.innerHTML = subs.map((s) => `<option value="${esc(s.name)}"></option>`).join("");
    }
    const sel = $("#tutor-subject");
    if (sel) {
      const prev = sel.value;
      sel.innerHTML = `<option value="">All my subjects</option>` +
        subs.map((s) => `<option value="${esc(s.name)}">${esc(s.name)} (${esc(s.code)})</option>`).join("");
      if (subs.some((s) => s.name === prev)) sel.value = prev;
    }
  }

  function showAiBadge(badgeSel, warnSel, configured, model) {
    const b = $(badgeSel);
    const w = $(warnSel);
    if (b) {
      b.textContent = configured ? `AI Ready · ${model || "gemini-3.5-flash-lite"}` : "API Key Needed";
      b.className = `badge-soft ${configured ? "ok" : "warn"}`;
    }
    if (w) {
      if (configured) {
        w.classList.add("hidden");
        w.textContent = "";
      } else {
        w.textContent = "Gemini API key (GEMINI_API_KEY) is not configured on the server yet. Add the API key to enable AI Short Notes and AI Tutor.";
        w.classList.remove("hidden");
      }
    }
  }

  function setNotesStatus(msg, type = "info") {
    const el = $("#notes-status");
    if (!el) return;
    if (!msg) {
      el.classList.add("hidden");
      return;
    }
    el.textContent = msg;
    el.className = `syl-status ${type}`;
    el.classList.remove("hidden");
  }

  async function loadNotesLibrary() {
    try {
      const data = await api("/api/me/notes");
      showAiBadge("#notes-ai-badge", "#notes-ai-warning", data.ai_configured, data.ai_model);
      const list = $("#notes-library-list");
      const notes = data.notes || [];
      $("#notes-count-label").textContent = `${notes.length} saved`;
      if (!notes.length) {
        list.innerHTML = `<div class="muted-xs" style="padding:10px 0;">No short notes saved yet. Upload a lecture PDF or paste notes above.</div>`;
        return;
      }
      list.innerHTML = notes.map((n) => `
        <button type="button" class="notes-lib-item${n.id === activeNoteId ? " active" : ""}" data-id="${n.id}">
          <div class="notes-lib-title">${esc(n.title)}</div>
          <div class="notes-lib-meta">${esc(n.subject_name)} · ${esc(n.language_mode)} · ${n.bullets_count} pts · ${n.flashcards_count} cards</div>
        </button>
      `).join("");
      list.querySelectorAll(".notes-lib-item").forEach((btn) => {
        btn.addEventListener("click", () => openSavedNote(Number(btn.dataset.id)));
      });
    } catch (err) {
      toast(err.message, true);
    }
  }

  function renderNoteDetail(noteObj) {
    activeNoteId = noteObj.id;
    $("#notes-empty-reader").classList.add("hidden");
    $("#notes-detail-view").classList.remove("hidden");
    $("#notes-detail-title").textContent = noteObj.title;
    $("#notes-detail-meta").textContent = `${noteObj.subject_name} · ${noteObj.language_mode.toUpperCase()}${noteObj.source_filename ? ` · ${noteObj.source_filename}` : ""}`;

    const n = noteObj.notes || {};
    const blocks = [];

    if (n.summary) {
      blocks.push(`<div class="note-section"><h3>Quick Revision Summary</h3><p style="margin:0;line-height:1.55;font-size:13.5px;">${esc(n.summary)}</p></div>`);
    }
    if (Array.isArray(n.easy_bullets) && n.easy_bullets.length) {
      blocks.push(`<div class="note-section"><h3>Easy Exam Bullet Points</h3><ul class="note-bullets">${n.easy_bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul></div>`);
    }
    if (Array.isArray(n.key_definitions) && n.key_definitions.length) {
      blocks.push(`<div class="note-section"><h3>Key Definitions</h3><div class="note-def-grid">${n.key_definitions.map((d) => `<div class="note-def-card"><div class="note-def-term">${esc(d.term)}</div><div>${esc(d.definition)}</div></div>`).join("")}</div></div>`);
    }
    if (Array.isArray(n.formulas_or_frameworks) && n.formulas_or_frameworks.length) {
      blocks.push(`<div class="note-section"><h3>Formulas / Syntax / Frameworks</h3><div class="note-def-grid">${n.formulas_or_frameworks.map((f) => `<div class="note-def-card"><div class="note-def-term">${esc(f.label)}</div><div style="white-space:pre-wrap;font-family:monospace;font-size:12.5px;">${esc(f.content)}</div></div>`).join("")}</div></div>`);
    }
    const renderQA = (title, items) => {
      if (!Array.isArray(items) || !items.length) return;
      blocks.push(`<div class="note-section"><h3>${esc(title)}</h3><div class="note-qa-list">${items.map((q) => `<div class="note-qa-item"><div class="note-qa-q">Q: ${esc(q.question)}</div><div style="white-space:pre-wrap;">${esc(q.answer)}</div></div>`).join("")}</div></div>`);
    };
    renderQA("Likely 2-Mark Questions", n.qa_2mark);
    renderQA("Likely 5-Mark Questions", n.qa_5mark);
    renderQA("Likely 10-Mark Essay Questions", n.qa_10mark);

    if (Array.isArray(n.flashcards) && n.flashcards.length) {
      blocks.push(`
        <div class="note-section">
          <h3>Interactive Flip Flashcards (click to reveal answer)</h3>
          <div class="flashcards-grid">
            ${n.flashcards.map((c, idx) => `
              <div class="flashcard" data-idx="${idx}" data-front="${esc(c.front)}" data-back="${esc(c.back)}" tabindex="0">
                <div class="flashcard-tag">Question</div>
                <div class="flashcard-text">${esc(c.front)}</div>
              </div>
            `).join("")}
          </div>
        </div>
      `);
    }
    if (Array.isArray(n.exam_tips) && n.exam_tips.length) {
      blocks.push(`<div class="note-section"><h3>Exam Tips &amp; Memory Tricks</h3><ul class="note-bullets">${n.exam_tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>`);
    }

    const body = $("#notes-rendered-body");
    body.innerHTML = blocks.join("");
    body.querySelectorAll(".flashcard").forEach((card) => {
      const toggle = () => {
        const flipped = card.classList.toggle("flipped");
        card.querySelector(".flashcard-tag").textContent = flipped ? "Answer" : "Question";
        card.querySelector(".flashcard-text").textContent = flipped ? card.dataset.back : card.dataset.front;
      };
      card.addEventListener("click", toggle);
      card.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    });

    document.querySelectorAll(".notes-lib-item").forEach((el) => {
      el.classList.toggle("active", Number(el.dataset.id) === activeNoteId);
    });
  }

  async function openSavedNote(noteId) {
    try {
      const data = await api(`/api/me/notes/${noteId}`);
      renderNoteDetail(data);
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function handleNotesPdf(file) {
    if (!file) return;
    const btn = $("#notes-pdf-btn");
    btn.disabled = true;
    setNotesStatus(`Reading "${file.name}" and generating exam short notes with Gemini AI…`, "info");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", $("#notes-title").value.trim());
    fd.append("subject_name", $("#notes-subject").value.trim() || "General");
    fd.append("language_mode", $("#notes-lang").value || "english");
    try {
      const res = await api("/api/me/notes/generate-pdf", { method: "POST", body: fd });
      setNotesStatus(`Generated exam short notes from ${res.page_count || 1} page(s) and saved privately!`, "info");
      renderNoteDetail(res);
      if (res.streak) renderStreak(res.streak);
      await loadNotesLibrary();
      toast("Short notes ready!");
    } catch (err) {
      setNotesStatus(err.message, "error");
    } finally {
      btn.disabled = false;
      $("#notes-pdf-input").value = "";
    }
  }

  async function handleNotesText() {
    const raw = ($("#notes-text-input").value || "").trim();
    if (raw.length < 40) {
      setNotesStatus("Please paste at least a short paragraph of notes (40+ characters).", "error");
      return;
    }
    const btn = $("#notes-text-btn");
    btn.disabled = true;
    setNotesStatus("Generating easy exam short notes with Gemini AI…", "info");
    try {
      const res = await api("/api/me/notes/generate-text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: $("#notes-title").value.trim() || "Exam Revision Notes",
          subject_name: $("#notes-subject").value.trim() || "General",
          text: raw,
          language_mode: $("#notes-lang").value || "english",
        }),
      });
      setNotesStatus("Short notes generated and saved privately!", "info");
      renderNoteDetail(res);
      if (res.streak) renderStreak(res.streak);
      await loadNotesLibrary();
      toast("Short notes ready!");
    } catch (err) {
      setNotesStatus(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  async function handleDeleteNote() {
    if (!activeNoteId) return;
    const pw = await bridge().askPasswordConfirm?.(
      "Confirm Note Deletion",
      "Re-enter your account password to permanently delete this saved AI note.",
      "Verify & Delete"
    );
    if (!pw) return;
    try {
      await api(`/api/me/notes/${activeNoteId}`, {
        method: "DELETE",
        headers: { "X-Confirm-Password": pw },
      });
      activeNoteId = null;
      $("#notes-detail-view").classList.add("hidden");
      $("#notes-empty-reader").classList.remove("hidden");
      await loadNotesLibrary();
      toast("Note deleted.");
    } catch (err) {
      toast(err.message, true);
    }
  }

  // -------------------------------------------------------------------
  // 4. AI Personal Tutor & Doubt Solver Chatbot
  // -------------------------------------------------------------------
  function renderTutorMessages(messages) {
    const box = $("#tutor-messages");
    if (!box) return;
    if (!messages || !messages.length) {
      box.innerHTML = `<div class="tutor-msg assistant">Hi! I'm your Nexbodh AI Personal Tutor. Ask any doubt in <strong>English</strong>, <strong>Tenglish</strong> (Telugu in English letters), or <strong>Telugu</strong> — I automatically know your course, syllabus, weak topics, and saved AI Notes.</div>`;
      return;
    }
    box.innerHTML = messages.map((m) => `
      <div class="tutor-msg ${m.role === "user" ? "user" : "assistant"}">${esc(m.message)}${m.subject_name ? `<div class="tutor-msg-meta">${esc(m.subject_name)}</div>` : ""}</div>
    `).join("");
    box.scrollTop = box.scrollHeight;
  }

  function appendTutorBubble(role, text, meta = "") {
    const box = $("#tutor-messages");
    if (!box) return;
    const div = document.createElement("div");
    div.className = `tutor-msg ${role}`;
    div.textContent = text;
    if (meta) {
      const m = document.createElement("div");
      m.className = "tutor-msg-meta";
      m.textContent = meta;
      div.appendChild(m);
    }
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    return div;
  }

  function renderQuickChips(report) {
    const wrap = $("#tutor-quick-chips");
    if (!wrap) return;
    const gaps = (report && report.topic_gaps) || [];
    const weak = gaps.filter((g) => g.mastery_pct < 75).slice(0, 3);
    const chips = weak.length
      ? weak.map((g) => `Explain "${g.topic_name}" easy ga Tenglish lo`)
      : [
          "Explain a key exam topic with a real-life example",
          "Give me a 5-mark answer structure for my next exam",
          "Naa syllabus lo difficult topics ni easy points lo cheppu",
        ];
    wrap.innerHTML = chips.map((c) => `<button type="button" class="tutor-chip">${esc(c)}</button>`).join("");
    wrap.querySelectorAll(".tutor-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#tutor-input").value = btn.textContent;
        $("#tutor-input").focus();
      });
    });
  }

  async function loadTutorHistory() {
    try {
      const data = await api("/api/me/tutor/history");
      showAiBadge("#tutor-ai-badge", "#tutor-ai-warning", data.ai_configured, data.ai_model);
      renderTutorMessages(data.messages || []);
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function handleTutorAsk(e) {
    e.preventDefault();
    const input = $("#tutor-input");
    const msg = (input.value || "").trim();
    if (!msg) return;
    const subject = $("#tutor-subject").value || "";
    const lang = $("#tutor-lang").value || "auto";
    const sendBtn = $("#tutor-send-btn");

    appendTutorBubble("user", msg, subject);
    input.value = "";
    sendBtn.disabled = true;
    const thinking = appendTutorBubble("assistant", "Thinking…");

    try {
      const res = await api("/api/me/tutor/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg, subject_name: subject, language_mode: lang }),
      });
      thinking.textContent = res.reply;
      if (res.used_notes_context) {
        const meta = document.createElement("div");
        meta.className = "tutor-msg-meta";
        meta.textContent = "Grounded in your saved notes & syllabus";
        thinking.appendChild(meta);
      }
      if (res.streak) renderStreak(res.streak);
    } catch (err) {
      thinking.textContent = `Error: ${err.message}`;
    } finally {
      sendBtn.disabled = false;
      $("#tutor-messages").scrollTop = $("#tutor-messages").scrollHeight;
    }
  }

  async function handleClearTutor() {
    const pw = await bridge().askPasswordConfirm?.(
      "Confirm Chat History Reset",
      "Re-enter your account password to permanently clear your AI Tutor chat history.",
      "Verify & Clear"
    );
    if (!pw) return;
    try {
      await api("/api/me/tutor/history", {
        method: "DELETE",
        headers: { "X-Confirm-Password": pw },
      });
      renderTutorMessages([]);
      toast("Tutor chat cleared.");
    } catch (err) {
      toast(err.message, true);
    }
  }

  // -------------------------------------------------------------------
  // 5. Admin Users & Audit Log Dashboard
  // -------------------------------------------------------------------
  async function loadAdminDashboard() {
    try {
      const [ov, usr, lgs] = await Promise.all([
        api("/api/admin/overview"),
        api(`/api/admin/users?q=${encodeURIComponent($("#admin-user-search")?.value || "")}&program=${encodeURIComponent($("#admin-program-filter")?.value || "")}`),
        api(`/api/admin/logs?event_type=${encodeURIComponent($("#admin-event-filter")?.value || "")}&q=${encodeURIComponent($("#admin-log-search")?.value || "")}`),
      ]);

      $("#admin-kpis").innerHTML = [
        { label: "Total Users", val: ov.total_users, sub: `${ov.active_today_ist} active today (IST)` },
        { label: "Live Sessions", val: ov.active_sessions, sub: "Active right now" },
        { label: "Quizzes Logged", val: ov.total_quizzes, sub: `${ov.community_colleges} colleges saved` },
        { label: "AI Notes / Doubts", val: `${ov.total_notes} / ${ov.total_doubts}`, sub: ov.ai_configured ? `Gemini ready` : "GEMINI_API_KEY missing" },
        { label: "Audit Log Events", val: ov.total_logs, sub: ov.persistent_storage?.enabled ? "Firestore synced" : "Local SQLite" },
      ].map((k) => `
        <div class="kpi-card">
          <div class="kpi-label">${esc(k.label)}</div>
          <div class="kpi-value">${esc(k.val)}</div>
          <div class="kpi-sub">${esc(k.sub)}</div>
        </div>
      `).join("");

      $("#admin-program-breakdown").innerHTML = (ov.by_program || []).length
        ? ov.by_program.map((p) => `<span class="admin-stat-pill">${esc(p.program)}: ${p.count}</span>`).join("")
        : `<span class="muted-xs">No registered users yet.</span>`;

      $("#admin-colleges-breakdown").innerHTML = (ov.top_colleges || []).length
        ? ov.top_colleges.map((c) => `<span class="admin-stat-pill">${esc(c.college)}: ${c.count}</span>`).join("")
        : `<span class="muted-xs">No colleges recorded yet.</span>`;

      adminUsersCache = usr.users || [];
      renderAdminUsersTable(adminUsersCache);

      const evSel = $("#admin-event-filter");
      if (evSel && Array.isArray(lgs.event_types)) {
        const prev = evSel.value;
        evSel.innerHTML = `<option value="">All Events</option>` + lgs.event_types.map((ev) => `<option value="${esc(ev)}">${esc(ev)}</option>`).join("");
        evSel.value = prev;
      }
      renderAdminLogsTable(lgs.logs || []);
    } catch (err) {
      toast(err.message, true);
    }
  }

  function renderAdminUsersTable(users) {
    const tb = $("#admin-users-tbody");
    if (!users.length) {
      tb.innerHTML = `<tr><td colspan="8" class="muted-xs" style="text-align:center;padding:18px;">No matching users found.</td></tr>`;
      return;
    }
    tb.innerHTML = users.map((u) => `
      <tr>
        <td><strong>${esc(u.name)}</strong><div class="muted-xs">${esc(u.email)} · ${esc(u.roll_no)}</div></td>
        <td>${esc(u.program)}<div class="muted-xs">${esc(u.department)} · Y${u.year_of_study} S${u.semester}</div></td>
        <td>${esc(u.college_name || "—")}<div class="muted-xs">${esc(u.regulation || "")} ${u.syllabus_confirmed ? "✓" : ""}</div></td>
        <td>${u.quizzes_count}${u.avg_score !== null ? ` (${u.avg_score}%)` : ""}</td>
        <td>${u.notes_count} / ${u.doubts_count}</td>
        <td>🔥 ${u.current_streak}d <span class="muted-xs">(best ${u.longest_streak}d)</span></td>
        <td class="muted-xs">${esc(u.last_active_ist || u.created_at || "—")}</td>
        <td><button type="button" class="btn btn-secondary btn-sm admin-view-user-btn" data-id="${u.id}">Logs</button></td>
      </tr>
    `).join("");
    tb.querySelectorAll(".admin-view-user-btn").forEach((b) => {
      b.addEventListener("click", () => openAdminUserDetail(Number(b.dataset.id)));
    });
  }

  function renderAdminLogsTable(logs) {
    const tb = $("#admin-logs-tbody");
    if (!logs.length) {
      tb.innerHTML = `<tr><td colspan="4" class="muted-xs" style="text-align:center;padding:18px;">No activity logs yet.</td></tr>`;
      return;
    }
    tb.innerHTML = logs.map((l) => `
      <tr>
        <td class="muted-xs" style="white-space:nowrap;">${esc(l.created_at_ist)}</td>
        <td><span class="ev-pill ${esc(l.event_type)}">${esc(l.event_type)}</span></td>
        <td><strong>${esc(l.user_name || "—")}</strong><div class="muted-xs">${esc(l.user_email || "")}</div></td>
        <td>${esc(l.summary)}</td>
      </tr>
    `).join("");
  }

  async function openAdminUserDetail(userId) {
    try {
      const d = await api(`/api/admin/users/${userId}/logs`);
      const u = d.user;
      $("#admin-user-modal-title").textContent = `${u.name} (${u.roll_no})`;
      $("#admin-user-modal-sub").textContent = `${u.email} · ${u.program} ${u.department} · Y${u.year_of_study} S${u.semester} · ${u.college_name || "College not set"}`;

      const sections = [];
      sections.push(`<div class="admin-detail-section"><h4>Streak &amp; Profile</h4><div class="muted-xs">Current streak: <strong>${d.streak.current_streak}d</strong> · Longest: <strong>${d.streak.longest_streak}d</strong> · Target: <strong>${u.target_score}%</strong> · Attendance: <strong>${u.attendance_pct}%</strong> · Joined: ${esc(u.created_at)}</div></div>`);

      sections.push(`<div class="admin-detail-section"><h4>Activity Log Timeline (${d.activity_logs.length})</h4>${d.activity_logs.length ? d.activity_logs.map((l) => `<div style="font-size:12.5px;padding:4px 0;border-bottom:1px solid #eef1f6;"><span class="ev-pill ${esc(l.event_type)}">${esc(l.event_type)}</span> <span class="muted-xs">${esc(l.created_at_ist)}</span> — ${esc(l.summary)}</div>`).join("") : `<div class="muted-xs">No logs recorded yet.</div>`}</div>`);

      sections.push(`<div class="admin-detail-section"><h4>Saved AI Notes (${d.notes.length})</h4>${d.notes.length ? d.notes.map((n) => `<div style="font-size:12.5px;padding:3px 0;"><strong>${esc(n.title)}</strong> · ${esc(n.subject_name)} · ${esc(n.language_mode)} ${n.source_filename ? `(${esc(n.source_filename)})` : ""}</div>`).join("") : `<div class="muted-xs">No notes generated yet.</div>`}</div>`);

      sections.push(`<div class="admin-detail-section"><h4>AI Tutor Doubts (${d.doubts.length} msgs)</h4>${d.doubts.length ? d.doubts.slice(0, 20).map((m) => `<div style="font-size:12.5px;padding:4px 0;border-bottom:1px solid #eef1f6;"><strong>${esc(m.role)}:</strong> ${esc(String(m.message).slice(0, 240))}</div>`).join("") : `<div class="muted-xs">No tutor chats yet.</div>`}</div>`);

      sections.push(`<div class="admin-detail-section"><h4>Logged Assessments (${d.quizzes.length})</h4>${d.quizzes.length ? d.quizzes.slice(0, 20).map((q) => `<div style="font-size:12.5px;padding:3px 0;"><strong>${esc(q.assessment_title)}</strong> · ${esc(q.subject_code)} · ${q.percentage}% (${q.taken_date})</div>`).join("") : `<div class="muted-xs">No scores logged yet.</div>`}</div>`);

      $("#admin-user-detail-body").innerHTML = sections.join("");
      $("#admin-user-backdrop").classList.remove("hidden");
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function downloadAdminCsv(endpoint, filename) {
    const pw = await bridge().askPasswordConfirm?.(
      "Confirm Admin CSV Export",
      "Re-enter your admin password to export user/audit log records.",
      "Verify & Export"
    );
    if (!pw) return;
    try {
      const tok = bridge().getToken?.();
      const res = await fetch(endpoint, {
        headers: {
          Authorization: `Bearer ${tok}`,
          "X-Confirm-Password": pw,
        },
      });
      if (!res.ok) {
        let msg = "Failed to export CSV.";
        try {
          const err = await res.json();
          msg = err.detail || msg;
        } catch (_) {}
        throw new Error(msg);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(err.message, true);
    }
  }

  // -------------------------------------------------------------------
  // Wire listeners + Public hook API called from app.js
  // -------------------------------------------------------------------
  // -------------------------------------------------------------------
  // 6. Forgot Password (3-step Email OTP verification)
  // -------------------------------------------------------------------
  function initForgotPassword() {
    const panel = $("#forgot-password-panel");
    const loginForm = $("#form-login");
    const regForm = $("#form-register");
    const fSend = $("#form-fp-send");
    const fVerify = $("#form-fp-verify");
    const fReset = $("#form-fp-reset");
    const errBox = $("#fp-error");
    const msgBox = $("#fp-msg");
    const badge = $("#fp-step-badge");
    if (!panel || !loginForm) return;

    let fpEmail = "";
    let fpResetToken = "";

    const setErr = (txt) => {
      if (!errBox) return;
      errBox.textContent = txt || "";
      errBox.classList.toggle("hidden", !txt);
    };
    const setMsg = (txt) => {
      if (!msgBox) return;
      msgBox.textContent = txt || "";
      msgBox.classList.toggle("hidden", !txt);
    };
    const showStep = (step) => {
      setErr("");
      fSend?.classList.toggle("hidden", step !== 1);
      fVerify?.classList.toggle("hidden", step !== 2);
      fReset?.classList.toggle("hidden", step !== 3);
      if (badge) badge.textContent = `Step ${step} of 3`;
    };
    const openPanel = () => {
      loginForm.classList.add("hidden");
      regForm?.classList.add("hidden");
      panel.classList.remove("hidden");
      setMsg("");
      const typed = ($("#login-email")?.value || "").trim();
      if (typed && typed.includes("@") && $("#fp-email")) $("#fp-email").value = typed;
      showStep(1);
    };
    const closePanel = () => {
      panel.classList.add("hidden");
      loginForm.classList.remove("hidden");
      setErr("");
      setMsg("");
      fpResetToken = "";
    };

    const parseJson = async (res) => {
      const t = await res.text();
      try { return t ? JSON.parse(t) : {}; } catch (_) { return { detail: t || "Request failed." }; }
    };

    async function sendOtp(email) {
      const btn = $("#btn-fp-send");
      if (btn) { btn.disabled = true; btn.textContent = "Sending OTP…"; }
      setErr(""); setMsg("");
      try {
        const res = await fetch("/api/auth/forgot-password/send-otp", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email }),
        });
        const data = await parseJson(res);
        if (!res.ok) throw new Error(data.detail || "Could not send OTP.");
        fpEmail = email;
        $("#fp-sent-hint").textContent = `We sent a 6-digit OTP to ${email}. It expires in 10 minutes.`;
        setMsg(data.message || "OTP sent! Check your inbox (and spam folder).");
        showStep(2);
      } catch (err) {
        setErr(err.message);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Send OTP to Email →"; }
      }
    }

    $("#btn-forgot-pw")?.addEventListener("click", openPanel);
    $("#btn-forgot-back")?.addEventListener("click", closePanel);
    $("#auth-tab-login")?.addEventListener("click", () => panel.classList.add("hidden"));
    $("#auth-tab-register")?.addEventListener("click", () => panel.classList.add("hidden"));

    fSend?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = ($("#fp-email")?.value || "").trim().toLowerCase();
      if (!email) return;
      await sendOtp(email);
    });

    $("#btn-fp-resend")?.addEventListener("click", async () => {
      if (!fpEmail) return;
      await sendOtp(fpEmail);
    });

    fVerify?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const otp = ($("#fp-otp")?.value || "").replace(/\D/g, "");
      const btn = $("#btn-fp-verify");
      if (btn) { btn.disabled = true; btn.textContent = "Verifying…"; }
      setErr(""); setMsg("");
      try {
        const res = await fetch("/api/auth/forgot-password/verify-otp", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email: fpEmail, otp }),
        });
        const data = await parseJson(res);
        if (!res.ok) throw new Error(data.detail || "Invalid OTP.");
        fpResetToken = data.reset_token;
        setMsg("OTP verified! Set your new password below.");
        showStep(3);
      } catch (err) {
        setErr(err.message);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Verify OTP →"; }
      }
    });

    fReset?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const newPw = $("#fp-new-pw")?.value || "";
      const confirmPw = $("#fp-confirm-pw")?.value || "";
      if (newPw !== confirmPw) {
        setErr("Passwords do not match. Please re-enter carefully.");
        return;
      }
      const btn = $("#btn-fp-reset");
      if (btn) { btn.disabled = true; btn.textContent = "Updating…"; }
      setErr(""); setMsg("");
      try {
        const res = await fetch("/api/auth/forgot-password/reset", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            email: fpEmail,
            reset_token: fpResetToken,
            new_password: newPw,
            confirm_password: confirmPw,
          }),
        });
        const data = await parseJson(res);
        if (!res.ok) throw new Error(data.detail || "Could not reset password.");
        fSend?.reset(); fVerify?.reset(); fReset?.reset();
        closePanel();
        if ($("#login-email")) $("#login-email").value = fpEmail;
        const banner = $("#auth-timeout-banner");
        if (banner) {
          banner.textContent = "Password changed successfully! Sign in with your new password.";
          banner.classList.remove("hidden");
        }
        toast("Password updated! Sign in now.");
      } catch (err) {
        setErr(err.message);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Update Password →"; }
      }
    });
  }

  function initV4() {
    loadCourseCatalog();
    initForgotPassword();

    $("#top-streak-pill")?.addEventListener("click", () => bridge().switchView?.("progress"));
    $("#notes-pdf-btn")?.addEventListener("click", () => $("#notes-pdf-input")?.click());
    $("#notes-pdf-input")?.addEventListener("change", (e) => handleNotesPdf(e.target.files?.[0]));
    $("#notes-text-btn")?.addEventListener("click", handleNotesText);
    $("#btn-print-notes")?.addEventListener("click", () => window.print());
    $("#btn-delete-note")?.addEventListener("click", handleDeleteNote);

    $("#tutor-form")?.addEventListener("submit", handleTutorAsk);
    $("#tutor-clear-btn")?.addEventListener("click", handleClearTutor);

    $("#admin-refresh-btn")?.addEventListener("click", loadAdminDashboard);
    $("#admin-user-search")?.addEventListener("input", () => loadAdminDashboard());
    $("#admin-program-filter")?.addEventListener("change", () => loadAdminDashboard());
    $("#admin-log-search")?.addEventListener("input", () => loadAdminDashboard());
    $("#admin-event-filter")?.addEventListener("change", () => loadAdminDashboard());
    $("#admin-export-users-btn")?.addEventListener("click", () => downloadAdminCsv("/api/admin/export/users.csv", "nexbodh_users.csv"));
    $("#admin-export-logs-btn")?.addEventListener("click", () => downloadAdminCsv("/api/admin/export/logs.csv", "nexbodh_activity_logs.csv"));
    $("#admin-user-close-btn")?.addEventListener("click", () => $("#admin-user-backdrop")?.classList.add("hidden"));
    $("#admin-user-backdrop")?.addEventListener("click", (e) => {
      if (e.target.id === "admin-user-backdrop") $("#admin-user-backdrop").classList.add("hidden");
    });
  }

  window.NexbodhV4 = {
    applyProgramOptions,
    onAuthReady(_student, curriculum, report) {
      populateSubjectHelpers(curriculum);
      renderQuickChips(report);
      refreshStreak();
    },
    onViewChange(viewName, student, curriculum, report) {
      populateSubjectHelpers(curriculum);
      if (viewName === "progress") refreshStreak();
      if (viewName === "notes") loadNotesLibrary();
      if (viewName === "tutor") {
        renderQuickChips(report);
        loadTutorHistory();
      }
      if (viewName === "admin" && student?.is_admin) loadAdminDashboard();
    },
  };

  document.addEventListener("DOMContentLoaded", initV4);
})();
