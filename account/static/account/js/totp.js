// Authenticator setup: copy the key. Without JavaScript the key is plain text.

(() => {
    "use strict";

    const root = document.querySelector("[data-totp-setup]");
    if (!root) return;
    const key = root.querySelector("[data-totp-key]");
    const button = root.querySelector("[data-totp-copy]");
    const status = root.querySelector("[data-totp-status]");

    // Make the QR scale to its card even if the server sent a fixed size.
    const svg = root.querySelector(".totp-qr svg");
    if (svg && !svg.hasAttribute("viewBox") && svg.getAttribute("width") && svg.getAttribute("height")) {
        svg.setAttribute("viewBox", `0 0 ${svg.getAttribute("width")} ${svg.getAttribute("height")}`);
    }
    if (!key || !button) return;
    let statusTimer = null;

    function say(text) {
        if (!status) return;
        status.textContent = text;
        window.clearTimeout(statusTimer);
        statusTimer = window.setTimeout(() => { status.textContent = ""; }, 8000);
    }

    button.hidden = false;
    button.addEventListener("click", async () => {
        try {
            if (!navigator.clipboard) throw new Error("clipboard unavailable");
            await navigator.clipboard.writeText(key.textContent.replace(/\s+/g, ""));
            say("Copied.");
        } catch (err) {
            console.warn("totp: copy failed", err);
            const range = document.createRange();
            range.selectNodeContents(key);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            say("Couldn't copy. The key is selected, press Ctrl+C.");
        }
    });

    window.addEventListener("pagehide", () => window.clearTimeout(statusTimer), { once: true });
})();
