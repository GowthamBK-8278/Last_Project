const appState = {
    csrfToken: "",
    user: null,
    activeView: "chat",
    currentConversationId: null,
    conversations: [],
    isSending: false
};

const sidebar = document.getElementById("sidebar");
const sidebarOverlay = document.getElementById("sidebarOverlay");
const topbarTitle = document.getElementById("topbarTitle");
const chatView = document.getElementById("chatView");
const chatArea = document.getElementById("chatArea");
const dynamicView = document.getElementById("dynamicView");
const messageInput = document.getElementById("messageInput");
const sendButton = document.getElementById("sendButton");
const messagesEl = document.getElementById("messages");
const welcomeSection = document.getElementById("welcomeSection");
const clearChatBtn = document.getElementById("clearChatBtn");
const historyListEl = document.getElementById("conversationHistory");

function escapeHTML(value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/[&<>"']/g, ch => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[ch]);
}

function formatMoney(amount) {
    const num = Number(amount || 0);
    return Number.isNaN(num) ? "0.00" : num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function safeHref(url) {
    if (!url) return "";
    const trimmed = String(url).trim();
    if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
        return escapeHTML(trimmed);
    }
    return "";
}

function showToast(message, type = "info") {
    const container = document.getElementById("toastContainer");
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
}

async function apiFetch(url, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = { ...(options.headers || {}) };

    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
        headers["X-CSRF-Token"] = appState.csrfToken;
        if (!headers["Content-Type"]) {
            headers["Content-Type"] = "application/json";
        }
    }

    const response = await fetch(url, {
        ...options,
        method,
        headers,
        credentials: "same-origin"
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        if (response.status === 401) {
            window.location.replace("/login");
        }
        throw new Error(data.message || "Request failed.");
    }
    return data;
}

function formatBotAnswer(text) {
    const escaped = escapeHTML(text);
    const lines = escaped.split(/\r?\n/);
    let html = "";
    let inList = false;

    const formatInline = (line) =>
        line
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/`([^`]+)`/g, "<code>$1</code>");

    for (const rawLine of lines) {
        const line = rawLine.trim();
        const bulletMatch = line.match(/^[-*•]\s+(.+)/);
        if (bulletMatch) {
            if (!inList) {
                html += "<ul>";
                inList = true;
            }
            html += `<li>${formatInline(bulletMatch[1])}</li>`;
        } else {
            if (inList) {
                html += "</ul>";
                inList = false;
            }
            if (line) {
                html += `<p>${formatInline(line)}</p>`;
            }
        }
    }
    if (inList) html += "</ul>";
    return html || `<p>${escaped}</p>`;
}

function appendMessage(sender, content, sources = []) {
    welcomeSection.classList.add("hidden");
    clearChatBtn.classList.remove("hidden");

    const msgDiv = document.createElement("div");
    msgDiv.className = `message ${sender === "user" ? "user" : "bot"}`;

    if (sender === "user") {
        msgDiv.textContent = content;
    } else {
        msgDiv.innerHTML = formatBotAnswer(content);
        if (Array.isArray(sources) && sources.length > 0) {
            const sourcesWrap = document.createElement("div");
            sourcesWrap.className = "message-sources";
            sources.forEach(src => {
                const chip = document.createElement("span");
                chip.className = "source-chip";
                chip.textContent = `📄 ${src.filename || src.title}`;
                sourcesWrap.appendChild(chip);
            });
            msgDiv.appendChild(sourcesWrap);
        }
    }

    messagesEl.appendChild(msgDiv);
    chatArea.scrollTop = chatArea.scrollHeight;
    return msgDiv;
}

function showTypingIndicator() {
    welcomeSection.classList.add("hidden");
    const typing = document.createElement("div");
    typing.className = "message bot";
    typing.id = "typingIndicator";
    typing.innerHTML = `
        <div class="typing-indicator" aria-label="EduBot is typing">
            <span class="typing-dot"></span>
            <span class="typing-dot"></span>
            <span class="typing-dot"></span>
        </div>
    `;
    messagesEl.appendChild(typing);
    chatArea.scrollTop = chatArea.scrollHeight;
    return typing;
}

async function sendMessage() {
    if (appState.isSending) return;
    const question = messageInput.value.trim();
    if (!question) return;

    appState.isSending = true;
    sendButton.disabled = true;
    messageInput.value = "";

    appendMessage("user", question);
    const typingEl = showTypingIndicator();

    try {
        const res = await apiFetch("/api/chat", {
            method: "POST",
            body: JSON.stringify({
                message: question,
                conversation_id: appState.currentConversationId
            })
        });

        typingEl.remove();
        appState.currentConversationId = res.conversation?.id || appState.currentConversationId;
        appendMessage("assistant", res.reply.content, res.reply.sources || []);
        await loadConversations();
    } catch (error) {
        typingEl.remove();
        appendMessage("assistant", `⚠ ${error.message}`);
        showToast(error.message, "error");
    } finally {
        appState.isSending = false;
        sendButton.disabled = false;
        messageInput.focus();
    }
}

async function loadConversations() {
    try {
        const res = await apiFetch("/api/conversations");
        appState.conversations = res.data || [];
        renderConversationHistory();
    } catch {
        // Ignore transient history fetch errors
    }
}

function renderConversationHistory() {
    if (!appState.conversations.length) {
        historyListEl.innerHTML = `<div style="font-size: 12px; color: var(--muted); padding: 6px 10px;">No saved chats yet</div>`;
        return;
    }

    historyListEl.innerHTML = appState.conversations.map(conv => `
        <div class="history-item ${conv.id === appState.currentConversationId ? "active" : ""}" data-conv-id="${conv.id}">
            <span class="history-title" title="${escapeHTML(conv.title)}">💬 ${escapeHTML(conv.title)}</span>
            <button class="history-delete" data-delete-conv="${conv.id}" title="Delete conversation" aria-label="Delete conversation">✕</button>
        </div>
    `).join("");

    historyListEl.querySelectorAll(".history-item").forEach(item => {
        item.addEventListener("click", async (e) => {
            if (e.target.closest("[data-delete-conv]")) return;
            await openConversation(Number(item.dataset.convId));
        });
    });

    historyListEl.querySelectorAll("[data-delete-conv]").forEach(btn => {
        btn.addEventListener("click", async (e) => {
            e.stopPropagation();
            const convId = Number(btn.dataset.deleteConv);
            try {
                await apiFetch(`/api/conversations/${convId}`, { method: "DELETE" });
                if (appState.currentConversationId === convId) {
                    resetToNewChat();
                }
                await loadConversations();
                showToast("Conversation deleted.", "success");
            } catch (err) {
                showToast(err.message, "error");
            }
        });
    });
}

async function openConversation(convId) {
    setView("chat");
    try {
        const res = await apiFetch(`/api/conversations/${convId}`);
        appState.currentConversationId = convId;
        messagesEl.innerHTML = "";
        const msgs = res.messages || [];
        if (!msgs.length) {
            welcomeSection.classList.remove("hidden");
            clearChatBtn.classList.add("hidden");
        } else {
            msgs.forEach(m => appendMessage(m.sender, m.content, m.sources || []));
        }
        renderConversationHistory();
    } catch (err) {
        showToast(err.message, "error");
    }
}

function resetToNewChat() {
    appState.currentConversationId = null;
    messagesEl.innerHTML = "";
    welcomeSection.classList.remove("hidden");
    clearChatBtn.classList.add("hidden");
    messageInput.value = "";
    renderConversationHistory();
    setView("chat");
}

function setView(view) {
    appState.activeView = view;
    document.querySelectorAll(".nav-item[data-view]").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.view === view);
    });
    const activeBtn = document.querySelector(`.nav-item[data-view="${view}"]`);
    topbarTitle.textContent = activeBtn ? activeBtn.textContent.trim().replace(/^[^\w]+/, "") : "AI Assistant";

    sidebar.classList.remove("open");
    sidebarOverlay.classList.remove("open");

    if (view === "chat") {
        chatView.classList.remove("hidden");
        dynamicView.classList.add("hidden");
        if (messagesEl.children.length > 0) {
            clearChatBtn.classList.remove("hidden");
        } else {
            clearChatBtn.classList.add("hidden");
        }
    } else {
        chatView.classList.add("hidden");
        dynamicView.classList.remove("hidden");
        clearChatBtn.classList.add("hidden");
        loadStudentView(view);
    }
}

function renderLoading(label = "Loading...") {
    dynamicView.innerHTML = `
        <div class="panel-card loading-state">
            <div class="spinner"></div>
            <p>${escapeHTML(label)}</p>
        </div>
    `;
}

async function loadStudentView(view) {
    renderLoading("Fetching college records...");
    try {
        if (view === "college") await renderCollegeInfoView();
        else if (view === "courses") await renderCoursesAndDepartmentsView();
        else if (view === "exams") await renderExamsView();
        else if (view === "fees") await renderFeesView();
        else if (view === "events") await renderEventsView();
        else if (view === "profile") await renderStudentProfileView();
    } catch (err) {
        dynamicView.innerHTML = `
            <div class="panel-card empty-state">
                <div class="empty-state-icon">⚠</div>
                <h3>Unable to load data</h3>
                <p>${escapeHTML(err.message)}</p>
            </div>
        `;
    }
}

async function renderCollegeInfoView() {
    const res = await apiFetch("/api/college/profile");
    const p = res.profile;
    if (!p) {
        dynamicView.innerHTML = `
            <div class="section-header"><div><h1>College Information</h1><p>Official institution overview and contact details.</p></div></div>
            <div class="panel-card empty-state">
                <div class="empty-state-icon">🏛</div>
                <h3>College profile not published yet</h3>
                <p>The college administrator has not added institutional details yet.</p>
            </div>
        `;
        return;
    }

    dynamicView.innerHTML = `
        <div class="section-header">
            <div>
                <h1>${escapeHTML(p.college_name)}</h1>
                <p>Official College Information &amp; Contact Directory</p>
            </div>
        </div>

        <div class="panel-card">
            <p style="font-size: 14px; line-height: 1.75; color: var(--text);">
                ${escapeHTML(p.description || "No description provided.")}
            </p>
        </div>

        <div class="cards-grid">
            <div class="info-card">
                <h3>📍 Campus Address</h3>
                <p>${escapeHTML(p.address || "Not specified")}</p>
            </div>
            <div class="info-card">
                <h3>✉ Official Email</h3>
                <p>${escapeHTML(p.email || "Not specified")}</p>
            </div>
            <div class="info-card">
                <h3>📞 Phone</h3>
                <p>${escapeHTML(p.phone || "Not specified")}</p>
            </div>
            <div class="info-card">
                <h3>🌐 Website</h3>
                <p>${safeHref(p.website) ? `<a href="${safeHref(p.website)}" target="_blank" rel="noopener noreferrer">${escapeHTML(p.website)}</a>` : "Not specified"}</p>
            </div>
        </div>
    `;
}

async function renderCoursesAndDepartmentsView(query = "", deptId = "") {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (deptId) params.set("department_id", deptId);

    const [deptsRes, coursesRes, facultyRes] = await Promise.all([
        apiFetch("/api/college/departments"),
        apiFetch(`/api/college/courses?${params.toString()}`),
        apiFetch(`/api/college/faculty?${params.toString()}`)
    ]);

    const depts = deptsRes.data || [];
    const courses = coursesRes.data || [];
    const faculty = facultyRes.data || [];

    dynamicView.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Courses &amp; Departments</h1>
                <p>Browse academic departments, degree programs, and faculty members.</p>
            </div>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="stuCourseSearch" class="input-control" placeholder="Search courses or faculty..." value="${escapeHTML(query)}">
                <select id="stuDeptFilter" class="select-control">
                    <option value="">All Departments</option>
                    ${depts.map(d => `<option value="${d.id}" ${String(d.id) === String(deptId) ? "selected" : ""}>${escapeHTML(d.name)}</option>`).join("")}
                </select>
                <button class="btn btn-primary" id="stuCourseFilterBtn">Search</button>
            </div>

            <h2 style="font-size: 16px; margin-bottom: 12px;">Departments (${depts.length})</h2>
            ${depts.length ? `
                <div class="cards-grid" style="margin-bottom: 24px;">
                    ${depts.map(d => `
                        <div class="info-card">
                            <h3>${escapeHTML(d.name)}</h3>
                            <p><strong>HOD:</strong> ${escapeHTML(d.hod_name || "Not assigned")}</p>
                            ${d.description ? `<p>${escapeHTML(d.description)}</p>` : ""}
                        </div>
                    `).join("")}
                </div>
            ` : `<div class="empty-state"><p>No departments have been added yet.</p></div>`}

            <h2 style="font-size: 16px; margin-bottom: 12px;">Courses (${courses.length})</h2>
            ${courses.length ? `
                <div class="cards-grid" style="margin-bottom: 24px;">
                    ${courses.map(c => `
                        <div class="info-card">
                            <h3>${escapeHTML(c.name)}</h3>
                            <div class="info-meta">
                                ${c.degree_type ? `<span class="badge badge-purple">${escapeHTML(c.degree_type)}</span>` : ""}
                                ${c.duration ? `<span class="badge badge-success">${escapeHTML(c.duration)}</span>` : ""}
                                ${c.department_name ? `<span class="badge badge-warning">${escapeHTML(c.department_name)}</span>` : ""}
                            </div>
                            ${c.description ? `<p>${escapeHTML(c.description)}</p>` : ""}
                        </div>
                    `).join("")}
                </div>
            ` : `<div class="empty-state"><p>No courses match your selection.</p></div>`}

            <h2 style="font-size: 16px; margin-bottom: 12px;">Faculty Directory (${faculty.length})</h2>
            ${faculty.length ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr><th>Name</th><th>Designation</th><th>Department</th><th>Qualification</th><th>Email</th></tr>
                        </thead>
                        <tbody>
                            ${faculty.map(f => `
                                <tr>
                                    <td><strong>${escapeHTML(f.name)}</strong></td>
                                    <td>${escapeHTML(f.designation || "—")}</td>
                                    <td>${escapeHTML(f.department_name || "General")}</td>
                                    <td>${escapeHTML(f.qualification || "—")}</td>
                                    <td>${escapeHTML(f.email || "—")}</td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
            ` : `<div class="empty-state"><p>No faculty records available.</p></div>`}
        </div>
    `;

    const applyFilter = () => renderCoursesAndDepartmentsView(
        document.getElementById("stuCourseSearch").value.trim(),
        document.getElementById("stuDeptFilter").value
    );
    document.getElementById("stuCourseFilterBtn").addEventListener("click", applyFilter);
    document.getElementById("stuDeptFilter").addEventListener("change", applyFilter);
    document.getElementById("stuCourseSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter();
    });
}

