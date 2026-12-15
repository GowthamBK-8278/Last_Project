const DOC_CATEGORIES = [
    "Admissions",
    "Courses",
    "Departments",
    "Fees",
    "Examinations",
    "Events",
    "General college information"
];

const state = {
    csrfToken: "",
    user: null,
    activeSection: "overview",
    stats: {},
    departments: [],
    courses: [],
    faculty: [],
    fees: [],
    exams: [],
    events: [],
    students: [],
    documents: [],
    collegeProfile: null,
    pages: {},
    pageSize: 8
};

const workspace = document.getElementById("adminWorkspace");
const topbarTitle = document.getElementById("topbarTitle");
const modalBackdrop = document.getElementById("modalBackdrop");
const modalTitle = document.getElementById("modalTitle");
const modalBody = document.getElementById("modalBody");
const sidebar = document.getElementById("sidebar");
const sidebarOverlay = document.getElementById("sidebarOverlay");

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

function showToast(message, type = "success") {
    const container = document.getElementById("toastContainer");
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
        toast.remove();
    }, 3500);
}

async function apiFetch(url, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = { ...(options.headers || {}) };

    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
        headers["X-CSRF-Token"] = state.csrfToken;
        if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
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

function openModal(title, htmlContent) {
    modalTitle.textContent = title;
    modalBody.innerHTML = htmlContent;
    modalBackdrop.classList.add("open");
}

function closeModal() {
    modalBackdrop.classList.remove("open");
    modalBody.innerHTML = "";
}

function confirmAction(title, message, onConfirm) {
    openModal(title, `
        <p style="font-size: 14px; color: var(--muted); margin-bottom: 20px;">
            ${escapeHTML(message)}
        </p>
        <div class="form-actions">
            <button type="button" class="btn btn-secondary" id="confirmCancelBtn">Cancel</button>
            <button type="button" class="btn btn-danger" id="confirmProceedBtn">Confirm</button>
        </div>
    `);
    document.getElementById("confirmCancelBtn").addEventListener("click", closeModal);
    document.getElementById("confirmProceedBtn").addEventListener("click", async () => {
        const btn = document.getElementById("confirmProceedBtn");
        btn.disabled = true;
        btn.textContent = "Processing...";
        try {
            await onConfirm();
            closeModal();
        } catch (err) {
            showToast(err.message, "error");
            btn.disabled = false;
            btn.textContent = "Confirm";
        }
    });
}

function formatBytes(bytes) {
    if (!bytes) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatMoney(amount) {
    const num = Number(amount || 0);
    return Number.isNaN(num) ? "0.00" : num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function paginateList(items, key) {
    const size = state.pageSize;
    const total = items.length;
    const totalPages = Math.max(1, Math.ceil(total / size));
    let page = state.pages[key] || 1;
    if (page > totalPages) page = totalPages;
    if (page < 1) page = 1;
    state.pages[key] = page;
    const startIdx = (page - 1) * size;
    return {
        items: items.slice(startIdx, startIdx + size),
        page,
        totalPages,
        total,
        startNum: total ? startIdx + 1 : 0,
        endNum: Math.min(startIdx + size, total)
    };
}

function renderPaginationBar(key, pageInfo) {
    if (pageInfo.total <= state.pageSize) {
        return `<div class="pagination-bar"><span>Showing ${pageInfo.total} record${pageInfo.total === 1 ? "" : "s"}</span></div>`;
    }
    return `
        <div class="pagination-bar" data-pagination-key="${key}">
            <span>Showing ${pageInfo.startNum}–${pageInfo.endNum} of ${pageInfo.total}</span>
            <div class="pagination-controls">
                <button type="button" class="btn btn-secondary btn-sm page-prev" ${pageInfo.page <= 1 ? "disabled" : ""}>Previous</button>
                <span>Page ${pageInfo.page} of ${pageInfo.totalPages}</span>
                <button type="button" class="btn btn-secondary btn-sm page-next" ${pageInfo.page >= pageInfo.totalPages ? "disabled" : ""}>Next</button>
            </div>
        </div>
    `;
}

function bindPagination(key, rerenderFn) {
    const bar = workspace.querySelector(`.pagination-bar[data-pagination-key="${key}"]`);
    if (!bar) return;
    bar.querySelector(".page-prev")?.addEventListener("click", () => {
        state.pages[key] = Math.max(1, (state.pages[key] || 1) - 1);
        rerenderFn();
    });
    bar.querySelector(".page-next")?.addEventListener("click", () => {
        state.pages[key] = (state.pages[key] || 1) + 1;
        rerenderFn();
    });
}

function renderLoading(text = "Loading...") {
    workspace.innerHTML = `
        <div class="panel-card loading-state">
            <div class="spinner"></div>
            <p>${escapeHTML(text)}</p>
        </div>
    `;
}

async function checkAdminAuth() {
    try {
        const data = await apiFetch("/api/me");
        if (!data.authenticated || data.user?.role !== "admin") {
            window.location.replace("/login");
            return false;
        }
        state.user = data.user;
        state.csrfToken = data.csrf_token || "";
        document.getElementById("adminName").textContent = data.user.name;
        document.getElementById("adminEmail").textContent = data.user.email;
        document.getElementById("adminAvatar").textContent = (data.user.name || "A").charAt(0).toUpperCase();
        return true;
    } catch {
        window.location.replace("/login");
        return false;
    }
}

function setActiveSection(section) {
    state.activeSection = section;
    document.querySelectorAll(".nav-item[data-section]").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.section === section);
    });
    const activeBtn = document.querySelector(`.nav-item[data-section="${section}"]`);
    topbarTitle.textContent = activeBtn ? activeBtn.textContent.trim().replace(/^[^\w]+/, "") : "Dashboard";
    sidebar.classList.remove("open");
    sidebarOverlay.classList.remove("open");
    loadCurrentSection();
}

async function loadReferenceData() {
    const [deptsRes, coursesRes] = await Promise.all([
        apiFetch("/api/college/departments"),
        apiFetch("/api/college/courses")
    ]);
    state.departments = deptsRes.data || [];
    state.courses = coursesRes.data || [];
}

async function loadCurrentSection() {
    const sec = state.activeSection;
    renderLoading(`Loading ${sec}...`);
    try {
        if (sec === "overview") await renderOverview();
        else if (sec === "profile") await renderProfile();
        else if (sec === "departments") await renderDepartments();
        else if (sec === "courses") await renderCourses();
        else if (sec === "faculty") await renderFaculty();
        else if (sec === "fees") await renderFees();
        else if (sec === "exams") await renderExams();
        else if (sec === "events") await renderEvents();
        else if (sec === "students") await renderStudents();
        else if (sec === "documents") await renderDocuments();
    } catch (error) {
        workspace.innerHTML = `
            <div class="panel-card empty-state">
                <div class="empty-state-icon">⚠</div>
                <h3>Unable to load section</h3>
                <p>${escapeHTML(error.message)}</p>
            </div>
        `;
    }
}

