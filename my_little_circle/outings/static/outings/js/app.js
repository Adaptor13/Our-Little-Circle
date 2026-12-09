/* Our Little Circle — small progressive enhancements. Everything works without JS. */
(function () {
    "use strict";

    // 1. Busy state for submit buttons: prevents double posts and shows progress.
    //    Opt out with data-no-busy on the form. The label comes from data-busy-text.
    document.addEventListener("submit", (event) => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || form.hasAttribute("data-no-busy")) return;
        if (event.defaultPrevented) return;
        const button = event.submitter || form.querySelector("[type=submit]");
        if (!button || button.getAttribute("aria-busy") === "true") return;
        // Deferred: the browser has already built the form data (including the
        // submitter's name/value) by the time this runs, so disabling is safe.
        window.setTimeout(() => {
            button.setAttribute("aria-busy", "true");
            button.disabled = true;
            const label = button.dataset.busyText;
            if (label && button.tagName === "BUTTON") {
                button.innerHTML = '<span class="spinner-border" role="status" aria-hidden="true"></span>';
                button.append(" " + label);
            }
        }, 0);
    });

    // 2. Restore buttons when the page comes back from the bfcache.
    window.addEventListener("pageshow", (event) => {
        if (!event.persisted) return;
        document.querySelectorAll('[aria-busy="true"]').forEach((button) => {
            button.removeAttribute("aria-busy");
            button.disabled = false;
        });
    });

    // 3. Auto-dismiss success/info toasts; errors and warnings stay until closed.
    document.querySelectorAll("[data-autodismiss]").forEach((alert) => {
        window.setTimeout(() => {
            if (window.bootstrap && alert.isConnected) {
                window.bootstrap.Alert.getOrCreateInstance(alert).close();
            }
        }, 5000);
    });

    // 4. Auto-submit for filter controls (segmented visibility, selects).
    document.querySelectorAll("[data-autosubmit]").forEach((control) => {
        control.addEventListener("change", () => {
            const form = control.form || control.closest("form");
            if (form) form.requestSubmit();
        });
    });

    // 5. Gallery thumbnail strips live outside the carousel, so keep their
    //    active state in step with the slide that is showing.
    document.addEventListener("slid.bs.carousel", (event) => {
        const id = event.target.id;
        if (!id) return;
        document.querySelectorAll(`.gallery-thumb[data-bs-target="#${id}"]`).forEach((thumb, index) => {
            const active = index === event.to;
            thumb.classList.toggle("active", active);
            if (active) {
                thumb.setAttribute("aria-current", "true");
                thumb.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
            } else {
                thumb.removeAttribute("aria-current");
            }
        });
    });

    // 6. Confirm dialogs for destructive single-click actions: data-confirm="…".
    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-confirm]");
        if (trigger && !window.confirm(trigger.dataset.confirm)) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }, true);

    // 7. Copy-to-clipboard: <button data-copy-target="inputId" data-copied-text="Copied!" hidden>.
    //    The button stays hidden without JS; the read-only field is the fallback.
    document.querySelectorAll("[data-copy-target]").forEach((button) => {
        const field = document.getElementById(button.dataset.copyTarget);
        if (!field) return;
        const label = button.querySelector("[data-copy-label]") || button;
        const status = (button.closest("section") || document).querySelector("[data-copy-status]");
        const original = label.textContent;
        let timer;
        button.hidden = false;
        field.addEventListener("focus", () => field.select());

        const legacyCopy = () => {
            field.select();
            try { return document.execCommand("copy"); } catch (error) { return false; }
        };

        button.addEventListener("click", async () => {
            let ok = false;
            if (navigator.clipboard && window.isSecureContext) {
                try { await navigator.clipboard.writeText(field.value); ok = true; } catch (error) { ok = false; }
            }
            if (!ok) ok = legacyCopy();
            window.clearTimeout(timer);
            if (ok) {
                label.textContent = button.dataset.copiedText || "Copied!";
                button.classList.add("is-copied");
                if (status) status.textContent = "Link copied to your clipboard.";
            } else {
                field.select();
                if (status) status.textContent = "Couldn't copy automatically. The link is selected: press Ctrl+C (or ⌘C).";
            }
            timer = window.setTimeout(() => {
                label.textContent = original;
                button.classList.remove("is-copied");
                if (status) status.textContent = "";
            }, 2500);
        });
    });
})();