async function renderExamsView(query = "", semester = "") {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (semester) params.set("semester", semester);

    const res = await apiFetch(`/api/college/exams?${params.toString()}`);
    const exams = res.data || [];

    dynamicView.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Examination Timetable</h1>
                <p>Upcoming examination schedules organized by date and semester.</p>
            </div>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="stuExamSearch" class="input-control" placeholder="Search subject or course..." value="${escapeHTML(query)}">
                <select id="stuExamSem" class="select-control">
                    <option value="">All Semesters</option>
                    ${[1,2,3,4,5,6,7,8].map(s => `<option value="${s}" ${String(s) === String(semester) ? "selected" : ""}>Semester ${s}</option>`).join("")}
                </select>
                <button class="btn btn-primary" id="stuExamFilterBtn">Filter</button>
            </div>

            ${exams.length ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr><th>Subject</th><th>Course</th><th>Semester</th><th>Date</th><th>Time</th></tr>
                        </thead>
                        <tbody>
                            ${exams.map(ex => `
                                <tr>
                                    <td><strong>${escapeHTML(ex.subject)}</strong></td>
                                    <td>${escapeHTML(ex.course_name || "General")}</td>
                                    <td>${ex.semester ? `<span class="badge badge-purple">Sem ${ex.semester}</span>` : "—"}</td>
                                    <td>${escapeHTML(ex.exam_date)}</td>
                                    <td>${escapeHTML(ex.exam_time || "TBA")}</td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
            ` : `<div class="empty-state"><div class="empty-state-icon">◷</div><h3>No examinations scheduled</h3><p>Examination dates will appear here once published by the administration.</p></div>`}
        </div>
    `;

    const applyFilter = () => renderExamsView(
        document.getElementById("stuExamSearch").value.trim(),
        document.getElementById("stuExamSem").value
    );
    document.getElementById("stuExamFilterBtn").addEventListener("click", applyFilter);
    document.getElementById("stuExamSem").addEventListener("change", applyFilter);
    document.getElementById("stuExamSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter();
    });
}

async function renderFeesView(query = "") {
    const url = query ? `/api/college/fees?q=${encodeURIComponent(query)}` : "/api/college/fees";
    const res = await apiFetch(url);
    const fees = res.data || [];

    dynamicView.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Fee Structure</h1>
                <p>Course-wise tuition and additional academic fee breakdown.</p>
            </div>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="stuFeeSearch" class="input-control" placeholder="Search by course or academic year..." value="${escapeHTML(query)}">
                <button class="btn btn-primary" id="stuFeeSearchBtn">Search</button>
            </div>

            ${fees.length ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr><th>Course</th><th>Academic Year</th><th>Tuition Fee</th><th>Other Fees</th><th>Total Fee</th></tr>
                        </thead>
                        <tbody>
                            ${fees.map(f => `
                                <tr>
                                    <td><strong>${escapeHTML(f.course_name || "General")}</strong></td>
                                    <td>${escapeHTML(f.academic_year || "—")}</td>
                                    <td>₹ ${formatMoney(f.tuition_fee)}</td>
                                    <td>₹ ${formatMoney(f.other_fee)}</td>
                                    <td><strong>₹ ${formatMoney(f.total_fee)}</strong></td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
            ` : `<div class="empty-state"><div class="empty-state-icon">₹</div><h3>No fee details published</h3><p>Fee structures will be displayed here once configured.</p></div>`}
        </div>
    `;

    document.getElementById("stuFeeSearchBtn").addEventListener("click", () => {
        renderFeesView(document.getElementById("stuFeeSearch").value.trim());
    });
    document.getElementById("stuFeeSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") renderFeesView(e.target.value.trim());
    });
}