/* =========================================
   1. OVERVIEW
========================================= */
async function renderOverview() {
    const res = await apiFetch("/api/admin/dashboard-stats");
    const s = res.stats || {};
    state.stats = s;

    const cards = [
        { label: "Departments", value: s.departments ?? 0, icon: "▤", target: "departments" },
        { label: "Courses", value: s.courses ?? 0, icon: "▣", target: "courses" },
        { label: "Faculty Members", value: s.faculty ?? 0, icon: "👩🏻‍🏫", target: "faculty" },
        { label: "Examinations", value: s.exams ?? 0, icon: "◷", target: "exams" },
        { label: "College Events", value: s.events ?? 0, icon: "✧", target: "events" },
        { label: "Fee Records", value: s.fees ?? 0, icon: "₹", target: "fees" },
        { label: "Students", value: s.students ?? 0, icon: "👥", target: "students" },
        { label: "RAG Documents", value: s.documents ?? 0, icon: "📄", target: "documents" }
    ];

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Welcome back, ${escapeHTML(state.user?.name || "Admin")}</h1>
                <p>Manage college academics, student accounts, and AI knowledge documents.</p>
            </div>
            <button class="btn btn-primary" id="quickUploadDocBtn">+ Upload RAG Document</button>
        </div>

        <div class="stats-grid">
            ${cards.map(card => `
                <div class="stat-card" data-jump="${card.target}" style="cursor: pointer;">
                    <div>
                        <h3>${escapeHTML(card.label)}</h3>
                        <div class="stat-value">${card.value}</div>
                    </div>
                    <div class="stat-icon">${card.icon}</div>
                </div>
            `).join("")}
        </div>

        <div class="panel-card">
            <h2 style="font-size: 16px; margin-bottom: 10px;">Quick Actions</h2>
            <div style="display: flex; flex-wrap: wrap; gap: 10px;">
                <button class="btn btn-secondary" data-jump="profile">Edit College Profile</button>
                <button class="btn btn-secondary" data-jump="departments">Manage Departments</button>
                <button class="btn btn-secondary" data-jump="courses">Manage Courses</button>
                <button class="btn btn-secondary" data-jump="exams">Schedule Exams</button>
                <button class="btn btn-secondary" data-jump="events">Post Event</button>
                <button class="btn btn-secondary" data-jump="students">Review Students (${s.active_students ?? 0} active)</button>
            </div>
        </div>
    `;

    workspace.querySelectorAll("[data-jump]").forEach(el => {
        el.addEventListener("click", () => setActiveSection(el.dataset.jump));
    });
    document.getElementById("quickUploadDocBtn").addEventListener("click", () => {
        setActiveSection("documents");
    });
}

/* =========================================
   2. COLLEGE PROFILE
========================================= */
async function renderProfile() {
    const res = await apiFetch("/api/college/profile");
    const p = res.profile || {};
    state.collegeProfile = p;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>College Profile</h1>
                <p>Configure verified institutional details used across the student dashboard and AI assistant.</p>
            </div>
        </div>

        <div class="panel-card">
            <form id="collegeProfileForm" class="form-grid">
                <div class="form-group full-width">
                    <label for="profName">College Name *</label>
                    <input id="profName" class="input-control" required value="${escapeHTML(p.college_name || "")}" placeholder="e.g. Horizon Institute of Technology">
                </div>
                <div class="form-group">
                    <label for="profEmail">Official Email</label>
                    <input id="profEmail" type="email" class="input-control" value="${escapeHTML(p.email || "")}" placeholder="info@college.edu">
                </div>
                <div class="form-group">
                    <label for="profPhone">Phone Number</label>
                    <input id="profPhone" class="input-control" value="${escapeHTML(p.phone || "")}" placeholder="+91 98765 43210">
                </div>
                <div class="form-group">
                    <label for="profWebsite">Website</label>
                    <input id="profWebsite" class="input-control" value="${escapeHTML(p.website || "")}" placeholder="https://www.college.edu">
                </div>
                <div class="form-group">
                    <label for="profAddress">Campus Address</label>
                    <input id="profAddress" class="input-control" value="${escapeHTML(p.address || "")}" placeholder="Street, City, State, PIN">
                </div>
                <div class="form-group full-width">
                    <label for="profDesc">About the College</label>
                    <textarea id="profDesc" rows="4" class="textarea-control" placeholder="Mission, accreditation, highlights...">${escapeHTML(p.description || "")}</textarea>
                </div>
                <div class="form-group full-width form-actions">
                    <button type="submit" class="btn btn-primary" id="saveProfileBtn">Save College Profile</button>
                </div>
            </form>
        </div>
    `;

    document.getElementById("collegeProfileForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = document.getElementById("saveProfileBtn");
        btn.disabled = true;
        btn.textContent = "Saving...";
        try {
            const payload = {
                college_name: document.getElementById("profName").value.trim(),
                email: document.getElementById("profEmail").value.trim(),
                phone: document.getElementById("profPhone").value.trim(),
                website: document.getElementById("profWebsite").value.trim(),
                address: document.getElementById("profAddress").value.trim(),
                description: document.getElementById("profDesc").value.trim()
            };
            const result = await apiFetch("/api/college/profile", {
                method: "PUT",
                body: JSON.stringify(payload)
            });
            showToast(result.message);
        } catch (err) {
            showToast(err.message, "error");
        } finally {
            btn.disabled = false;
            btn.textContent = "Save College Profile";
        }
    });
}

