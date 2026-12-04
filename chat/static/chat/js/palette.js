// Command palette: Ctrl+K or Cmd+K (or a button marked data-palette-open)
// opens one search over your chats, people and messages. Everything from the
// server is inserted as text; the search term is highlighted by splitting
// text nodes, never by building HTML.

(() => {
    "use strict";

    const dialog = document.getElementById("palette");
    if (!dialog || typeof dialog.showModal !== "function") return;

    const input = document.getElementById("palette-input");
    const list = document.getElementById("palette-list");
    const note = document.getElementById("palette-note");
    const status = document.getElementById("palette-status");
    const roomEl = document.getElementById("room-id");
    const currentRoom = roomEl ? JSON.parse(roomEl.textContent) : null;

    const DEBOUNCE_MS = 250;
    const MIN_MESSAGE_CHARS = 2;
    const CHATS_SHOWN = 6;
    const PEOPLE_SHOWN = 5;

    const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
    const dayFormat = new Intl.DateTimeFormat(undefined, { weekday: "short" });
    const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
    function shortWhen(iso) {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return "";
        const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
        const ago = Math.round((start(new Date()) - start(date)) / 86400000);
        if (ago === 0) return timeFormat.format(date);
        return ago < 7 ? dayFormat.format(date) : dateFormat.format(date);
    }

    // The shortcut shown next to "Find a chat".
    const isApple = /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || "");
    for (const hint of document.querySelectorAll("[data-palette-hint]")) {
        hint.textContent = isApple ? "⌘K" : "Ctrl K";
        hint.hidden = false;
    }

    // State: sections are { key, label, rows: [{ key, build, run }] } and
    // `options` is every row in order, for the arrow keys.
    let chats = [];
    let people = null; // null until a search answers
    let messages = null;
    let problem = ""; // what to say when a search failed
    let options = [];
    let active = 0;
    let activeKey = null;
    let timer = null;
    let seq = 0; // answers to an older query are dropped
    let opener = null;
    let busy = false;

    // Text nodes and <mark> around each match of `query`, never HTML.
    let patternFor = { needle: null, pattern: null };
    function highlight(text, query) {
        const out = document.createDocumentFragment();
        const needle = query.trim();
        if (!needle) {
            out.append(document.createTextNode(text));
            return out;
        }
        // One RegExp per query, not per row.
        if (patternFor.needle !== needle) {
            patternFor = { needle, pattern: new RegExp(needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi") };
        }
        const pattern = patternFor.pattern;
        let at = 0;
        for (const match of text.matchAll(pattern)) {
            if (!match[0]) continue;
            if (match.index > at) out.append(document.createTextNode(text.slice(at, match.index)));
            const mark = document.createElement("mark");
            mark.textContent = match[0];
            out.append(mark);
            at = match.index + match[0].length;
        }
        if (at < text.length) out.append(document.createTextNode(text.slice(at)));
        return out;
    }

    function avatar(initials, group, color = "") {
        const span = document.createElement("span");
        span.className = "avatar palette__avatar" + (group ? " room-link__avatar--group" : "");
        if (color) span.dataset.color = color;
        span.setAttribute("aria-hidden", "true");
        span.textContent = initials || "?";
        return span;
    }

    function rowBody(title, sub, aside) {
        const text = document.createElement("span");
        text.className = "palette__text";
        const strong = document.createElement("span");
        strong.className = "palette__title";
        const small = document.createElement("span");
        small.className = "palette__sub";
        if (typeof title === "string") strong.textContent = title;
        else strong.append(title);
        if (typeof sub === "string") small.textContent = sub;
        else small.append(sub);
        text.append(strong, small);
        const end = document.createElement("span");
        end.className = "palette__aside";
        if (aside) end.textContent = aside;
        return [text, end];
    }

    // Sources

    function chatRows(query) {
        const needle = query.trim().toLowerCase();
        const rows = [];
        for (const link of document.querySelectorAll("#room-list .room-link")) {
            const title = link.querySelector(".room-link__title")?.textContent.trim() || "";
            if (needle && !(link.dataset.title || title.toLowerCase()).includes(needle)) continue;
            const group = link.dataset.roomType === "group";
            const initials = link.querySelector(".room-link__avatar")?.textContent.trim() || "?";
            const color = link.querySelector(".room-link__avatar")?.dataset.color || "";
            rows.push({
                key: `chat:${link.dataset.roomId}`,
                username: link.dataset.username || "",
                label: title,
                build(el) {
                    const sub = group ? "Group" : link.dataset.username ? `@${link.dataset.username}` : "Direct chat";
                    el.append(avatar(initials, group, color), ...rowBody(highlight(title, query), sub, ""));
                },
                run: () => window.location.assign(link.href),
            });
            if (rows.length >= CHATS_SHOWN) break;
        }
        return rows;
    }

    function personRows(query, found) {
        const rows = [];
        // Someone whose chat is already listed under Chats isn't listed twice.
        const inChats = new Set(chats.map((c) => c.username).filter(Boolean));
        for (const person of found.filter((p) => !inChats.has(p.username)).slice(0, PEOPLE_SHOWN)) {
            rows.push({
                key: `person:${person.username}`,
                label: person.name,
                build(el) {
                    el.append(avatar(person.initials, false), ...rowBody(highlight(person.name, query), `@${person.username}`, ""));
                },
                run: () => openDirect(person.username),
            });
        }
        return rows;
    }

    // "Whisper to A, B" ("to you, B" as a recipient) for a whisper hit, else "".
    function whisperLabel(hit) {
        if (!Array.isArray(hit.whisper_to)) return "";
        let me = "";
        try {
            me = JSON.parse(document.getElementById("me")?.textContent || '""');
        } catch (error) {
            console.warn("Relay: couldn't read the signed-in user.", error);
        }
        const list = hit.whisper_to.filter((w) => w && typeof w.username === "string");
        const names = list.filter((w) => w.username !== me).map((w) => w.name || w.username);
        const parts = list.some((w) => w.username === me) ? ["you", ...names] : names;
        return parts.length ? `Whisper to ${parts.join(", ")}` : "Whisper";
    }

    function messageRows(query, found) {
        return found.map((hit) => {
            const whisper = whisperLabel(hit);
            return {
                key: `message:${hit.id}`,
                label: `${whisper ? `${whisper}, ` : ""}${hit.room.title}, ${hit.name}: ${hit.excerpt}`,
                build(el) {
                    let sub = highlight(hit.excerpt, query);
                    if (whisper) {
                        const tag = document.createElement("span");
                        tag.className = "palette__whisper";
                        tag.textContent = `${whisper}: `;
                        const wrap = document.createDocumentFragment();
                        wrap.append(tag, sub);
                        sub = wrap;
                    }
                    el.append(avatar(hit.initials, false), ...rowBody(`${hit.room.title} \u00b7 ${hit.name}`, sub, shortWhen(hit.created_at)));
                },
                run: () => {
                    if (currentRoom && hit.room.id === currentRoom) {
                        document.dispatchEvent(new CustomEvent("relay:jump-to", { detail: { room: currentRoom, id: hit.id } }));
                    } else {
                        window.location.assign(hit.url);
                    }
                },
            };
        });
    }

    // A person you have no chat with yet: start one (the server redirects
    // into it); with a chat already, open that.
    function openDirect(username) {
        const existing = document.querySelector(`#room-list .room-link[data-username="${CSS.escape(username)}"]`);
        if (existing) return window.location.assign(existing.href);
        const form = document.getElementById("direct-form");
        const field = document.getElementById("direct-username");
        if (!form || !field) return;
        field.value = username;
        form.submit();
    }

    // Rendering

    function render() {
        const query = input.value;
        const sections = [{ key: "chats", label: "Chats", rows: chats }];
        if (people && people.length) sections.push({ key: "people", label: "People", rows: people });
        if (messages && messages.length) sections.push({ key: "messages", label: "Messages", rows: messages });

        options = [];
        const items = [];
        for (const section of sections) {
            if (!section.rows.length) continue;
            const wrap = document.createElement("li");
            wrap.setAttribute("role", "presentation");
            const head = document.createElement("span");
            head.className = "palette__head";
            head.id = `palette-head-${section.key}`;
            head.textContent = section.label;
            const group = document.createElement("ul");
            group.className = "palette__group";
            group.setAttribute("role", "group");
            group.setAttribute("aria-labelledby", head.id);
            for (const row of section.rows) {
                const el = document.createElement("li");
                el.className = "palette__row";
                el.id = `palette-option-${options.length}`;
                el.setAttribute("role", "option");
                el.setAttribute("aria-selected", "false");
                el.setAttribute("aria-label", row.label);
                row.build(el);
                el.addEventListener("click", () => choose(row));
                options.push({ row, el });
                group.append(el);
            }
            wrap.append(head, group);
            items.push(wrap);
        }
        list.replaceChildren(...items);

        let index = options.findIndex((o) => o.row.key === activeKey);
        if (index === -1) index = 0;
        setActive(index, { scroll: false });

        let text = problem;
        if (!text && !options.length) text = query.trim() ? `No matches for \u201c${query.trim()}\u201d. Try a name or a word from the message.` : "No chats yet.";
        note.textContent = text;
        note.hidden = !text;
    }

    function setActive(index, { scroll = true } = {}) {
        active = options.length ? (index + options.length) % options.length : 0;
        options.forEach(({ el }, i) => el.setAttribute("aria-selected", String(i === active)));
        const current = options[active];
        activeKey = current ? current.row.key : null;
        if (current) {
            input.setAttribute("aria-activedescendant", current.el.id);
            if (scroll) current.el.scrollIntoView({ block: "nearest" });
        } else {
            input.removeAttribute("aria-activedescendant");
        }
    }

    function say(text) {
        if (status.textContent !== text) status.textContent = text;
    }

    // Searching

    async function fetchJSON(url) {
        const response = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } });
        if (response.status === 429) {
            const error = new Error("rate limited");
            error.rate = true;
            throw error;
        }
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
    }

    async function search(query, mine) {
        const text = query.trim();
        problem = "";
        const jobs = [];
        if (text) {
            jobs.push(
                fetchJSON(`/chat/people/?q=${encodeURIComponent(text)}`)
                    .then((data) => {
                        if (mine === seq) people = personRows(query, Array.isArray(data.results) ? data.results : []);
                    })
                    .catch((error) => failed("people", error, mine))
            );
        }
        if (text.length >= MIN_MESSAGE_CHARS) {
            jobs.push(
                fetchJSON(`/chat/search/?q=${encodeURIComponent(text)}`)
                    .then((data) => {
                        if (mine === seq) messages = messageRows(query, Array.isArray(data.results) ? data.results : []);
                    })
                    .catch((error) => failed("messages", error, mine))
            );
        }
        await Promise.all(jobs);
        if (mine !== seq) return;
        busy = false;
        render();
        const count = options.length;
        say(count ? `${count} result${count === 1 ? "" : "s"}. Up and down to choose, Enter to open.` : problem || "No matches.");
    }

    function failed(what, error, mine) {
        console.warn("Relay: palette search failed (%s): %s", what, String(error));
        if (mine !== seq) return;
        if (what === "people") people = null;
        else messages = null;
        problem = error.rate ? "Slow down a moment, then try again." : "Search isn’t available right now. Try again.";
    }

    function onInput() {
        const query = input.value;
        seq += 1;
        clearTimeout(timer);
        chats = chatRows(query);
        people = null;
        messages = null;
        problem = "";
        if (query.trim()) {
            busy = true;
            note.textContent = "Searching…";
            note.hidden = false;
            timer = setTimeout(() => search(query, seq), DEBOUNCE_MS);
        }
        render();
        if (busy) {
            note.textContent = "Searching…";
            note.hidden = false;
        }
    }

    function choose(row) {
        close();
        // Let the dialog hand focus back before the page moves or jumps.
        row.run();
    }

    // Open and close

    function open(from) {
        if (dialog.open) return;
        // Another dialog (new chat, delete, clear) has the page: leave it be.
        if (document.querySelector("dialog[open]")) return;
        opener = from || document.activeElement;
        input.value = "";
        activeKey = null;
        onInput();
        dialog.showModal();
        input.focus();
        say("Search chats, people and messages.");
    }

    function close() {
        clearTimeout(timer);
        seq += 1;
        if (dialog.open) dialog.close();
    }

    dialog.addEventListener("close", () => {
        clearTimeout(timer);
        seq += 1;
        busy = false;
        status.textContent = "";
        // Back to what had focus, unless something moved focus meanwhile.
        if (opener && opener.isConnected && (document.activeElement === document.body || !document.activeElement)) {
            opener.focus({ preventScroll: true });
        }
        opener = null;
    });

    // A click on the backdrop closes it.
    dialog.addEventListener("mousedown", (event) => {
        if (event.target === dialog) close();
    });
    dialog.querySelector("[data-palette-close]").addEventListener("click", close);
    input.addEventListener("input", onInput);
    input.addEventListener("keydown", (event) => {
        if (event.isComposing) return;
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (options.length) setActive(active + (event.key === "ArrowDown" ? 1 : -1));
        } else if (event.key === "Enter") {
            event.preventDefault();
            // Results still on their way: wait rather than open whatever is listed now.
            if (busy) return;
            if (options[active]) choose(options[active].row);
        }
    });

    for (const button of document.querySelectorAll("[data-palette-open]")) {
        button.addEventListener("click", () => open(button));
    }
    document.addEventListener("keydown", (event) => {
        if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        event.preventDefault();
        if (dialog.open) close();
        else open(document.activeElement);
    });
    // The room list is rebuilt live; a palette open while that happens refreshes its Chats.
    document.addEventListener("relay:rooms-changed", () => {
        if (!dialog.open) return;
        chats = chatRows(input.value);
        render();
    });
})();
