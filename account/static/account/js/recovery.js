// Recovery codes: copy, download and print the new codes, and remember a
// dismissed "set up recovery codes" banner in this browser.

(() => {
    "use strict";

    const DISMISS_KEY = "relay.recoveryBanner.dismissed";

    function storageGet() {
        try {
            return window.localStorage.getItem(DISMISS_KEY);
        } catch (err) {
            console.warn("recovery: storage unavailable", err);
            return null;
        }
    }

    function storageSet() {
        try {
            window.localStorage.setItem(DISMISS_KEY, "1");
        } catch (err) {
            console.warn("recovery: could not remember dismissal", err);
        }
    }

    const banner = document.querySelector("[data-recovery-banner]");
    if (banner) {
        if (storageGet() === "1") {
            banner.hidden = true;
        } else {
            const button = banner.querySelector("[data-recovery-banner-dismiss]");
            if (button) {
                button.addEventListener("click", () => {
                    storageSet();
                    banner.hidden = true;
                    const main = document.getElementById("main");
                    if (main) {
                        main.setAttribute("tabindex", "-1");
                        main.focus({ preventScroll: true });
                    }
                });
            }
        }
    }

    const panel = document.querySelector("[data-recovery-new]");
    if (!panel) return;
    const list = panel.querySelector("[data-recovery-codes]");
    const status = panel.querySelector("[data-recovery-status]");
    const username = panel.getAttribute("data-username") || "";
    let statusTimer = null;

    // Move focus to the heading so the warning and codes are announced.
    const heading = panel.querySelector("[data-recovery-heading]");
    if (heading) heading.focus();

    function say(text) {
        if (!status) return;
        status.textContent = text;
        window.clearTimeout(statusTimer);
        statusTimer = window.setTimeout(() => { status.textContent = ""; }, 8000);
    }

    function codes() {
        return [...list.querySelectorAll("code")].map((el) => el.textContent.trim());
    }

    function fileText() {
        const date = new Date().toISOString().slice(0, 10);
        return [
            "Relay recovery codes",
            `Account: ${username}`,
            `Created: ${date}`,
            "",
            ...codes(),
            "",
            "Each code works once. Keep this file somewhere safe.",
            "",
        ].join("\n");
    }

    async function copy() {
        try {
            if (!navigator.clipboard) throw new Error("clipboard unavailable");
            await navigator.clipboard.writeText(codes().join("\n"));
            say("Copied.");
        } catch (err) {
            console.warn("recovery: copy failed", err);
            const range = document.createRange();
            range.selectNodeContents(list);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            say("Couldn't copy. The codes are selected, press Ctrl+C.");
        }
    }

    function download() {
        try {
            const blob = new Blob([fileText()], { type: "text/plain" });
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = "relay-recovery-codes.txt";
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.setTimeout(() => URL.revokeObjectURL(url), 1000);
            say("Downloaded.");
        } catch (err) {
            console.warn("recovery: download failed", err);
            say("Couldn't download the file. Copy the codes instead.");
        }
    }

    function print() {
        document.body.classList.add("is-printing-codes");
        const done = () => {
            document.body.classList.remove("is-printing-codes");
            window.removeEventListener("afterprint", done);
        };
        window.addEventListener("afterprint", done);
        try {
            window.print();
        } catch (err) {
            console.warn("recovery: print failed", err);
            done();
            say("Couldn't open the print dialog.");
        }
    }

    const handlers = { "[data-recovery-copy]": copy, "[data-recovery-download]": download, "[data-recovery-print]": print };
    for (const [selector, fn] of Object.entries(handlers)) {
        const button = panel.querySelector(selector);
        if (!button) continue;
        button.hidden = false;
        button.addEventListener("click", fn);
    }
})();
