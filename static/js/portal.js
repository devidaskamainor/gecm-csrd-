document.addEventListener("DOMContentLoaded", function () {
  // Accessibility: Font Size & Contrast Controls
  let fontSize = 100;
  const incBtn = document.getElementById("fontIncBtn");
  const decBtn = document.getElementById("fontDecBtn");
  const contrastBtn = document.getElementById("contrastToggleBtn");

  if (incBtn) {
    incBtn.addEventListener("click", () => {
      fontSize = Math.min(120, fontSize + 5);
      document.documentElement.style.fontSize = fontSize + "%";
    });
  }
  if (decBtn) {
    decBtn.addEventListener("click", () => {
      fontSize = Math.max(85, fontSize - 5);
      document.documentElement.style.fontSize = fontSize + "%";
    });
  }
  if (contrastBtn) {
    if (localStorage.getItem("gecm_dark_mode") === "1") {
      document.body.classList.add("high-contrast");
    }
    contrastBtn.addEventListener("click", () => {
      document.body.classList.toggle("high-contrast");
      localStorage.setItem("gecm_dark_mode", document.body.classList.contains("high-contrast") ? "1" : "0");
    });
  }

  // Notice Board Auto-scroll with Pause/Play
  const noticeList = document.getElementById("noticeBoardList");
  const pauseBtn = document.getElementById("pauseNoticeBtn");
  let scrolling = true;
  if (noticeList && pauseBtn) {
    setInterval(() => {
      if (!scrolling) return;
      if (noticeList.scrollTop + noticeList.clientHeight >= noticeList.scrollHeight - 2) {
        noticeList.scrollTop = 0;
      } else {
        noticeList.scrollTop += 1;
      }
    }, 60);

    pauseBtn.addEventListener("click", () => {
      scrolling = !scrolling;
      pauseBtn.innerHTML = scrolling
        ? '<i class="fa-solid fa-pause"></i> Pause'
        : '<i class="fa-solid fa-play"></i> Play';
    });
  }

  // Client-side table quick filter if present
  const tableSearch = document.getElementById("quickTableSearch");
  if (tableSearch) {
    tableSearch.addEventListener("input", function () {
      const q = this.value.toLowerCase();
      document.querySelectorAll("table.filterable-table tbody tr").forEach((row) => {
        row.style.display = row.innerText.toLowerCase().includes(q) ? "" : "none";
      });
    });
  }

  // Global Loading States & Duplicate Submission Prevention
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", function (e) {
      if (form.id === "gecmAssistantForm" || form.dataset.noLoading === "true") {
        return;
      }
      if (form.dataset.submitted === "true") {
        e.preventDefault();
        return;
      }
      if (!form.checkValidity()) {
        return;
      }
      form.dataset.submitted = "true";
      const submitter = e.submitter || form.querySelector('button[type="submit"]');
      if (submitter && submitter.name) {
        const hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.name = submitter.name;
        hidden.value = submitter.value;
        form.appendChild(hidden);
      }
      if (submitter && !submitter.dataset.noLoading) {
        setTimeout(() => {
          submitter.disabled = true;
          submitter.innerHTML =
            '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Processing...';
        }, 0);
      }
    });
  });

  // Auto-open Onboarding Modal if present for first-time users
  const onboardingEl = document.getElementById("onboardingModal");
  if (onboardingEl && window.bootstrap) {
    const modal = new bootstrap.Modal(onboardingEl);
    modal.show();
  }

  // Homepage Track Application Status AJAX Widget
  const trackForm = document.getElementById("publicTrackForm");
  const trackResult = document.getElementById("publicTrackResult");
  if (trackForm && trackResult) {
    trackForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const appUid = document.getElementById("trackAppIdInput").value.trim();
      const usn = document.getElementById("trackUsnInput").value.trim();
      trackResult.innerHTML = '<div class="text-muted small"><span class="spinner-border spinner-border-sm me-2"></span>Checking status...</div>';
      try {
        const resp = await fetch("/api/track-application", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": document.querySelector('meta[name="csrf-token"]')?.content || document.querySelector('input[name="csrf_token"]')?.value || ""
          },
          body: JSON.stringify({ application_uid: appUid, usn: usn })
        });
        const esc = (v) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
        const json = await resp.json();
        if (!json.found) {
          trackResult.innerHTML = `<div class="alert alert-warning mb-0 small">${esc(json.error || "No matching application found.")}</div>`;
          return;
        }
        const d = json.data;
        const stepsHtml = d.steps.map((st, idx) => {
          const badge = st.state === "completed" ? '<span class="badge bg-success">Completed</span>'
            : st.state === "current" ? '<span class="badge bg-warning text-dark">In Progress</span>'
            : st.state === "rejected" ? '<span class="badge bg-danger">Rejected</span>'
            : st.state === "returned" ? '<span class="badge bg-warning text-dark">Returned</span>'
            : '<span class="badge bg-secondary">Pending</span>';
          return `<div class="vertical-track-item">
            <span class="vertical-track-dot ${esc(st.state)}"></span>
            <div class="d-flex flex-wrap justify-content-between align-items-center small">
              <span class="fw-bold">${idx + 1}. ${esc(st.label)}</span>
              ${badge}
            </div>
            ${st.time ? `<div class="text-muted" style="font-size:0.75rem;">${esc(st.time)}</div>` : ""}
          </div>`;
        }).join("");
        const remarksHtml = d.rejection_remarks
          ? `<div class="alert alert-danger mt-2 mb-0 py-2 small"><strong>Remarks:</strong> ${esc(d.rejection_remarks)}</div>`
          : "";
        const safeDownloadUrl = (d.download_url && d.download_url.startsWith("/")) ? esc(d.download_url) : "";
        const downloadHtml = safeDownloadUrl
          ? `<a href="${safeDownloadUrl}" class="btn btn-success btn-sm fw-semibold"><i class="fa-solid fa-file-pdf me-1"></i>Download QR-Secured PDF</a>`
          : "";
        trackResult.innerHTML = `<div class="p-3 border rounded bg-light">
          <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
            <div class="small"><strong>${esc(d.student_name)}</strong> (<code>${esc(d.usn)}</code>) &mdash; <strong>${esc(d.doc_name)}</strong> (<code>${esc(d.application_uid)}</code>)</div>
            <div class="d-flex align-items-center gap-2">
              <span class="badge bg-primary text-uppercase">${esc(String(d.status || "").replaceAll("_", " "))}</span>
              ${downloadHtml}
            </div>
          </div>
          <div class="vertical-track-timeline">${stepsHtml}</div>
          ${remarksHtml}
        </div>`;
      } catch (err) {
        trackResult.innerHTML = '<div class="alert alert-danger mb-0 small">Unable to fetch application status right now.</div>';
      }
    });
  }

  // Try Demo ID & Sample QR Modal Test Live Verification
  const tryDemoBtn = document.getElementById("tryDemoTrackBtn");
  if (tryDemoBtn && trackForm) {
    tryDemoBtn.addEventListener("click", () => {
      document.getElementById("trackAppIdInput").value = "GECM-2026-DEMO";
      document.getElementById("trackUsnInput").value = "4GM22CS042";
      trackForm.dispatchEvent(new Event("submit", { cancelable: true }));
    });
  }

  const testLiveVerifyBtn = document.getElementById("testLiveVerifyBtn");
  if (testLiveVerifyBtn) {
    testLiveVerifyBtn.addEventListener("click", () => {
      const modalEl = document.getElementById("sampleQrModal");
      if (modalEl && window.bootstrap) {
        bootstrap.Modal.getInstance(modalEl)?.hide();
      }
      if (tryDemoBtn) {
        tryDemoBtn.click();
        document.getElementById("track-status")?.scrollIntoView({ behavior: "smooth" });
      }
    });
  }

  // Quick Status Check Pill in Hero
  const quickPill = document.getElementById("quickDemoCheckPill");
  if (quickPill && tryDemoBtn) {
    quickPill.addEventListener("click", () => {
      tryDemoBtn.click();
      document.getElementById("track-status")?.scrollIntoView({ behavior: "smooth" });
    });
  }

  // Interactive 4-Step Workflow Simulator
  const wfCards = document.querySelectorAll(".workflow-step-card[data-wf-step]");
  const wfFill = document.getElementById("workflowProgressFill");
  const wfHeadline = document.getElementById("wfSimHeadline");
  const wfTimestamps = document.getElementById("wfSimTimestamps");
  const simBtn = document.getElementById("simulateWorkflowBtn");
  const wfMessages = {
    1: "Active Preview: Step 1 — Student submits application online and receives a unique Application ID.",
    2: "Active Preview: Step 2 — Department HOD verifies USN, semester standing, and supporting documents.",
    3: "Active Preview: Step 3 — Principal reviews HOD recommendation and applies digital approval timestamp.",
    4: "Active Preview: Step 4 — Admin issues SHA-256 sealed PDF with scannable QR code for instant download."
  };
  const wfTimelines = {
    1: '<span class="badge bg-primary me-1">Student Submission: 05 Dec, 10:15 AM</span><span class="badge bg-secondary me-1">HOD Sign-off: Pending</span><span class="badge bg-secondary me-1">Principal Approval: Pending</span><span class="badge bg-secondary">SHA-256 Seal: Pending</span>',
    2: '<span class="badge bg-success me-1">Student Submission: 05 Dec, 10:15 AM</span><span class="badge bg-primary me-1">HOD Sign-off: 05 Dec, 02:30 PM</span><span class="badge bg-secondary me-1">Principal Approval: Pending</span><span class="badge bg-secondary">SHA-256 Seal: Pending</span>',
    3: '<span class="badge bg-success me-1">Student Submission: 05 Dec, 10:15 AM</span><span class="badge bg-success me-1">HOD Sign-off: 05 Dec, 02:30 PM</span><span class="badge bg-primary me-1">Principal Approval: 05 Dec, 04:10 PM</span><span class="badge bg-secondary">SHA-256 Seal: Pending</span>',
    4: '<span class="badge bg-success me-1">Student Submission: 05 Dec, 10:15 AM</span><span class="badge bg-success me-1">HOD Sign-off: 05 Dec, 02:30 PM</span><span class="badge bg-success me-1">Principal Approval: 05 Dec, 04:10 PM</span><span class="badge bg-success">SHA-256 Seal: Issued</span>'
  };
  let currentWfStep = 1;
  function setWorkflowStep(step) {
    currentWfStep = step;
    wfCards.forEach((card) => {
      const s = parseInt(card.dataset.wfStep, 10);
      card.classList.toggle("active-stage", s === step);
      card.classList.toggle("completed-stage", s < step);
    });
    if (wfFill) wfFill.style.width = (step * 25) + "%";
    if (wfHeadline) wfHeadline.textContent = wfMessages[step] || "";
    if (wfTimestamps) wfTimestamps.innerHTML = wfTimelines[step] || "";
  }
  wfCards.forEach((c) => {
    c.addEventListener("click", () => setWorkflowStep(parseInt(c.dataset.wfStep, 10)));
  });
  if (simBtn) {
    simBtn.addEventListener("click", () => {
      setWorkflowStep(currentWfStep >= 4 ? 1 : currentWfStep + 1);
    });
  }

  // Smooth Count-Up Animation on Scroll for KPI Stats Strip
  const statCounters = document.querySelectorAll(".stat-count-up");
  if (statCounters.length) {
    const animateCounter = (el) => {
      const target = parseInt(el.dataset.target || "0", 10);
      if (target <= 0) { el.textContent = "0"; return; }
      let cur = 0;
      const step = Math.max(1, Math.ceil(target / 24));
      const timer = setInterval(() => {
        cur = Math.min(target, cur + step);
        el.textContent = cur;
        if (cur >= target) clearInterval(timer);
      }, 25);
    };
    if ("IntersectionObserver" in window) {
      const obs = new IntersectionObserver((entries) => {
        entries.forEach((en) => {
          if (en.isIntersecting) {
            animateCounter(en.target);
            obs.unobserve(en.target);
          }
        });
      }, { threshold: 0.2 });
      statCounters.forEach((el) => obs.observe(el));
    } else {
      statCounters.forEach(animateCounter);
    }
  }

  // 15-Minute Idle Session Timeout Warning Modal
  if (document.body.dataset.authenticated === "true") {
    const IDLE_WARN_MS = 14 * 60 * 1000;
    const idleModalEl = document.getElementById("idleTimeoutModal");
    const countdownEl = document.getElementById("idleCountdown");
    const stayBtn = document.getElementById("stayLoggedInBtn");
    let warnTimer = null;
    let countdownTimer = null;

    function resetIdleTimer() {
      clearTimeout(warnTimer);
      clearInterval(countdownTimer);
      warnTimer = setTimeout(() => {
        if (!idleModalEl || !window.bootstrap) return;
        let secs = 60;
        if (countdownEl) countdownEl.textContent = secs;
        const modal = bootstrap.Modal.getOrCreateInstance(idleModalEl);
        modal.show();
        countdownTimer = setInterval(() => {
          secs--;
          if (countdownEl) countdownEl.textContent = secs;
          if (secs <= 0) {
            clearInterval(countdownTimer);
            window.location.href = "/logout";
          }
        }, 1000);
      }, IDLE_WARN_MS);
    }

    ["mousemove", "keydown", "click", "scroll"].forEach((evt) => {
      document.addEventListener(evt, resetIdleTimer, { passive: true });
    });

    if (stayBtn) {
      stayBtn.addEventListener("click", async () => {
        await fetch("/session/ping");
        const modal = bootstrap.Modal.getInstance(idleModalEl);
        if (modal) modal.hide();
        resetIdleTimer();
      });
    }
    resetIdleTimer();
  }

  initAssistantWidget();
});

