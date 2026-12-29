// Lightweight UI helpers for Metro Agro Hardware ERP (2026 shell)
document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("ma-sidebar-toggle");
    const sidebar = document.getElementById("ma-sidebar");
    if (toggle && sidebar) {
        toggle.addEventListener("click", () => sidebar.classList.toggle("open"));
    }

    document.querySelectorAll(".ma-toast").forEach(el => {
        setTimeout(() => {
            el.style.opacity = "0";
            setTimeout(() => el.remove(), 400);
        }, 4000);
    });
});

// Close mobile sidebar when clicking outside
document.addEventListener("click", (e) => {
    const sidebar = document.getElementById("ma-sidebar");
    const toggle = document.getElementById("ma-sidebar-toggle");
    if (!sidebar || !toggle) return;
    if (window.innerWidth <= 992 && sidebar.classList.contains("open")) {
        if (!sidebar.contains(e.target) && e.target !== toggle && !toggle.contains(e.target)) {
            sidebar.classList.remove("open");
        }
    }
});