/* =========================================
   3. DEPARTMENTS
========================================= */
async function renderDepartments(query = "") {
    const url = query ? `/api/college/departments?q=${encodeURIComponent(query)}` : "/api/college/departments";
    const res = await apiFetch(url);
    state.departments = res.data || [];

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Department Management</h1>
                <p>Add, edit, search, and organize academic departments and HODs.</p>
            </div>
            <button class="btn btn-primary" id="addDeptBtn">+ Add Department</button>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="deptSearch" class="input-control" placeholder="Search departments or HOD name..." value="${escapeHTML(query)}">
                <button class="btn btn-secondary" id="deptSearchBtn">Search</button>
            </div>

            ${renderDepartmentsTable(state.departments)}
        </div>
    `;

    document.getElementById("addDeptBtn").addEventListener("click", () => openDepartmentModal());
    document.getElementById("deptSearchBtn").addEventListener("click", () => {
        state.pages.departments = 1;
        renderDepartments(document.getElementById("deptSearch").value.trim());
    });
    document.getElementById("deptSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") {
            state.pages.departments = 1;
            renderDepartments(e.target.value.trim());
        }
    });
    bindDepartmentRowActions();
    bindPagination("departments", () => renderDepartments(document.getElementById("deptSearch").value.trim()));
}

function renderDepartmentsTable(items) {
    if (!items.length) {
        return `<div class="empty-state"><div class="empty-state-icon">▤</div><h3>No departments found</h3><p>Add your first department to organize courses and faculty.</p></div>`;
    }
    const paged = paginateList(items, "departments");
    return `
        <div class="data-table-wrap">
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Department</th>
                        <th>HOD Name</th>
                        <th>Description</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    ${paged.items.map(d => `
                        <tr>
                            <td><strong>${escapeHTML(d.name)}</strong></td>
                            <td>${escapeHTML(d.hod_name || "Not assigned")}</td>
                            <td>${escapeHTML(d.description || "—")}</td>
                            <td class="table-actions">
                                <button class="btn btn-secondary btn-sm edit-dept" data-id="${d.id}">Edit</button>
                                <button class="btn btn-ghost-danger btn-sm delete-dept" data-id="${d.id}" data-name="${escapeHTML(d.name)}">Delete</button>
                            </td>
                        </tr>
                    `).join("")}
                </tbody>
            </table>
        </div>
        ${renderPaginationBar("departments", paged)}
    `;
}

function bindDepartmentRowActions() {
    workspace.querySelectorAll(".edit-dept").forEach(btn => {
        btn.addEventListener("click", () => {
            const dept = state.departments.find(d => d.id === Number(btn.dataset.id));
            if (dept) openDepartmentModal(dept);
        });
    });
    workspace.querySelectorAll(".delete-dept").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction(
                "Delete Department",
                `Are you sure you want to delete "${btn.dataset.name}"? Linked courses and faculty will remain unassigned.`,
                async () => {
                    const res = await apiFetch(`/api/college/departments/${btn.dataset.id}`, { method: "DELETE" });
                    showToast(res.message);
                    await renderDepartments(document.getElementById("deptSearch")?.value.trim() || "");
                }
            );
        });
    });
}

function openDepartmentModal(dept = null) {
    openModal(dept ? "Edit Department" : "Add Department", `
        <form id="deptForm" class="form-grid">
            <div class="form-group full-width">
                <label>Department Name *</label>
                <input id="deptName" class="input-control" required value="${escapeHTML(dept?.name || "")}" placeholder="e.g. AI and Data Science">
            </div>
            <div class="form-group full-width">
                <label>Head of Department (HOD)</label>
                <input id="deptHod" class="input-control" value="${escapeHTML(dept?.hod_name || "")}" placeholder="e.g. Dr. Priya Sharma">
            </div>
            <div class="form-group full-width">
                <label>Description</label>
                <textarea id="deptDesc" rows="3" class="textarea-control">${escapeHTML(dept?.description || "")}</textarea>
            </div>
            <div class="form-group full-width form-actions">
                <button type="button" class="btn btn-secondary" id="cancelModalBtn">Cancel</button>
                <button type="submit" class="btn btn-primary">${dept ? "Update" : "Add"} Department</button>
            </div>
        </form>
    `);
    document.getElementById("cancelModalBtn").addEventListener("click", closeModal);
    document.getElementById("deptForm").addEventListener("submit", async e => {
        e.preventDefault();
        const payload = {
            name: document.getElementById("deptName").value.trim(),
            hod_name: document.getElementById("deptHod").value.trim(),
            description: document.getElementById("deptDesc").value.trim()
        };
        try {
            const url = dept ? `/api/college/departments/${dept.id}` : "/api/college/departments";
            const res = await apiFetch(url, { method: dept ? "PUT" : "POST", body: JSON.stringify(payload) });
            showToast(res.message);
            closeModal();
            await renderDepartments();
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

/* =========================================
   4. COURSES
========================================= */
async function renderCourses(query = "", deptFilter = "") {
    await loadReferenceData();
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (deptFilter) params.set("department_id", deptFilter);

    const res = await apiFetch(`/api/college/courses?${params.toString()}`);
    state.courses = res.data || [];

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Course Management</h1>
                <p>Manage degree programs, durations, and department mappings.</p>
            </div>
            <button class="btn btn-primary" id="addCourseBtn">+ Add Course</button>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="courseSearch" class="input-control" placeholder="Search courses or degree type..." value="${escapeHTML(query)}">
                <select id="courseDeptFilter" class="select-control">
                    <option value="">All Departments</option>
                    ${state.departments.map(d => `<option value="${d.id}" ${String(d.id) === String(deptFilter) ? "selected" : ""}>${escapeHTML(d.name)}</option>`).join("")}
                </select>
                <button class="btn btn-secondary" id="courseFilterBtn">Filter</button>
            </div>
            ${renderCoursesTable(state.courses)}
        </div>
    `;

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.courses = 1;
        return renderCourses(
            document.getElementById("courseSearch").value.trim(),
            document.getElementById("courseDeptFilter").value
        );
    };
    document.getElementById("addCourseBtn").addEventListener("click", () => openCourseModal());
    document.getElementById("courseFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("courseDeptFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("courseSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("courses", () => applyFilter(false));

    workspace.querySelectorAll(".edit-course").forEach(btn => {
        btn.addEventListener("click", () => {
            const item = state.courses.find(c => c.id === Number(btn.dataset.id));
            if (item) openCourseModal(item);
        });
    });
    workspace.querySelectorAll(".delete-course").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction("Delete Course", `Delete "${btn.dataset.name}"?`, async () => {
                const resDel = await apiFetch(`/api/college/courses/${btn.dataset.id}`, { method: "DELETE" });
                showToast(resDel.message);
                await applyFilter();
            });
        });
    });
}

function renderCoursesTable(items) {
    if (!items.length) {
        return `<div class="empty-state"><div class="empty-state-icon">▣</div><h3>No courses found</h3><p>Add a course to link fees and examination schedules.</p></div>`;
    }
    const paged = paginateList(items, "courses");
    return `
        <div class="data-table-wrap">
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Course</th>
                        <th>Department</th>
                        <th>Degree</th>
                        <th>Duration</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    ${paged.items.map(c => `
                        <tr>
                            <td><strong>${escapeHTML(c.name)}</strong><br><small style="color:var(--muted);">${escapeHTML(c.description || "")}</small></td>
                            <td>${escapeHTML(c.department_name || "Unassigned")}</td>
                            <td><span class="badge badge-purple">${escapeHTML(c.degree_type || "—")}</span></td>
                            <td>${escapeHTML(c.duration || "—")}</td>
                            <td class="table-actions">
                                <button class="btn btn-secondary btn-sm edit-course" data-id="${c.id}">Edit</button>
                                <button class="btn btn-ghost-danger btn-sm delete-course" data-id="${c.id}" data-name="${escapeHTML(c.name)}">Delete</button>
                            </td>
                        </tr>
                    `).join("")}
                </tbody>
            </table>
        </div>
        ${renderPaginationBar("courses", paged)}
    `;
}

