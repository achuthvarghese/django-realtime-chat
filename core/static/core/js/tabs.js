// Relay tabs: loaded on every signed-in page. Tabs tell each other when
// they become visible or hidden on the "relay-visibility" BroadcastChannel,
// so hidden chat tabs stay quiet while you're looking at any Relay page
// (chat or settings). It also
// holds the checks both notifications.js and the Settings page need:
// whether this browser can show notifications, and which hidden tab shows
// a given one (only one alerts). Exposed as window.relayTabs.

(() => {
    "use strict";

    const VISIBLE_WINDOW = 2000; // ms a tab that just hid still counts as visible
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

    // Tabs post when their visibility changes ("visible", "hidden", "gone"
    // on pagehide), and a visible tab repeats "visible" every 15 seconds; a
    // new tab says "hello" and visible tabs answer. Each tab keeps the other
    // visible tabs' ids with when it last heard from them, and forgets one
    // after 40 seconds of silence (a tab that crashed never says "gone").
    // A tab that hid in the last 2 seconds still counts (you may be
    // switching between tabs).
    const HEARTBEAT = 15000;
    const STALE = 40000;
    const CLAIM_WINDOW = 150;
    const EARLY_CLAIMS = 1000;
    const visibleTabs = new Map(); // tab id -> last heard (ms)
    let otherHiddenAt = 0;
    let lastVisibleAt = document.visibilityState === "visible" ? Date.now() : 0;
    const claims = new Map(); // election key -> [{ at, id }], ours or early ones
    const listeners = new Set();
    const isVisible = () => document.visibilityState === "visible";

    function announce() {
        if (isVisible()) lastVisibleAt = Date.now();
        post({ type: isVisible() ? "visible" : "hidden", id });
    }

    if (channel) {
        channel.addEventListener("message", (event) => {
            const data = event.data || {};
            const from = typeof data.id === "string" ? data.id : null;
            if (data.type === "visible" && from) {
                visibleTabs.set(from, Date.now());
            } else if ((data.type === "hidden" || data.type === "gone") && from) {
                if (visibleTabs.delete(from)) otherHiddenAt = Date.now();
            } else if (data.type === "hello" && from) {
                if (isVisible()) post({ type: "visible", id });
            } else if (data.type === "claim" && typeof data.key === "string") {
                // Kept even before this tab has the frame (its socket may be
                // slower), and dropped after a second if it never does.
                if (!claims.has(data.key)) {
                    claims.set(data.key, []);
                    setTimeout(() => {
                        if (!started.has(data.key)) claims.delete(data.key);
                    }, EARLY_CLAIMS);
                }
                claims.get(data.key).push({ at: Number(data.at) || 0, id: String(data.id) });
            }
            for (const listener of listeners) listener(data);
        });
    }

    let heartbeat = null;
    function onVisibility() {
        clearInterval(heartbeat);
        heartbeat = isVisible() ? setInterval(announce, HEARTBEAT) : null;
    }
    document.addEventListener("visibilitychange", () => {
        if (!isVisible()) lastVisibleAt = Date.now();
        announce();
        onVisibility();
    });
    window.addEventListener("pagehide", () => {
        clearInterval(heartbeat);
        post({ type: "gone", id });
    });
    window.addEventListener("pageshow", (event) => {
        if (!event.persisted) return; // back from the back/forward cache
        announce();
        onVisibility();
    });
    if (isVisible()) announce();
    onVisibility();
    post({ type: "hello", id });

    function otherTabVisible() {
        const now = Date.now();
        for (const [tab, at] of visibleTabs) {
            if (now - at > STALE) visibleTabs.delete(tab);
        }
        return visibleTabs.size > 0 || now - otherHiddenAt <= VISIBLE_WINDOW;
    }

    // Every hidden tab gets the same notify frame; one of them shows it. The
    // key is unique per frame (its "nid"). With Web Locks the first tab to
    // take the frame's lock wins (it holds it a few seconds so slower tabs
    // find it taken). Without them, tabs trade claims for 150 ms and the
    // most recently visible one wins.
    const started = new Set(); // keys this tab is electing for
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
        started.add(key);
        claims.set(key, [...(claims.get(key) || []), mine]);
        post({ type: "claim", key, at: mine.at, id });
        return new Promise((resolve) => {
            setTimeout(() => {
                const all = claims.get(key) || [mine];
                claims.delete(key);
                started.delete(key);
                all.sort((a, b) => b.at - a.at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
                resolve(all[0].id === id);
            }, CLAIM_WINDOW);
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