async function renderEventsView(query = "", dateFilter = "") {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (dateFilter) params.set("date", dateFilter);

    const res = await apiFetch(`/api/college/events?${params.toString()}`);
    const events = res.data || [];

    dynamicView.innerHTML = `
        <div class="section-header">
            <div>
                <h1>College Events</h1>
                <p>Upcoming campus workshops, fests, seminars, and notices.</p>
            </div>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="stuEventSearch" class="input-control" placeholder="Search events or locations..." value="${escapeHTML(query)}">
                <input type="date" id="stuEventDate" class="input-control" style="max-width: 190px;" value="${escapeHTML(dateFilter)}">
                <button class="btn btn-primary" id="stuEventFilterBtn">Filter</button>
            </div>

            ${events.length ? `
                <div class="cards-grid">
                    ${events.map(ev => `
                        <div class="info-card">
                            <h3>${escapeHTML(ev.title)}</h3>
                            <div class="info-meta">
                                <span class="badge badge-purple">📅 ${escapeHTML(ev.event_date)}</span>
                                <span class="badge badge-success">📍 ${escapeHTML(ev.location || "Campus")}</span>
                            </div>
                            ${ev.description ? `<p>${escapeHTML(ev.description)}</p>` : ""}
                        </div>
                    `).join("")}
                </div>
            ` : `<div class="empty-state"><div class="empty-state-icon">✧</div><h3>No upcoming events</h3><p>Check back soon for campus announcements and events.</p></div>`}
        </div>
    `;

    const applyFilter = () => renderEventsView(
        document.getElementById("stuEventSearch").value.trim(),
        document.getElementById("stuEventDate").value
    );
    document.getElementById("stuEventFilterBtn").addEventListener("click", applyFilter);
    document.getElementById("stuEventDate").addEventListener("change", applyFilter);
    document.getElementById("stuEventSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter();
    });
}

