// Settings → Notifications. Without JavaScript the event checkboxes and
// "Unmute selected" are plain forms. Here each checkbox saves when it
// changes, "Unmute selected" works in place, and the device block turns
// browser notifications on or off for this browser (localStorage).

(() => {
    "use strict";

    const DEVICE_KEY = "relay.notify.device";
    const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";

    async function postForm(url, body) {
        const response = await fetch(url, {
            method: "POST",
            credentials: "same-origin",
            headers: { Accept: "application/json", "X-CSRFToken": csrf() },
            body,
        });
        let result;
        try {
            result = await response.json();
        } catch (error) {
            throw new Error(`HTTP ${response.status}, not JSON`);
        }
        return result;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    // Event checkboxes: each change saves only that field (field=<name>
    // plus its value when ticked); a failed save puts the box back.

    const form = document.querySelector("[data-notify-form]");
    const status = document.querySelector("[data-notify-status]");
    const say = (text, error = false) => {
        if (!status) return;
        status.textContent = text;
        status.classList.toggle("is-error", error);
    };

    if (form) {
        let saving = Promise.resolve();
        form.addEventListener("submit", (event) => event.preventDefault());
        form.addEventListener("change", (event) => {
            const box = event.target;
            if (!(box instanceof HTMLInputElement) || box.type !== "checkbox") return;
            const wanted = box.checked;
            // One save at a time, in order.
            saving = saving.then(() => save(box, wanted));
        });

        async function save(box, wanted) {
            say("Saving…");
            const body = new FormData();
            body.append("csrfmiddlewaretoken", csrf());
            body.append("field", box.name);
            if (wanted) body.append(box.name, box.value || "on");
            try {
                const result = await postForm(form.action, body);
                if (!result.ok) throw new Error(result.error || "not ok");
                say("Saved.");
            } catch (error) {
                console.warn("Relay: couldn't save notification settings (%s).", String(error));
                box.checked = !wanted;
                say("Couldn't save that change. Check your connection and try again.", true);
            }
        }
    }

    // This device: supported, secure, permission and the local switch.

    const device = document.querySelector("[data-notify-device]");
    const tabs = window.relayTabs;

    function readDevice() {
        try {
            return window.localStorage.getItem(DEVICE_KEY) === "on";
        } catch (error) {
            return false;
        }
    }
    function writeDevice(on) {
        try {
            if (on) window.localStorage.setItem(DEVICE_KEY, "on");
            else window.localStorage.removeItem(DEVICE_KEY);
            return true;
        } catch (error) {
            console.warn("Relay: couldn't store the notification switch (%s).", String(error));
            return false;
        }
    }

    function deviceState() {
        const supported = tabs ? tabs.notificationsSupported() : "Notification" in window;
        if (!supported) return "unsupported";
        if (!window.isSecureContext) return "insecure";
        if (Notification.permission === "denied") return "denied";
        return Notification.permission === "granted" && readDevice() ? "on" : "off";
    }

    const TEXT = {
        unsupported: "Not supported in this browser",
        insecure: "Needs HTTPS",
        denied: "Blocked in your browser settings",
        on: "On for this browser",
        off: "Off for this browser",
    };
    const DENIED_HINT = "Allow notifications for this site in your browser to turn them on.";

    // The state line is a live region that stays in place (so changes are
    // announced); only its siblings, the button and a note, are replaced.
    let label = null;
    function renderDevice({ focus = null, note = "" } = {}) {
        if (!device) return;
        const state = deviceState();
        device.dataset.deviceState = state;
        if (!label) {
            label = el("p", "settings__device-text");
            label.dataset.notifyDeviceText = "";
            label.setAttribute("role", "status");
            label.tabIndex = -1;
            device.replaceChildren(label);
        }
        for (const node of [...device.children]) if (node !== label) node.remove();
        label.textContent = TEXT[state];
        if (state === "on" || state === "off") {
            const button = el("button", `btn btn--sm ${state === "on" ? "btn--ghost" : "btn--primary"}`, state === "on" ? "Turn off" : "Turn on");
            button.type = "button";
            button.dataset.deviceToggle = state === "on" ? "off" : "on";
            device.append(button);
        }
        if (state === "denied") note = note || DENIED_HINT;
        if (note) device.append(el("p", "field__hint settings__device-note", note));
        if (focus === "button") (device.querySelector("button") || label).focus();
        else if (focus === "label") label.focus();
    }

    if (device) {
        device.addEventListener("click", async (event) => {
            const button = event.target.closest("[data-device-toggle]");
            if (!button) return;
            if (button.dataset.deviceToggle === "off") {
                writeDevice(false);
                renderDevice({ focus: "button" });
                return;
            }
            button.disabled = true;
            let permission = Notification.permission;
            try {
                // Only this click asks the browser for permission.
                if (permission !== "granted") permission = await Notification.requestPermission();
            } catch (error) {
                console.warn("Relay: the notification permission request failed (%s).", String(error));
            }
            let note = "";
            if (permission === "granted") {
                if (!writeDevice(true)) note = "This browser won't store the setting, so notifications stay off.";
            } else if (permission === "default") {
                note = "Notifications stay off until you allow them.";
            }
            renderDevice({ focus: permission === "denied" ? "label" : "button", note });
        });
        // Permission can change in another tab or the browser's site settings.
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") renderDevice();
        });
        renderDevice();
    }

    // Unmute selected: in place, then drop those rows. The button waits
    // until something is ticked (it stays enabled without JavaScript).

    const unmute = document.querySelector("[data-unmute-form]");
    if (unmute) {
        const unmuteStatus = unmute.querySelector("[data-unmute-status]");
        const button = unmute.querySelector("[data-unmute-submit]");
        const boxes = () => [...unmute.querySelectorAll('input[name="rooms"]')];
        const tell = (text, error = false) => {
            if (!unmuteStatus) return;
            unmuteStatus.textContent = text;
            unmuteStatus.classList.toggle("is-error", error);
        };
        let busy = false;
        const sync = () => {
            if (button) button.disabled = busy || !boxes().some((box) => box.checked);
        };
        unmute.addEventListener("change", sync);
        sync();

        unmute.addEventListener("submit", async (event) => {
            event.preventDefault();
            const picked = boxes().filter((box) => box.checked);
            if (!picked.length || busy) return;
            busy = true;
            sync();
            try {
                const result = await postForm(unmute.action, new FormData(unmute));
                if (!result.ok || !Array.isArray(result.unmuted)) throw new Error(result.error || "not ok");
                const done = new Set(result.unmuted.map(String));
                // Focus goes to the next row still listed after the last one removed.
                const all = boxes();
                const lastIndex = Math.max(-1, ...all.map((box, i) => (done.has(box.value) ? i : -1)));
                const next = all.slice(lastIndex + 1).find((box) => !done.has(box.value)) || [...all].reverse().find((box) => !done.has(box.value));
                for (const box of all) {
                    if (done.has(box.value)) box.closest("li[data-room-id]")?.remove();
                }
                const n = done.size;
                tell(`Unmuted ${n} chat${n === 1 ? "" : "s"}.`);
                busy = false;
                sync();
                if (!boxes().length) {
                    unmute.querySelector("[data-unmute-list]")?.setAttribute("hidden", "");
                    unmute.querySelector("[data-unmute-actions]")?.setAttribute("hidden", "");
                    const empty = unmute.querySelector("[data-unmute-empty]");
                    if (empty) {
                        empty.hidden = false;
                        empty.tabIndex = -1;
                        empty.focus();
                    }
                } else if (next) {
                    next.focus();
                } else {
                    button?.focus();
                }
            } catch (error) {
                console.warn("Relay: unmuting chats failed (%s).", String(error));
                tell("Couldn't unmute those chats. Check your connection and try again.", true);
                busy = false;
                sync();
            }
        });
    }
})();
