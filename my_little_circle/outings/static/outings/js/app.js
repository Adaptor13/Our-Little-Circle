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

    // 10. Outing chat: <section data-chat data-poll-url data-last-id data-poll-seconds>.
    //     Polls "?after=<last id>&oldest=<first shown id>" while the tab is
    //     visible (paused when hidden, immediate catch-up when it comes back);
    //     the reply's live_ids drop messages deleted in another tab. "Load older
    //     messages" fetches "?before=<first shown id>" and keeps the scroll
    //     position. Sends/deletes happen in place via fetch with Accept:
    //     application/json (a 429 shows the rate-limit message). Message markup
    //     comes from the server (escaped there), so nothing here builds HTML
    //     from user text. Without JS the forms POST and redirect back to #chat.
    document.querySelectorAll("[data-chat]").forEach((chat) => {
        const log = chat.querySelector("[data-chat-log]");
        const empty = chat.querySelector("[data-chat-empty]");
        const form = chat.querySelector("[data-chat-form]");
        const status = chat.querySelector("[data-chat-status]");
        const pollUrl = chat.dataset.pollUrl;
        if (!log || !pollUrl) return;
        const interval = Math.max(10, Number(chat.dataset.pollSeconds) || 25) * 1000;
        let lastId = Number(chat.dataset.lastId) || 0;
        let timer = null;
        let busy = false;
        let stopped = false;

        const say = (text, isError) => {
            if (!status) return;
            status.textContent = text || "";
            status.classList.toggle("is-error", Boolean(isError));
        };
        const nearBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight < 48;
        const scrollToEnd = () => { log.scrollTop = log.scrollHeight; };
        const syncEmpty = () => { if (empty) empty.hidden = log.children.length > 0; };
        const shown = (id) => log.querySelector(`[data-message-id="${Number(id)}"]`);
        const toFragment = (messages) => {
            const template = document.createElement("template");
            messages.forEach((message) => {
                if (message && message.html && !shown(message.id)) template.innerHTML += message.html.trim();
            });
            return template.content;
        };
        const append = (message) => { log.append(toFragment([message])); };
        const firstShownId = () => {
            const first = log.querySelector("[data-message-id]");
            return first ? Number(first.dataset.messageId) : 0;
        };
        // Drop messages deleted elsewhere: only inside [live_from, last_id], the
        // range the server vouched for (newer ones may be our own fresh sends).
        const prune = (data) => {
            if (!Array.isArray(data.live_ids)) return;
            const live = new Set(data.live_ids.map(Number));
            const from = Number(data.live_from) || 0;
            const to = Number(data.last_id) || 0;
            log.querySelectorAll("[data-message-id]").forEach((item) => {
                const id = Number(item.dataset.messageId);
                if (id >= from && id <= to && !live.has(id)) item.remove();
            });
        };
        const post = (target) => fetch(target.action, {
            method: "POST",
            body: new FormData(target), // includes csrfmiddlewaretoken
            headers: { Accept: "application/json" },
            credentials: "same-origin",
        });
        const schedule = (delay) => {
            window.clearTimeout(timer);
            if (!stopped && !document.hidden) timer = window.setTimeout(poll, delay);
        };

        async function poll() {
            if (busy || stopped || document.hidden) return;
            busy = true;
            window.clearTimeout(timer);
            let again = false;
            try {
                const oldest = firstShownId();
                const query = `?after=${lastId}` + (oldest ? `&oldest=${oldest}` : "");
                const response = await fetch(pollUrl + query, {
                    headers: { Accept: "application/json" },
                    credentials: "same-origin",
                    cache: "no-store",
                });
                if (response.status === 404 || response.status === 403) {
                    stopped = true; // removed from the outing, or logged out
                    say("This chat isn't available any more. Reload the page.", true);
                } else if (response.ok) {
                    const data = await response.json();
                    const stick = nearBottom();
                    log.append(toFragment(data.messages));
                    prune(data);
                    lastId = Math.max(lastId, Number(data.last_id) || 0);
                    syncEmpty();
                    if (data.messages.length && stick) scrollToEnd();
                    again = Boolean(data.has_more);
                }
            } catch (error) {
                // Offline or a network blip: try again on the next tick.
            } finally {
                busy = false;
            }
            schedule(again ? 0 : interval);
        }

        if (form) {
            const field = form.querySelector("textarea");
            const button = form.querySelector("[type=submit]");
            form.addEventListener("submit", async (event) => {
                event.preventDefault();
                if (!field.value.trim()) {
                    say("Write something first.", true);
                    field.focus();
                    return;
                }
                button.disabled = true;
                try {
                    const response = await post(form);
                    const data = await response.json().catch(() => ({}));
                    if (response.ok) {
                        append(data.message);
                        syncEmpty();
                        scrollToEnd();
                        field.value = "";
                        say("");
                        poll(); // pick up anything others sent meanwhile
                    } else {
                        say(data.error || "That message couldn't be sent. Try again.", true);
                    }
                } catch (error) {
                    say("You seem to be offline, so the message wasn't sent.", true);
                } finally {
                    button.disabled = false;
                    field.focus();
                }
            });
            // Ctrl/Cmd+Enter sends; plain Enter keeps adding lines.
            field.addEventListener("keydown", (event) => {
                if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
                    event.preventDefault();
                    form.requestSubmit();
                }
            });
        }

        // Delete buttons (hook 6 asks for confirmation on click first).
        log.addEventListener("submit", async (event) => {
            const target = event.target.closest("[data-chat-delete]");
            if (!target) return;
            event.preventDefault();
            const item = target.closest("[data-message-id]");
            try {
                const response = await post(target);
                if (response.ok || response.status === 404) { // 404: already gone
                    if (item) item.remove();
                    syncEmpty();
                    say("Message deleted.");
                } else {
                    say("That message couldn't be deleted.", true);
                }
            } catch (error) {
                say("You seem to be offline, so the message wasn't deleted.", true);
            }
        });

        // "Load older messages": the server-rendered note stays for no-JS.
        const olderWrap = chat.querySelector("[data-chat-older-wrap]");
        const olderButton = chat.querySelector("[data-chat-older]");
        if (olderWrap && olderButton) {
            olderWrap.classList.add("has-js");
            olderButton.hidden = false;
            olderButton.addEventListener("click", async () => {
                const before = firstShownId();
                if (!before) return;
                olderButton.disabled = true;
                try {
                    const response = await fetch(`${pollUrl}?before=${before}`, {
                        headers: { Accept: "application/json" },
                        credentials: "same-origin",
                        cache: "no-store",
                    });
                    if (!response.ok) throw new Error(String(response.status));
                    const data = await response.json();
                    // Keep what the reader was looking at in place.
                    const previousHeight = log.scrollHeight;
                    const previousTop = log.scrollTop;
                    log.prepend(toFragment(data.messages));
                    log.scrollTop = previousTop + (log.scrollHeight - previousHeight);
                    if (!data.has_older) {
                        // Same-height line instead of removing the row, so nothing jumps.
                        const note = olderWrap.querySelector("[data-chat-older-note]");
                        if (note) note.textContent = "This is the start of the chat.";
                        olderWrap.classList.remove("has-js");
                        olderButton.remove();
                    }
                    say("");
                } catch (error) {
                    say("Older messages couldn't be loaded. Try again.", true);
                } finally {
                    olderButton.disabled = false;
                }
            });
        }

        document.addEventListener("visibilitychange", () => {
            if (document.hidden) window.clearTimeout(timer);
            else poll();
        });
        scrollToEnd();
        schedule(interval);
    });
})();