function openCourseModal(course = null) {
    openModal(course ? "Edit Course" : "Add Course", `
        <form id="courseForm" class="form-grid">
            <div class="form-group full-width">
                <label>Course Name *</label>
                <input id="cName" class="input-control" required value="${escapeHTML(course?.name || "")}" placeholder="e.g. B.Tech Artificial Intelligence">
            </div>
            <div class="form-group">
                <label>Department</label>
                <select id="cDept" class="select-control">
                    <option value="">Select Department</option>
                    ${state.departments.map(d => `<option value="${d.id}" ${course?.department_id === d.id ? "selected" : ""}>${escapeHTML(d.name)}</option>`).join("")}
                </select>
            </div>
            <div class="form-group">
                <label>Degree Type</label>
                <input id="cDegree" class="input-control" value="${escapeHTML(course?.degree_type || "")}" placeholder="e.g. Undergraduate / B.Tech">
            </div>
            <div class="form-group full-width">
                <label>Duration</label>
                <input id="cDuration" class="input-control" value="${escapeHTML(course?.duration || "")}" placeholder="e.g. 4 Years">
            </div>
            <div class="form-group full-width">
                <label>Description</label>
                <textarea id="cDesc" rows="3" class="textarea-control">${escapeHTML(course?.description || "")}</textarea>
            </div>
            <div class="form-group full-width form-actions">
                <button type="button" class="btn btn-secondary" id="cancelModalBtn">Cancel</button>
                <button type="submit" class="btn btn-primary">${course ? "Update" : "Add"} Course</button>
            </div>
        </form>
    `);
    document.getElementById("cancelModalBtn").addEventListener("click", closeModal);
    document.getElementById("courseForm").addEventListener("submit", async e => {
        e.preventDefault();
        const payload = {
            name: document.getElementById("cName").value.trim(),
            department_id: document.getElementById("cDept").value || null,
            degree_type: document.getElementById("cDegree").value.trim(),
            duration: document.getElementById("cDuration").value.trim(),
            description: document.getElementById("cDesc").value.trim()
        };
        try {
            const url = course ? `/api/college/courses/${course.id}` : "/api/college/courses";
            const res = await apiFetch(url, { method: course ? "PUT" : "POST", body: JSON.stringify(payload) });
            showToast(res.message);
            closeModal();
            await renderCourses();
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

/* =========================================
   5. FACULTY
========================================= */
async function renderFaculty(query = "", deptFilter = "") {
    await loadReferenceData();
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (deptFilter) params.set("department_id", deptFilter);

    const res = await apiFetch(`/api/college/faculty?${params.toString()}`);
    state.faculty = res.data || [];

    const facultyPaged = state.faculty.length ? paginateList(state.faculty, "faculty") : null;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Faculty Management</h1>
                <p>Maintain faculty directory, designations, and qualifications.</p>
            </div>
            <button class="btn btn-primary" id="addFacultyBtn">+ Add Faculty</button>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="facultySearch" class="input-control" placeholder="Search faculty by name, designation, or qualification..." value="${escapeHTML(query)}">
                <select id="facultyDeptFilter" class="select-control">
                    <option value="">All Departments</option>
                    ${state.departments.map(d => `<option value="${d.id}" ${String(d.id) === String(deptFilter) ? "selected" : ""}>${escapeHTML(d.name)}</option>`).join("")}
                </select>
                <button class="btn btn-secondary" id="facultyFilterBtn">Filter</button>
            </div>
            ${facultyPaged ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>Name</th>
                                <th>Designation</th>
                                <th>Department</th>
                                <th>Qualification</th>
                                <th>Email</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${facultyPaged.items.map(f => `
                                <tr>
                                    <td><strong>${escapeHTML(f.name)}</strong></td>
                                    <td>${escapeHTML(f.designation || "—")}</td>
                                    <td>${escapeHTML(f.department_name || "Unassigned")}</td>
                                    <td>${escapeHTML(f.qualification || "—")}</td>
                                    <td>${escapeHTML(f.email || "—")}</td>
                                    <td class="table-actions">
                                        <button class="btn btn-secondary btn-sm edit-faculty" data-id="${f.id}">Edit</button>
                                        <button class="btn btn-ghost-danger btn-sm delete-faculty" data-id="${f.id}" data-name="${escapeHTML(f.name)}">Delete</button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
                ${renderPaginationBar("faculty", facultyPaged)}
            ` : `<div class="empty-state"><div class="empty-state-icon">👩🏻‍🏫</div><h3>No faculty records found</h3><p>Add faculty members to display them across departments.</p></div>`}
        </div>
    `;

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.faculty = 1;
        return renderFaculty(
            document.getElementById("facultySearch").value.trim(),
            document.getElementById("facultyDeptFilter").value
        );
    };
    document.getElementById("addFacultyBtn").addEventListener("click", () => openFacultyModal());
    document.getElementById("facultyFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("facultyDeptFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("facultySearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("faculty", () => applyFilter(false));
    workspace.querySelectorAll(".edit-faculty").forEach(btn => {
        btn.addEventListener("click", () => {
            const item = state.faculty.find(f => f.id === Number(btn.dataset.id));
            if (item) openFacultyModal(item);
        });
    });
    workspace.querySelectorAll(".delete-faculty").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction("Delete Faculty", `Remove "${btn.dataset.name}" from faculty records?`, async () => {
                const resDel = await apiFetch(`/api/college/faculty/${btn.dataset.id}`, { method: "DELETE" });
                showToast(resDel.message);
                await applyFilter();
            });
        });
    });
}

function openFacultyModal(item = null) {
    openModal(item ? "Edit Faculty Member" : "Add Faculty Member", `
        <form id="facultyForm" class="form-grid">
            <div class="form-group">
                <label>Full Name *</label>
                <input id="fName" class="input-control" required value="${escapeHTML(item?.name || "")}">
            </div>
            <div class="form-group">
                <label>Email</label>
                <input id="fEmail" type="email" class="input-control" value="${escapeHTML(item?.email || "")}">
            </div>
            <div class="form-group">
                <label>Designation</label>
                <input id="fDesig" class="input-control" value="${escapeHTML(item?.designation || "")}" placeholder="e.g. Associate Professor">
            </div>
            <div class="form-group">
                <label>Department</label>
                <select id="fDept" class="select-control">
                    <option value="">Select Department</option>
                    ${state.departments.map(d => `<option value="${d.id}" ${item?.department_id === d.id ? "selected" : ""}>${escapeHTML(d.name)}</option>`).join("")}
                </select>
            </div>
            <div class="form-group full-width">
                <label>Qualification</label>
                <input id="fQual" class="input-control" value="${escapeHTML(item?.qualification || "")}" placeholder="e.g. Ph.D. in Machine Learning">
            </div>
            <div class="form-group full-width form-actions">
                <button type="button" class="btn btn-secondary" id="cancelModalBtn">Cancel</button>
                <button type="submit" class="btn btn-primary">${item ? "Update" : "Add"} Faculty</button>
            </div>
        </form>
    `);
    document.getElementById("cancelModalBtn").addEventListener("click", closeModal);
    document.getElementById("facultyForm").addEventListener("submit", async e => {
        e.preventDefault();
        const payload = {
            name: document.getElementById("fName").value.trim(),
            email: document.getElementById("fEmail").value.trim(),
            designation: document.getElementById("fDesig").value.trim(),
            department_id: document.getElementById("fDept").value || null,
            qualification: document.getElementById("fQual").value.trim()
        };
        try {
            const url = item ? `/api/college/faculty/${item.id}` : "/api/college/faculty";
            const res = await apiFetch(url, { method: item ? "PUT" : "POST", body: JSON.stringify(payload) });
            showToast(res.message);
            closeModal();
            await renderFaculty();
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

/* =========================================
   6. FEES
========================================= */
async function renderFees(query = "", courseFilter = "") {
    await loadReferenceData();
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (courseFilter) params.set("course_id", courseFilter);

    const res = await apiFetch(`/api/college/fees?${params.toString()}`);
    state.fees = res.data || [];

    const feesPaged = state.fees.length ? paginateList(state.fees, "fees") : null;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Fee Management</h1>
                <p>Configure tuition and additional academic fees per course.</p>
            </div>
            <button class="btn btn-primary" id="addFeeBtn">+ Add Fee Record</button>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="feeSearch" class="input-control" placeholder="Search by course or academic year..." value="${escapeHTML(query)}">
                <select id="feeCourseFilter" class="select-control">
                    <option value="">All Courses</option>
                    ${state.courses.map(c => `<option value="${c.id}" ${String(c.id) === String(courseFilter) ? "selected" : ""}>${escapeHTML(c.name)}</option>`).join("")}
                </select>
                <button class="btn btn-secondary" id="feeFilterBtn">Filter</button>
            </div>
            ${feesPaged ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>Course</th>
                                <th>Academic Year</th>
                                <th>Tuition Fee</th>
                                <th>Other Fees</th>
                                <th>Total Fee</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${feesPaged.items.map(f => `
                                <tr>
                                    <td><strong>${escapeHTML(f.course_name || "General")}</strong></td>
                                    <td>${escapeHTML(f.academic_year || "—")}</td>
                                    <td>₹ ${formatMoney(f.tuition_fee)}</td>
                                    <td>₹ ${formatMoney(f.other_fee)}</td>
                                    <td><strong>₹ ${formatMoney(f.total_fee)}</strong></td>
                                    <td class="table-actions">
                                        <button class="btn btn-secondary btn-sm edit-fee" data-id="${f.id}">Edit</button>
                                        <button class="btn btn-ghost-danger btn-sm delete-fee" data-id="${f.id}">Delete</button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
                ${renderPaginationBar("fees", feesPaged)}
            ` : `<div class="empty-state"><div class="empty-state-icon">₹</div><h3>No fee records found</h3><p>Add fee structures so students and EduBot can answer fee questions accurately.</p></div>`}
        </div>
    `;

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.fees = 1;
        return renderFees(
            document.getElementById("feeSearch").value.trim(),
            document.getElementById("feeCourseFilter").value
        );
    };
    document.getElementById("addFeeBtn").addEventListener("click", () => openFeeModal());
    document.getElementById("feeFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("feeCourseFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("feeSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("fees", () => applyFilter(false));
    workspace.querySelectorAll(".edit-fee").forEach(btn => {
        btn.addEventListener("click", () => {
            const item = state.fees.find(f => f.id === Number(btn.dataset.id));
            if (item) openFeeModal(item);
        });
    });
    workspace.querySelectorAll(".delete-fee").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction("Delete Fee Record", "Delete this fee structure record?", async () => {
                const resDel = await apiFetch(`/api/college/fees/${btn.dataset.id}`, { method: "DELETE" });
                showToast(resDel.message);
                await applyFilter();
            });
        });
    });
}

function openFeeModal(item = null) {
    openModal(item ? "Edit Fee Record" : "Add Fee Record", `
        <form id="feeForm" class="form-grid">
            <div class="form-group">
                <label>Course</label>
                <select id="feeCourse" class="select-control">
                    <option value="">General / All Courses</option>
                    ${state.courses.map(c => `<option value="${c.id}" ${item?.course_id === c.id ? "selected" : ""}>${escapeHTML(c.name)}</option>`).join("")}
                </select>
            </div>
            <div class="form-group">
                <label>Academic Year</label>
                <input id="feeYear" class="input-control" value="${escapeHTML(item?.academic_year || "")}" placeholder="e.g. 2026-2027">
            </div>
            <div class="form-group">
                <label>Tuition Fee *</label>
                <input id="feeTuition" type="number" step="0.01" min="0" class="input-control" required value="${item?.tuition_fee ?? ""}">
            </div>
            <div class="form-group">
                <label>Additional Fees</label>
                <input id="feeOther" type="number" step="0.01" min="0" class="input-control" value="${item?.other_fee ?? 0}">
            </div>
            <div class="form-group full-width form-actions">
                <button type="button" class="btn btn-secondary" id="cancelModalBtn">Cancel</button>
                <button type="submit" class="btn btn-primary">${item ? "Update" : "Add"} Fee Record</button>
            </div>
        </form>
    `);
    document.getElementById("cancelModalBtn").addEventListener("click", closeModal);
    document.getElementById("feeForm").addEventListener("submit", async e => {
        e.preventDefault();
        const payload = {
            course_id: document.getElementById("feeCourse").value || null,
            academic_year: document.getElementById("feeYear").value.trim(),
            tuition_fee: document.getElementById("feeTuition").value,
            other_fee: document.getElementById("feeOther").value || 0
        };
        try {
            const url = item ? `/api/college/fees/${item.id}` : "/api/college/fees";
            const res = await apiFetch(url, { method: item ? "PUT" : "POST", body: JSON.stringify(payload) });
            showToast(res.message);
            closeModal();
            await renderFees();
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

/* =========================================
   7. EXAMS
========================================= */
async function renderExams(query = "", semesterFilter = "") {
    await loadReferenceData();
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (semesterFilter) params.set("semester", semesterFilter);

    const res = await apiFetch(`/api/college/exams?${params.toString()}`);
    state.exams = res.data || [];

    const examsPaged = state.exams.length ? paginateList(state.exams, "exams") : null;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Examination Management</h1>
                <p>Schedule exam dates, times, and semesters per course.</p>
            </div>
            <button class="btn btn-primary" id="addExamBtn">+ Add Exam</button>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="examSearch" class="input-control" placeholder="Search by subject or course..." value="${escapeHTML(query)}">
                <select id="examSemFilter" class="select-control">
                    <option value="">All Semesters</option>
                    ${[1,2,3,4,5,6,7,8].map(s => `<option value="${s}" ${String(s) === String(semesterFilter) ? "selected" : ""}>Semester ${s}</option>`).join("")}
                </select>
                <button class="btn btn-secondary" id="examFilterBtn">Filter</button>
            </div>
            ${examsPaged ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>Subject</th>
                                <th>Course</th>
                                <th>Semester</th>
                                <th>Date</th>
                                <th>Time</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${examsPaged.items.map(ex => `
                                <tr>
                                    <td><strong>${escapeHTML(ex.subject)}</strong></td>
                                    <td>${escapeHTML(ex.course_name || "General")}</td>
                                    <td>${ex.semester ? `<span class="badge badge-purple">Sem ${ex.semester}</span>` : "—"}</td>
                                    <td>${escapeHTML(ex.exam_date)}</td>
                                    <td>${escapeHTML(ex.exam_time || "TBA")}</td>
                                    <td class="table-actions">
                                        <button class="btn btn-secondary btn-sm edit-exam" data-id="${ex.id}">Edit</button>
                                        <button class="btn btn-ghost-danger btn-sm delete-exam" data-id="${ex.id}" data-name="${escapeHTML(ex.subject)}">Delete</button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
                ${renderPaginationBar("exams", examsPaged)}
            ` : `<div class="empty-state"><div class="empty-state-icon">◷</div><h3>No examinations scheduled</h3><p>Add examination entries to populate student timetables.</p></div>`}
        </div>
    `;

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.exams = 1;
        return renderExams(
            document.getElementById("examSearch").value.trim(),
            document.getElementById("examSemFilter").value
        );
    };
    document.getElementById("addExamBtn").addEventListener("click", () => openExamModal());
    document.getElementById("examFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("examSemFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("examSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("exams", () => applyFilter(false));
    workspace.querySelectorAll(".edit-exam").forEach(btn => {
        btn.addEventListener("click", () => {
            const item = state.exams.find(ex => ex.id === Number(btn.dataset.id));
            if (item) openExamModal(item);
        });
    });
    workspace.querySelectorAll(".delete-exam").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction("Delete Examination", `Remove exam "${btn.dataset.name}"?`, async () => {
                const resDel = await apiFetch(`/api/college/exams/${btn.dataset.id}`, { method: "DELETE" });
                showToast(resDel.message);
                await applyFilter();
            });
        });
    });
}

function openExamModal(item = null) {
    openModal(item ? "Edit Examination" : "Add Examination", `
        <form id="examForm" class="form-grid">
            <div class="form-group">
                <label>Subject *</label>
                <input id="exSubject" class="input-control" required value="${escapeHTML(item?.subject || "")}" placeholder="e.g. Data Structures">
            </div>
            <div class="form-group">
                <label>Course</label>
                <select id="exCourse" class="select-control">
                    <option value="">General</option>
                    ${state.courses.map(c => `<option value="${c.id}" ${item?.course_id === c.id ? "selected" : ""}>${escapeHTML(c.name)}</option>`).join("")}
                </select>
            </div>
            <div class="form-group">
                <label>Exam Date *</label>
                <input id="exDate" type="date" class="input-control" required value="${escapeHTML(item?.exam_date || "")}">
            </div>
            <div class="form-group">
                <label>Exam Time</label>
                <input id="exTime" class="input-control" value="${escapeHTML(item?.exam_time || "")}" placeholder="e.g. 09:30 AM - 12:30 PM">
            </div>
            <div class="form-group full-width">
                <label>Semester</label>
                <select id="exSem" class="select-control">
                    <option value="">Select Semester</option>
                    ${[1,2,3,4,5,6,7,8].map(s => `<option value="${s}" ${item?.semester === s ? "selected" : ""}>Semester ${s}</option>`).join("")}
                </select>
            </div>
            <div class="form-group full-width form-actions">
                <button type="button" class="btn btn-secondary" id="cancelModalBtn">Cancel</button>
                <button type="submit" class="btn btn-primary">${item ? "Update" : "Add"} Exam</button>
            </div>
        </form>
    `);
    document.getElementById("cancelModalBtn").addEventListener("click", closeModal);
    document.getElementById("examForm").addEventListener("submit", async e => {
        e.preventDefault();
        const payload = {
            subject: document.getElementById("exSubject").value.trim(),
            course_id: document.getElementById("exCourse").value || null,
            exam_date: document.getElementById("exDate").value,
            exam_time: document.getElementById("exTime").value.trim(),
            semester: document.getElementById("exSem").value || null
        };
        try {
            const url = item ? `/api/college/exams/${item.id}` : "/api/college/exams";
            const res = await apiFetch(url, { method: item ? "PUT" : "POST", body: JSON.stringify(payload) });
            showToast(res.message);
            closeModal();
            await renderExams();
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

/* =========================================
   8. EVENTS
========================================= */
async function renderEvents(query = "", dateFilter = "") {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (dateFilter) params.set("date", dateFilter);

    const res = await apiFetch(`/api/college/events?${params.toString()}`);
    state.events = res.data || [];

    const eventsPaged = state.events.length ? paginateList(state.events, "events") : null;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Event Management</h1>
                <p>Publish and manage campus events, workshops, and seminars.</p>
            </div>
            <button class="btn btn-primary" id="addEventBtn">+ Add Event</button>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="eventSearch" class="input-control" placeholder="Search events or locations..." value="${escapeHTML(query)}">
                <input type="date" id="eventDateFilter" class="input-control" style="max-width: 190px;" value="${escapeHTML(dateFilter)}">
                <button class="btn btn-secondary" id="eventFilterBtn">Filter</button>
                ${dateFilter || query ? `<button class="btn btn-secondary" id="eventResetBtn">Reset</button>` : ""}
            </div>
            ${eventsPaged ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>Event Title</th>
                                <th>Date</th>
                                <th>Location</th>
                                <th>Description</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${eventsPaged.items.map(ev => `
                                <tr>
                                    <td><strong>${escapeHTML(ev.title)}</strong></td>
                                    <td>${escapeHTML(ev.event_date)}</td>
                                    <td>${escapeHTML(ev.location || "Campus")}</td>
                                    <td>${escapeHTML(ev.description || "—")}</td>
                                    <td class="table-actions">
                                        <button class="btn btn-secondary btn-sm edit-event" data-id="${ev.id}">Edit</button>
                                        <button class="btn btn-ghost-danger btn-sm delete-event" data-id="${ev.id}" data-name="${escapeHTML(ev.title)}">Delete</button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
                ${renderPaginationBar("events", eventsPaged)}
            ` : `<div class="empty-state"><div class="empty-state-icon">✧</div><h3>No events found</h3><p>Create college events so students can stay informed.</p></div>`}
        </div>
    `;

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.events = 1;
        return renderEvents(
            document.getElementById("eventSearch").value.trim(),
            document.getElementById("eventDateFilter").value
        );
    };
    document.getElementById("addEventBtn").addEventListener("click", () => openEventModal());
    document.getElementById("eventFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("eventDateFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("eventResetBtn")?.addEventListener("click", () => {
        state.pages.events = 1;
        renderEvents("", "");
    });
    document.getElementById("eventSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("events", () => applyFilter(false));
    workspace.querySelectorAll(".edit-event").forEach(btn => {
        btn.addEventListener("click", () => {
            const item = state.events.find(ev => ev.id === Number(btn.dataset.id));
            if (item) openEventModal(item);
        });
    });
    workspace.querySelectorAll(".delete-event").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction("Delete Event", `Delete event "${btn.dataset.name}"?`, async () => {
                const resDel = await apiFetch(`/api/college/events/${btn.dataset.id}`, { method: "DELETE" });
                showToast(resDel.message);
                await applyFilter();
            });
        });
    });
}

function openEventModal(item = null) {
    openModal(item ? "Edit Event" : "Add Event", `
        <form id="eventForm" class="form-grid">
            <div class="form-group full-width">
                <label>Event Title *</label>
                <input id="evTitle" class="input-control" required value="${escapeHTML(item?.title || "")}">
            </div>
            <div class="form-group">
                <label>Event Date *</label>
                <input id="evDate" type="date" class="input-control" required value="${escapeHTML(item?.event_date || "")}">
            </div>
            <div class="form-group">
                <label>Location</label>
                <input id="evLocation" class="input-control" value="${escapeHTML(item?.location || "")}" placeholder="e.g. Main Auditorium">
            </div>
            <div class="form-group full-width">
                <label>Description</label>
                <textarea id="evDesc" rows="3" class="textarea-control">${escapeHTML(item?.description || "")}</textarea>
            </div>
            <div class="form-group full-width form-actions">
                <button type="button" class="btn btn-secondary" id="cancelModalBtn">Cancel</button>
                <button type="submit" class="btn btn-primary">${item ? "Update" : "Add"} Event</button>
            </div>
        </form>
    `);
    document.getElementById("cancelModalBtn").addEventListener("click", closeModal);
    document.getElementById("eventForm").addEventListener("submit", async e => {
        e.preventDefault();
        const payload = {
            title: document.getElementById("evTitle").value.trim(),
            event_date: document.getElementById("evDate").value,
            location: document.getElementById("evLocation").value.trim(),
            description: document.getElementById("evDesc").value.trim()
        };
        try {
            const url = item ? `/api/college/events/${item.id}` : "/api/college/events";
            const res = await apiFetch(url, { method: item ? "PUT" : "POST", body: JSON.stringify(payload) });
            showToast(res.message);
            closeModal();
            await renderEvents();
        } catch (err) {
            showToast(err.message, "error");
        }
    });
}

/* =========================================
   9. STUDENTS
========================================= */
async function renderStudents(query = "", statusFilter = "") {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (statusFilter) params.set("status", statusFilter);

    const res = await apiFetch(`/api/admin/students?${params.toString()}`);
    state.students = res.data || [];

    const studentsPaged = state.students.length ? paginateList(state.students, "students") : null;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Student Management</h1>
                <p>View registered student accounts and manage account access.</p>
            </div>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="studentSearch" class="input-control" placeholder="Search students by name or email..." value="${escapeHTML(query)}">
                <select id="studentStatusFilter" class="select-control">
                    <option value="">All Statuses</option>
                    <option value="active" ${statusFilter === "active" ? "selected" : ""}>Active</option>
                    <option value="inactive" ${statusFilter === "inactive" ? "selected" : ""}>Inactive</option>
                </select>
                <button class="btn btn-secondary" id="studentFilterBtn">Filter</button>
            </div>

            ${studentsPaged ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>Student</th>
                                <th>Email</th>
                                <th>Status</th>
                                <th>Registered</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${studentsPaged.items.map(st => `
                                <tr>
                                    <td><strong>${escapeHTML(st.name)}</strong></td>
                                    <td>${escapeHTML(st.email)}</td>
                                    <td>
                                        <span class="badge ${st.is_active ? "badge-success" : "badge-danger"}">
                                            ${st.is_active ? "Active" : "Deactivated"}
                                        </span>
                                    </td>
                                    <td>${escapeHTML(st.created_at || "—")}</td>
                                    <td class="table-actions">
                                        <button class="btn btn-secondary btn-sm view-student" data-id="${st.id}">Profile</button>
                                        <button class="btn ${st.is_active ? "btn-ghost-danger" : "btn-primary"} btn-sm toggle-student" data-id="${st.id}" data-active="${st.is_active ? 1 : 0}" data-name="${escapeHTML(st.name)}">
                                            ${st.is_active ? "Deactivate" : "Activate"}
                                        </button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
                ${renderPaginationBar("students", studentsPaged)}
            ` : `<div class="empty-state"><div class="empty-state-icon">👥</div><h3>No students found</h3><p>Registered student accounts will appear here.</p></div>`}
        </div>
    `;

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.students = 1;
        return renderStudents(
            document.getElementById("studentSearch").value.trim(),
            document.getElementById("studentStatusFilter").value
        );
    };
    document.getElementById("studentFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("studentStatusFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("studentSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("students", () => applyFilter(false));

    workspace.querySelectorAll(".view-student").forEach(btn => {
        btn.addEventListener("click", async () => {
            try {
                const detail = await apiFetch(`/api/admin/students/${btn.dataset.id}`);
                const s = detail.student;
                openModal("Student Profile", `
                    <div style="display: grid; gap: 12px; font-size: 14px;">
                        <div><strong>Name:</strong> ${escapeHTML(s.name)}</div>
                        <div><strong>Email:</strong> ${escapeHTML(s.email)}</div>
                        <div><strong>Status:</strong> <span class="badge ${s.is_active ? "badge-success" : "badge-danger"}">${s.is_active ? "Active" : "Deactivated"}</span></div>
                        <div><strong>Registered:</strong> ${escapeHTML(s.created_at || "—")}</div>
                        <div><strong>AI Conversations:</strong> ${s.conversation_count ?? 0}</div>
                    </div>
                    <div class="form-actions">
                        <button type="button" class="btn btn-primary" id="closeStudentBtn">Close</button>
                    </div>
                `);
                document.getElementById("closeStudentBtn").addEventListener("click", closeModal);
            } catch (err) {
                showToast(err.message, "error");
            }
        });
    });

    workspace.querySelectorAll(".toggle-student").forEach(btn => {
        btn.addEventListener("click", () => {
            const currentlyActive = btn.dataset.active === "1";
            const actionWord = currentlyActive ? "deactivate" : "activate";
            confirmAction(
                `${currentlyActive ? "Deactivate" : "Activate"} Student`,
                `Are you sure you want to ${actionWord} ${btn.dataset.name}'s account?`,
                async () => {
                    const resToggle = await apiFetch(`/api/admin/students/${btn.dataset.id}/status`, {
                        method: "PATCH",
                        body: JSON.stringify({ is_active: !currentlyActive })
                    });
                    showToast(resToggle.message);
                    await applyFilter();
                }
            );
        });
    });
}

/* =========================================
   10. DOCUMENTS (RAG)
========================================= */
async function renderDocuments(query = "", categoryFilter = "") {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (categoryFilter) params.set("category", categoryFilter);

    const res = await apiFetch(`/api/admin/documents?${params.toString()}`);
    state.documents = res.data || [];

    const docsPaged = state.documents.length ? paginateList(state.documents, "documents") : null;

    workspace.innerHTML = `
        <div class="section-header">
            <div>
                <h1>Document &amp; Dataset Management (RAG)</h1>
                <p>Upload PDF, DOCX, TXT, CSV, or JSON college documents/datasets to ground EduBot's AI answers with citations.</p>
            </div>
        </div>

        <div class="panel-card">
            <h2 style="font-size: 16px; margin-bottom: 14px;">Upload New College Document</h2>
            <form id="docUploadForm" class="form-grid">
                <div class="form-group">
                    <label for="docTitle">Document Title</label>
                    <input id="docTitle" class="input-control" placeholder="Optional display title (defaults to filename)">
                </div>
                <div class="form-group">
                    <label for="docCategory">Category *</label>
                    <select id="docCategory" class="select-control" required>
                        ${DOC_CATEGORIES.map(cat => `<option value="${escapeHTML(cat)}">${escapeHTML(cat)}</option>`).join("")}
                    </select>
                </div>
                <div class="form-group full-width">
                    <label for="docFile">Select Document or Dataset (PDF, DOCX, TXT, CSV, JSON) *</label>
                    <input id="docFile" type="file" accept=".pdf,.docx,.txt,.csv,.json" class="input-control" required>
                </div>
                <div class="form-group full-width form-actions">
                    <button type="submit" class="btn btn-primary" id="uploadDocBtn">Upload &amp; Index Document</button>
                </div>
            </form>
        </div>

        <div class="panel-card">
            <div class="toolbar">
                <input type="search" id="docSearch" class="input-control" placeholder="Search documents by title or filename..." value="${escapeHTML(query)}">
                <select id="docCatFilter" class="select-control">
                    <option value="">All Categories</option>
                    ${DOC_CATEGORIES.map(cat => `<option value="${escapeHTML(cat)}" ${cat === categoryFilter ? "selected" : ""}>${escapeHTML(cat)}</option>`).join("")}
                </select>
                <button class="btn btn-secondary" id="docFilterBtn">Filter</button>
            </div>

            ${docsPaged ? `
                <div class="data-table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>Title / File</th>
                                <th>Category</th>
                                <th>Type &amp; Size</th>
                                <th>RAG Chunks</th>
                                <th>Uploaded</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${docsPaged.items.map(doc => `
                                <tr>
                                    <td><strong>${escapeHTML(doc.title)}</strong><br><small style="color:var(--muted);">${escapeHTML(doc.original_filename)}</small></td>
                                    <td><span class="badge badge-purple">${escapeHTML(doc.category)}</span></td>
                                    <td>${escapeHTML(doc.file_type.toUpperCase())} · ${formatBytes(doc.file_size)}</td>
                                    <td>${doc.chunk_count} chunks</td>
                                    <td>${escapeHTML(doc.created_at || "—")}</td>
                                    <td class="table-actions">
                                        <button class="btn btn-ghost-danger btn-sm delete-doc" data-id="${doc.id}" data-name="${escapeHTML(doc.title)}">Delete</button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
                ${renderPaginationBar("documents", docsPaged)}
            ` : `<div class="empty-state"><div class="empty-state-icon">📄</div><h3>No documents indexed yet</h3><p>Upload college handbooks, fee circulars, or admission brochures above.</p></div>`}
        </div>
    `;

    document.getElementById("docUploadForm").addEventListener("submit", async e => {
        e.preventDefault();
        const fileInput = document.getElementById("docFile");
        const file = fileInput.files[0];
        if (!file) {
            showToast("Please select a file.", "error");
            return;
        }
        const formData = new FormData();
        formData.append("file", file);
        formData.append("category", document.getElementById("docCategory").value);
        formData.append("title", document.getElementById("docTitle").value.trim());

        const btn = document.getElementById("uploadDocBtn");
        btn.disabled = true;
        btn.textContent = "Extracting & Indexing...";
        try {
            const uploadRes = await apiFetch("/api/admin/documents", {
                method: "POST",
                body: formData
            });
            showToast(uploadRes.message);
            state.pages.documents = 1;
            await renderDocuments();
        } catch (err) {
            showToast(err.message, "error");
            btn.disabled = false;
            btn.textContent = "Upload & Index Document";
        }
    });

    const applyFilter = (resetPage = false) => {
        if (resetPage) state.pages.documents = 1;
        return renderDocuments(
            document.getElementById("docSearch").value.trim(),
            document.getElementById("docCatFilter").value
        );
    };
    document.getElementById("docFilterBtn").addEventListener("click", () => applyFilter(true));
    document.getElementById("docCatFilter").addEventListener("change", () => applyFilter(true));
    document.getElementById("docSearch").addEventListener("keydown", e => {
        if (e.key === "Enter") applyFilter(true);
    });
    bindPagination("documents", () => applyFilter(false));

    workspace.querySelectorAll(".delete-doc").forEach(btn => {
        btn.addEventListener("click", () => {
            confirmAction(
                "Delete Document",
                `Delete "${btn.dataset.name}" and remove all its indexed vectors from ChromaDB?`,
                async () => {
                    const resDel = await apiFetch(`/api/admin/documents/${btn.dataset.id}`, { method: "DELETE" });
                    showToast(resDel.message);
                    await applyFilter();
                }
            );
        });
    });
}

/* =========================================
   INIT & NAVIGATION
========================================= */
document.addEventListener("DOMContentLoaded", async () => {
    const ok = await checkAdminAuth();
    if (!ok) return;

    document.querySelectorAll(".nav-item[data-section]").forEach(btn => {
        btn.addEventListener("click", () => setActiveSection(btn.dataset.section));
    });

    document.getElementById("menuToggle").addEventListener("click", () => {
        sidebar.classList.toggle("open");
        sidebarOverlay.classList.toggle("open");
    });

    sidebarOverlay.addEventListener("click", () => {
        sidebar.classList.remove("open");
        sidebarOverlay.classList.remove("open");
    });

    modalClose.addEventListener("click", closeModal);
    modalBackdrop.addEventListener("click", e => {
        if (e.target === modalBackdrop) closeModal();
    });

    document.getElementById("logoutBtn").addEventListener("click", async () => {
        try {
            await apiFetch("/api/logout", { method: "POST" });
            window.location.href = "/login";
        } catch (err) {
            showToast(err.message, "error");
        }
    });

    await setActiveSection("overview");
});
