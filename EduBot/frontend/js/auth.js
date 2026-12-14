const message = document.getElementById("authMessage");
let csrfToken = "";

function showMessage(text, success = false) {
    if (!message) return;
    message.textContent = text;
    message.style.color = success ? "#149b65" : "#dc3545";
}

async function ensureCsrfToken() {
    if (csrfToken) return csrfToken;
    const response = await fetch("/api/csrf-token", {
        credentials: "same-origin"
    });
    const result = await response.json();
    csrfToken = result.csrf_token || "";
    return csrfToken;
}

async function sendRequest(url, data) {
    const token = await ensureCsrfToken();
    const response = await fetch(url, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": token
        },
        credentials: "same-origin",
        body: JSON.stringify(data)
    });

    const result = await response.json();

    if (!response.ok) {
        if (response.status === 403) {
            csrfToken = "";
        }
        throw new Error(result.message || "Something went wrong.");
    }

    if (result.csrf_token) {
        csrfToken = result.csrf_token;
    }

    return result;
}

document.addEventListener("DOMContentLoaded", () => {
    ensureCsrfToken().catch(() => {});
});

// REGISTRATION
const registerForm = document.getElementById("registerForm");

if (registerForm) {
    registerForm.addEventListener("submit", async function(event) {
        event.preventDefault();

        const name = document.getElementById("name").value.trim();
        const email = document.getElementById("email").value.trim();
        const password = document.getElementById("password").value;
        const confirmPassword = document.getElementById("confirmPassword").value;

        if (!name || !email || !password) {
            showMessage("All fields are required.");
            return;
        }

        if (password.length < 8) {
            showMessage("Password must contain at least 8 characters.");
            return;
        }

        if (password !== confirmPassword) {
            showMessage("Passwords do not match.");
            return;
        }

        try {
            const result = await sendRequest("/api/register", {
                name,
                email,
                password
            });

            showMessage(result.message, true);
            registerForm.reset();

            setTimeout(() => {
                window.location.href = "/login";
            }, 1100);
        } catch (error) {
            showMessage(error.message);
        }
    });
}

// LOGIN
const loginForm = document.getElementById("loginForm");

if (loginForm) {
    loginForm.addEventListener("submit", async function(event) {
        event.preventDefault();

        const email = document.getElementById("email").value.trim();
        const password = document.getElementById("password").value;

        try {
            const result = await sendRequest("/api/login", {
                email,
                password
            });

            showMessage("Login successful! Redirecting...", true);

            const target = result.user?.role === "admin" ? "/admin" : "/";
            setTimeout(() => {
                window.location.href = target;
            }, 600);
        } catch (error) {
            showMessage(error.message);
        }
    });
}
