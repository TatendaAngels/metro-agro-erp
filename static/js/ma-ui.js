// Metro Agro Hardware ERP — UI helpers (2026)
// Includes: sidebar mobile toggle, toast auto-dismiss, global command palette search.

document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("ma-sidebar-toggle");
    const sidebar = document.getElementById("ma-sidebar");
    if (toggle && sidebar) {
        toggle.addEventListener("click", () => sidebar.classList.toggle("open"));
    }
    document.addEventListener("click", (event) => {
        if (!sidebar || !toggle) return;
        if (window.innerWidth <= 992 && sidebar.classList.contains("open")) {
            if (!sidebar.contains(event.target) && !toggle.contains(event.target)) {
                sidebar.classList.remove("open");
            }
        }
    });

    document.querySelectorAll(".ma-toast").forEach(el => {
        setTimeout(() => {
            el.style.transition = "opacity .4s";
            el.style.opacity = "0";
            setTimeout(() => el.remove(), 400);
        }, 4000);
    });

    const modal = document.getElementById("ma-search-modal");
    const input = document.getElementById("ma-search-input");
    const resultsBox = document.getElementById("ma-search-results");
    const trigger = document.getElementById("ma-search-trigger");

    if (!modal || !input || !resultsBox) {
        console.warn("[MA Search] modal/input/results missing from DOM.");
        return;
    }

    const SEARCH_URL = "/manage/search/";
    let debounceTimer = null;
    let searchController = null;
    let searchSequence = 0;
    let activeIndex = -1;
    let lastItems = [];

    function openModal() {
        clearTimeout(debounceTimer);
        searchSequence += 1;
        if (searchController) searchController.abort();
        searchController = null;
        modal.classList.add("open");
        modal.setAttribute("aria-hidden", "false");
        input.value = "";
        renderEmptyHint();
        setTimeout(() => {
            try {
                input.focus();
                input.select();
            } catch (error) {}
        }, 30);
    }

    function closeModal() {
        clearTimeout(debounceTimer);
        searchSequence += 1;
        if (searchController) searchController.abort();
        searchController = null;
        modal.classList.remove("open");
        modal.setAttribute("aria-hidden", "true");
    }

    function renderEmptyHint() {
        resultsBox.innerHTML =
            '<div class="ma-search-empty">Type to search pages, reports, products, customers, sales, suppliers…</div>';
    }

    function setActive(index) {
        const items = resultsBox.querySelectorAll(".ma-search-item");
        items.forEach(item => item.classList.remove("active"));
        if (index < 0 || index >= items.length) return;
        items[index].classList.add("active");
        items[index].scrollIntoView({ block: "nearest" });
    }

    function bindItemClicks() {
        resultsBox.querySelectorAll(".ma-search-item").forEach(element => {
            element.addEventListener("click", () => {
                const url = element.getAttribute("data-url");
                if (url) window.location.href = url;
            });
            element.addEventListener("mouseenter", () => {
                const all = Array.from(resultsBox.querySelectorAll(".ma-search-item"));
                activeIndex = all.indexOf(element);
                setActive(activeIndex);
            });
        });
    }

    function escapeHtml(value) {
        return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    }

    function renderResults(data) {
        lastItems = [];
        activeIndex = -1;
        let html = "";

        function group(title, items) {
            if (!items || !items.length) return "";
            const rows = items.map(item => {
                const index = lastItems.length;
                lastItems.push(item);
                const subtitle = item.subtitle
                    ? `<span class="ma-search-item-sub">${escapeHtml(item.subtitle)}</span>`
                    : "";
                return `<div class="ma-search-item" data-url="${escapeHtml(item.url)}" data-index="${index}">
                            <span class="ma-search-item-title">${escapeHtml(item.title)}</span>
                            ${subtitle}
                        </div>`;
            }).join("");
            return `<div class="ma-search-section">${escapeHtml(title)}</div>${rows}`;
        }

        html += group("Pages & Reports", data.pages || []);
        html += group("Products", data.products || []);
        html += group("Customers", data.customers || []);
        html += group("Sales", data.sales || []);
        html += group("Suppliers", data.suppliers || []);
        html += group("Goods Received", data.grns || []);

        if (!lastItems.length) {
            html = '<div class="ma-search-empty">No matches found.</div>';
        }
        resultsBox.innerHTML = html;
        bindItemClicks();
    }

    async function runSearch(query) {
        const trimmed = (query || "").trim();
        if (!trimmed) {
            searchSequence += 1;
            if (searchController) searchController.abort();
            lastItems = [];
            activeIndex = -1;
            renderEmptyHint();
            return;
        }
        searchSequence += 1;
        const thisSearch = searchSequence;
        if (searchController) searchController.abort();
        searchController = new AbortController();

        try {
            const response = await fetch(
                SEARCH_URL + "?q=" + encodeURIComponent(trimmed),
                {
                    headers: { "X-Requested-With": "fetch" },
                    credentials: "same-origin",
                    signal: searchController.signal,
                }
            );
            if (!response.ok) throw new Error("HTTP " + response.status);
            const data = await response.json();
            if (thisSearch === searchSequence) renderResults(data);
        } catch (error) {
            if (error.name === "AbortError") return;
            if (thisSearch !== searchSequence) return;
            console.error("[MA Search] error:", error);
            resultsBox.innerHTML =
                '<div class="ma-search-empty">Search failed — check server connection.</div>';
        }
    }

    input.addEventListener("input", () => {
        const value = input.value;
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => runSearch(value), 140);
    });

    input.addEventListener("keydown", event => {
        const items = resultsBox.querySelectorAll(".ma-search-item");
        if (event.key === "ArrowDown") {
            if (!items.length) return;
            event.preventDefault();
            activeIndex = (activeIndex + 1) % items.length;
            setActive(activeIndex);
        } else if (event.key === "ArrowUp") {
            if (!items.length) return;
            event.preventDefault();
            activeIndex = (activeIndex - 1 + items.length) % items.length;
            setActive(activeIndex);
        } else if (event.key === "Enter") {
            event.preventDefault();
            if (!items.length) return;
            const target = activeIndex >= 0 && items[activeIndex]
                ? items[activeIndex]
                : items[0];
            const url = target.getAttribute("data-url");
            if (url) window.location.href = url;
        } else if (event.key === "Escape") {
            closeModal();
        }
    });

    modal.addEventListener("mousedown", event => {
        if (event.target === modal) closeModal();
    });

    if (trigger) {
        trigger.addEventListener("click", event => {
            event.preventDefault();
            openModal();
        });
    }

    document.addEventListener("keydown", event => {
        const active = document.activeElement;
        const typing = active && (
            active.tagName === "INPUT"
            || active.tagName === "TEXTAREA"
            || active.tagName === "SELECT"
            || active.isContentEditable
        );

        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
            event.preventDefault();
            if (modal.classList.contains("open")) closeModal();
            else openModal();
            return;
        }

        if (event.key === "/" && !typing && !modal.classList.contains("open")) {
            event.preventDefault();
            openModal();
            return;
        }

        if (event.key === "Escape" && modal.classList.contains("open")) closeModal();
    });

    if (resultsBox && !resultsBox.innerHTML.trim()) renderEmptyHint();
});
