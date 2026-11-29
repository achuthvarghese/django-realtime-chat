// Relay tabs: loaded on every signed-in page. A visible tab says so on the
// "relay-visibility" BroadcastChannel every second, so hidden chat tabs stay
// quiet while you're looking at any Relay page (chat or settings). It also
// holds the checks both notifications.js and the Settings page need:
// whether this browser can show notifications, and which hidden tab shows
// a given one (only one alerts). Exposed as window.relayTabs.

(() => {
    "use strict";

    const VISIBLE_WINDOW = 2000; // ms a visible beat from another tab counts
    const UNSUPPORTED_KEY = "relay.notify.unsupported";
    const id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

    // This browser

    function storageGet(key) {
        try {
            return window.localStorage.getItem(key);
        } catch (error) {
            return null;
        }
    }
    function storageSet(key, value) {
        try {
            window.localStorage.setItem(key, value);
        } catch (error) {
            // Private mode or blocked storage: nothing to remember.
        }
    }

    const mobile = () => navigator.userAgentData?.mobile === true || /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent);

    // Mobile Chrome has a Notification object whose constructor throws
    // ("Illegal constructor"): notifications need a service worker there.
    // Without permission a probe shows nothing, so try one; with permission
    // a probe would show, so rely on the mobile check and on notifications.js
    // remembering a constructor that threw (markUnsupported).
    function notificationsSupported() {
        if (!("Notification" in window) || typeof window.Notification !== "function") return false;
        if (mobile() || storageGet(UNSUPPORTED_KEY) === "1") return false;
        if (Notification.permission === "denied") {
            try {
                const probe = new Notification("", { silent: true });
                probe.close();
            } catch (error) {
                if (error instanceof TypeError) return false;
            }
        }
        return true;
    }
    const markUnsupported = () => storageSet(UNSUPPORTED_KEY, "1");

    // Other tabs

    let channel = null;
    try {
        if ("BroadcastChannel" in window) channel = new BroadcastChannel("relay-visibility");
    } catch (error) {
        console.warn("Relay: tabs can't coordinate (%s).", String(error));
    }
    function post(data) {
        try {
            channel?.postMessage(data);
        } catch (error) {
            console.warn("Relay: couldn't message other tabs (%s).", String(error));
        }
    }

    let otherVisibleAt = 0;
    let lastVisibleAt = document.visibilityState === "visible" ? Date.now() : 0;
    const claims = new Map(); // election key -> [{ at, id }]
    const listeners = new Set();

    if (channel) {
        channel.addEventListener("message", (event) => {
            const data = event.data || {};
            if (data.type === "visible") otherVisibleAt = Date.now();
            else if (data.type === "claim" && claims.has(data.key)) claims.get(data.key).push({ at: Number(data.at) || 0, id: String(data.id) });
            for (const listener of listeners) listener(data);
        });
    }

    let beatTimer = null;
    function beat() {
        lastVisibleAt = Date.now();
        post({ type: "visible", at: lastVisibleAt });
    }
    function onVisibility() {
        clearInterval(beatTimer);
        beatTimer = null;
        if (document.visibilityState !== "visible") return;
        beat();
        beatTimer = setInterval(beat, 1000);
    }
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", () => clearInterval(beatTimer));
    onVisibility();

    const otherTabVisible = () => Date.now() - otherVisibleAt <= VISIBLE_WINDOW;

    // Every hidden tab gets the same notify frame; one of them shows it.
    // With Web Locks the first tab to take the frame's lock wins (it holds
    // it a few seconds so slower tabs find it taken). Without them, tabs
    // trade claims for 150 ms and the most recently visible one wins.
    function elect(key) {
        if (navigator.locks && typeof navigator.locks.request === "function") {
            return new Promise((resolve) => {
                navigator.locks
                    .request(`relay-notify:${key}`, { ifAvailable: true }, (lock) => {
                        resolve(!!lock);
                        return lock ? new Promise((done) => setTimeout(done, 5000)) : null;
                    })
                    .catch((error) => {
                        console.warn("Relay: notification lock failed (%s).", String(error));
                        resolve(true);
                    });
            });
        }
        if (!channel) return Promise.resolve(true);
        const mine = { at: lastVisibleAt, id };
        claims.set(key, [mine]);
        post({ type: "claim", key, at: mine.at, id });
        return new Promise((resolve) => {
            setTimeout(() => {
                const all = claims.get(key) || [mine];
                claims.delete(key);
                all.sort((a, b) => b.at - a.at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
                resolve(all[0].id === id);
            }, 150);
        });
    }

    window.relayTabs = {
        notificationsSupported,
        markUnsupported,
        otherTabVisible,
        elect,
        post,
        onMessage: (listener) => listeners.add(listener),
    };
})();
