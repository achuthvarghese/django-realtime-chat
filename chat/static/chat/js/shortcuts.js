// Keyboard shortcuts sheet: "?" (outside text fields) or the account menu's
// "Keyboard shortcuts" item opens it. A native modal <dialog>: Esc, the ×
// button or a click on the backdrop closes it, and focus goes back to where
// it was.

(() => {
    "use strict";

    const dialog = document.getElementById("shortcuts");
    if (!dialog) return;
    let opener = null;

    // ⌘ on Apple devices, Ctrl elsewhere (same test as palette.js).
    const isApple = /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || "");
    for (const key of dialog.querySelectorAll("kbd[data-mod]")) {
        key.textContent = isApple ? "⌘" : "Ctrl";
        if (isApple) key.setAttribute("aria-label", "Command");
    }

    function open(from) {
        if (dialog.open) return;
        // Another dialog has the page (palette, new chat, a confirmation).
        if (document.querySelector("dialog[open]")) return;
        opener = from || document.activeElement;
        // The account menu closes behind it.
        for (const menu of document.querySelectorAll("details[data-popover][open]")) menu.open = false;
        dialog.showModal();
        dialog.querySelector(".shortcuts__head button")?.focus();
    }

    dialog.addEventListener("close", () => {
        const back = opener;
        opener = null;
        // The account menu item lives in a closed menu now: go to its summary.
        const target = back?.closest?.("details[data-popover]")?.querySelector("summary") || back;
        if (target && target.isConnected && typeof target.focus === "function") target.focus({ preventScroll: true });
    });
    dialog.addEventListener("mousedown", (event) => {
        if (event.target === dialog) dialog.close();
    });

    for (const button of document.querySelectorAll("[data-shortcuts-open]")) {
        button.addEventListener("click", () => open(button));
    }

    // "?" anywhere but in a text field (where it types a "?"); radios,
    // checkboxes and buttons don't type, so it works there too.
    const typing = (node) =>
        !!node &&
        (node.isContentEditable ||
            !!node.matches?.("textarea, select, input:not([type=radio]):not([type=checkbox]):not([type=button]):not([type=submit]):not([type=reset]):not([type=range]):not([type=color])") ||
            !!node.closest?.("[contenteditable='true']"));
    document.addEventListener("keydown", (event) => {
        if (event.key !== "?" || event.repeat || event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return;
        if (event.defaultPrevented || typing(event.target)) return;
        event.preventDefault();
        if (dialog.open) dialog.close();
        else open(document.activeElement);
    });
})();
