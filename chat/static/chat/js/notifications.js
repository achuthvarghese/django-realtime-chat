// Browser notifications on the chat page. inbox.js passes on each "notify"
// frame as a relay:notify event; the server has already applied your
// settings, mutes and the rate limit. This module only decides whether this
// tab shows it: supported, allowed, switched on for this device
// (localStorage relay.notify.device, set in Settings → Notifications), the
// tab hidden and no other Relay tab visible in the last 2 seconds.

(() => {
    "use strict";

    const DEVICE_KEY = "relay.notify.device";
    const VISIBLE_WINDOW = 2000;

    const readJSON = (id) => {
        const element = document.getElementById(id);
        return element ? JSON.parse(element.textContent) : null;
    };
    let openRoom = readJSON("room-id");

    const supported = () => "Notification" in window && window.isSecureContext;

    function deviceOn() {
        try {
            return window.localStorage.getItem(DEVICE_KEY) === "on";
        } catch (error) {
            return false;
        }
    }

    // Other tabs: each visible Relay tab says so every second, and a tab
    // that opens a room asks the others to close that room's notifications.
    let channel = null;
    let otherVisibleAt = 0;
    try {
        if ("BroadcastChannel" in window) channel = new BroadcastChannel("relay-visibility");
    } catch (error) {
        console.warn("Relay: tabs can't coordinate notifications (%s).", String(error));
    }
    const post = (data) => {
        try {
            channel?.postMessage(data);
        } catch (error) {
            console.warn("Relay: couldn't message other tabs (%s).", String(error));
        }
    };
    if (channel) {
        channel.addEventListener("message", (event) => {
            const data = event.data || {};
            if (data.type === "visible") otherVisibleAt = Date.now();
            else if (data.type === "read" && typeof data.room === "string") closeRoom(data.room, { broadcast: false });
        });
    }

    let beatTimer = null;
    function beat() {
        post({ type: "visible", at: Date.now() });
    }
    function onVisibility() {
        clearInterval(beatTimer);
        beatTimer = null;
        if (document.visibilityState !== "visible") return;
        beat();
        beatTimer = setInterval(beat, 1000);
        if (openRoom) closeRoom(openRoom);
    }
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", () => clearInterval(beatTimer));

    // Shown notifications, by tag (a newer one with the same tag replaces it).
    const shown = new Map();

    function closeTag(tag) {
        const notification = shown.get(tag);
        if (!notification) return;
        shown.delete(tag);
        try {
            notification.close();
        } catch (error) {
            console.warn("Relay: couldn't close a notification (%s).", String(error));
        }
    }

    // A room's notifications: its messages and reactions to messages in it.
    function closeRoom(roomId, { broadcast = true } = {}) {
        for (const [tag, notification] of [...shown]) {
            if (notification.relayRoom === roomId) closeTag(tag);
        }
        if (broadcast) post({ type: "read", room: roomId });
    }

    function shouldShow() {
        return (
            supported() &&
            Notification.permission === "granted" &&
            deviceOn() &&
            document.visibilityState === "hidden" &&
            Date.now() - otherVisibleAt > VISIBLE_WINDOW
        );
    }

    function show(frame) {
        if (!frame || typeof frame.room !== "string" || typeof frame.tag !== "string") return;
        if (!shouldShow()) return;
        const roomId = frame.room;
        let notification;
        try {
            notification = new Notification(String(frame.title || "Relay"), {
                body: String(frame.body || ""),
                tag: frame.tag,
                renotify: true,
            });
        } catch (error) {
            console.warn("Relay: couldn't show a notification (%s).", String(error));
            return;
        }
        notification.relayRoom = roomId;
        shown.set(frame.tag, notification);
        notification.addEventListener("close", () => {
            if (shown.get(frame.tag) === notification) shown.delete(frame.tag);
        });
        notification.addEventListener("click", (event) => {
            event.preventDefault();
            window.focus();
            closeTag(frame.tag);
            notification.close();
            if (roomId !== openRoom) window.location.assign(`/chat/?room=${encodeURIComponent(roomId)}`);
        });
    }

    document.addEventListener("relay:notify", (event) => show(event.detail));
    // chat.js: a message in the open room was deleted; drop its reaction one.
    document.addEventListener("relay:message-deleted", (event) => {
        const id = event.detail && event.detail.message;
        if (id !== undefined && id !== null) closeTag(`reaction:${id}`);
    });
    // chat.js: the open room went away; clicking its notifications opens it again.
    document.addEventListener("relay:room-removed", (event) => {
        if (event.detail && event.detail.room === openRoom) openRoom = null;
    });

    onVisibility();
})();
