// Chat screen: renders the transcript, keeps the room socket alive and
// handles the composer. Messages are always inserted as text, never HTML.

(() => {
    "use strict";

    const readJSON = (id) => {
        const element = document.getElementById(id);
        return element ? JSON.parse(element.textContent) : null;
    };

    const me = readJSON("me");
    const GROUP_GAP_MS = 5 * 60 * 1000;

    // The characters Python's str.split() splits on (JavaScript's \s differs).
    const PY_WHITESPACE = /[\t\n\v\f\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/u;
    // A reply's quote of its original: the same rule as the server (collapse
    // whitespace runs to one space, strip, first 200 characters).
    const EXCERPT_CHARS = 200;
    const excerptOf = (text) =>
        Array.from((text || "").split(PY_WHITESPACE).filter(Boolean).join(" "))
            .slice(0, EXCERPT_CHARS)
            .join("");

    // Dates

    const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
    const fullFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "full", timeStyle: "short" });
    const dayFormat = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "short", day: "numeric" });

    const dayKey = (date) => `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
    function daysAgo(date) {
        const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
        return Math.round((start(new Date()) - start(date)) / 86400000);
    }
    function dayLabel(date) {
        const ago = daysAgo(date);
        if (ago === 0) return "Today";
        if (ago === 1) return "Yesterday";
        return dayFormat.format(date);
    }

    // Day dividers keep their message's date (data-date), so after midnight
    // "Today" becomes "Yesterday" (and so on) instead of a second "Today"
    // appearing below it. Checked every minute, when the tab shows again
    // and before each new row.
    let today = dayKey(new Date());
    function relabelDays() {
        const now = dayKey(new Date());
        if (now === today) return;
        today = now;
        for (const divider of document.querySelectorAll(".transcript__day[data-date]")) {
            divider.textContent = dayLabel(new Date(divider.dataset.date));
        }
    }
    setInterval(relabelDays, 60000);
    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") relabelDays();
    });

    // Room list search. inbox.js owns the rows and fires relay:rooms-changed
    // whenever it adds, removes or changes one, so the filter is re-applied.

    const search = document.getElementById("room-search");
    if (search) {
        const searchBox = search.closest(".chat-side__search");
        const noMatch = document.getElementById("room-nomatch");
        const applyFilter = () => {
            const query = search.value.trim().toLowerCase();
            const links = document.querySelectorAll("#room-list .room-link");
            let shown = 0;
            for (const link of links) {
                const match = (link.dataset.title || "").includes(query);
                link.parentElement.hidden = !match;
                if (match) shown += 1;
            }
            noMatch.hidden = shown > 0 || links.length === 0;
            // No rooms, nothing to search (the list shows its empty note).
            if (searchBox) searchBox.hidden = links.length === 0 && query === "";
        };
        search.addEventListener("input", applyFilter);
        document.addEventListener("relay:rooms-changed", applyFilter);
        applyFilter();
    }

    // The welcome pane (no room open) says "Pick a chat" or "Welcome" to
    // match the list as rooms arrive or go.
    const welcomeParts = document.querySelectorAll("[data-welcome-title], [data-welcome-text]");
    if (welcomeParts.length) {
        document.addEventListener("relay:rooms-changed", () => {
            const any = !!document.querySelector("#room-list .room-link");
            for (const part of welcomeParts) {
                const text = any ? part.dataset.rooms : part.dataset.empty;
                if (part.textContent !== text) part.textContent = text;
            }
        });
    }

    const roomId = readJSON("room-id");
    if (!roomId) return;
    let gone = false; // the room went away while open (see showGone)

    // Transcript
    //
    // `messages` holds every loaded message, oldest first. Appending renders
    // one row; loading older history prepends its rows and rebuilds the row
    // at the old boundary so grouping and day markers stay right.
    //
    // Keyboard: the transcript is one tab stop (roving tabindex). One row,
    // the newest unless you moved, has tabindex 0 and so do its quote and
    // action buttons; every other row and button has -1. Up and Down move
    // between rows, Home and End go to the first and last loaded.

    const transcript = document.getElementById("messages");
    const scroller = document.getElementById("chat-scroll");
    const emptyNote = document.getElementById("chat-empty");
    const historyStatus = document.getElementById("history-status");
    const historyMeta = readJSON("history-meta") || { has_more: false, page_size: 50 };
    const messages = readJSON("initial-messages") || [];
    let hasMore = historyMeta.has_more;
    let loadingOlder = false;

    const nearBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 120;
    const atBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 4;
    const scrollToEnd = () => { scroller.scrollTop = scroller.scrollHeight; };
    const speaker = (data) => (data.user === me ? "You" : data.name || data.user);

    // Whispers: `whisper_to` is [{username, name}] (the recipients, not the
    // sender) or null. Only the sender and those people ever get the message.
    const whisperList = (data) => (Array.isArray(data && data.whisper_to) ? data.whisper_to.filter((w) => w && typeof w.username === "string") : []);
    const isWhisper = (data) => !!data && Array.isArray(data.whisper_to);
    const whisperKey = (data) => (isWhisper(data) ? whisperList(data).map((w) => w.username).join("|") : "");
    const whoName = (w) => w.name || w.username;
    // "Whisper to A, B"; as a recipient: "Whisper to you, B".
    function whisperLabel(data) {
        const list = whisperList(data);
        const names = list.filter((w) => w.username !== me).map(whoName);
        const parts = list.some((w) => w.username === me) ? ["you", ...names] : names;
        return parts.length ? `Whisper to ${parts.join(", ")}` : "Whisper";
    }
    // The other people in a whisper's audience (a reply goes to them): the
    // sender, unless that is you, and the recipients except you.
    const whisperAudience = (data) =>
        [
            ...(data.user === me ? [] : [data.name || data.user]),
            ...whisperList(data).filter((w) => w.username !== me).map(whoName),
        ].sort((a, b) => a.localeCompare(b));

    // Mentions: the server lists who a message mentions (`mentions`:
    // [{user, name}], current members only). Only those are highlighted,
    // found the way chat/mentions.py finds them: "@" not right after a
    // letter, digit or underscore, then the exact username (any case) not
    // followed by more of a handle ("@lee." names lee, "@lee.chen" and
    // "@leech" don't); the longest username wins at one "@".
    const mentionsOf = (data) => (Array.isArray(data.mentions) ? data.mentions : []).filter((m) => m && typeof m.user === "string" && m.user);
    const WORD_CHAR = /[\p{L}\p{N}_]/u;
    const HANDLE_PUNCTUATION = "@.+-_";
    const isWordChar = (char) => !!char && WORD_CHAR.test(char);
    function endsHandle(text, end) {
        if (end >= text.length) return true;
        const char = text[end];
        if (isWordChar(char)) return false;
        if (HANDLE_PUNCTUATION.includes(char)) {
            const following = text[end + 1];
            return !(following && (isWordChar(following) || following === "@"));
        }
        return true;
    }

    // Text nodes and <span class="mention"> for `text`; never HTML.
    function mentionNodes(text, mentions) {
        const byName = mentions
            .map((m) => [m.user.toLowerCase(), m])
            .sort((a, b) => b[0].length - a[0].length);
        if (!byName.length || !text.includes("@")) return [document.createTextNode(text)];
        const nodes = [];
        let at = 0;
        let position = text.indexOf("@");
        while (position !== -1) {
            if (position === 0 || !isWordChar(text[position - 1])) {
                const start = position + 1;
                for (const [name, who] of byName) {
                    const end = start + name.length;
                    if (text.slice(start, end).toLowerCase() !== name || !endsHandle(text, end)) continue;
                    if (position > at) nodes.push(document.createTextNode(text.slice(at, position)));
                    const span = document.createElement("span");
                    span.className = "mention" + (who.user === me ? " mention--me" : "");
                    span.dataset.user = who.user;
                    span.textContent = text.slice(position, end);
                    if (who.name) span.title = who.user === me ? "You" : who.name;
                    nodes.push(span);
                    at = end;
                    position = end - 1;
                    break;
                }
            }
            position = text.indexOf("@", position + 1);
        }
        if (at < text.length) nodes.push(document.createTextNode(text.slice(at)));
        return nodes;
    }

    // In groups, a message that mentions you or replies to yours (not your
    // own) is "for you" and gets a subtle emphasis. Direct chats are all
    // for you, so they don't.
    const isDirect = document.querySelector(".chat-head")?.dataset.roomType !== "group";
    const forYou = (data) =>
        !isDirect &&
        data.kind !== "system" &&
        !data.deleted &&
        data.user !== me &&
        (mentionsOf(data).some((m) => m.user === me) || (!!data.reply_to && data.reply_to.available && data.reply_to.user === me));

    function fillText(container, data) {
        container.replaceChildren();
        container.closest(".msg")?.classList.toggle("msg--for-you", forYou(data));
        if (data.deleted) {
            container.classList.add("msg__text--deleted");
            container.textContent = "Message deleted";
            return;
        }
        container.classList.remove("msg__text--deleted");
        if (data.kind === "action") {
            // "/me waves" shows as "* Name waves".
            const lead = document.createElement("span");
            lead.className = "msg__action-name";
            lead.textContent = `* ${data.name || data.user}`;
            container.append(lead, " ");
        }
        container.append(...mentionNodes(data.message, mentionsOf(data)));
        if (data.edited) {
            const edited = document.createElement("span");
            edited.className = "msg__edited";
            edited.textContent = " (edited)";
            container.append(edited);
        }
    }

    // Text messages you can act on: not group events, not deleted.
    const actionable = (data) => data.kind !== "system" && !data.deleted;

    // The per-message action bar. Everyone can reply; only the author can
    // edit or delete. Each entry is [data-action, label, accessible name].
    // Buttons are named for the message ("Reply to Anika Shah"), and
    // described by the row's time so each one is distinct.
    // Grouped React · Reply | Edit · Delete, with a separator before your
    // own message's Edit and Delete.
    function actionsFor(data) {
        const who = data.user === me ? "your message" : data.name || data.user;
        const items = [
            ["react", "React", `React to ${who}`],
            ["reply", "Reply", `Reply to ${who}`],
        ];
        // Whisper: starts "/whisper @name " in the composer (groups, others' messages).
        if (!isDirect && data.user !== me) items.push(["whisper", "Whisper", `Whisper to ${who}`]);
        if (data.user === me) items.push(null, ["edit", "Edit", "Edit your message"], ["delete", "Delete", "Delete your message"]);
        const bar = document.createElement("span");
        bar.className = "msg__actions";
        for (const item of items) {
            if (!item) {
                const separator = document.createElement("span");
                separator.className = "msg__actions-sep";
                separator.setAttribute("aria-hidden", "true");
                bar.append(separator);
                continue;
            }
            const [action, label, name] = item;
            const button = document.createElement("button");
            button.type = "button";
            button.className = "msg__action";
            button.dataset.action = action;
            button.tabIndex = -1;
            button.textContent = label;
            button.setAttribute("aria-label", name);
            button.setAttribute("aria-describedby", timeId(data.id));
            if (action === "react") button.setAttribute("aria-expanded", "false");
            bar.append(button);
        }
        return bar;
    }
    const timeId = (id) => `msg-time-${id}`;

    // Reactions: the server's fixed set ("reaction-emoji": [{key, char,
    // label}] in display order). Each message's `reactions` is
    // [{emoji, count, users: [{user, name}]}], the server's state; your
    // toggles not yet confirmed (`pendingToggles`) are shown on top of it.
    const REACTIONS = (readJSON("reaction-emoji") || [])
        .filter((r) => r && typeof r.key === "string" && typeof r.char === "string" && typeof r.label === "string")
        .map((r) => [r.key, r.char, r.label]);
    const REACTION = new Map(REACTIONS.map(([key, char, label]) => [key, { char, label }]));
    const REACTION_ORDER = REACTIONS.map(([key]) => key);
    const reactionsOf = (data) => (Array.isArray(data.reactions) ? data.reactions : []).filter((r) => REACTION.has(r.emoji) && r.count > 0);
    const isMine = (reaction) => (reaction.users || []).some((u) => u.user === me);

    // Sent react frames the server hasn't answered yet, oldest first:
    // { id, emoji, on }. The server answers each in order, with a
    // reactions_updated for that message or an error.
    let pendingToggles = [];

    // What a message's chips show: the server's reactions with your
    // unconfirmed toggles applied, in order.
    function shownReactions(data) {
        let list = reactionsOf(data);
        for (const toggle of pendingToggles) {
            if (toggle.id === data.id) list = withMine(list, toggle.emoji, toggle.on);
        }
        return list;
    }

    // `list` with your reaction `emoji` added or removed, in the fixed order.
    function withMine(list, emoji, on) {
        const next = [];
        let found = false;
        for (const reaction of list) {
            if (reaction.emoji !== emoji) {
                next.push(reaction);
                continue;
            }
            found = true;
            const others = (reaction.users || []).filter((u) => u.user !== me);
            const had = isMine(reaction);
            if (on) {
                next.push({ ...reaction, count: reaction.count + (had ? 0 : 1), users: [...others, { user: me, name: "" }] });
            } else if (reaction.count - (had ? 1 : 0) > 0) {
                next.push({ ...reaction, count: reaction.count - (had ? 1 : 0), users: others });
            }
        }
        if (on && !found) next.push({ emoji, count: 1, users: [{ user: me, name: "" }] });
        return next.sort((a, b) => REACTION_ORDER.indexOf(a.emoji) - REACTION_ORDER.indexOf(b.emoji));
    }

    // "Maya Rao", "Maya Rao and you", "Maya Rao, Lee Chen and you", and
    // "… and 4 others" past ten names.
    const NAMES_SHOWN = 10;
    function reactorNames(reaction) {
        const mine = isMine(reaction);
        const others = (reaction.users || []).filter((u) => u.user !== me).map((u) => u.name || u.user);
        const listed = (reaction.count || 0) - (mine ? 1 : 0);
        const shown = others.slice(0, NAMES_SHOWN);
        const rest = Math.max(0, listed - shown.length);
        const parts = [...shown];
        if (rest) parts.push(`${rest} other${rest === 1 ? "" : "s"}`);
        if (mine) parts.push(parts.length ? "you" : "You");
        if (parts.length <= 1) return parts.join("");
        return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
    }

    // Each chip carries a tooltip naming who reacted (shown on hover and
    // keyboard focus, see the tooltip handlers below) and describes itself
    // with it.
    let tipCount = 0;
    function fillChip(chip, reaction) {
        const { char, label } = REACTION.get(reaction.emoji);
        const mine = isMine(reaction);
        chip.classList.toggle("reaction--mine", mine);
        chip.setAttribute("aria-pressed", String(mine));
        chip.setAttribute(
            "aria-label",
            `${label}, ${reaction.count} reaction${reaction.count === 1 ? "" : "s"}${mine ? ", including you" : ""}`
        );
        const emoji = chip.querySelector(".reaction__emoji");
        if (emoji.textContent !== char) emoji.textContent = char;
        chip.querySelector(".reaction__count").textContent = String(reaction.count);
        chip.querySelector(".reaction__tip").textContent = reactorNames(reaction);
    }

    function buildChip(reaction, tabIndex) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "reaction";
        chip.dataset.reaction = reaction.emoji;
        chip.tabIndex = tabIndex;
        const emoji = document.createElement("span");
        emoji.className = "reaction__emoji";
        emoji.setAttribute("aria-hidden", "true");
        const count = document.createElement("span");
        count.className = "reaction__count";
        count.setAttribute("aria-hidden", "true");
        const tip = document.createElement("span");
        tip.className = "reaction__tip";
        tip.id = `reaction-tip-${++tipCount}`;
        tip.setAttribute("role", "tooltip");
        tip.hidden = true;
        chip.setAttribute("aria-describedby", tip.id);
        chip.append(emoji, count, tip);
        fillChip(chip, reaction);
        return chip;
    }

    // The names line a selected row shows on touch screens (where there is
    // no hover): "👍 Lee Chen and you · 🎉 Arjun Kumar, Lee Chen and you".
    function fillReactors(line, list) {
        line.textContent = list.map((r) => `${REACTION.get(r.emoji).char} ${reactorNames(r)}`).join(" · ");
    }

    function buildReactions(list) {
        const box = document.createElement("div");
        box.className = "msg__reactions";
        // The transcript is a live log; chip changes aren't news.
        box.setAttribute("aria-live", "off");
        const chips = document.createElement("div");
        chips.className = "msg__chips";
        for (const reaction of list) chips.append(buildChip(reaction, -1));
        const line = document.createElement("p");
        line.className = "msg__reactors";
        fillReactors(line, list);
        box.append(chips, line);
        return box;
    }

    // Bring a row's chips in line with what its message shows. Chips are
    // updated in place (never the row), so an inline edit stays open and a
    // focused chip keeps focus; if the focused chip goes, focus moves to its
    // neighbour, else the React button, else the row.
    function updateReactions(row) {
        if (!row) return;
        const data = messages.find((m) => m.id === row.dataset.id);
        const list = data && actionable(data) ? shownReactions(data) : [];
        if (picker && picker.row === row) {
            const mine = new Set(list.filter(isMine).map((r) => r.emoji));
            for (const option of picker.el.children) option.setAttribute("aria-pressed", String(mine.has(option.dataset.pick)));
        }
        let box = row.querySelector(".msg__reactions");
        if (!list.length) {
            if (!box) return;
            const lost = box.contains(document.activeElement);
            box.remove();
            if (lost) (row.querySelector('[data-action="react"]') || row).focus({ preventScroll: true });
            return;
        }
        if (!box) {
            box = buildReactions([]);
            // Below the text, or below an open inline edit.
            (row.querySelector(".msg__edit") || row.querySelector(".msg__text")).after(box);
        }
        const chips = box.querySelector(".msg__chips");
        const tabIndex = row === stopRow ? 0 : -1;
        const keep = new Set(list.map((r) => r.emoji));
        let lostAt = -1;
        [...chips.children].forEach((chip, i) => {
            if (keep.has(chip.dataset.reaction)) return;
            if (chip === document.activeElement) lostAt = i;
            chip.remove();
        });
        let before = chips.firstElementChild;
        for (const reaction of list) {
            let chip = chips.querySelector(`.reaction[data-reaction="${CSS.escape(reaction.emoji)}"]`);
            if (chip) fillChip(chip, reaction);
            else chip = buildChip(reaction, tabIndex);
            if (chip !== before) chips.insertBefore(chip, before);
            before = chip.nextElementSibling;
        }
        fillReactors(box.querySelector(".msg__reactors"), list);
        if (lostAt !== -1) {
            (chips.children[Math.min(lostAt, chips.children.length - 1)] || row).focus({ preventScroll: true });
        }
    }

    // The quote above a reply: a button that jumps to the original, or a
    // plain note when you can't see the original.
    function buildQuote(reply) {
        if (!reply.available) {
            const note = document.createElement("div");
            note.className = "msg__quote msg__quote--unavailable";
            note.textContent = "Original message unavailable";
            note.title = "Sent before you joined, or not visible to you";
            return note;
        }
        const quote = document.createElement("button");
        quote.type = "button";
        quote.className = "msg__quote";
        quote.tabIndex = -1;
        quote.dataset.replyTo = reply.id;
        fillQuote(quote, reply);
        return quote;
    }

    function fillQuote(quote, reply) {
        const hidden = document.createElement("span");
        hidden.className = "visually-hidden";
        hidden.textContent = "In reply to ";
        const name = document.createElement("span");
        name.className = "msg__quote-name";
        name.textContent = reply.user === me ? "You" : reply.name || reply.user;
        const separator = document.createElement("span");
        separator.className = "visually-hidden";
        separator.textContent = ": ";
        const text = document.createElement("span");
        text.className = "msg__quote-text";
        quote.classList.toggle("msg__quote--deleted", !!reply.deleted);
        text.textContent = reply.deleted ? "Message deleted" : reply.excerpt;
        quote.replaceChildren(hidden, name, separator, text);
        quote.title = reply.deleted ? "Message deleted. Jump to it" : "Jump to the original message";
    }

    // Build the nodes for `data`, given the message before it (or null).
    function buildRow(data, prev) {
        const nodes = [];
        const date = new Date(data.created_at);
        const prevDate = prev ? new Date(prev.created_at) : null;
        const mine = data.user === me;

        relabelDays();
        if (!prev || dayKey(prevDate) !== dayKey(date)) {
            const day = document.createElement("span");
            day.className = "transcript__day";
            day.dataset.date = data.created_at;
            day.textContent = dayLabel(date);
            nodes.push(day);
            prev = null;
        }
        if (data.kind === "system") {
            // Group events: a muted line with a diamond node, no avatar.
            const row = document.createElement("div");
            row.className = "msg msg--system";
            row.dataset.id = data.id;
            row.tabIndex = -1;
            const time = document.createElement("time");
            time.className = "msg__time";
            time.dateTime = data.created_at;
            time.title = fullFormat.format(date);
            time.textContent = timeFormat.format(date);
            const node = document.createElement("span");
            node.className = "msg__sysnode";
            node.setAttribute("aria-hidden", "true");
            const body = document.createElement("div");
            body.className = "msg__body";
            const text = document.createElement("span");
            text.className = "msg__text";
            text.textContent = data.message;
            body.append(text);
            row.append(time, node, body);
            nodes.push(row);
            return nodes;
        }

        const isAction = data.kind === "action";
        // An action ("* Name text") always starts a new group, and so does the message after one.
        const continues =
            prev &&
            prev.kind !== "system" &&
            prev.kind !== "action" &&
            !isAction &&
            prev.user === data.user &&
            whisperKey(prev) === whisperKey(data) &&
            isWhisper(prev) === isWhisper(data) &&
            date - prevDate < GROUP_GAP_MS &&
            !data.reply_to; // a reply always starts a new group

        const row = document.createElement("div");
        row.className = "msg" + (continues ? " msg--cont" : "") + (isAction ? " msg--action" : "") + (mine ? " msg--mine" : "") + (forYou(data) ? " msg--for-you" : "") + (isWhisper(data) ? " msg--whisper" : "");
        row.dataset.id = data.id;
        row.tabIndex = -1;

        const time = document.createElement("time");
        time.id = timeId(data.id);
        time.className = "msg__time";
        time.dateTime = data.created_at;
        time.title = fullFormat.format(date);
        time.textContent = timeFormat.format(date);

        const node = document.createElement("span");
        if (!continues) {
            node.className = "msg__node avatar" + (mine ? " avatar--mine" : "");
            node.textContent = data.initials || "?";
            node.setAttribute("aria-hidden", "true");
        }

        const body = document.createElement("div");
        body.className = "msg__body";
        if (!continues) {
            const name = document.createElement("span");
            name.className = "msg__name";
            name.textContent = speaker(data);
            const inlineTime = document.createElement("span");
            inlineTime.className = "msg__inline-time";
            inlineTime.textContent = timeFormat.format(date);
            // An action carries the name in its text ("* Name waves").
            if (isAction && !data.deleted) body.append(inlineTime);
            else body.append(name, inlineTime);
        } else {
            const who = document.createElement("span");
            who.className = "visually-hidden";
            who.textContent = speaker(data) + ": ";
            body.append(who);
        }
        if (isWhisper(data)) {
            // Real text for screen readers; a run of whispers to the same people says it once.
            const label = document.createElement("p");
            label.className = "msg__whisper" + (continues ? " visually-hidden" : "");
            label.textContent = whisperLabel(data);
            body.append(label);
        }
        if (data.reply_to && !data.deleted) body.append(buildQuote(data.reply_to));
        const text = document.createElement("span");
        text.className = "msg__text";
        fillText(text, data);
        body.append(text);
        if (actionable(data)) {
            const list = shownReactions(data);
            if (list.length) body.append(buildReactions(list));
            body.append(actionsFor(data));
        }

        row.append(time, node, body);
        nodes.push(row);
        return nodes;
    }

    const rowFor = (id) => transcript.querySelector(`.msg[data-id="${CSS.escape(id)}"]`);

    // Roving tabindex. `currentId` is the row you moved to; null means the
    // newest row, so the tab stop follows new messages.
    let currentId = null;
    let stopRow = null;

    // The reaction picker keeps its own roving tab stop.
    function setStop(row, on) {
        row.tabIndex = on ? 0 : -1;
        for (const button of row.querySelectorAll("button")) {
            if (!button.closest(".reaction-picker")) button.tabIndex = on ? 0 : -1;
        }
    }

    // The newest message row (a read receipt may sit after it).
    const lastRowEl = () => {
        let node = transcript.lastElementChild;
        while (node && !node.matches(".msg[data-id]")) node = node.previousElementSibling;
        return node;
    };

    function updateStop() {
        const last = lastRowEl();
        const row = (currentId && rowFor(currentId)) || (last && last.matches(".msg") ? last : null);
        if (stopRow && stopRow !== row && stopRow.isConnected) setStop(stopRow, false);
        if (row) setStop(row, true);
        stopRow = row;
    }

    // Where focus is inside the transcript, so it can come back after a
    // row is rebuilt: the row itself, its quote or one of its actions.
    function focusKey() {
        const el = document.activeElement;
        if (!el || !transcript.contains(el)) return null;
        const row = el.closest(".msg[data-id]");
        if (!row) return null;
        if (el === row) return { id: row.dataset.id, part: "row" };
        if (el.matches(".msg__quote")) return { id: row.dataset.id, part: "quote" };
        if (el.matches(".reaction")) return { id: row.dataset.id, part: `reaction:${el.dataset.reaction}` };
        // In the picker: it closes when the row is rebuilt, so back to React.
        if (el.closest(".reaction-picker")) return { id: row.dataset.id, part: "react" };
        if (el.dataset.action) return { id: row.dataset.id, part: el.dataset.action };
        return null;
    }

    function restoreFocus(key) {
        if (!key) return;
        const active = document.activeElement;
        if (active && active !== document.body && active.isConnected) return; // focus didn't get lost
        const row = rowFor(key.id);
        if (!row) return;
        let el = row;
        if (key.part === "quote") el = row.querySelector("button.msg__quote") || row;
        else if (key.part.startsWith("reaction:")) {
            const emoji = key.part.slice("reaction:".length);
            el = row.querySelector(`.reaction[data-reaction="${CSS.escape(emoji)}"]`) || row.querySelector(".reaction") || row;
        } else if (key.part !== "row") el = row.querySelector(`[data-action="${CSS.escape(key.part)}"]`) || row;
        el.focus({ preventScroll: true });
    }

    function renderAll() {
        const key = focusKey();
        const targetId = transcript.querySelector(".msg--target")?.dataset.id;
        const nodes = [];
        messages.forEach((data, i) => nodes.push(...buildRow(data, messages[i - 1] || null)));
        closeReceiptPopover();
        transcript.replaceChildren(...nodes);
        receiptEl = null;
        renderReceipt();
        stopRow = null;
        if (currentId && !rowFor(currentId)) currentId = null;
        updateStop();
        restoreFocus(key);
        if (targetId) rowFor(targetId)?.classList.add("msg--target");
        emptyNote.hidden = messages.length > 0;
        updateHistoryStatus();
    }

    function appendMessage(data) {
        if (messages.some((m) => m.id === data.id)) return;
        transcript.append(...buildRow(data, messages[messages.length - 1] || null));
        messages.push(data);
        emptyNote.hidden = true;
        updateStop();
        if (data.user === me && data.kind !== "system") resetReceipt(data.id);
    }

    // Older messages go above the loaded ones. Only the old first row is
    // rebuilt (its day marker and grouping depend on the row before it),
    // unless you're editing it, when it is left as it is.
    function prependOlder(older) {
        if (!older.length) return;
        const boundary = messages[0] || null;
        const nodes = [];
        older.forEach((data, i) => nodes.push(...buildRow(data, older[i - 1] || null)));
        const oldFirst = boundary ? rowFor(boundary.id) : null;
        if (oldFirst) {
            // Drop the old first row's day marker; the rebuilt row adds one
            // back if the day changes there.
            let marker = oldFirst.previousElementSibling;
            while (marker && marker.classList.contains("transcript__day")) {
                const before = marker.previousElementSibling;
                marker.remove();
                marker = before;
            }
            const last = older[older.length - 1];
            if (oldFirst.querySelector(".msg__edit")) {
                if (dayKey(new Date(last.created_at)) !== dayKey(new Date(boundary.created_at))) {
                    oldFirst.before(buildRow(boundary, null)[0]);
                }
            } else {
                const key = focusKey();
                const tinted = oldFirst.classList.contains("msg--target");
                const selected = oldFirst.classList.contains("is-selected");
                const fresh = buildRow(boundary, last);
                oldFirst.replaceWith(...fresh);
                const row = fresh[fresh.length - 1];
                row.classList.toggle("msg--target", tinted);
                row.classList.toggle("is-selected", selected);
                if (stopRow === oldFirst) stopRow = null;
                restoreFocus(key);
            }
        }
        transcript.prepend(...nodes);
        messages.unshift(...older);
        emptyNote.hidden = messages.length > 0;
        updateStop();
        scheduleReceipt();
    }

    // message_updated is the authority on text and deletion; reactions_updated
    // on reactions, so the reactions already held are kept unless the
    // message was deleted (a deleted message has none).
    function updateMessage(data) {
        const index = messages.findIndex((m) => m.id === data.id);
        if (index === -1) return;
        if (data.deleted) {
            dropToggles(data.id);
            document.dispatchEvent(new CustomEvent("relay:message-deleted", { detail: { room: roomId, message: data.id } }));
        } else {
            data = { ...data, reactions: messages[index].reactions };
        }
        if (!data.kind) data = { ...data, kind: messages[index].kind };
        if (data.whisper_to === undefined) data = { ...data, whisper_to: messages[index].whisper_to };
        messages[index] = data;
        if (data.deleted && receipt && receipt.message === data.id) {
            scheduleReceipt();
            refetchReceipt();
        }
        const row = rowFor(data.id);
        if (!row) return;
        const key = focusKey();
        if (picker && picker.row === row) closePicker({ focus: false });
        const body = row.querySelector(".msg__body");
        const text = row.querySelector(".msg__text");
        fillText(text, data);
        text.hidden = false;
        // A deleted action has no "* Name" in its text: show the author like a deleted message does.
        if (data.deleted && data.kind === "action" && !row.querySelector(".msg__name")) {
            const who = document.createElement("span");
            who.className = "msg__name";
            who.textContent = speaker(data);
            body.prepend(who);
        }
        // The quote follows reply_to, as in buildRow: none on a deleted
        // message or when the original is gone (reply_to null).
        row.querySelector(".msg__quote")?.remove();
        if (data.reply_to && !data.deleted) text.before(buildQuote(data.reply_to));
        if (data.deleted) row.classList.remove("is-selected");
        row.querySelector(".msg__actions")?.remove();
        row.querySelector(".msg__edit")?.remove();
        if (actionable(data)) body.append(actionsFor(data));
        redrawReactions(data.id);
        setStop(row, row === stopRow);
        restoreFocus(key);
    }

    // Read receipts. Only under your own newest message: "Seen" in a direct
    // chat, "Seen by N" (a button opening the names) or "Seen by everyone" in
    // a group. The server sends the initial state (#receipt-data) and a
    // `seen` frame when someone reads on; both already follow the privacy
    // settings, so nothing is hidden or guessed here. The element lives in
    // the transcript right after the message row, outside the row list that
    // the arrow keys walk. Renders are debounced; a screen reader hears only
    // live changes (not the first render) through #receipt-status.
    const receiptStatus = document.getElementById("receipt-status");
    const isGroupRoom = document.querySelector(".chat-head")?.dataset.roomType === "group";
    const readTime = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
    const RECEIPT_DELAY_MS = 250;
    let receipt = null; // { message, seen_by: [{username, name, read_at}], everyone }
    let receiptEl = null;
    let receiptTimer = null;
    let receiptAnnounce = false;
    let popoverOpen = false;

    function normalizeReceipt(raw) {
        if (!raw || typeof raw.message !== "string") return null;
        const seen = new Map();
        for (const entry of Array.isArray(raw.seen_by) ? raw.seen_by : []) {
            if (entry && typeof entry.username === "string" && entry.username !== me) seen.set(entry.username, entry);
        }
        return { message: raw.message, seen_by: [...seen.values()], everyone: raw.everyone === true };
    }
    receipt = normalizeReceipt(readJSON("receipt-data"));

    function resetReceipt(id) {
        // Your new message takes the receipt; it stays empty until it is seen.
        receiptSeq += 1;
        receipt = { message: id, seen_by: [], everyone: false };
        scheduleReceipt();
    }

    function applySeen(data) {
        if (!data || typeof data.user !== "string" || data.user === me) return;
        let id = typeof data.message === "string" ? data.message : null;
        if (!id) {
            const mine = [...messages].reverse().find((m) => m.user === me && !m.deleted && m.kind !== "system");
            id = mine ? mine.id : null;
        }
        if (!id) return;
        // Only the newest own message holds the receipt: a late frame for an
        // older one must not move it back (unless there is no receipt yet).
        const newest = [...messages].reverse().find((m) => m.user === me && !m.deleted && m.kind !== "system");
        if (newest && newest.id !== id && receipt) return;
        if (!receipt || receipt.message !== id) receipt = { message: id, seen_by: [], everyone: false };
        const entry = { username: data.user, name: data.name || data.user, read_at: data.read_at || null };
        const at = receipt.seen_by.findIndex((e) => e.username === data.user);
        if (at === -1) receipt.seen_by.push(entry);
        else receipt.seen_by[at] = entry;
        if (typeof data.everyone === "boolean") receipt.everyone = data.everyone;
        receiptSeq += 1;
        receiptAnnounce = true;
        scheduleReceipt();
    }

    // Ask the server for the receipt (after your newest message is deleted
    // or the socket reconnected). Only the newest answer is used.
    let receiptSeq = 0;
    async function refetchReceipt() {
        const seq = ++receiptSeq;
        try {
            const response = await fetch(`/chat/rooms/${encodeURIComponent(roomId)}/receipt/`, {
                credentials: "same-origin",
                headers: { Accept: "application/json" },
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const result = await response.json();
            if (seq !== receiptSeq) return;
            receipt = normalizeReceipt(result.receipt);
            scheduleReceipt();
        } catch (error) {
            console.warn("Relay: couldn't refresh the read receipt (%s).", String(error));
        }
    }

    function scheduleReceipt() {
        clearTimeout(receiptTimer);
        receiptTimer = setTimeout(renderReceipt, RECEIPT_DELAY_MS);
    }

    function receiptLabel() {
        if (!isGroupRoom) return "Seen";
        // A whisper's "everyone" is its audience: name them instead.
        const target = messages.find((m) => m.id === receipt.message);
        if (isWhisper(target) && receipt.everyone) {
            const names = receipt.seen_by.map((e) => e.name || e.username).sort((a, b) => a.localeCompare(b));
            return names.length === 2 ? "Seen by both" : `Seen by ${names.join(", ")}`;
        }
        return receipt.everyone ? "Seen by everyone" : `Seen by ${receipt.seen_by.length}`;
    }

    function closeReceiptPopover({ focus = false } = {}) {
        popoverOpen = false;
        document.removeEventListener("click", onReceiptOutside, true);
        if (!receiptEl) return;
        const pop = receiptEl.querySelector(".receipt__popover");
        const more = receiptEl.querySelector(".receipt__more");
        receiptEl.classList.remove("receipt--up");
        if (pop) pop.hidden = true;
        if (more) more.setAttribute("aria-expanded", "false");
        popoverOpen = false;
        document.removeEventListener("click", onReceiptOutside, true);
        if (focus && more) more.focus();
    }
    function onReceiptOutside(event) {
        if (receiptEl && !receiptEl.contains(event.target)) closeReceiptPopover();
    }
    function toggleReceiptPopover() {
        const pop = receiptEl.querySelector(".receipt__popover");
        const more = receiptEl.querySelector(".receipt__more");
        if (popoverOpen) return closeReceiptPopover({ focus: true });
        pop.hidden = false;
        // Down when there is room below, else up (never over its own message).
        receiptEl.classList.remove("receipt--up");
        const box = scroller.getBoundingClientRect();
        const rect = more.getBoundingClientRect();
        const need = pop.offsetHeight + 8;
        if (rect.bottom + need > box.bottom && rect.top - need > box.top) receiptEl.classList.add("receipt--up");
        more.setAttribute("aria-expanded", "true");
        popoverOpen = true;
        document.addEventListener("click", onReceiptOutside, true);
        pop.focus({ preventScroll: true });
        pop.scrollIntoView({ block: "nearest" });
    }

    function buildReceiptEl() {
        const p = document.createElement("p");
        p.className = "receipt";
        p.setAttribute("aria-live", "off"); // changes are announced by #receipt-status
        const body = document.createElement("span");
        body.className = "receipt__body";
        p.append(body);
        if (isGroupRoom) {
            const more = document.createElement("button");
            more.type = "button";
            more.className = "receipt__more";
            more.setAttribute("aria-expanded", "false");
            more.setAttribute("aria-controls", "receipt-popover");
            const pop = document.createElement("div");
            pop.className = "receipt__popover";
            pop.id = "receipt-popover";
            pop.setAttribute("role", "group");
            pop.setAttribute("aria-label", "Seen by");
            pop.tabIndex = -1;
            pop.hidden = true;
            const title = document.createElement("span");
            title.className = "receipt__title";
            title.textContent = "Seen by";
            title.setAttribute("aria-hidden", "true");
            const list = document.createElement("ul");
            list.className = "receipt__list";
            pop.append(title, list);
            body.append(more, pop);
            more.addEventListener("click", toggleReceiptPopover);
        } else {
            body.append(document.createElement("time"));
            body.firstChild.className = "receipt__time";
        }
        // Escape closes the popover only, and doesn't reach other handlers.
        p.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && popoverOpen) {
                event.preventDefault();
                event.stopPropagation();
                closeReceiptPopover({ focus: true });
            }
        });
        p.addEventListener("focusout", (event) => {
            if (popoverOpen && !p.contains(event.relatedTarget)) closeReceiptPopover();
        });
        return p;
    }

    function renderReceipt() {
        clearTimeout(receiptTimer);
        receiptTimer = null;
        const row = receipt && receipt.seen_by.length ? rowFor(receipt.message) : null;
        const shown = row && !messages.find((m) => m.id === receipt.message)?.deleted;
        if (!shown) {
            if (receiptEl) {
                if (popoverOpen) closeReceiptPopover();
                receiptEl.remove();
                receiptEl = null;
            }
            receiptAnnounce = false;
            return;
        }
        const stick = nearBottom();
        if (!receiptEl) receiptEl = buildReceiptEl();
        if (row.nextElementSibling !== receiptEl) {
            row.after(receiptEl);
            if (stick) scrollToEnd(); // only if you were already at the bottom
        }
        receiptEl.dataset.receiptFor = receipt.message;
        const label = receiptLabel();
        if (isGroupRoom) {
            const more = receiptEl.querySelector(".receipt__more");
            if (more.textContent !== label) more.textContent = label;
            const list = receiptEl.querySelector(".receipt__list");
            list.replaceChildren(
                ...receipt.seen_by.map((entry) => {
                    const li = document.createElement("li");
                    const name = document.createElement("span");
                    name.className = "receipt__name";
                    name.textContent = entry.name || entry.username;
                    li.append(name);
                    const when = entry.read_at ? new Date(entry.read_at) : null;
                    if (when && !Number.isNaN(when.getTime())) {
                        const t = document.createElement("time");
                        t.dateTime = entry.read_at;
                        t.title = fullFormat.format(when);
                        t.textContent = readTime.format(when);
                        li.append(t);
                    }
                    return li;
                }),
            );
        } else {
            const time = receiptEl.querySelector(".receipt__time");
            time.textContent = label;
            const when = receipt.seen_by[0].read_at ? new Date(receipt.seen_by[0].read_at) : null;
            if (when && !Number.isNaN(when.getTime())) {
                time.dateTime = receipt.seen_by[0].read_at;
                time.title = fullFormat.format(when);
            } else {
                time.removeAttribute("datetime");
                time.removeAttribute("title");
            }
        }
        if (receiptAnnounce && receiptStatus) {
            receiptAnnounce = false;
            receiptStatus.textContent = label === "Seen" ? "Message seen" : label;
        }
    }

    // Reacting. A click shows the change at once and sends the frame; it
    // stays in `pendingToggles` until the server's answer. A refusal (or a
    // lost socket) takes it back off.
    function toggleReaction(id, emoji) {
        const data = messages.find((m) => m.id === id);
        if (!data || !REACTION.has(emoji) || !actionable(data)) return;
        if (!socket || socket.readyState !== WebSocket.OPEN) {
            showToast("Not connected yet. Try again in a moment.");
            return;
        }
        // From what you see, including toggles still on their way.
        const current = shownReactions(data).find((r) => r.emoji === emoji);
        const on = !(current && isMine(current));
        socket.send(JSON.stringify({ type: "react", id, emoji, on }));
        pendingToggles.push({ id, emoji, on });
        redrawReactions(id);
    }

    // The server's state for a message. The oldest unconfirmed toggle of
    // each emoji that this state matches is confirmed (and announced);
    // later ones stay shown on top.
    function applyReactions(id, reactions) {
        const data = messages.find((m) => m.id === id);
        if (!data || !actionable(data)) return;
        data.reactions = Array.isArray(reactions) ? reactions : [];
        const mine = new Set(reactionsOf(data).filter(isMine).map((r) => r.emoji));
        const seen = new Set();
        pendingToggles = pendingToggles.filter((toggle) => {
            if (toggle.id !== id || seen.has(toggle.emoji)) return true;
            seen.add(toggle.emoji);
            if (mine.has(toggle.emoji) !== toggle.on) return true;
            const { label } = REACTION.get(toggle.emoji);
            announce(toggle.on ? `Reacted with ${label}` : `Removed ${label}`);
            return false;
        });
        redrawReactions(id);
    }

    // The server refused the oldest toggle it hadn't answered: take it back.
    function refuseOldestToggle() {
        const toggle = pendingToggles.shift();
        if (!toggle) return;
        const { label } = REACTION.get(toggle.emoji);
        announce(toggle.on ? `Couldn’t react with ${label}` : `Couldn’t remove ${label}`);
        redrawReactions(toggle.id);
    }

    function dropToggles(id = null) {
        const ids = new Set(pendingToggles.filter((t) => id === null || t.id === id).map((t) => t.id));
        pendingToggles = id === null ? [] : pendingToggles.filter((t) => t.id !== id);
        return ids;
    }

    // Chips can add or remove a line. Keep what you're reading where it is:
    // the newest message if you were right at the bottom, else the first
    // row in view (browsers without scroll anchoring would let it jump).
    // "Near" the bottom (120 px, used for new messages) isn't enough here: a
    // reaction shouldn't pull you down past what you're reading.
    function redrawReactions(id) {
        const row = rowFor(id);
        if (!row) return;
        if (atBottom()) {
            updateReactions(row);
            scrollToEnd();
            return;
        }
        const top = scroller.getBoundingClientRect().top;
        let anchor = null;
        for (const candidate of transcript.querySelectorAll(".msg[data-id]")) {
            if (candidate.getBoundingClientRect().bottom > top) {
                anchor = candidate;
                break;
            }
        }
        const before = anchor ? anchor.getBoundingClientRect().top : 0;
        updateReactions(row);
        if (anchor && anchor !== row && anchor.isConnected) {
            const shift = anchor.getBoundingClientRect().top - before;
            if (shift) scroller.scrollTop += shift;
        }
    }

    // The reaction picker: a small popover under (or above) the action bar
    // with the six reactions as buttons. Left and Right move, Enter picks,
    // Escape (in it or on React) closes; focus goes back to React. One is
    // open at a time, and it closes when focus leaves it and React.
    let picker = null; // { el, row, opener }
    const PICKER_ID = "reaction-picker";

    function openPicker(opener) {
        const row = opener.closest(".msg[data-id]");
        const data = row && messages.find((m) => m.id === row.dataset.id);
        if (!data || !actionable(data)) return;
        if (picker) {
            const same = picker.opener === opener;
            closePicker({ focus: false });
            if (same) return;
        }
        const mineSet = new Set(shownReactions(data).filter(isMine).map((r) => r.emoji));
        const el = document.createElement("div");
        el.className = "reaction-picker";
        el.id = PICKER_ID;
        el.setAttribute("role", "toolbar");
        el.setAttribute("aria-label", "Pick a reaction");
        REACTIONS.forEach(([key, char, label], i) => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "reaction-picker__option";
            button.dataset.pick = key;
            button.tabIndex = i === 0 ? 0 : -1;
            button.textContent = char;
            button.title = label;
            button.setAttribute("aria-label", label);
            button.setAttribute("aria-pressed", String(mineSet.has(key)));
            el.append(button);
        });
        // Open upward unless the bar is near the top of the view.
        const room = opener.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
        if (room < 64) el.classList.add("reaction-picker--below");
        // Right after React in the tab order; Tab moves on to Reply.
        opener.after(el);
        opener.setAttribute("aria-expanded", "true");
        opener.setAttribute("aria-controls", PICKER_ID);
        picker = { el, row, opener };
        el.firstElementChild.focus({ preventScroll: true });
        // On touch the bar is sticky inside a selected row: bring the whole
        // row (text, chips, bar and picker) into view when it fits.
        const selected = row.classList.contains("is-selected") && row.offsetHeight < scroller.clientHeight;
        (selected ? row : el).scrollIntoView({ block: "nearest" });
    }

    function closePicker({ focus = true } = {}) {
        // Also clears a picker whose row was rebuilt or removed meanwhile.
        for (const stray of document.querySelectorAll(".reaction-picker")) {
            if (!picker || stray !== picker.el) stray.remove();
        }
        if (!picker) return;
        const { el, opener } = picker;
        picker = null;
        const hadFocus = el.contains(document.activeElement);
        el.remove();
        opener.setAttribute("aria-expanded", "false");
        opener.removeAttribute("aria-controls");
        if ((focus || hadFocus) && opener.isConnected) opener.focus({ preventScroll: true });
    }

    transcript.addEventListener("keydown", (event) => {
        if (!picker) return;
        if (event.key === "Escape" && event.target === picker.opener) {
            event.preventDefault();
            closePicker();
            return;
        }
        if (!picker.el.contains(event.target)) return;
        const options = [...picker.el.children];
        const at = options.indexOf(event.target);
        let next = -1;
        if (event.key === "ArrowRight") next = (at + 1) % options.length;
        else if (event.key === "ArrowLeft") next = (at - 1 + options.length) % options.length;
        else if (event.key === "Home") next = 0;
        else if (event.key === "End") next = options.length - 1;
        else if (event.key === "Escape") {
            event.preventDefault();
            closePicker();
            return;
        } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
            event.preventDefault(); // don't move between rows from here
            return;
        }
        if (next === -1) return;
        event.preventDefault();
        options.forEach((option, i) => { option.tabIndex = i === next ? 0 : -1; });
        options[next].focus();
    });
    // Focus leaving the picker and React (Tab, Shift+Tab, a click, arrows
    // to another row) closes the picker.
    transcript.addEventListener("focusout", (event) => {
        if (!picker) return;
        const inside = (node) => !!node && (picker.el.contains(node) || node === picker.opener);
        if (!inside(event.target) || inside(event.relatedTarget)) return;
        closePicker({ focus: false });
    });
    document.addEventListener("click", (event) => {
        if (!picker) return;
        if (picker.el.contains(event.target) || picker.opener.contains(event.target)) return;
        closePicker({ focus: false });
    });

    // Chip tooltips: who reacted, on mouse hover or keyboard focus. Escape
    // hides one (before anything else closes); it comes back on the next
    // hover or focus.
    const canHover = window.matchMedia("(hover: hover)");
    const showTip = (chip) => {
        for (const open of transcript.querySelectorAll(".reaction__tip:not([hidden])")) {
            if (open.parentElement !== chip) open.hidden = true;
        }
        const tip = chip.querySelector(".reaction__tip");
        if (tip) tip.hidden = false;
    };
    const hideTip = (chip) => {
        const tip = chip.querySelector(".reaction__tip");
        if (tip && !(chip.matches(":hover") && canHover.matches) && document.activeElement !== chip) tip.hidden = true;
    };
    transcript.addEventListener("focusin", (event) => {
        const chip = event.target.closest?.("button.reaction");
        if (chip && chip.matches(":focus-visible")) showTip(chip);
    });
    transcript.addEventListener("focusout", (event) => {
        const chip = event.target.closest?.("button.reaction");
        if (chip) setTimeout(() => hideTip(chip), 0);
    });
    transcript.addEventListener("mouseover", (event) => {
        const chip = event.target.closest("button.reaction");
        if (chip && canHover.matches && !chip.contains(event.relatedTarget)) showTip(chip);
    });
    transcript.addEventListener("mouseout", (event) => {
        const chip = event.target.closest("button.reaction");
        if (chip && !chip.contains(event.relatedTarget)) setTimeout(() => hideTip(chip), 0);
    });
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        for (const tip of transcript.querySelectorAll(".reaction__tip:not([hidden])")) tip.hidden = true;
    });

    // An original was edited or deleted: refresh every loaded quote of it
    // (quotes you can't see stay unavailable) and the reply bar.
    function updateQuotesOf(data) {
        const reply = {
            id: data.id,
            available: true,
            deleted: !!data.deleted,
            user: data.user,
            name: data.name,
        };
        if (!data.deleted) reply.excerpt = excerptOf(data.message);
        for (const m of messages) {
            if (m.reply_to && m.reply_to.id === data.id && m.reply_to.available) m.reply_to = reply;
        }
        for (const quote of transcript.querySelectorAll(`button.msg__quote[data-reply-to="${CSS.escape(data.id)}"]`)) {
            fillQuote(quote, reply);
        }
        if (replyTarget && replyTarget.id === data.id) {
            if (data.deleted) {
                cancelReply({ announce: false, focus: false });
                showToast("The message you were replying to was deleted.");
            } else {
                setReply(data, { announce: false, focus: false });
            }
        }
    }

    // "Also delete my messages for everyone" (a member's clear): each id
    // shows as "Message deleted", and quotes of it follow.
    function applyMessagesDeleted(ids) {
        if (!Array.isArray(ids)) return;
        let changed = false;
        const loaded = new Map(messages.map((m) => [m.id, m]));
        for (const id of ids) {
            const found = loaded.get(id);
            if (!found || found.deleted) continue;
            const gone = { ...found, deleted: true, message: "", reactions: [], mentions: [] };
            updateMessage(gone);
            updateQuotesOf(gone);
            changed = true;
        }
        // Previews and counts: the server's row may differ now.
        if (changed) refreshRow();
    }

    function updateHistoryStatus() {
        if (loadingOlder) {
            historyStatus.textContent = "Loading earlier messages…";
            historyStatus.hidden = false;
        } else if (!hasMore && messages.length > 0) {
            historyStatus.textContent = "Start of the conversation";
            historyStatus.hidden = false;
        } else {
            historyStatus.hidden = true;
        }
    }

    // Load the page before the oldest loaded message. Resolves true when a
    // page was added; a call while one is loading shares that request.
    let olderRequest = null;
    // `quiet`: the caller (a jump) says what went wrong itself.
    function loadOlder(limit = historyMeta.page_size, { quiet = false } = {}) {
        if (olderRequest) return olderRequest;
        if (!hasMore || !messages.length) return Promise.resolve(false);
        olderRequest = fetchOlder(limit, quiet).finally(() => { olderRequest = null; });
        return olderRequest;
    }

    // Bumped when history is cleared, so a page that was loading then is dropped.
    let clearGen = 0;

    async function fetchOlder(limit, quiet) {
        loadingOlder = true;
        updateHistoryStatus();
        const before = messages[0].id;
        const gen = clearGen;
        try {
            const url = `/chat/rooms/${encodeURIComponent(roomId)}/messages/?before=${encodeURIComponent(before)}&limit=${encodeURIComponent(limit)}`;
            const response = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } });
            if (!response.ok) throw new Error(String(response.status));
            const page = await response.json();
            loadingOlder = false;
            if (gen !== clearGen) {
                updateHistoryStatus();
                return false;
            }
            const known = new Set(messages.map((m) => m.id));
            const older = page.messages.filter((m) => !known.has(m.id));
            const fromBottom = scroller.scrollHeight - scroller.scrollTop;
            hasMore = page.has_more;
            prependOlder(older);
            updateHistoryStatus();
            scroller.scrollTop = scroller.scrollHeight - fromBottom;
            return true;
        } catch (error) {
            console.warn("Relay: couldn't load earlier messages: %s", String(error));
            loadingOlder = false;
            updateHistoryStatus();
            if (!quiet) showToast("Couldn't load earlier messages. Scroll up to try again.");
            return false;
        }
    }

    // Jump to a reply's original: scroll it into view, tint it briefly and
    // focus it. If it isn't loaded, load older pages (100 at a time, up to
    // 10 pages) until it is.
    const JUMP_PAGE_SIZE = 100;
    const JUMP_MAX_PAGES = 10;
    const TARGET_MS = 4000;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let jumping = false;
    let targetTimer = null;
    // True while a jump's smooth scroll runs, so it doesn't load older pages.
    let scrollHold = false;
    let holdTimer = null;

    function showTarget(row) {
        for (const old of transcript.querySelectorAll(".msg--target")) old.classList.remove("msg--target");
        clearTimeout(targetTimer);
        const smooth = !reducedMotion.matches;
        if (smooth) {
            scrollHold = true;
            clearTimeout(holdTimer);
            const release = () => {
                scrollHold = false;
                clearTimeout(holdTimer);
            };
            scroller.addEventListener("scrollend", release, { once: true });
            holdTimer = setTimeout(release, 800);
        }
        row.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
        // Focusing it makes it the transcript's tab stop (see focusin below).
        row.focus({ preventScroll: true });
        // Restart the tint if the same message is the target again.
        void row.offsetWidth;
        row.classList.add("msg--target");
        // Query again: loading older history may have rebuilt the row.
        targetTimer = setTimeout(() => {
            for (const tinted of transcript.querySelectorAll(".msg--target")) tinted.classList.remove("msg--target");
        }, TARGET_MS);
    }

    const FINDING = "Finding message\u2026";
    async function jumpTo(id, quote = null) {
        if (jumping) return;
        let row = rowFor(id);
        if (row) return showTarget(row);
        jumping = true;
        // Paging can take a while and the loading note is at the top, out
        // of view: mark the quote busy and say so near the composer.
        quote?.setAttribute("aria-busy", "true");
        showToast(FINDING, { persist: true });
        let note = "";
        try {
            for (let pages = 0; !row && hasMore && pages < JUMP_MAX_PAGES; pages += 1) {
                if (!(await loadOlder(JUMP_PAGE_SIZE, { quiet: true }))) {
                    if (hasMore) note = "Couldn't find that message. Try again.";
                    break;
                }
                row = rowFor(id);
            }
            if (!row && !note) note = hasMore ? "That message is too far back." : "Couldn't find that message.";
        } catch (error) {
            console.warn("Relay: couldn't jump to message %s: %s", id, String(error));
            note = "Couldn't find that message. Try again.";
        } finally {
            jumping = false;
            // The quote may have been rebuilt meanwhile; clear any busy one.
            for (const busy of transcript.querySelectorAll('.msg__quote[aria-busy="true"]')) busy.removeAttribute("aria-busy");
            quote?.removeAttribute("aria-busy");
        }
        if (note) showToast(note);
        else {
            if (toast.textContent === FINDING) hideToast();
            showTarget(row);
        }
    }

    scroller.addEventListener("scroll", () => {
        if (scroller.scrollTop < 80 && !jumping && !scrollHold) loadOlder();
    });

    // Roving tabindex: whatever row gets focus (Up/Down, a click on its
    // quote, a jump) becomes the tab stop.
    transcript.addEventListener("focusin", (event) => {
        const row = event.target.closest(".msg[data-id]");
        if (!row) return;
        currentId = row === lastRowEl() ? null : row.dataset.id;
        updateStop();
    });

    const isRow = (node) => node && node.matches(".msg[data-id]");
    function siblingRow(row, step) {
        let node = step < 0 ? row.previousElementSibling : row.nextElementSibling;
        while (node && !isRow(node)) node = step < 0 ? node.previousElementSibling : node.nextElementSibling;
        return node;
    }
    function moveTo(row) {
        row.focus({ preventScroll: true });
        row.scrollIntoView({ block: "nearest" });
    }

    transcript.addEventListener("keydown", (event) => {
        if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
        if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        if (event.target.closest(".msg__edit, .reaction-picker")) return;
        const row = event.target.closest(".msg[data-id]");
        if (!row) return;
        event.preventDefault();
        let next = null;
        if (event.key === "ArrowUp") next = siblingRow(row, -1);
        else if (event.key === "ArrowDown") next = siblingRow(row, 1);
        else if (event.key === "Home") next = transcript.querySelector(".msg[data-id]");
        else next = lastRowEl();
        if (next && next !== row) return moveTo(next);
        // Up from the oldest loaded row loads the page before it.
        if (event.key === "ArrowUp" && hasMore) {
            const id = row.dataset.id;
            loadOlder().then((added) => {
                const fresh = rowFor(id);
                const above = added && fresh ? siblingRow(fresh, -1) : null;
                if (above) moveTo(above);
            });
        }
    });

    renderAll();
    scrollToEnd();
    // If the first page doesn't fill the pane there is nothing to scroll; load more.
    const filled = (async () => {
        while (hasMore && scroller.scrollHeight <= scroller.clientHeight) {
            if (!(await loadOlder())) break;
        }
        scrollToEnd();
    })();

    // The room list row for this room (inbox.js owns the list).
    function refreshRow() {
        document.dispatchEvent(new CustomEvent("relay:room-refresh", { detail: { room: roomId } }));
    }

    function updatePreview(data, moveToTop = true) {
        document.dispatchEvent(
            new CustomEvent("relay:room-message", { detail: { room: roomId, message: data, moveToTop } })
        );
    }

    // Toast for errors and connection notes

    const toast = document.getElementById("chat-toast");
    let toastTimer = null;
    function showToast(text, { persist = false, action = null, error = false } = {}) {
        // A refusal is announced at once (alert) and marked with a danger edge.
        toast.setAttribute("role", error ? "alert" : "status");
        toast.classList.toggle("chat-toast--error", error);
        toast.replaceChildren(document.createTextNode(text));
        if (action) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "btn btn--ghost btn--sm";
            button.textContent = action.label;
            button.addEventListener("click", action.run);
            toast.append(button);
        }
        toast.hidden = false;
        clearTimeout(toastTimer);
        if (!persist) toastTimer = setTimeout(() => { toast.hidden = true; }, error ? 7000 : 4000);
    }
    function hideToast() {
        clearTimeout(toastTimer);
        toast.hidden = true;
    }
    // Other modules (details.js: /invite and /leave) say things here.
    document.addEventListener("relay:toast", (event) => {
        if (event.detail && event.detail.text) showToast(event.detail.text);
    });
    // The command palette picked a message in this room.
    document.addEventListener("relay:jump-to", (event) => {
        if (event.detail && event.detail.id) jumpTo(event.detail.id);
    });

    // Connection

    const status = document.getElementById("status");
    const statusLabel = status.querySelector(".status__label");
    const sendButton = document.getElementById("send");
    const STATUS_TEXT = { connecting: "Connecting…", live: "Live", offline: "Reconnecting…" };

    function setStatus(state) {
        status.dataset.state = state;
        statusLabel.textContent = STATUS_TEXT[state];
        sendButton.disabled = state !== "live";
    }

    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    const socketUrl = `${scheme}://${window.location.host}/chat/${encodeURIComponent(roomId)}`;
    let socket = null;
    let attempts = 0;
    let everConnected = false;
    let reconnectTimer = null;
    let checkTimer = null; // set while checking whether you're still a member
    let rechecking = false; // the socket was closed on purpose to check
    const STILL_HERE_MS = 1000;

    const SESSION_RECONNECT_MS = 300;
    let sessionRetries = 0;
    function connect() {
        if (gone) return;
        setStatus(attempts === 0 && !everConnected ? "connecting" : "offline");
        socket = new WebSocket(socketUrl);

        socket.addEventListener("open", () => {
            sessionRetries = 0;
            if (checkTimer) {
                // The server accepts for a moment before refusing (4403 or
                // 4404), so only an open socket that stays open means you're
                // still a member (e.g. added back).
                // Send nothing until then.
                clearTimeout(checkTimer);
                checkTimer = setTimeout(() => {
                    checkTimer = null;
                    if (socket.readyState !== WebSocket.OPEN) return; // closed meanwhile: reconnecting
                    attempts = 0;
                    setStatus("live");
                    markRead();
                    refetchReceipt();
                    document.dispatchEvent(new CustomEvent("relay:room-still-here", { detail: { room: roomId } }));
                }, STILL_HERE_MS);
                return;
            } else if (everConnected) {
                refetchReceipt();
                showToast("Reconnected. Messages sent while you were away may be missing.", {
                    persist: true,
                    action: { label: "Reload", run: () => window.location.reload() },
                });
            }
            everConnected = true;
            attempts = 0;
            setStatus("live");
            markRead();
        });

        socket.addEventListener("message", (event) => {
            let data;
            try {
                data = JSON.parse(event.data);
            } catch (error) {
                console.warn("Relay: ignored a room frame that wasn't JSON.", error);
                return;
            }
            if (data.type === "save_message") {
                // Your reply arrived, so it wasn't refused.
                if (
                    pendingReply &&
                    data.user === me &&
                    data.reply_to &&
                    data.reply_to.id === pendingReply.target.id &&
                    data.message === pendingReply.text
                ) {
                    pendingReply = null;
                }
                if (data.user === me && isWhisper(data)) whisperEchoed(data);
                const stick = nearBottom() || data.user === me;
                appendMessage(data);
                // Previews show conversation, not group events (matches the server).
                if (data.kind !== "system") updatePreview(data);
                if (stick) scrollToEnd();
                if (data.user !== me) {
                    hideTyping(data.user);
                    markRead();
                }
            } else if (data.type === "seen") {
                applySeen(data);
            } else if (data.type === "typing") {
                if (data.user !== me) showTyping(data);
            } else if (data.type === "message_updated") {
                updateMessage(data);
                updateQuotesOf(data);
                if (messages.length && messages[messages.length - 1].id === data.id) {
                    updatePreview({ ...data, message: data.deleted ? "Message deleted" : data.message }, false);
                }
                // The server's row may differ (e.g. a deleted last message); refetch it.
                refreshRow();
            } else if (data.type === "clear_room" && data.for === me) {
                clearGen += 1;
                messages.length = 0;
                hasMore = false;
                currentId = null;
                cancelReply({ announce: false, focus: false });
                pendingReply = null;
                dropToggles();
                closePicker({ focus: false });
                receipt = null;
                renderAll();
                showToast("History cleared for you.");
                refreshRow();
            } else if (data.type === "messages_deleted") {
                applyMessagesDeleted(data.ids);
            } else if (data.type === "reactions_updated") {
                applyReactions(data.id, data.reactions);
            } else if (data.type === "room_updated") {
                applyRoomUpdate(data);
            } else if (data.type === "error") {
                if (data.for === "react") {
                    showToast(data.message || "Couldn\u2019t change that reaction.", { error: true });
                    refuseOldestToggle();
                    return;
                }
                // A refused reply: its original was most likely deleted or
                // hidden meanwhile, so say so.
                // Whisper refusals say why in the server's own words.
                const whisperRefusal = data.for === "save_message" && WHISPER_ERROR.test(data.message || "");
                const refusedReply = data.for === "save_message" && data.code === 400 && pendingReply && !whisperRefusal;
                showToast(refusedReply ? "You can\u2019t reply to that message \u2014 it was deleted or isn\u2019t available." : data.message, { error: true });
                // A refused send gives back the reply's text and target.
                if (data.for === "save_message") {
                    restorePendingReply();
                    restorePendingWhisper(whisperRefusal);
                }
            }
        });

        socket.addEventListener("close", (event) => {
            // Nothing will answer a reply or reaction sent on this socket now.
            pendingReply = null;
            pendingWhisper.length = 0;
            for (const id of dropToggles()) redrawReactions(id);
            if (gone) return;
            // 4401 signed out, 4403 not a member, 4404 unknown room
            if (event.code === 4401) return window.location.assign("/account/login/");
            if (event.code === 4403 || event.code === 4404) return showGone(event.code === 4404);
            clearTimeout(reconnectTimer);
            // 4001: the session changed (password change, sign out other
            // devices). Reconnect at once with the new cookie; if this
            // browser was signed out, the server answers 4401. Wait a moment
            // for the new cookie to arrive, then retry quickly (twice at most)
            // without growing the back-off; a refused handshake is a 1006.
            if (event.code === 4001) {
                sessionRetries = 2;
                reconnectTimer = setTimeout(connect, SESSION_RECONNECT_MS);
                return;
            }
            if (sessionRetries > 0 && event.code === 1006) {
                sessionRetries -= 1;
                reconnectTimer = setTimeout(connect, SESSION_RECONNECT_MS * 2);
                return;
            }
            if (rechecking) {
                rechecking = false;
                connect();
                return;
            }
            setStatus("offline");
            attempts += 1;
            // 4429: the server closed this socket for flooding; wait longer.
            const delay = event.code === 4429 ? 10000 : Math.min(15000, 1000 * 2 ** Math.min(attempts - 1, 4));
            reconnectTimer = setTimeout(connect, delay);
        });
    }
    connect();

    // Read receipts: tell the server while this tab is visible.
    function markRead() {
        if (document.visibilityState !== "visible") return;
        if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "read" }));
    }
    document.addEventListener("visibilitychange", markRead);

    // Typing indicator

    const typingEl = document.getElementById("typing");
    const typers = new Map(); // username -> { name, timer }
    function renderTyping() {
        const names = [...typers.values()].map((t) => t.name);
        typingEl.hidden = names.length === 0;
        if (names.length === 1) typingEl.textContent = `${names[0]} is typing…`;
        else if (names.length === 2) typingEl.textContent = `${names[0]} and ${names[1]} are typing…`;
        else if (names.length > 2) typingEl.textContent = "Several people are typing…";
    }
    function showTyping(data) {
        const existing = typers.get(data.user);
        if (existing) clearTimeout(existing.timer);
        typers.set(data.user, {
            name: data.name || data.user,
            timer: setTimeout(() => hideTyping(data.user), 4000),
        });
        renderTyping();
    }
    function hideTyping(user) {
        const existing = typers.get(user);
        if (!existing) return;
        clearTimeout(existing.timer);
        typers.delete(user);
        renderTyping();
    }

    // The room went away while open: keep a muted header so you know which
    // chat it was, explain in the pane, and offer a way back.
    function showGone(deleted) {
        if (gone) return;
        gone = true;
        clearTimeout(checkTimer);
        clearTimeout(reconnectTimer);
        socket?.close();
        for (const t of typers.values()) clearTimeout(t.timer);
        typers.clear();
        clearTimeout(toastTimer);
        document.querySelectorAll(".chat-main dialog[open]").forEach((d) => d.close());

        const main = document.querySelector(".chat-main");
        const head = main.querySelector(".chat-head");
        const name = head.querySelector(".chat-head__title").textContent.trim();

        // Header: muted, no Details button, "Not a member" or "Deleted".
        // The pane's heading is now the page's h1, so the title becomes a p.
        head.classList.add("chat-head--gone");
        head.querySelector(".chat-head__details")?.remove();
        const oldTitle = head.querySelector(".chat-head__title");
        const title = document.createElement("p");
        title.className = oldTitle.className;
        title.textContent = name;
        oldTitle.replaceWith(title);
        const meta = head.querySelector(".chat-head__meta");
        const state = document.createElement("span");
        state.textContent = deleted ? "Deleted" : "Not a member";
        meta.replaceChildren(state);

        const pane = document.getElementById("gone-template").content.firstElementChild.cloneNode(true);
        pane.querySelector(`[data-gone-icon="${deleted ? "removed" : "deleted"}"]`).remove();
        const heading = pane.querySelector("[data-gone-heading]");
        heading.textContent = deleted ? `${name} was deleted` : `You\u2019re no longer in ${name}`;
        pane.querySelector("[data-gone-text]").textContent = deleted
            ? "An admin deleted it, so its messages are gone for everyone."
            : "You were removed or left, so you can\u2019t read or send messages here any more. Ask a member to add you back.";

        for (const child of [...main.children]) {
            if (child !== head && !child.classList.contains("chat-notices")) child.remove();
        }
        main.append(pane);

        document.getElementById("details")?.setAttribute("hidden", "");
        document.querySelector(".chat")?.classList.remove("chat--details-open");
        // inbox.js owns the room list (and its empty state) and the tab title.
        document.dispatchEvent(new CustomEvent("relay:room-removed", { detail: { room: roomId } }));
        document.dispatchEvent(
            new CustomEvent("relay:base-title", {
                detail: { title: `${deleted ? `${name} was deleted` : `No longer in ${name}`} \u00b7 Relay` },
            })
        );
        heading.focus();
    }
    // inbox.js heard the room left your list (room_removed, or missing after
    // a resync). Reconnect now: the server refuses with 4403 (not a member)
    // or 4404 (deleted), which picks the right copy. If neither answer comes
    // within 3 seconds (e.g. offline), say you're no longer in it.
    const CHECK_TIMEOUT_MS = 3000;
    document.addEventListener("relay:room-check", (event) => {
        if (event.detail.room !== roomId || gone || checkTimer) return;
        checkTimer = setTimeout(() => {
            checkTimer = null;
            showGone(false);
        }, CHECK_TIMEOUT_MS);
        clearTimeout(reconnectTimer);
        attempts = 0;
        if (socket && socket.readyState === WebSocket.CLOSED) {
            connect();
        } else if (socket) {
            rechecking = true;
            socket.close();
        }
    });

    // Group changes: new name or member count in the header. inbox.js
    // updates the room list row.
    // Same rule as initials() in chat/presenters.py: the first letter or
    // digit of the first two words, else the first two letters or digits
    // of the only word, else "?".
    function initialsOf(name) {
        const words = (name || "")
            .split(PY_WHITESPACE)
            .map((word) => Array.from(word.replace(/[^\p{L}\p{N}]/gu, "")))
            .filter((chars) => chars.length);
        if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
        return words.length ? words[0].slice(0, 2).join("").toUpperCase() : "?";
    }

    const GROUP_COLORS = new Set(["coral", "amber", "lime", "teal", "sky", "indigo", "violet", "rose"]);
    function applyRoomUpdate(data) {
        if (gone) return;
        const title = document.querySelector(".chat-head__title");
        const isGroup = title && !title.dataset.private;
        const initials = data.name ? initialsOf(data.name) : undefined;
        const headAvatar = document.querySelector(".chat-head .avatar");
        if (isGroup && data.name) {
            title.textContent = data.name;
            if (headAvatar) headAvatar.textContent = initials;
            basePlaceholder = `Message ${data.name}`;
            if (!replyTarget) input.placeholder = basePlaceholder;
            document.querySelector('label[for="message"]').textContent = `Message ${data.name}`;
            document.dispatchEvent(new CustomEvent("relay:base-title", { detail: { title: `${data.name} \u00b7 Relay` } }));
        }
        if (isGroup && headAvatar && typeof data.color === "string") {
            if (GROUP_COLORS.has(data.color)) headAvatar.dataset.color = data.color;
            else delete headAvatar.dataset.color;
        }
        const count = document.querySelector("[data-member-count]");
        if (count) count.textContent = `${data.member_count} member${data.member_count === 1 ? "" : "s"}`;
        document.dispatchEvent(new CustomEvent("relay:room-updated", { detail: { ...data, initials } }));
    }

    function send(payload) {
        if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify(payload));
            return true;
        }
        showToast("Not connected yet. Your message is still in the box.");
        return false;
    }

    // Composer

    const composer = document.getElementById("composer");
    const input = document.getElementById("message");

    function autosize() {
        input.style.height = "auto";
        input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
    }
    input.addEventListener("input", autosize);

    let lastTypingSent = 0;
    input.addEventListener("input", () => {
        const now = Date.now();
        // A whisper is private: no typing frames in whisper mode, a whisper reply or a /whisper line.
        const quiet = whisper || (replyTarget && replyTarget.whisper) || /^[\s\u200b-\u200d\ufeff]*\//.test(input.value);
        if (!quiet && input.value.trim() && now - lastTypingSent > 2500 && socket && socket.readyState === WebSocket.OPEN) {
            lastTypingSent = now;
            socket.send(JSON.stringify({ type: "typing" }));
        }
    });

    // Autocomplete popovers. One listbox (#mention-list) above the composer
    // serves both "@" mentions and "/" commands; `popover` renders it, moves
    // the highlight (aria-activedescendant on the textarea) and closes it.
    // The caller keeps what the items mean and what picking one does.
    //
    // Mentions: typing "@" (not right after a letter, digit or underscore)
    // and the start of a username or name opens a list of matching members
    // (not you), at most 8. Commands: "/" as the first character lists the
    // slash commands. Up and Down move, Enter or Tab picks, Escape closes;
    // while a list is open those keys do nothing else (no send, no
    // edit-last, no cancelling the reply). A click or tap picks.

    const POPOVER_MAX = 8;
    const MENTION_MAX = POPOVER_MAX;
    const popoverList = document.getElementById("mention-list");
    const popover = (() => {
        let count = 0;
        let active = 0;
        const optionId = (i) => `mention-option-${i}`;
        const paint = () => {
            [...popoverList.children].forEach((option, i) => option.setAttribute("aria-selected", String(i === active)));
            input.setAttribute("aria-activedescendant", optionId(active));
            popoverList.children[active]?.scrollIntoView({ block: "nearest" });
        };
        return {
            // `build(option, item)` fills one <li> with text nodes and spans.
            show(items, current, build, label) {
                popoverList.setAttribute("aria-label", label);
                const options = items.map((item, i) => {
                    const option = document.createElement("li");
                    option.className = "mention-option";
                    option.id = optionId(i);
                    option.setAttribute("role", "option");
                    option.setAttribute("aria-selected", String(i === current));
                    build(option, item);
                    return option;
                });
                popoverList.replaceChildren(...options);
                popoverList.hidden = false;
                count = items.length;
                active = current;
                paint();
            },
            move(step) {
                active = (active + step + count) % count;
                paint();
                return active;
            },
            hide() {
                popoverList.hidden = true;
                popoverList.replaceChildren();
                count = 0;
                input.removeAttribute("aria-activedescendant");
            },
            indexOf(target) {
                const option = target.closest(".mention-option");
                return option ? [...popoverList.children].indexOf(option) : -1;
            },
        };
    })();

    // Polite status: how many match, said when the list opens or the
    // count changes (not on every arrow move); cleared when it closes.
    const mentionStatus = document.getElementById("mention-status");
    function sayMention(text) {
        if (mentionStatus && mentionStatus.textContent !== text) mentionStatus.textContent = text;
    }
    const matchText = (n) =>
        `${n} ${n === 1 ? "person matches" : "people match"}. Up and down to choose, Enter to insert.`;
    // [{username, name, initials}], current members sorted by name.
    let members = (readJSON("room-member-list") || []).filter((m) => m && typeof m.username === "string");
    // Members joined or left (inbox.js, from room_changed): keep who is
    // still here; newcomers have only a username until the next load.
    document.addEventListener("relay:room-members", (event) => {
        if (event.detail.room !== roomId || !Array.isArray(event.detail.usernames)) return;
        const known = new Map(members.map((m) => [m.username, m]));
        members = event.detail.usernames
            .map((u) => known.get(u) || { username: u, name: u, initials: initialsOf(u) })
            .sort((a, b) => a.name.localeCompare(b.name));
        if (mention) refreshMention();
        pruneWhisper();
    });

    let mention = null; // { start, end, query, items, active } while open
    let dismissed = null; // "start:query" of a token you closed with Escape
    let slash = null; // { mode, query, items, active } while open
    let slashDismissed = null; // the composer text you closed the command list on
    let whisper = null; // { users: [{username, name}] } while in whisper mode (this room only)
    // Whispers sent and not yet echoed or refused, oldest first (the socket answers in order):
    // { raw, content, users, chip, fromChip, reply }. Echoed: the chip may turn on. Refused: the text comes back.
    const pendingWhisper = [];
    const WHISPER_ERROR = /whisper|same people|normal message|people in this chat/i;

    // The "@token" the caret is in or right after, or null. A token takes
    // the server's username characters (letters, digits, _ . + - and @ for
    // admin-made names) and any Unicode letter or digit, so display names in
    // any script can be searched. In "@@maya" the part after the last "@"
    // is tried too.
    const TOKEN_BEFORE = /(?<![\p{L}\p{N}_])@([\p{L}\p{N}_.+\-@]*)$/u;
    const TOKEN_AFTER = /^[\p{L}\p{N}_.+\-@]*/u;
    function tokenAtCaret() {
        if (input.selectionStart !== input.selectionEnd) return null;
        const caret = input.selectionStart;
        const match = TOKEN_BEFORE.exec(input.value.slice(0, caret));
        if (!match) return null;
        const end = caret + TOKEN_AFTER.exec(input.value.slice(caret))[0].length;
        const token = { start: match.index, end, query: match[1].toLowerCase() };
        const inner = match[1].lastIndexOf("@");
        if (inner !== -1 && !matchMembers(token.query).length) {
            return { start: match.index + 1 + inner, end, query: match[1].slice(inner + 1).toLowerCase() };
        }
        return token;
    }

    // Username prefix matches first, then display-name matches (the whole
    // name, any word of it, or any part of a hyphenated word), lowercased.
    const nameWords = (name) => {
        const words = name.split(PY_WHITESPACE).filter(Boolean);
        return [...words, ...words.flatMap((w) => (w.includes("-") ? w.split("-").filter(Boolean) : []))];
    };
    function matchMembers(query) {
        const byUser = [];
        const byName = [];
        for (const m of members) {
            if (m.username === me) continue;
            // In whisper mode a mention can only be of someone who gets the whisper.
            if (whisper && !whisper.users.some((u) => u.username === m.username)) continue;
            const name = (m.name || "").toLowerCase();
            if (m.username.toLowerCase().startsWith(query)) byUser.push(m);
            else if (name.startsWith(query) || nameWords(name).some((w) => w.startsWith(query))) byName.push(m);
        }
        return [...byUser, ...byName].slice(0, MENTION_MAX);
    }

    // A person row: avatar, name and @handle (mentions and /invite).
    function buildPersonOption(option, person) {
        option.dataset.username = person.username;
        const avatar = document.createElement("span");
        avatar.className = "avatar mention-option__avatar";
        avatar.setAttribute("aria-hidden", "true");
        avatar.textContent = person.initials || initialsOf(person.name || person.username);
        const name = document.createElement("span");
        name.className = "mention-option__name";
        name.textContent = person.name || person.username;
        const handle = document.createElement("span");
        handle.className = "mention-option__handle";
        handle.textContent = `@${person.username}`;
        option.append(avatar, name, " ", handle);
    }

    function renderMention(previousCount) {
        popover.show(mention.items, mention.active, buildPersonOption, "Mention someone");
        if (previousCount !== mention.items.length) sayMention(matchText(mention.items.length));
        renderHint();
    }

    // `say`: what the status says after closing ("No one matches" when
    // typing narrowed the list to nobody); otherwise it is cleared.
    function closeMention({ say = "" } = {}) {
        if (!mention) {
            if (!say && !slash) sayMention(""); // a "No one matches" stays while you type on
            return;
        }
        mention = null;
        popover.hide();
        sayMention(say);
        renderHint();
    }

    // /invite @name: the composer belongs to the command's people list.
    const inviting = () => !isDirect && /^\/invite[ \t]/i.test(input.value);

    // Open, update or close the list for where the caret is now.
    function refreshMention() {
        const token = inviting() ? null : tokenAtCaret();
        if (!token || dismissed === `${token.start}:${token.query}`) return closeMention();
        const items = matchMembers(token.query);
        if (!items.length) return closeMention({ say: "No one matches" });
        const previousCount = mention ? mention.items.length : null;
        const keep = mention && mention.start === token.start ? mention.items[mention.active]?.username : null;
        const active = Math.max(0, items.findIndex((m) => m.username === keep));
        mention = { ...token, items, active };
        renderMention(previousCount);
    }

    // Replace the typed token with "@username " (one space, unless one
    // follows already), keeping undo where the browser supports it.
    function pickMention(index) {
        const picked = mention && mention.items[index];
        if (!picked) return;
        const { start, end } = mention;
        closeMention();
        const spaced = /^\s/.test(input.value.slice(end));
        const text = `@${picked.username}${spaced ? "" : " "}`;
        input.focus();
        input.setSelectionRange(start, end);
        let done = false;
        try {
            done = document.execCommand("insertText", false, text);
        } catch (error) {
            console.warn("Relay: insertText failed: %s", String(error));
        }
        if (!done || input.value.slice(start, start + text.length) !== text) {
            input.setRangeText(text, start, end, "end");
        }
        const caret = start + text.length + (spaced ? 1 : 0);
        input.setSelectionRange(caret, caret);
        dismissed = null;
        closeMention();
        autosize();
    }

    // Slash commands. "/" as the first character of the composer lists them
    // (group-only ones are left out of direct chats); "/invite " then lists
    // people who are not members yet. Picking /clear or /leave runs it, /me
    // and /invite put their name in the composer for you to finish. A
    // "/word" that is not a command is sent as plain text.

    const COMMANDS = [
        { name: "clear", usage: "/clear", desc: "Clear history for you", takesText: false },
        { name: "invite", usage: "/invite @name", desc: "Add someone to this group", takesText: true, groupOnly: true },
        { name: "leave", usage: "/leave", desc: "Leave this group", takesText: false, groupOnly: true },
        { name: "me", usage: "/me text", desc: "", takesText: true },
        { name: "whisper", usage: "/whisper @name text", desc: "Message some people privately", takesText: true, groupOnly: true },
    ];
    const availableCommands = () => COMMANDS.filter((c) => !c.groupOnly || !isDirect);
    const commandsText = (n) => `${n} ${n === 1 ? "command" : "commands"}. Up and down to choose, Enter to select.`;
    let peopleTimer = null;
    let peopleSeq = 0; // answers to an older query are dropped

    function slashContext() {
        if (input.selectionStart !== input.selectionEnd) return null;
        const value = input.value;
        let match = /^\/(\S*)$/.exec(value);
        if (match) return { mode: "commands", query: match[1].toLowerCase() };
        match = /^\/invite[ \t]+@?(\S*)$/i.exec(value);
        if (match && !isDirect) return { mode: "people", query: match[1] };
        return null;
    }

    function buildSlashOption(option, item) {
        if (item.username !== undefined) return buildPersonOption(option, item);
        option.dataset.command = item.name;
        const myName = members.find((m) => m.username === me)?.name || me;
        const usage = document.createElement("span");
        usage.className = "mention-option__name slash-option__usage";
        usage.textContent = item.usage;
        const desc = document.createElement("span");
        desc.className = "slash-option__desc";
        desc.textContent = item.name === "me" ? `Send an action, like \u201c* ${myName} waves\u201d` : item.desc;
        option.append(usage, " ", desc);
    }

    function showSlash(context, items) {
        const previousCount = slash ? slash.items.length : null;
        const keep = slash && slash.mode === context.mode ? slash.items[slash.active] : null;
        const active = Math.max(0, items.findIndex((item) => keep && (item.name || item.username) === (keep.name || keep.username)));
        slash = { ...context, items, active };
        popover.show(items, active, buildSlashOption, context.mode === "commands" ? "Commands" : "Invite someone");
        if (previousCount !== items.length) {
            sayMention(context.mode === "commands" ? commandsText(items.length) : matchText(items.length).replace("insert", "invite"));
        }
        renderHint();
    }

    function closeSlash({ say = "" } = {}) {
        peopleSeq += 1;
        clearTimeout(peopleTimer);
        if (!slash) {
            if (say) sayMention(say);
            return;
        }
        slash = null;
        if (!mention) popover.hide();
        sayMention(say);
        renderHint();
    }

    function refreshSlash() {
        clearTimeout(peopleTimer);
        const context = slashContext();
        if (!context || slashDismissed === input.value) return closeSlash();
        if (context.mode === "commands") {
            peopleSeq += 1;
            const items = availableCommands().filter((c) => c.name.startsWith(context.query));
            if (!items.length) return closeSlash();
            showSlash(context, items);
            return;
        }
        if (!context.query) return closeSlash({ say: "Type a name to find someone to invite." });
        const seq = (peopleSeq += 1);
        peopleTimer = setTimeout(() => findInvitable(context, seq), 150);
    }

    async function findInvitable(context, seq) {
        try {
            const response = await fetch(`/chat/people/?q=${encodeURIComponent(context.query)}`, {
                credentials: "same-origin",
                headers: { Accept: "application/json" },
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const found = (await response.json()).results;
            if (seq !== peopleSeq) return; // typed on since
            const here = new Set(members.map((m) => m.username));
            const items = (Array.isArray(found) ? found : []).filter((p) => p && !here.has(p.username)).slice(0, POPOVER_MAX);
            if (!items.length) return closeSlash({ say: "No one to invite matches" });
            showSlash(context, items);
        } catch (error) {
            console.warn("Relay: people search failed (/invite): %s", String(error));
            if (seq !== peopleSeq) return;
            closeSlash();
            showToast("Couldn’t search people right now. Try again.");
        }
    }

    const setComposer = (text) => {
        input.value = text;
        input.setSelectionRange(text.length, text.length);
        autosize();
    };

    function runCommand(name, arg = "") {
        if (name === "clear") openClear(input);
        else if (name === "leave") document.dispatchEvent(new CustomEvent("relay:group-command", { detail: { command: "leave", room: roomId } }));
        else if (name === "invite") {
            document.dispatchEvent(
                new CustomEvent("relay:group-command", { detail: { command: "invite", room: roomId, username: arg.replace(/^@/, "") } })
            );
        }
    }

    function pickSlash(index) {
        const picked = slash && slash.items[index];
        if (!picked) return;
        const mode = slash.mode;
        closeSlash();
        if (mode === "people") {
            setComposer("");
            runCommand("invite", picked.username);
        } else if (picked.takesText) {
            setComposer(`/${picked.name} `);
            slashDismissed = null;
            refreshSlash();
        } else {
            setComposer("");
            runCommand(picked.name);
        }
        input.focus();
    }

    // The command a sent line names, or null (then it is plain text).
    // /clear and /leave take no words; /invite and /me need some.
    function parseCommand(text) {
        const match = /^\/([A-Za-z]+)(?:\s+([\s\S]*))?$/.exec(text);
        if (!match) return null;
        const name = match[1].toLowerCase();
        const command = availableCommands().find((c) => c.name === name);
        const arg = (match[2] || "").trim();
        if (!command || (!command.takesText && arg)) return null;
        return { name, arg };
    }

    const pickActive = () => (mention ? pickMention(mention.active) : pickSlash(slash.active));

    // A textarea can't take role="combobox" (so not aria-expanded either);
    // aria-activedescendant makes screen readers read the active option.
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-controls", "mention-list");

    input.addEventListener("input", () => {
        dismissed = null;
        slashDismissed = null;
        refreshMention();
        refreshSlash();
    });
    // The caret moved without typing (arrows, a click): follow it.
    const followCaret = () => {
        refreshMention();
        refreshSlash();
    };
    input.addEventListener("keyup", (event) => {
        if (["ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"].includes(event.key)) followCaret();
    });
    input.addEventListener("click", followCaret);
    input.addEventListener("blur", () => {
        closeMention();
        closeSlash();
    });

    // Capture: runs before the composer's own keys (send, edit last,
    // cancel reply), which an open list takes over.
    composer.addEventListener(
        "keydown",
        (event) => {
            if ((!mention && !slash) || event.target !== input || event.isComposing) return;
            if (event.altKey || event.ctrlKey || event.metaKey) {
                // Ctrl/Cmd/Alt+Enter sends as usual; the list goes first.
                if (event.key === "Enter") {
                    closeMention();
                    closeSlash();
                }
                return;
            }
            let handled = true;
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                const step = event.key === "ArrowDown" ? 1 : -1;
                const index = popover.move(step);
                if (mention) mention.active = index;
                else slash.active = index;
            } else if ((event.key === "Enter" && !event.shiftKey) || (event.key === "Tab" && !event.shiftKey)) pickActive();
            else if (event.key === "Escape") {
                if (mention) {
                    dismissed = `${mention.start}:${mention.query}`;
                    closeMention();
                } else {
                    slashDismissed = input.value;
                    closeSlash();
                }
            } else handled = false;
            if (!handled) return;
            event.preventDefault();
            event.stopPropagation();
        },
        true
    );
    // Keep focus in the textarea; the click picks.
    popoverList.addEventListener("mousedown", (event) => event.preventDefault());
    popoverList.addEventListener("click", (event) => {
        const index = popover.indexOf(event.target);
        if (index === -1 || (!mention && !slash)) return;
        if (mention) pickMention(index);
        else pickSlash(index);
    });

    // Replying: the bar above the composer says to whom; sending clears it.

    const replyBar = document.getElementById("reply-bar");
    const replyName = replyBar.querySelector("[data-reply-name]");
    const replyExcerpt = replyBar.querySelector("[data-reply-excerpt]");
    const replyStatus = document.getElementById("reply-status");
    const hint = composer.querySelector(".composer__hint");
    let basePlaceholder = input.placeholder;
    const baseHint = hint ? hint.textContent : "";
    let replyTarget = null; // { id, name, excerpt } while replying
    // A reply just sent: if the server refuses it, its text and target come back.
    let pendingReply = null;

    // The composer hint follows what the keys do now: the mention list,
    // a reply being written, or plain sending.
    function renderHint() {
        if (!hint) return;
        const text = mention
            ? "\u2191\u2193 choose \u00b7 \u21b5 insert \u00b7 Esc close"
            : slash
              ? "\u2191\u2193 choose \u00b7 \u21b5 select \u00b7 Esc close"
              : replyTarget
              ? "Esc cancel reply \u00b7 Shift \u21b5 new line"
              : whisper
              ? "Esc stop whispering \u00b7 Shift \u21b5 new line"
              : baseHint;
        if (hint.textContent !== text) hint.textContent = text;
    }

    function announce(text) {
        // Clear first so the same words are read again.
        replyStatus.textContent = "";
        setTimeout(() => { replyStatus.textContent = text; }, 50);
    }

    // Showing or hiding the bar shrinks or grows the transcript; keep the
    // newest message in view if you were at the bottom.
    function toggleBar(show) {
        const stick = nearBottom();
        replyBar.hidden = !show;
        if (stick) scrollToEnd();
    }

    const replyPrefix = replyBar.querySelector("[data-reply-prefix]");
    const whisperChip = document.querySelector("[data-whisper-chip]");
    const whisperNamesEl = whisperChip && whisperChip.querySelector("[data-whisper-names]");

    function renderPlaceholder() {
        input.placeholder = replyTarget
            ? `${replyTarget.whisper ? "Whisper reply to" : "Reply to"} ${replyTarget.name}`
            : whisper
              ? `Whisper to ${whisper.users.map(whoName).join(", ")}`
              : basePlaceholder;
    }

    function setReply(data, { announce: say = true, focus = true } = {}) {
        const whispered = isWhisper(data);
        // A reply to a whisper is a whisper to the same people: say who.
        const name = whispered ? whisperAudience(data).join(", ") || "yourself" : data.user === me ? "yourself" : data.name || data.user;
        replyTarget = { id: data.id, user: data.user, name, excerpt: excerptOf(data.message), whisper: whispered };
        replyName.textContent = name;
        replyExcerpt.textContent = replyTarget.excerpt;
        if (replyPrefix) replyPrefix.textContent = whispered ? "Whisper reply to" : "Replying to";
        replyBar.classList.toggle("reply-bar--whisper", whispered);
        renderPlaceholder();
        renderHint();
        toggleBar(true);
        if (say) announce(`${whispered ? "Whisper reply to" : "Replying to"} ${name}`);
        if (focus) input.focus();
    }

    function cancelReply({ announce: say = true, focus = true } = {}) {
        if (!replyTarget) return;
        replyTarget = null;
        toggleBar(false);
        replyName.textContent = "";
        replyExcerpt.textContent = "";
        if (replyPrefix) replyPrefix.textContent = "Replying to";
        replyBar.classList.remove("reply-bar--whisper");
        renderPlaceholder();
        renderHint();
        if (say) announce("Reply cancelled");
        if (focus) input.focus();
    }

    // Whisper mode: a chip above the composer says who normal text goes to,
    // until you close it. It lives in memory, for this room only.
    function showWhisper(users, { say = true } = {}) {
        const stick = nearBottom();
        users = [...users].sort((a, b) => whoName(a).localeCompare(whoName(b)));
        whisper = { users };
        whisperNamesEl.textContent = users.map(whoName).join(", ");
        whisperChip.hidden = false;
        renderPlaceholder();
        renderHint();
        if (stick) scrollToEnd();
        if (say) announce(`Whispering to ${users.map(whoName).join(", ")}`);
    }

    function stopWhisper({ say = true, focus = true } = {}) {
        if (!whisper) return;
        const stick = nearBottom();
        whisper = null;
        whisperChip.hidden = true;
        whisperNamesEl.textContent = "";
        renderPlaceholder();
        renderHint();
        if (stick) scrollToEnd();
        if (say) announce("Stopped whispering");
        if (focus) input.focus();
    }

    // Someone left: they no longer get the whisper.
    function pruneWhisper() {
        if (!whisper) return;
        const here = new Set(members.map((m) => m.username));
        const users = whisper.users.filter((u) => here.has(u.username));
        if (users.length === whisper.users.length) return;
        if (users.length) showWhisper(users, { say: false });
        else stopWhisper({ focus: false });
    }

    function expectWhisper(entry) {
        pendingWhisper.push(entry);
        if (pendingWhisper.length > 20) pendingWhisper.shift();
    }

    // Your own whisper came back: only now does a /whisper turn the chip on.
    function whisperEchoed(data) {
        const i = pendingWhisper.findIndex((e) => e.content === data.message);
        if (i === -1) return;
        const [entry] = pendingWhisper.splice(i, 1);
        if (entry.chip) showWhisper(entry.users, { say: false });
    }

    // The server refused the oldest whisper still waiting: its text (and the
    // message it replied to) come back, unless you've started something else.
    // A refusal about the people ends whisper mode.
    function restorePendingWhisper(refusal = false) {
        const entry = pendingWhisper.shift();
        if (!entry) return;
        if (refusal && entry.fromChip) stopWhisper({ say: false, focus: false });
        if (input.value.trim() !== "") return;
        closeMention();
        setComposer(entry.raw);
        const original = entry.reply && messages.find((m) => m.id === entry.reply);
        if (original && actionable(original) && !replyTarget) setReply(original, { announce: false, focus: false });
    }

    // "@a @b rest" after /whisper: who, and what is left. Names are matched
    // to members (not you) by username, any case, ignoring closing punctuation.
    function parseWhisper(arg) {
        let rest = arg.trim();
        const handles = [];
        for (;;) {
            const match = /^@(\S+)(?:\s+|$)/.exec(rest);
            if (!match) break;
            handles.push(match[1]);
            rest = rest.slice(match[0].length);
        }
        const users = [];
        for (const handle of handles) {
            const lower = handle.toLowerCase();
            const found =
                members.find((m) => m.username.toLowerCase() === lower) ||
                members.find((m) => m.username.toLowerCase() === lower.replace(/[.,;:!?]+$/, ""));
            if (!found) return { error: `@${handle} isn\u2019t in this chat. Pick someone from the list after @.` };
            if (found.username === me) return { error: "You can\u2019t whisper to yourself. Pick someone else." };
            if (!users.some((u) => u.username === found.username)) users.push({ username: found.username, name: found.name || found.username });
        }
        if (!users.length) return { error: "Say who to whisper to, like /whisper @name your message." };
        if (users.length >= members.filter((m) => m.username !== me).length) {
            return { error: "That\u2019s everyone here. Pick fewer people, or send it as a normal message." };
        }
        return { users, rest: rest.trim() };
    }

    // "/whisper @a @b text": send it (the chip follows once it is delivered);
    // with no text, just start whisper mode. "/whisper @a /me waves" is an
    // action. A refusal here leaves the typed line in the box.
    function whisperCommand(arg, raw) {
        const refuse = (text) => showToast(text, { error: true });
        if (isDirect) return refuse("Whispers are for groups. Just send it as a normal message.");
        // A reply to a whisper already goes to the same people: typed names would be ignored.
        if (replyTarget && replyTarget.whisper) return refuse("Replies to a whisper go to the same people.");
        const parsed = parseWhisper(arg);
        if (parsed.error) return refuse(parsed.error);
        const { users, rest } = parsed;
        const names = users.map((u) => u.username);
        if (!rest) {
            showWhisper(users);
            setComposer("");
            input.focus();
            return;
        }
        const action = /^\/me(?:\s+([\s\S]*))?$/i.exec(rest);
        if (action && !action[1]?.trim()) return refuse("Add some words after /me.");
        // Replying to a whisper keeps its own audience: the server sets it.
        const payload = { type: "save_message", message: action ? action[1].trim() : rest };
        if (action) payload.kind = "action";
        const replying = replyTarget && !action ? replyTarget : null;
        if (replying) payload.reply_to = replying.id;
        if (!(replying && replying.whisper)) payload.whisper_to = names;
        if (replyTarget && action) {
            cancelReply({ announce: false, focus: false });
            showToast("/me can\u2019t be a reply.");
        }
        if (send(payload)) {
            expectWhisper({ raw, content: payload.message, users, chip: !!payload.whisper_to, fromChip: false, reply: replying ? replying.id : null });
            setComposer("");
            cancelReply({ announce: false, focus: false });
        }
        input.focus();
    }

    if (whisperChip) {
        whisperChip.querySelector("[data-whisper-close]").addEventListener("click", () => stopWhisper());
    }

    // The server refused the reply you sent: put its text and target back,
    // unless you've started writing something else.
    function restorePendingReply() {
        if (!pendingReply) return;
        const { text, target } = pendingReply;
        pendingReply = null;
        if (input.value.trim() !== "") return;
        closeMention();
        input.value = text;
        autosize();
        const original = messages.find((m) => m.id === target.id);
        if (original && actionable(original)) setReply(original, { announce: false, focus: false });
        else cancelReply({ announce: false, focus: false });
    }

    replyBar.querySelector("[data-reply-cancel]").addEventListener("click", () => cancelReply());

    composer.addEventListener("submit", (event) => {
        event.preventDefault();
        const typed = input.value.trim();
        if (!typed) return;
        closeMention();
        closeSlash();
        // Anything that starts like /whisper (even "/whisper@a" or after
        // zero-width characters) is the command, never a plain message.
        const probe = typed.replace(/^[\s\u200b-\u200d\ufeff]+/, "");
        if (/^\/whisper/i.test(probe)) {
            whisperCommand(probe.slice(8), typed);
            return;
        }
        // "//text" sends "/text": the way to start a message with a slash.
        const escaped = typed.startsWith("//");
        const text = escaped ? typed.slice(1) : typed;
        const command = escaped ? null : parseCommand(text);
        const groupOnly = escaped ? null : /^\/(invite|leave)(\s|$)/i.exec(text);
        const slashWord = escaped ? null : /^\/([A-Za-z][\w-]*)/.exec(text);
        if (slashWord && !command && !groupOnly) {
            const known = COMMANDS.some((c) => c.name === slashWord[1].toLowerCase());
            showToast(
                known
                    ? `/${slashWord[1].toLowerCase()} doesn\u2019t take any words. Send it on its own.`
                    : `Unknown command /${slashWord[1]}. Start with // to send it as text.`,
                { error: true }
            );
            return;
        }
        if (!command && isDirect && groupOnly) {
            showToast(`/${groupOnly[1].toLowerCase()} works in groups only.`, { error: true });
            return;
        }
        if (command && command.name !== "me") {
            if (command.name === "invite" && !command.arg) {
                showToast("Say who to invite, like /invite @name.");
                return;
            }
            setComposer("");
            runCommand(command.name, command.arg);
            input.focus();
            return;
        }
        if (command) {
            // "/me waves": an action, sent without the "/me ". It can't be a reply.
            if (!command.arg) {
                showToast("Add some words after /me.");
                return;
            }
            if (replyTarget) {
                cancelReply({ announce: false, focus: false });
                showToast("/me can\u2019t be a reply.");
            }
            const action = { type: "save_message", message: command.arg, kind: "action" };
            if (whisper) action.whisper_to = whisper.users.map((u) => u.username);
            if (send(action)) {
                if (whisper) expectWhisper({ raw: text, content: command.arg, users: whisper.users, chip: false, fromChip: true, reply: null });
                input.value = "";
                autosize();
            }
            input.focus();
            return;
        }
        const payload = { type: "save_message", message: text };
        if (replyTarget) payload.reply_to = replyTarget.id;
        // Whisper mode sends to its people; a reply to a whisper goes to that whisper's own people (the server sets them).
        if (whisper && !(replyTarget && replyTarget.whisper)) payload.whisper_to = whisper.users.map((u) => u.username);
        if (send(payload)) {
            if (payload.whisper_to) expectWhisper({ raw: text, content: text, users: whisper.users, chip: false, fromChip: true, reply: replyTarget ? replyTarget.id : null });
            // A plain send keeps an earlier reply's pending state, so if that
            // reply is refused its text still comes back.
            if (replyTarget) pendingReply = { text, target: replyTarget };
            input.value = "";
            autosize();
            cancelReply({ announce: false, focus: false });
        }
        input.focus();
    });

    // Escape in the composer cancels a reply (details.js leaves it to us).
    // The mention list, then an open dialog or menu, take Escape first.
    const overlayOpen = () =>
        !!document.querySelector(
            ".mention-list:not([hidden]), dialog[open], details[data-popover][open], .reaction-picker, button.reaction:focus .reaction__tip:not([hidden])"
        );
    composer.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || event.isComposing || overlayOpen()) return;
        if (replyTarget) {
            event.preventDefault();
            cancelReply();
        } else if (whisper && input.value === "") {
            // The chip goes when the composer is empty and no reply is open.
            event.preventDefault();
            stopWhisper();
        }
    });
    replyBar.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || !replyTarget || overlayOpen()) return;
        event.preventDefault();
        cancelReply();
    });

    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            composer.requestSubmit();
        }
    });

    // Edit and delete your own messages

    function startEdit(row) {
        const data = messages.find((m) => m.id === row.dataset.id);
        if (!data || data.deleted || row.querySelector(".msg__edit")) return;
        const text = row.querySelector(".msg__text");
        const actions = row.querySelector(".msg__actions");
        text.hidden = true;
        if (actions) actions.hidden = true;

        const form = document.createElement("form");
        form.className = "msg__edit";
        const area = document.createElement("textarea");
        area.className = "input msg__edit-input";
        area.value = data.message;
        area.rows = Math.min(6, data.message.split("\n").length);
        area.maxLength = 4000;
        area.setAttribute("aria-label", "Edit message");
        const save = document.createElement("button");
        save.type = "submit";
        save.className = "btn btn--primary btn--sm";
        save.textContent = "Save";
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "btn btn--ghost btn--sm";
        cancel.textContent = "Cancel";
        const hint = document.createElement("span");
        hint.className = "msg__edit-hint";
        hint.textContent = "Enter to save · Esc to cancel";
        form.append(area, save, cancel, hint);
        text.after(form);
        form.scrollIntoView({ block: "nearest" });
        area.focus();
        area.setSelectionRange(area.value.length, area.value.length);

        const finish = () => {
            form.remove();
            text.hidden = false;
            if (actions) actions.hidden = false;
        };
        cancel.addEventListener("click", () => { finish(); input.focus(); });
        area.addEventListener("keydown", (event) => {
            if (event.key === "Escape") { event.preventDefault(); finish(); input.focus(); }
            if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); }
        });
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            const value = area.value.trim();
            if (!value) return showToast("Message cannot be empty. Use Delete to remove it.");
            if (value === data.message || send({ type: "edit_message", id: data.id, message: value })) finish();
            input.focus();
        });
    }

    const deleteDialog = document.getElementById("delete-dialog");
    let pendingDelete = null;
    const touchOnly = window.matchMedia("(hover: none)");
    function selectRow(row) {
        for (const other of transcript.querySelectorAll(".msg.is-selected")) {
            if (other !== row) other.classList.remove("is-selected");
        }
        if (row) row.classList.toggle("is-selected");
    }

    transcript.addEventListener("click", (event) => {
        const quote = event.target.closest("button.msg__quote");
        if (quote) {
            selectRow(null);
            jumpTo(quote.dataset.replyTo, quote);
            return;
        }
        // Reactions: a chip toggles yours; a picker option toggles it and
        // closes the picker. Neither selects or deselects the row.
        const chip = event.target.closest("button.reaction");
        if (chip) {
            toggleReaction(chip.closest(".msg[data-id]").dataset.id, chip.dataset.reaction);
            return;
        }
        const option = event.target.closest(".reaction-picker__option");
        if (option) {
            const id = picker?.row.dataset.id;
            closePicker();
            if (id) toggleReaction(id, option.dataset.pick);
            return;
        }
        if (event.target.closest(".reaction-picker, .msg__reactions")) return;
        const button = event.target.closest(".msg__action");
        if (!button) {
            // Touch screens: tap a message to show its actions.
            if (!touchOnly.matches || event.target.closest(".msg__edit")) return;
            const row = event.target.closest(".msg:not(.msg--system)");
            selectRow(row && row.querySelector(".msg__actions") ? row : null);
            return;
        }
        const row = button.closest(".msg");
        // React keeps a selected row's bar (touch) open; its picker opens there.
        if (button.dataset.action === "react") return openPicker(button);
        row.classList.remove("is-selected");
        if (button.dataset.action === "reply") {
            const data = messages.find((m) => m.id === row.dataset.id);
            if (data && actionable(data)) setReply(data);
        }
        if (button.dataset.action === "whisper") {
            const data = messages.find((m) => m.id === row.dataset.id);
            if (data && actionable(data)) {
                if (whisper) stopWhisper({ say: false, focus: false });
                setComposer(`/whisper @${data.user} `);
                input.focus();
            }
        }
        if (button.dataset.action === "edit") startEdit(row);
        if (button.dataset.action === "delete") {
            pendingDelete = row.dataset.id;
            deleteDialog.returnValue = "";
            deleteDialog.showModal();
        }
    });
    deleteDialog.addEventListener("close", () => {
        if (deleteDialog.returnValue === "delete" && pendingDelete) {
            send({ type: "delete_message", id: pendingDelete });
        }
        pendingDelete = null;
        input.focus();
    });

    // Up arrow in an empty composer edits your last message.
    input.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowUp" || input.value !== "") return;
        const lastMine = [...messages].reverse().find((m) => m.user === me && !m.deleted && m.kind !== "system");
        if (!lastMine) return;
        const row = transcript.querySelector(`.msg[data-id="${CSS.escape(lastMine.id)}"]`);
        if (!row) return;
        event.preventDefault();
        row.scrollIntoView({ block: "nearest" });
        startEdit(row);
    });

    // Clear history, after confirmation

    // The button lives in the Details panel, which is loaded later, so
    // listen on the document.
    // "Also delete my messages for everyone" is off each time it opens.
    const dialog = document.getElementById("clear-dialog");
    const deleteMine = document.getElementById("clear-delete-mine");
    const clearConfirm = document.getElementById("clear-confirm");
    // Ticked: the button says what will happen and turns solid red.
    function syncClearButton() {
        const on = !!(deleteMine && deleteMine.checked);
        clearConfirm.textContent = on ? "Delete and clear" : "Clear history";
        clearConfirm.classList.toggle("btn--danger-solid", on);
    }
    if (deleteMine) deleteMine.addEventListener("change", syncClearButton);
    let clearOpener = null;
    function openClear(opener) {
        if (typeof dialog.showModal !== "function" || dialog.open) return;
        clearOpener = opener;
        dialog.returnValue = "";
        if (deleteMine) deleteMine.checked = false;
        syncClearButton();
        dialog.showModal();
    }
    document.addEventListener("click", (event) => {
        const button = event.target.closest("[data-clear-room]");
        if (button) openClear(button);
    });
    dialog.addEventListener("close", () => {
        if (dialog.returnValue === "clear") send({ type: "clear_room", delete_mine: !!(deleteMine && deleteMine.checked) });
        clearOpener?.focus();
    });

    // Arrived from a search result (?room=...&message=...): the server puts
    // the id on the chat root. Jump to it once the first page is in, then
    // drop it from the address so a reload doesn't jump again.
    const jumpId = document.querySelector(".chat")?.dataset.jumpMessage;
    if (jumpId) {
        filled
            .then(() => jumpTo(jumpId))
            .catch((error) => console.warn("Relay: couldn't jump to the found message: %s", String(error)))
            .finally(() => {
                try {
                    const url = new URL(window.location.href);
                    url.searchParams.delete("message");
                    window.history.replaceState(window.history.state, "", url);
                } catch (error) {
                    console.warn("Relay: couldn't tidy the address: %s", String(error));
                }
            });
    } else {
        // An invalid ?message= is dropped from the address too.
        try {
            const url = new URL(window.location.href);
            if (url.searchParams.has("message")) {
                url.searchParams.delete("message");
                window.history.replaceState(window.history.state, "", url);
            }
        } catch (error) {
            console.warn("Relay: couldn't tidy the address: %s", String(error));
        }
        if (window.matchMedia("(min-width: 600px)").matches) input.focus();
    }
})();