function initAssistantWidget() {
  const root = document.getElementById("gecmAssistantRoot");
  const fab = document.getElementById("gecmAssistantFab");
  const win = document.getElementById("gecmAssistantWindow");
  const closeBtn = document.getElementById("gecmAssistantCloseBtn");
  const minBtn = document.getElementById("gecmAssistantMinBtn");
  const clearBtn = document.getElementById("gecmAssistantClearBtn");
  const messagesEl = document.getElementById("gecmAssistantMessages");
  const typingEl = document.getElementById("gecmAssistantTyping");
  const suggestionsEl = document.getElementById("gecmAssistantSuggestions");
  const form = document.getElementById("gecmAssistantForm");
  const input = document.getElementById("gecmAssistantInput");
  const sendBtn = document.getElementById("gecmAssistantSendBtn");

  if (!root || !fab || !win || !form || !input || !messagesEl) return;

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
  let historyLoaded = false;

  function setOpen(isOpen) {
    win.classList.toggle("is-open", isOpen);
    win.setAttribute("aria-hidden", String(!isOpen));
    fab.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) {
      if (!historyLoaded) {
        loadAssistantHistory();
      }
      setTimeout(() => input.focus(), 180);
    }
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function appendMessage(role, text) {
    const wrapper = document.createElement("div");
    wrapper.className = `gecm-msg ${role === "user" ? "gecm-msg-user" : "gecm-msg-ai"}`;

    const bubble = document.createElement("div");
    bubble.className = "gecm-msg-bubble gecm-msg-bubble-pre";
    bubble.textContent = text;
    wrapper.appendChild(bubble);

    if (role === "assistant") {
      const actions = document.createElement("div");
      actions.className = "gecm-msg-actions";

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "gecm-msg-action-btn";
      copyBtn.innerHTML = '<i class="fas fa-copy"></i> Copy';
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(text);
          copyBtn.innerHTML = '<i class="fas fa-check"></i> Copied';
          setTimeout(() => {
            copyBtn.innerHTML = '<i class="fas fa-copy"></i> Copy';
          }, 1500);
        } catch (_err) {
          copyBtn.textContent = "Copy failed";
        }
      });

      const helpfulBtn = document.createElement("button");
      helpfulBtn.type = "button";
      helpfulBtn.className = "gecm-msg-action-btn";
      helpfulBtn.innerHTML = '<i class="fas fa-thumbs-up"></i>';
      helpfulBtn.title = "Helpful";

      const notHelpfulBtn = document.createElement("button");
      notHelpfulBtn.type = "button";
      notHelpfulBtn.className = "gecm-msg-action-btn";
      notHelpfulBtn.innerHTML = '<i class="fas fa-thumbs-down"></i>';
      notHelpfulBtn.title = "Not helpful";

      async function submitFeedback(rating, activeBtn, otherBtn) {
        activeBtn.classList.add("is-active");
        otherBtn.classList.remove("is-active");
        try {
          await fetch("/api/assistant/feedback", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRFToken": csrfToken,
            },
            body: JSON.stringify({
              rating,
              message_snippet: text.slice(0, 100),
            }),
          });
        } catch (_err) {
          // Non-blocking feedback
        }
      }

      helpfulBtn.addEventListener("click", () => submitFeedback("helpful", helpfulBtn, notHelpfulBtn));
      notHelpfulBtn.addEventListener("click", () => submitFeedback("not_helpful", notHelpfulBtn, helpfulBtn));

      actions.appendChild(copyBtn);
      actions.appendChild(helpfulBtn);
      actions.appendChild(notHelpfulBtn);
      wrapper.appendChild(actions);
    }

    messagesEl.appendChild(wrapper);
    scrollToBottom();
  }

  function renderSuggestions(items) {
    if (!suggestionsEl) return;
    suggestionsEl.innerHTML = "";
    (items || []).forEach((q) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "gecm-suggestion-chip";
      chip.textContent = q;
      chip.addEventListener("click", () => {
        input.value = q;
        sendMessage(q);
      });
      suggestionsEl.appendChild(chip);
    });
  }

  async function loadAssistantHistory() {
    historyLoaded = true;
    try {
      const resp = await fetch("/api/assistant/history");
      if (resp.ok) {
        const data = await resp.json();
        renderSuggestions(data.suggested_questions || []);
      }
      await fetch("/api/assistant/clear", {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
      });
    } catch (_err) {
      // Keep welcome message if history fetch/clear fails
    }
  }

  async function sendMessage(rawText) {
    const text = (rawText || "").trim();
    if (!text) return;

    appendMessage("user", text);
    input.value = "";
    input.disabled = true;
    if (sendBtn) sendBtn.disabled = true;
    if (typingEl) typingEl.classList.remove("d-none");
    scrollToBottom();

    try {
      const resp = await fetch("/api/assistant/chat", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ message: text }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        appendMessage("assistant", data.error || "Unable to process your request right now. Please try again.");
      } else {
        appendMessage("assistant", data.reply || "No response received.");
      }
    } catch (_err) {
      appendMessage("assistant", "Network error while contacting GECM Smart Assistant. Please check your connection.");
    } finally {
      if (typingEl) typingEl.classList.add("d-none");
      input.disabled = false;
      if (sendBtn) sendBtn.disabled = false;
      input.focus();
      scrollToBottom();
    }
  }

  async function clearChat() {
    const welcome = document.getElementById("gecmAssistantWelcome");
    messagesEl.innerHTML = "";
    if (welcome) messagesEl.appendChild(welcome);
    try {
      await fetch("/api/assistant/clear", {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
      });
    } catch (_err) {
      // Ignore network failure on clear
    }
  }

  fab.addEventListener("click", () => {
    setOpen(!win.classList.contains("is-open"));
  });

  if (closeBtn) {
    closeBtn.addEventListener("click", () => {
      setOpen(false);
      clearChat();
    });
  }
  if (minBtn) minBtn.addEventListener("click", () => setOpen(false));

  if (clearBtn) {
    clearBtn.addEventListener("click", clearChat);
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage(input.value);
  });
}
