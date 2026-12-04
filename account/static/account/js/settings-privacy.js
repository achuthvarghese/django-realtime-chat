// Settings → Privacy. Without JavaScript the two checkboxes are a plain
// form with a Save button. Here each one saves when it changes (only that
// field is sent); a failed save puts the box back and says so.

(() => {
    "use strict";

    const form = document.querySelector("[data-privacy-form]");
    if (!form) return;
    const status = form.querySelector("[data-privacy-status]");
    const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";
    let clearTimer = null;
    const say = (text, error = false) => {
        if (!status) return;
        clearTimeout(clearTimer);
        if (text === "Saved.") clearTimer = setTimeout(() => (status.textContent = ""), 3000);
        status.textContent = text;
        status.classList.toggle("is-error", error);
    };

    async function save(box, wanted) {
        say("Saving…");
        const body = new FormData();
        body.append("csrfmiddlewaretoken", csrf());
        body.append("field", box.name);
        if (wanted) body.append(box.name, box.value || "on");
        try {
            const response = await fetch(form.action, {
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
            if (!result.ok) throw new Error(result.error || "not ok");
            // The server's answer is the truth for both switches.
            for (const name of ["read_receipts", "show_online"]) {
                const input = form.elements[name];
                if (input && typeof result[name] === "boolean") input.checked = result[name];
            }
            say("Saved.");
        } catch (error) {
            console.warn("Relay: couldn't save privacy settings (%s).", String(error));
            box.checked = !wanted;
            say("Couldn't save that change. Check your connection and try again.", true);
        }
    }

    // One save at a time, in order.
    let saving = Promise.resolve();
    form.addEventListener("submit", (event) => event.preventDefault());
    form.addEventListener("change", (event) => {
        const box = event.target;
        if (!(box instanceof HTMLInputElement) || box.type !== "checkbox") return;
        const wanted = box.checked;
        saving = saving.then(() => save(box, wanted));
    });
})();
