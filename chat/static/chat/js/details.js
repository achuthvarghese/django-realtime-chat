// Details panel: room info, members and group actions.
// The panel's HTML comes from /chat/rooms/<id>/details/. Its forms work
// without JavaScript; here they are submitted in place, after a confirmation
// where the form asks for one. Text from the server is inserted as text.

(() => {
    "use strict";

    const panel = document.getElementById("details");
    if (!panel) return;
    const shell = document.querySelector(".chat");
    const opener = document.querySelector("[data-details-open]");
    const confirmDialog = document.getElementById("confirm-dialog");
    const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";

    // Open, close, load

    async function load() {
        try {
            const response = await fetch(panel.dataset.detailsUrl, { credentials: "same-origin" });
            if (!response.ok) throw new Error(String(response.status));
            // A colour option with focus keeps it across the reload (arrow
            // keys move through the colours, each one saved and reloaded).
            const focusedColor = document.activeElement?.matches?.(".color-pick__input") ? document.activeElement.value : null;
            panel.innerHTML = await response.text(); // trusted, escaped server template
            if (pendingColor !== null) {
                const pending = [...panel.querySelectorAll(".color-pick__input")].find((input) => input.value === pendingColor);
                if (pending) pending.checked = true;
                showColorName();
            }
            if (focusedColor !== null) {
                const option = [...panel.querySelectorAll(".color-pick__input")].find((input) => input.value === focusedColor);
                option?.focus({ preventScroll: true });
            }
            wireAddPeople();
            document.dispatchEvent(new CustomEvent("relay:details-loaded"));
        } catch (error) {
            console.warn("Relay: couldn't load the Details panel.", error);
            const note = document.createElement("p");
            note.className = "details__loading muted";
            note.textContent = "Couldn't load details. Close and try again.";
            panel.replaceChildren(note);
        }
    }

    function open() {
        panel.hidden = false;
        shell.classList.add("chat--details-open");
        opener.setAttribute("aria-expanded", "true");
        load().then(() => panel.querySelector("[data-details-close]")?.focus());
    }

    function close() {
        panel.hidden = true;
        shell.classList.remove("chat--details-open");
        opener.setAttribute("aria-expanded", "false");
        opener.focus();
    }

    opener.addEventListener("click", () => (panel.hidden ? open() : close()));
    panel.addEventListener("click", (event) => {
        if (event.target.closest("[data-details-close]")) close();
    });
    // Escape closes the innermost thing only: the mention list, then an
    // open menu, dialog, reaction picker or chip tooltip, then a reply
    // being written (when you're in the composer; chat.js cancels it), the
    // panel on the next press. Capture phase, so this sees the menu before theme.js
    // closes it.
    const replying = () => {
        const bar = document.getElementById("reply-bar");
        const focused = document.activeElement;
        if (!focused) return false;
        if (bar && !bar.hidden && (bar.contains(focused) || focused.closest("#composer"))) return true;
        // Whisper mode: Escape in an empty composer ends it (chat.js) before the panel.
        const chip = document.querySelector("[data-whisper-chip]");
        return !!chip && !chip.hidden && focused.id === "message" && focused.value === "";
    };
    document.addEventListener(
        "keydown",
        (event) => {
            if (event.key !== "Escape" || panel.hidden) return;
            if (document.querySelector(".mention-list:not([hidden]), dialog[open], details[data-popover][open], .reaction-picker, button.reaction:focus .reaction__tip:not([hidden])")) return;
            if (replying()) return;
            // Escape in an inline message edit cancels the edit (chat.js).
            if (document.activeElement?.closest(".msg__edit")) return;
            close();
        },
        true
    );
    document.addEventListener("relay:room-updated", () => {
        if (!panel.hidden) load();
    });

    // Confirmation for destructive actions

    function confirmAction(form) {
        return confirmWith(form.dataset.confirmTitle, form.dataset.confirmBody, form.dataset.confirmButton);
    }

    function confirmWith(title, body, button) {
        if (!title || typeof confirmDialog.showModal !== "function") {
            return Promise.resolve(true);
        }
        document.getElementById("confirm-title").textContent = title;
        document.getElementById("confirm-text").textContent = body || "";
        document.getElementById("confirm-ok").textContent = button || "Confirm";
        confirmDialog.returnValue = "";
        confirmDialog.showModal();
        return new Promise((resolve) => {
            confirmDialog.addEventListener("close", () => resolve(confirmDialog.returnValue === "ok"), { once: true });
        });
    }

    // Submit group actions in place

    panel.addEventListener("submit", async (event) => {
        const form = event.target.closest("form[data-group-action]");
        if (!form) return;
        event.preventDefault();
        if (!(await confirmAction(form))) return;
        const button = form.querySelector('button[type="submit"]');
        if (button) button.disabled = true;
        try {
            const response = await fetch(form.action, {
                method: "POST",
                credentials: "same-origin",
                headers: { Accept: "application/json", "X-CSRFToken": csrf() },
                body: new FormData(form),
            });
            let result;
            try {
                result = await response.json();
            } catch (error) {
                throw new Error(`HTTP ${response.status}, not JSON`);
            }
            if (!result.ok) {
                notify(result.error || "That didn't work. Try again.");
                if (button) button.disabled = false;
                return;
            }
            if (result.redirect) {
                window.location.assign(result.redirect);
                return;
            }
            await load();
        } catch (error) {
            console.warn("Relay: a group action failed.", error);
            if (button) button.disabled = false;
            notify("That didn't work. Check your connection and try again.");
        }
    });

    // Group colour: picking one saves it straight away. Arrow keys move
    // through the options, so wait a moment and save only where they stop.
    // The pick is kept here, not in the form: the panel can be reloaded
    // meanwhile (a socket echo, another admin's change) and load() puts the
    // pending pick back.
    let colorTimer = null;
    let pendingColor = null;
    panel.addEventListener("change", (event) => {
        if (!event.target.matches(".color-pick__input")) return;
        pendingColor = event.target.value;
        showColorName();
        clearTimeout(colorTimer);
        colorTimer = setTimeout(saveColor, 350);
    });
    async function saveColor() {
        const color = pendingColor;
        try {
            const result = await postGroup("color", [["color", color]]);
            if (!result.ok) notify(result.error || "Couldn't change the colour. Try again.");
        } catch (error) {
            console.warn("Relay: saving the group colour failed.", error);
            notify("That didn't work. Check your connection and try again.");
        }
        // A newer pick waits for its own save; otherwise show what was saved.
        if (pendingColor === color) {
            pendingColor = null;
            await load();
        }
    }
    // The legend names the chosen colour ("Colour · Violet"); the options
    // carry their names for screen readers, but touch has no tooltips.
    function showColorName() {
        const checked = panel.querySelector(".color-pick__input:checked");
        const name = panel.querySelector("[data-color-name]");
        if (checked && name) name.textContent = checked.closest(".color-pick__option").title;
    }

    // Slash commands from the composer (chat.js): /leave and /invite @name
    // do what the Details panel's buttons do. chat.js shows what comes back.
    const say = (text) => document.dispatchEvent(new CustomEvent("relay:toast", { detail: { text } }));
    const roomIdOf = () => JSON.parse(document.getElementById("room-id").textContent);
    const composerInput = () => document.getElementById("message");

    async function postGroup(action, data) {
        // URL-encoded (not FormData): an empty multipart body is a 400 in Django.
        const body = new URLSearchParams();
        for (const [key, value] of data) body.append(key, value);
        const response = await fetch(`/chat/rooms/${encodeURIComponent(roomIdOf())}/group/${encodeURIComponent(action)}/`, {
            method: "POST",
            credentials: "same-origin",
            headers: { Accept: "application/json", "X-CSRFToken": csrf() },
            body,
        });
        try {
            return await response.json();
        } catch (error) {
            throw new Error(`HTTP ${response.status}, not JSON`);
        }
    }

    async function commandLeave() {
        const name = document.querySelector(".chat-head__title")?.textContent.trim() || "this group";
        // Same words as the Details panel's Leave button, when it is loaded.
        const form = panel.querySelector('form[action$="/group/leave/"]');
        const ok = await confirmWith(
            form?.dataset.confirmTitle || `Leave ${name}?`,
            form ? form.dataset.confirmBody : "You\u2019ll stop receiving messages from this group.",
            form?.dataset.confirmButton || "Leave"
        );
        if (!ok) return composerInput()?.focus();
        try {
            const result = await postGroup("leave", []);
            if (!result.ok) return say(result.error || "Couldn\u2019t leave the group. Try again.");
            if (result.redirect) window.location.assign(result.redirect);
        } catch (error) {
            console.warn("Relay: /leave failed.", error);
            say("Couldn\u2019t leave the group. Check your connection and try again.");
        }
    }

    async function commandInvite(username) {
        if (!username) return say("Say who to invite, like /invite @name.");
        try {
            const result = await postGroup("add", [["members", username]]);
            if (!result.ok) return say(result.error || "Couldn\u2019t add them. Try again.");
            say(`Added @${username} to the group.`);
            if (!panel.hidden) load();
        } catch (error) {
            console.warn("Relay: /invite failed.", error);
            say("Couldn\u2019t add them. Check your connection and try again.");
        }
    }

    document.addEventListener("relay:group-command", (event) => {
        const { command, username } = event.detail || {};
        if (command === "leave") commandLeave();
        else if (command === "invite") commandInvite(username);
    });

    // Mute toggle: in place with JSON. The room row follows through the
    // rooms_muted frame the server sends to all your tabs.
    function showMuted(form, muted) {
        const field = form.querySelector('input[name="muted"]');
        if (field) field.value = muted ? "0" : "1"; // the next press does the opposite
        const button = form.querySelector('button[type="submit"]');
        if (button) button.textContent = muted ? "Unmute notifications" : "Mute notifications";
        const hint = form.querySelector("[data-mute-hint]");
        if (hint) hint.hidden = !muted;
    }

    panel.addEventListener("submit", async (event) => {
        const form = event.target.closest("form[data-mute-form]");
        if (!form) return;
        event.preventDefault();
        const button = form.querySelector('button[type="submit"]');
        if (button?.disabled) return;
        if (button) button.disabled = true;
        try {
            const response = await fetch(form.action, {
                method: "POST",
                credentials: "same-origin",
                headers: { Accept: "application/json", "X-CSRFToken": csrf() },
                body: new FormData(form),
            });
            let result;
            try {
                result = await response.json();
            } catch (error) {
                throw new Error(`HTTP ${response.status}, not JSON`);
            }
            if (!result.ok) {
                notify(result.error || "Couldn't change notifications for this chat. Try again.");
                return;
            }
            panel.querySelector(".details__error")?.remove();
            showMuted(form, !!result.muted);
        } catch (error) {
            console.warn("Relay: muting the chat failed (%s).", String(error));
            notify("Couldn't change notifications for this chat. Check your connection and try again.");
        } finally {
            if (button) {
                button.disabled = false;
                button.focus();
            }
        }
    });

    // inbox.js: chats were muted or unmuted (here, in another tab or in
    // Settings). Keep this chat's toggle in step.
    document.addEventListener("relay:rooms-muted", (event) => {
        const form = panel.querySelector("form[data-mute-form]");
        const roomId = panel.querySelector(".details__inner")?.dataset.roomId;
        const { rooms, muted } = event.detail || {};
        if (form && roomId && Array.isArray(rooms) && rooms.includes(roomId)) showMuted(form, !!muted);
    });

    function notify(text) {
        let note = panel.querySelector(".details__error");
        if (!note) {
            note = document.createElement("p");
            note.className = "notice notice--error details__error";
            note.setAttribute("role", "alert");
            panel.querySelector(".details__head")?.after(note);
        }
        note.textContent = text;
    }

    // Add people: search, pick as chips, submit

    function wireAddPeople() {
        const form = panel.querySelector("#add-people");
        const toggle = panel.querySelector("[data-add-toggle]");
        if (!form || !toggle) return;
        const search = form.querySelector("[data-add-search]");
        const results = form.querySelector("[data-add-results]");
        const chips = form.querySelector("[data-add-chips]");
        const submit = form.querySelector("[data-add-submit]");
        const members = new Set([...panel.querySelectorAll(".member[data-username]")].map((m) => m.dataset.username));
        const picked = new Map();

        toggle.addEventListener("click", () => {
            form.hidden = !form.hidden;
            toggle.setAttribute("aria-expanded", String(!form.hidden));
            if (!form.hidden) search.focus();
        });

        function renderChips() {
            chips.replaceChildren(
                ...[...picked.values()].map((person) => {
                    const li = document.createElement("li");
                    li.className = "chip";
                    const hidden = document.createElement("input");
                    hidden.type = "hidden";
                    hidden.name = "members";
                    hidden.value = person.username;
                    const label = document.createElement("span");
                    label.textContent = person.name;
                    const remove = document.createElement("button");
                    remove.type = "button";
                    remove.className = "chip__remove";
                    remove.setAttribute("aria-label", `Remove ${person.name}`);
                    remove.textContent = "×";
                    remove.addEventListener("click", () => {
                        picked.delete(person.username);
                        renderChips();
                    });
                    li.append(hidden, label, remove);
                    return li;
                })
            );
            submit.disabled = picked.size === 0;
        }

        let timer = null;
        search.addEventListener("input", () => {
            clearTimeout(timer);
            const query = search.value.trim();
            if (!query) return results.replaceChildren();
            timer = setTimeout(async () => {
                try {
                    const response = await fetch(`/chat/people/?q=${encodeURIComponent(query)}`, {
                        credentials: "same-origin",
                        headers: { Accept: "application/json" },
                    });
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    const people = (await response.json()).results.filter((p) => !members.has(p.username));
                    if (!people.length) {
                        const li = document.createElement("li");
                        li.className = "people__note";
                        li.textContent = "No one else matches that.";
                        return results.replaceChildren(li);
                    }
                    results.replaceChildren(
                        ...people.map((person) => {
                            const li = document.createElement("li");
                            const button = document.createElement("button");
                            button.type = "button";
                            button.className = "person";
                            const avatar = document.createElement("span");
                            avatar.className = "avatar";
                            avatar.textContent = person.initials;
                            const text = document.createElement("span");
                            text.className = "person__text";
                            const name = document.createElement("span");
                            name.className = "person__name";
                            name.textContent = person.name;
                            const handle = document.createElement("span");
                            handle.className = "person__handle";
                            handle.textContent = "@" + person.username;
                            text.append(name, handle);
                            const action = document.createElement("span");
                            action.className = "person__action";
                            action.textContent = picked.has(person.username) ? "Added" : "Add";
                            button.append(avatar, text, action);
                            button.addEventListener("click", () => {
                                if (picked.has(person.username)) picked.delete(person.username);
                                else picked.set(person.username, person);
                                action.textContent = picked.has(person.username) ? "Added" : "Add";
                                renderChips();
                            });
                            li.append(button);
                            return li;
                        })
                    );
                } catch (error) {
                    console.warn("Relay: people search failed (add people).", error);
                    notify("Search isn't available right now.");
                }
            }, 200);
        });
    }
})();