async function renderStudentProfileView() {
    const me = await apiFetch("/api/me");
    const u = me.user;
    appState.user = u;

    dynamicView.innerHTML = `
        <div class="section-header">
            <div>
                <h1>My Profile</h1>
                <p>View your account details or update your display name and password.</p>
            </div>
        </div>

        <div class="panel-card">
            <form id="studentProfileForm" class="form-grid">
                <div class="form-group">
                    <label for="stuName">Full Name *</label>
                    <input id="stuName" class="input-control" required value="${escapeHTML(u.name)}">
                </div>
                <div class="form-group">
                    <label>Email Address</label>
                    <input class="input-control" disabled value="${escapeHTML(u.email)}">
                </div>
                <div class="form-group">
                    <label>Role</label>
                    <input class="input-control" disabled value="${escapeHTML(u.role)}">
                </div>
                <div class="form-group">
                    <label>Member Since</label>
                    <input class="input-control" disabled value="${escapeHTML(u.created_at || "—")}">
                </div>
                <div class="form-group">
                    <label for="stuCurPass">Current Password (only to change password)</label>
                    <input id="stuCurPass" type="password" class="input-control" placeholder="Enter current password">
                </div>
                <div class="form-group">
                    <label for="stuNewPass">New Password (min 8 chars)</label>
                    <input id="stuNewPass" type="password" minlength="8" class="input-control" placeholder="Leave blank to keep current">
                </div>
                <div class="form-group full-width form-actions">
                    <button type="submit" class="btn btn-primary" id="saveStuProfileBtn">Update Profile</button>
                </div>
            </form>
        </div>
    `;

    document.getElementById("studentProfileForm").addEventListener("submit", async e => {
        e.preventDefault();
        const name = document.getElementById("stuName").value.trim();
        const current_password = document.getElementById("stuCurPass").value;
        const new_password = document.getElementById("stuNewPass").value;
        try {
            const res = await apiFetch("/api/me", {
                method: "PUT",
                body: JSON.stringify({ name, current_password, new_password })
            });
            appState.user = res.user;
            syncUserUI(res.user);
            showToast(res.message, "success");
            document.getElementById("stuCurPass").value = "";
            document.getElementById("stuNewPass").value = "";
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

function syncUserUI(user) {
    document.getElementById("userName").textContent = user.name;
    document.getElementById("welcomeUserName").textContent = user.name;
    document.getElementById("userAvatar").textContent = (user.name || "S").charAt(0).toUpperCase();
    document.getElementById("userRoleLabel").textContent =
        user.role === "admin" ? "Administrator" : "Student Account";
    if (user.role === "admin") {
        document.getElementById("adminLinkBtn").classList.remove("hidden");
    }
}

async function checkAuthentication() {
    try {
        const result = await apiFetch("/api/me");
        if (!result.authenticated || !result.user) {
            window.location.replace("/login");
            return false;
        }
        appState.user = result.user;
        appState.csrfToken = result.csrf_token || "";
        syncUserUI(result.user);
        return true;
    } catch {
        window.location.replace("/login");
        return false;
    }
}

document.addEventListener("DOMContentLoaded", async () => {
    const ok = await checkAuthentication();
    if (!ok) return;

    await loadConversations();

    sendButton.addEventListener("click", sendMessage);
    messageInput.addEventListener("keydown", event => {
        if (event.key === "Enter") {
            sendMessage();
        }
    });

    document.querySelectorAll(".suggestion-card").forEach(card => {
        card.addEventListener("click", () => {
            messageInput.value = card.dataset.question;
            sendMessage();
        });
    });

    document.getElementById("newChatBtn").addEventListener("click", resetToNewChat);

    clearChatBtn.addEventListener("click", async () => {
        if (appState.currentConversationId) {
            try {
                await apiFetch(`/api/conversations/${appState.currentConversationId}`, { method: "DELETE" });
                await loadConversations();
            } catch (err) {
                showToast(err.message, "error");
            }
        }
        resetToNewChat();
    });

    document.querySelectorAll(".nav-item[data-view]").forEach(btn => {
        btn.addEventListener("click", () => setView(btn.dataset.view));
    });

    document.getElementById("menuToggle").addEventListener("click", () => {
        sidebar.classList.toggle("open");
        sidebarOverlay.classList.toggle("open");
    });

    sidebarOverlay.addEventListener("click", () => {
        sidebar.classList.remove("open");
        sidebarOverlay.classList.remove("open");
    });

    document.getElementById("logoutButton").addEventListener("click", async () => {
        try {
            await apiFetch("/api/logout", { method: "POST" });
            window.location.href = "/login";
        } catch (err) {
            showToast(err.message, "error");
        }
    });
});
