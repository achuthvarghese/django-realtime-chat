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

    // Event checkboxes: save on change, revert if the save fails.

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
            // One save at a time, in order; each sends the whole form.
            saving = saving.then(() => save(box));
        });

        async function save(box) {
            say("Saving…");
            try {
                const result = await postForm(form.action, new FormData(form));
                if (!result.ok) throw new Error(result.error || "not ok");
                say("Saved.");
            } catch (error) {
                console.warn("Relay: couldn't save notification settings (%s).", String(error));
                box.checked = !box.checked;
                say("Couldn't save that change. Check your connection and try again.", true);
            }
        }
    }

    // This device: supported, secure, permission and the local switch.

    const device = document.querySelector("[data-notify-device]");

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
        if (!("Notification" in window)) return "unsupported";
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

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    // The state line stays in place (a live region that is already in the
    // page announces its changes); the button and note are rebuilt.
    let label = null;
    function renderDevice({ focus = false, note = "" } = {}) {
        if (!device) return;
        const state = deviceState();
        device.dataset.deviceState = state;
        if (!label) {
            label = device.querySelector("[data-notify-device-text]") || el("p", "settings__device-text");
            label.dataset.notifyDeviceText = "";
            label.setAttribute("role", "status");
        }
        label.textContent = TEXT[state];
        const parts = [label];
        if (state === "on" || state === "off") {
            const button = el("button", `btn btn--sm ${state === "on" ? "btn--ghost" : "btn--primary"}`, state === "on" ? "Turn off" : "Turn on");
            button.type = "button";
            button.dataset.deviceToggle = state === "on" ? "off" : "on";
            parts.push(button);
        }
        if (note) parts.push(el("p", "field__hint settings__device-note", note));
        device.replaceChildren(...parts);
        if (focus) device.querySelector("button")?.focus();
    }

    if (device) {
        device.addEventListener("click", async (event) => {
            const button = event.target.closest("[data-device-toggle]");
            if (!button) return;
            if (button.dataset.deviceToggle === "off") {
                writeDevice(false);
                renderDevice({ focus: true });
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
            renderDevice({ focus: true, note });
        });
        // Permission can change in another tab or the browser's site settings.
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") renderDevice();
        });
        renderDevice();
    }

    // Unmute selected: in place, then drop those rows.

    const unmute = document.querySelector("[data-unmute-form]");
    if (unmute) {
        const unmuteStatus = unmute.querySelector("[data-unmute-status]");
        const tell = (text, error = false) => {
            if (!unmuteStatus) return;
            unmuteStatus.textContent = text;
            unmuteStatus.classList.toggle("is-error", error);
        };
        unmute.addEventListener("submit", async (event) => {
            event.preventDefault();
            const picked = [...unmute.querySelectorAll('input[name="rooms"]:checked')];
            if (!picked.length) {
                tell("Select the chats to unmute first.", true);
                return;
            }
            const button = unmute.querySelector("[data-unmute-submit]");
            if (button) button.disabled = true;
            try {
                const result = await postForm(unmute.action, new FormData(unmute));
                if (!result.ok || !Array.isArray(result.unmuted)) throw new Error(result.error || "not ok");
                const done = new Set(result.unmuted.map(String));
                for (const box of unmute.querySelectorAll('input[name="rooms"]')) {
                    if (done.has(box.value)) box.closest("li[data-room-id]")?.remove();
                }
                const left = unmute.querySelectorAll('input[name="rooms"]').length;
                const n = done.size;
                tell(`Unmuted ${n} chat${n === 1 ? "" : "s"}.`);
                if (!left) {
                    unmute.querySelector("[data-unmute-list]")?.setAttribute("hidden", "");
                    unmute.querySelector("[data-unmute-submit]")?.closest("div")?.setAttribute("hidden", "");
                    const empty = unmute.querySelector("[data-unmute-empty]");
                    if (empty) empty.hidden = false;
                }
            } catch (error) {
                console.warn("Relay: unmuting chats failed (%s).", String(error));
                tell("Couldn't unmute those chats. Check your connection and try again.", true);
            } finally {
                if (button) button.disabled = false;
            }
        });
    }
})();
