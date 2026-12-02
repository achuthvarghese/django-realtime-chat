// Browser notifications on the chat page. inbox.js passes on each "notify"
// frame as a relay:notify event; the server has already applied your
// settings, mutes and the rate limit. This module only decides whether this
// tab shows it: supported, allowed, switched on for this device
// (localStorage relay.notify.device, set in Settings → Notifications), the
// tab hidden, no other Relay tab visible in the last 2 seconds, and this
// tab elected among the hidden ones (core/js/tabs.js), so one alerts.

(() => {
    "use strict";

    const DEVICE_KEY = "relay.notify.device";
    const tabs = window.relayTabs;
    if (!tabs) return;

    const readJSON = (id) => {
        const element = document.getElementById(id);
        return element ? JSON.parse(element.textContent) : null;
    };
    let openRoom = readJSON("room-id");

    function deviceOn() {
        try {
            return window.localStorage.getItem(DEVICE_KEY) === "on";
        } catch (error) {
            return false;
        }
    }

    // Shown notifications, by tag (a newer one with the same tag replaces it).
    const shown = new Map(); // tag -> { notification, room, message }

    function closeTag(tag) {
        const entry = shown.get(tag);
        if (!entry) return;
        shown.delete(tag);
        try {
            entry.notification.close();
        } catch (error) {
            console.warn("Relay: couldn't close a notification (%s).", String(error));
        }
    }

    // A room's notifications: its messages and reactions to messages in it.
    // Other tabs are asked to close theirs too.
    function closeRoom(roomId, { broadcast = true } = {}) {
        for (const [tag, entry] of [...shown]) {
            if (entry.room === roomId) closeTag(tag);
        }
        if (broadcast) tabs.post({ type: "read", room: roomId });
    }

    // A deleted message: its reaction notification, and its room's message
    // notification if that one is about this message.
    function closeMessage(messageId, { broadcast = true } = {}) {
        const id = String(messageId);
        closeTag(`reaction:${id}`);
        for (const [tag, entry] of [...shown]) {
            if (tag.startsWith("room:") && entry.message === id) closeTag(tag);
        }
        if (broadcast) tabs.post({ type: "deleted", message: id });
    }

    tabs.onMessage((data) => {
        if (data.type === "read" && typeof data.room === "string") closeRoom(data.room, { broadcast: false });
        else if (data.type === "deleted" && data.message !== undefined) closeMessage(data.message, { broadcast: false });
    });

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible" && openRoom) closeRoom(openRoom);
    });

    // Cheap checks first; the support check may probe the constructor.
    const allowed = () =>
        window.isSecureContext &&
        "Notification" in window &&
        Notification.permission === "granted" &&
        tabs.notificationsSupported() &&
        deviceOn() &&
        document.visibilityState === "hidden" &&
        !tabs.otherTabVisible();

    async function show(frame) {
        if (!frame || typeof frame.room !== "string" || typeof frame.tag !== "string") return;
        if (!allowed()) return;
        const message = String(frame.message ?? "");
        // nid is unique per frame. Without it every tab must still build the
        // same key: tag, message and text (a second reaction on the same
        // message has different text, so it isn't mistaken for the first).
        const key = typeof frame.nid === "string" && frame.nid ? frame.nid : `${frame.tag}:${message}:${String(frame.body || "")}`;
        if (!(await tabs.elect(key))) return;
        if (!allowed()) return; // the tab may have become visible meanwhile
        const roomId = frame.room;
        let notification;
        try {
            notification = new Notification(String(frame.title || "Relay"), {
                body: String(frame.body || ""),
                tag: frame.tag,
                // Over the sender's cap: update the text without alerting.
                silent: frame.silent === true,
                renotify: frame.silent !== true,
            });
        } catch (error) {
            // Mobile Chrome: "Illegal constructor". Settings then says
            // "Not supported in this browser".
            if (error instanceof TypeError) tabs.markUnsupported();
            console.warn("Relay: couldn't show a notification (%s).", String(error));
            return;
        }
        const entry = { notification, room: roomId, message };
        shown.set(frame.tag, entry);
        notification.addEventListener("close", () => {
            if (shown.get(frame.tag) === entry) shown.delete(frame.tag);
        });
        notification.addEventListener("click", (event) => {
            event.preventDefault();
            window.focus();
            closeTag(frame.tag);
            notification.close();
            if (roomId !== openRoom) window.location.assign(`/chat/?room=${encodeURIComponent(roomId)}`);
        });
    }

    document.addEventListener("relay:notify", (event) => {
        show(event.detail).catch((error) => console.warn("Relay: notification failed (%s).", String(error)));
    });
    // chat.js: a message in the open room was deleted.
    document.addEventListener("relay:message-deleted", (event) => {
        const id = event.detail && event.detail.message;
        if (id !== undefined && id !== null) closeMessage(id);
    });
    // inbox.js: you read this chat on another tab or device.
    document.addEventListener("relay:room-read", (event) => {
        const room = event.detail && event.detail.room;
        if (typeof room === "string") closeRoom(room, { broadcast: false });
    });
    // chat.js: the open room went away; clicking its notifications opens it again.
    document.addEventListener("relay:room-removed", (event) => {
        if (event.detail && event.detail.room === openRoom) openRoom = null;
    });

    if (openRoom && document.visibilityState === "visible") closeRoom(openRoom);
})();
