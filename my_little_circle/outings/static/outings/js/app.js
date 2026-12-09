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

    // Shared by hooks 7 and 8: copy text, preferring the async Clipboard API,
    // then execCommand on the read-only field. Resolves to true on success.
    const copyText = async (text, field) => {
        if (navigator.clipboard && window.isSecureContext) {
            try { await navigator.clipboard.writeText(text); return true; } catch (error) { /* fall through */ }
        }
        if (!field) return false;
        field.select();
        try { return document.execCommand("copy"); } catch (error) { return false; }
    };

    // A status line ([data-copy-status], role=status) that clears itself.
    const statusTimers = new WeakMap();
    const announce = (status, message, ms) => {
        if (!status) return;
        window.clearTimeout(statusTimers.get(status));
        status.textContent = message;
        statusTimers.set(status, window.setTimeout(() => { status.textContent = ""; }, ms));
    };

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

        button.addEventListener("click", async () => {
            const ok = await copyText(field.value, field);
            window.clearTimeout(timer);
            if (ok) {
                label.textContent = button.dataset.copiedText || "Copied!";
                button.classList.add("is-copied");
                announce(status, "Link copied to your clipboard.", 2500);
            } else {
                field.select();
                announce(status, "Couldn't copy automatically. The link is selected: press Ctrl+C (or ⌘C).", 5000);
            }
            timer = window.setTimeout(() => {
                label.textContent = original;
                button.classList.remove("is-copied");
            }, 2500);
        });
    });

    // 8. Native share sheet: <button data-native-share data-share-title/-text/-url
    //    data-copy-source="inputId" hidden> plus an optional [data-share-fallback] link.
    //    Where navigator.share works the button shows and the fallback hides (the
    //    sheet already lists mail and messaging apps). Cancelling the sheet
    //    (AbortError) is silent; any other failure copies the link instead and
    //    says so. Without support (or JS) the button stays hidden and the
    //    fallback link stays visible.
    document.querySelectorAll("[data-native-share]").forEach((button) => {
        const card = button.closest("section") || document;
        const field = document.getElementById(button.dataset.copySource || "");
        const status = card.querySelector("[data-copy-status]");
        const data = {
            title: button.dataset.shareTitle || document.title,
            text: button.dataset.shareText || "",
            url: button.dataset.shareUrl || (field && field.value) || window.location.href,
        };
        const supported = () => {
            if (typeof navigator.share !== "function") return false;
            if (typeof navigator.canShare !== "function") return true;
            try { return navigator.canShare(data); } catch (error) { return false; }
        };
        if (!supported()) return;

        button.hidden = false;
        card.querySelectorAll("[data-share-fallback]").forEach((link) => { link.hidden = true; });

        const copyInstead = async (reason) => {
            const ok = await copyText(data.url, field);
            if (ok) {
                announce(status, `${reason} The link was copied instead, so you can paste it anywhere.`, 5000);
            } else {
                if (field) field.select();
                announce(status, `${reason} Copy the link above to share it.`, 6000);
            }
        };

        button.addEventListener("click", async () => {
            if (!supported()) {
                await copyInstead("Sharing isn't available in this browser.");
                return;
            }
            try {
                await navigator.share(data);
            } catch (error) {
                if (error && error.name === "AbortError") return; // The user closed the sheet.
                await copyInstead("Couldn't open your device's share sheet.");
            }
        });
    });

    // 9. QR code fallback: if [data-qr-image] can't load, show [data-qr-fallback]
    //    instead of a broken image, and hide the download links.
    document.querySelectorAll("[data-qr-image]").forEach((image) => {
        const container = image.closest(".share-qr") || document;
        const showFallback = () => {
            const frame = image.closest(".share-qr-frame") || image;
            frame.hidden = true;
            container.querySelectorAll("[data-qr-downloads], [data-qr-hint]").forEach((el) => { el.hidden = true; });
            const fallback = container.querySelector("[data-qr-fallback]");
            if (fallback) fallback.hidden = false;
        };
        image.addEventListener("error", showFallback);
        // Already failed before this script ran (lazy images haven't started yet).
        if (image.complete && image.currentSrc && !image.naturalWidth) showFallback();
    });
})();
