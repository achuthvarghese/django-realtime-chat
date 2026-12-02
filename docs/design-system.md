# Design system: Signal

Relay's UI style is called **Signal**: chrome in a dark (or paper) sidebar, a
light or dark reading pane, and conversations laid out as a transcript, one
line per message on a vertical spine.

The code lives in the `core` app:

| File | Purpose |
| --- | --- |
| `core/theme.py` | Palette, mode and density options and defaults |
| `core/context_processors.py` | Puts the active theme in every template as `ui` |
| `core/static/core/css/tokens.css` | Design tokens for every palette, mode and density |
| `core/static/core/css/relay.css` | Base styles and components |
| `core/static/core/js/theme.js` | Wires theme pickers; saves choices on the device |
| `core/templates/core/base.html` | Base template every page extends |
| `core/templates/core/partials/` | `notices.html`, `theme_picker.html`, `theme_menu.html` |
| `core/templates/{400,403,403_csrf,404,500}.html` | Error pages |

With `DJANGO_DEBUG=true`, every component is shown at
[`/styleguide/`](http://localhost:8000/styleguide/).

## Theme axes

Three independent attributes on `<html>`:

| Attribute | Values | Default | Controls |
| --- | --- | --- | --- |
| `data-palette` | `graphite`, `midnight`, `slate`, `plum`, `moss`, `paper` | `graphite` | Chrome colours, accent, your own messages |
| `data-mode` | `light`, `dark`, `system` | `system` | Reading surface; `system` follows the OS |
| `data-density` | `compact`, `comfortable` | `compact` | Row padding, line height, control height |

| Palette | Chrome | Accent | Your messages |
| --- | --- | --- | --- |
| Graphite + Coral | `#16181d` | `#ff5a36` | `#2ec4a6` |
| Midnight + Saffron | `#121a2b` | `#f5a524` | `#7c9cff` |
| Slate + Electric | `#1c2430` | `#3d7bff` | `#22c3a6` |
| Plum + Rose | `#2a1630` | `#ff4f8b` | `#ffb547` |
| Moss + Tangerine | `#17241e` | `#ff7a2f` | `#7bd88f` |
| Paper + Red | `#eceef2` | `#cf2e33` | `#2f6fde` |

Paper switches its chrome to graphite tones in dark mode. Paper also sets
`--preview-opacity` and `--time-opacity` to 0.9 for room-list previews and
times (the other palettes use the 0.75 and 0.7 fallbacks in `chat.css`).

### Where the theme comes from

1. The server renders the defaults from `core/theme.py` on `<html>`.
2. An inline script in `base.html` applies the choice saved on this device
   (`localStorage` keys `relay.palette`, `relay.mode`, `relay.density`) before
   the first paint, so there is no flash.
3. For signed-in users the server renders their saved
   [`Preference`](./data-model.md#accountpreference) with
   `data-theme-source="server"`, so the inline script leaves it alone.
   `theme.js` then also POSTs every change to `data-theme-save-url`
   (`/account/settings/appearance/`) using the CSRF token from
   `<meta name="csrf-token">`, and fires `relay:theme-save-failed` if that
   fails.

Any `<details data-popover>` (the Theme menu, the account menu) closes on Escape or an outside click; `theme.js` handles it.

Any element with `data-theme-control` containing radio inputs named
`palette`, `mode` or `density` (or with `data-axis` set to one of those, so a
picker inside a form can use its own group name) changes the theme instantly; `theme.js` handles
it. Include `core/partials/theme_picker.html` for the full picker or
`core/partials/theme_menu.html` for a compact popover. Signed-out pages use the
menu; signed-in users change the theme in Settings → Appearance.

### Adding a palette

1. Add a `Palette` to `PALETTES` in `core/theme.py`.
2. Add a `:root[data-palette="<key>"]` block to `tokens.css`.
3. Add the key to the `allowed.palette` list in `base.html`.

`core/tests.py` fails if these drift apart.

## Tokens

Use tokens, never literal colours, in components.

| Group | Tokens |
| --- | --- |
| Chrome (palette) | `--chrome`, `--chrome-fg`, `--chrome-strong`, `--chrome-raised`, `--accent`, `--on-accent`, `--mine`, `--on-mine` |
| Surface (mode) | `--bg`, `--surface`, `--fg`, `--muted`, `--line`, `--hover` |
| Semantic | `--danger`, `--success`, `--warning` |
| Type | `--font-display` (Sora), `--font-body` (Manrope), `--font-mono` (JetBrains Mono); `--text-xs` … `--text-2xl` |
| Space and shape | `--space-1` … `--space-7`, `--radius-sm/md/lg`, `--shadow-float`, `--focus-ring` |
| Density | `--row-pad-y`, `--row-line`, `--group-gap`, `--control-h` |
| Group colours | `--gc-coral`, `--gc-amber`, `--gc-lime`, `--gc-teal`, `--gc-sky`, `--gc-indigo`, `--gc-violet`, `--gc-rose` (one per `Room.Colors` key), `--on-gc` (initials on them). Set in `core/static/core/css/tokens.css`: deep tones on light surfaces, soft tones on dark ones and the sidebar (light Paper uses deep there). `[data-color="<key>"]` sets `--gc` in `relay.css` |

## Components

| Class | Notes |
| --- | --- |
| `.wordmark` | "relay" with an accent dot; `--lg`, `--on-surface` |
| `.btn` | `--primary`, `--ghost`, `--danger`, `--block`, `--icon`, `--sm` |
| `.field`, `.input` | Label, hint, error; set `aria-invalid="true"` on invalid inputs |
| `.notice` | `--error`, `--success`, `--warning`, `--info`; `notices.html` renders Django messages |
| `.card`, `.badge`, `.avatar` | Avatar is an initials square; `--mine`, `--muted`, `--lg` |
| `.segmented`, `.swatch` | Radio-based controls used by the theme picker |
| `.transcript`, `.msg` | Spine layout. See below |
| `.composer` | Floating message bar with an auto-growing textarea |
| `.shell`, `.shell__side`, `.shell__main` | App layout: chrome sidebar plus reading pane |
| `.on-chrome` | Paints an element with chrome colours and adapts buttons and inputs inside |
| `.page-center` | Centred single-column page |
| `.password`, `.password__toggle` | Show/Hide button inside a password input |

Screen-specific components live with their screens:

| Class | File | Notes |
| --- | --- | --- |
| `.auth`, `.auth__aside`, `.auth__panel` | `account/css/auth.css` | Two-column sign-in layout |
| `.form-spine`, `.form-spine__step` | `account/css/auth.css` | Form groups as spine nodes; `is-done`, `has-error` |
| `.palette-chip` | `account/css/auth.css` | Compact palette radio |
| `.home-hero`, `.home-demo`, `.feature-spine` | `core/css/home.css` | Home page |
| `.settings`, `.settings__nav`, `.settings__section`, `.settings__identity` | `account/css/settings.css` | Settings sections; the current section link has `aria-current="page"` |
| `.account-menu`, `.account-menu__panel`, `.account-menu__item` | `chat/css/chat.css` | Account popover above your name in the chat sidebar |
| `.chat`, `.chat-side`, `.room-link`, `.chat-head`, `.status`, `.chat-toast`, `.confirm` | `chat/css/chat.css` | Chat screen; see [screens.md](./screens.md#chat) |
| `.room-list__new` | `chat/css/chat.css` | A room that just arrived: the row grows from zero height (`grid-template-rows` 0fr to 1fr, 200ms, `cubic-bezier(.2, 0, 0, 1)`) so the rows below move down smoothly, its content fades in, then an accent tint (`color-mix(in srgb, var(--accent) 22%, transparent)`) fades out over 1.6s. `inbox.js` removes the class when the tint is done |
| `.chat-head--gone`, `.chat-gone`, `.chat-gone__heading`, `.chat-gone__back` | `chat/css/chat.css` | The open room went away: muted header avatar and title, an icon, the heading (focused, without a focus ring) and Back to chats (44px tall on touch screens and phones) |
| `.chat-notices--side` | `chat/css/chat.css` | Notices in the room list on phones when no room is open; uses the chrome colours (`--chrome-raised`, `--chrome-strong`) |
| `.msg__actions`, `.msg__action`, `.msg__actions-sep` | `chat/css/chat.css` | Action bar at a message's top right, grouped React · Reply \| Edit · Delete: `.msg__actions-sep` is a 1px `--line` rule (`aria-hidden`) before your own message's Edit and Delete; Delete is in `--danger`. Hidden with `opacity: 0` and `pointer-events: none` (not `display: none`) so its buttons stay reachable by keyboard; shown on hover or `:focus-within`, and kept up while its reaction picker is open. Focus on the row itself (`.msg:focus`, from ↑/↓ or a jump) doesn't open it; Tab into its buttons does. On touch screens (`hover: none`) a tapped row gets `.is-selected` and shows the bar on its own line below the text, wrapping when it doesn't fit; rows that aren't selected show no bar unless keyboard focus (`:focus-visible`) is inside it. Hover tints apply only where there is hover. Buttons are 44px tall on coarse pointers |
| `.msg__reactions`, `.msg__chips`, `.reaction` | `chat/css/chat.css` | Reaction chips under a message's text. `.msg__reactions` has `aria-live="off"` (the transcript is a live log) and holds `.msg__chips`, a wrapping row of `button.reaction[data-reaction="<key>"][aria-pressed]` pills: `.reaction__emoji` then `.reaction__count` (tabular numbers), `--surface` fill, a `color-mix(in srgb, var(--muted) 35%, var(--surface))` border, 24px tall (28px in comfortable density). `.reaction--mine` marks yours: border and a 1px inset ring in `--mine-edge` (`color-mix(in srgb, var(--accent) 70%, var(--fg))`, 3:1 against the page in every palette), `--mine-fill` (14% accent) and an 800-weight count; on `:focus-visible` the `--focus-ring` stacks on top, so pressed and focused look different. On coarse pointers chips are 32px tall and at least 44px wide, with a `::before` reaching 6px above and below for a 44px tap area and a 12px gap between wrapped lines |
| `.reaction__tip` | `chat/css/chat.css` | Tooltip inside a chip (`role="tooltip"`, the chip's `aria-describedby`) naming who reacted; shown on mouse hover (`hover: hover`) or keyboard focus, hidden with `[hidden]`. `--surface`, `--line` border, `--radius-sm`, `--shadow-float`, `--text-xs`, up to `min(320px, 70vw)` wide, no pointer events |
| `.msg__reactors` | `chat/css/chat.css` | The names line under the chips ("👍 Lee Chen and you · 🎉 …"), `--muted`, `--text-xs`. Shown only in a selected row on touch screens (`hover: none`) |
| `.reaction-picker`, `.reaction-picker__option` | `chat/css/chat.css` | The React action's popover (`role="toolbar"`, "Pick a reaction"): six 32px emoji buttons (44px on coarse pointers) in a `--surface` box with a `--line` border, `--radius-md` and `--shadow-float`, above the bar or below it with `--below`. The option for a reaction you have has `aria-pressed="true"` and the same `--mine-edge` and `--mine-fill` look as `.reaction--mine`. With hover and no reduced-motion preference, options grow slightly on hover. In a selected row on touch screens it sits on its own line inside the bar, without a shadow |
| `.msg__quote` | `chat/css/chat.css` | A reply's quote above its text: one line, 2px `--accent` left rule, no fill at rest (`--hover` on hover and focus), name (`.msg__quote-name`, bold, `--fg`) then excerpt (`.msg__quote-text`, `color-mix(in srgb, var(--fg) 72%, var(--bg))`, cut with an ellipsis). A `button` that jumps to the original; `--deleted` sets the text in italics; `--unavailable` is a plain `div` with a `--line` rule and italic text. At least 44px tall on coarse pointers |
| `.reply-bar` | `chat/css/chat.css` | "Replying to" bar on top of the composer: `--surface`, `--line` border with no bottom edge, top corners `--radius-lg`; the composer loses its top corners while the bar shows, so the two read as one unit, and the bar's border turns `--accent` while the composer has focus. Parts: `__icon` (accent), `__label`, `__name`, `__excerpt` (one line, ellipsis), `__cancel` (44px on coarse pointers) |
| `.mention`, `.mention--me` | `chat/css/chat.css` | A matched `@username` in a message's text: `span.mention[data-user]`, built with `textContent`, weight 600, `color-mix(in srgb, var(--accent) 55%, var(--fg))`, no wrapping, a `title` with the person's name ("You" for you). `.mention--me` is a mention of you and the strongest of the "yours" marks: `--fg` text on a 20% accent fill with a 1px inset ring in `--you-edge` (`color-mix(in srgb, var(--accent) 70%, var(--fg))`, set on `.chat-main` and `.chat-side`), `--radius` 4px. In forced colours it gets a 1px `CanvasText` outline |
| `.msg--for-you` | `chat/css/chat.css` | A group message from someone else that mentions you or replies to you: a 3% accent tint (6% over `--hover` on hover) and a 3px `--you-edge` bar on the left, drawn by `::before` so nothing shifts (`CanvasText` in forced colours). Its gutter and inline times use `color-mix(in srgb, var(--muted) 88%, var(--fg))` to keep contrast on the tint |
| `.mention-anchor`, `.mention-list`, `.mention-option` | `chat/css/chat.css` | The composer's mention autocomplete. `.mention-anchor` is a zero-height box above the reply bar and composer; `ul.mention-list[role="listbox"]` (`#mention-list`, "Mention someone") grows upward from it: up to `min(100%, 340px)` wide (full width under 600px) and `min(320px, 50vh)` tall, `--surface`, `--line` border, `--radius-md`, `--shadow-float`. Each `li.mention-option[role="option"][data-username]` holds `__avatar` (24px initials), `__name` (bold, ellipsis) and `__handle` (`@username`, `--font-mono`, `--text-xs`, `--muted`, at most 45% wide with an ellipsis). The active option has `aria-selected="true"`: a 14% accent fill and a 3px inset `--you-edge` bar (a 2px `Highlight` outline in forced colours). Options are 32px tall, 44px on coarse pointers, where the list is at most `min(4.5 × 44px + 8px, 45dvh)` tall. The textarea has `aria-autocomplete="list"`, `aria-controls="mention-list"` and `aria-activedescendant`; `#mention-status` is the polite status line |
| `.room-link__badges`, `.room-link__mentions` | `chat/css/chat.css` | A room row's badges: `.room-link__badges` holds the "@" chip, then the unread `.badge`. `.badge.room-link__mentions` is outlined, not filled: transparent, 1px `--accent` border (`CanvasText` in forced colours), `--chrome-strong` text, weight 700. It shows an `aria-hidden` "@" and a visually hidden "Mentions and replies: N. " (`[data-mention-count]`); hidden with `[hidden]` when the count is 0. On the tablet rail (600 to 1023px), a row with the chip hides the unread badge visually but keeps it for screen readers |
| `.room-link--muted`, `.room-link__muted-state`, `.room-link__muted` | `chat/css/chat.css` | A muted chat's row. `.room-link--muted` dims it with `color-mix` rather than `opacity`, so text keeps its contrast: title `color-mix(in srgb, var(--chrome-fg) 88%, transparent)` at weight 500, preview `color-mix(in srgb, var(--chrome-fg) 85%, var(--chrome))`, avatar at `opacity: 0.55` (0.8 for the open room, 1 in forced colours). Hover and the open room bring the title back to `--chrome-strong`. `.room-link__muted-state` sits first in `.room-link__badges` and holds the 12px bell-off icon `svg.room-link__muted` (`aria-hidden`, `color-mix(in srgb, var(--chrome-fg) 80%, transparent)`) and a visually hidden "Muted. ". It is in the row only while muted. On the tablet rail it gets a round `--chrome` backing and is hidden visually when the "@" chip shows |
| `.details__mute` | `chat/css/chat.css` | The Details "This chat" mute form (`form[data-mute-form]`): a column with the toggle button and the `[data-mute-hint]` hint. Details buttons are 44px tall on coarse pointers |
| `.settings__device`, `.settings__device-text`, `.settings__device-note` | `account/css/settings.css` | Settings → Notifications device block (`[data-notify-device][data-device-state]`): a `--bg` box with a `--line` border and `--radius-md`. The state text is bold, `--success` when `on`, `--muted` when `denied`, `insecure`, `unsupported` or `nojs` |
| `.check`, `.settings__checks`, `.settings__check-group`, `.settings__status` | `account/css/settings.css` | Checkbox rows (18px boxes in `--accent`, rows 28px tall, 44px on coarse pointers); `.settings__status` is hidden while empty and `--danger` with `.is-error` |
| `.settings__muted`, `.settings__muted-row`, `.settings__muted-avatar` | `account/css/settings.css` | The muted chats list: rows split by `--line` rules, a 28px avatar (round for groups), the name with an ellipsis and "Muted <date>" in `--text-xs` `--muted` |
| `.totp-setup`, `.totp-qr`, `.totp-key`, `.totp-key__value` | `account/css/settings.css` | Security → Authenticator app setup. The QR code sits on a light card (`--qr-bg` and `--qr-fg` from `core/css/tokens.css`, black on white in every palette and mode, so it scans in dark mode). The key is a mono `--hover` box that can be selected whole; `.auth__cancel` in `auth.css` places the Cancel button on the two-step sign-in page |
| `.palette`, `.palette__box`, `.palette__q`, `.palette__input`, `.palette__body`, `.palette__list`, `.palette__group`, `.palette__row`, `.palette__avatar`, `.palette__text`, `.palette__aside`, `.palette__note`, `.palette__foot`, `.palette__close` | `chat/css/chat.css` | The command palette (`<dialog class="palette">`, from `chat/static/chat/js/palette.js`): a centred box, 560px wide at most, under the top 12vh. Rows are a 44px touch target on coarse pointers; search matches are `<mark>` inside the title or excerpt. The footer hints hide on phones and on coarse pointers. Tokens only, so all six palettes work in light and dark |
| `.chat-side__find`, `.chat-side__search-hint` | `chat/css/chat.css` | The search button in the room list header (shown below 1024px) and the `Ctrl K` / `⌘K` chip inside "Find a chat", hidden once you type in the field |
| `.msg--action`, `.msg__action-name` | `chat/css/chat.css` | A `/me` message: its text is italic and `.msg__action-name` ("* Name") is bold italic |
| `.slash-option__usage`, `.slash-option__desc`, `.confirm__check`, `.confirm__hint`, `.btn--danger-solid` | `chat/css/chat.css` | Slash command rows (they share the `@` list's look), the checkbox and hint in the Clear history dialog, and the solid red button that reads "Delete and clear" once the box is ticked |
| `.avatar[data-color]` | `core/css/relay.css` | A group avatar in its colour: background `--gc`, initials `--on-gc`. Used by the sidebar, chat header, Details, the palette and the muted list. Without `data-color` the avatar keeps the palette accent |
| `.color-pick`, `.color-pick__option`, `.color-pick__input`, `.color-pick__dot` | `chat/css/chat.css` | The Details colour picker: a fieldset of radio buttons, each a sample avatar with a visible focus ring. 44px options on coarse pointers |
| `.shortcuts`, `.shortcuts__head`, `.shortcuts__body`, `.shortcuts__list`, `kbd[data-mod]` | `chat/css/chat.css` | The keyboard shortcuts sheet, a native modal `<dialog>` with one section per area. `kbd[data-mod]` shows ⌘ or Ctrl, set by `shortcuts.js` |
| `.msg--target` | `chat/css/chat.css` | The message you jumped to: an accent tint (`color-mix(in srgb, var(--accent) 22%, transparent)`) that fades out over 1.6s. With reduced motion, a still 16% tint for the same time. `chat.js` removes the class |

### Transcript

```html
<div class="transcript">
  <span class="transcript__day">Today</span>
  <div class="msg">
    <time class="msg__time">09:38</time>
    <span class="msg__node avatar">AK</span>
    <div class="msg__body"><span class="msg__name">Arjun</span><span class="msg__inline-time">09:38</span>Morning</div>
  </div>
  <div class="msg msg--cont">
    <time class="msg__time">09:38</time>
    <span></span>
    <div class="msg__body">Pulled the branch</div>
  </div>
</div>
```

- The time gutter is 52px and never wraps, so 12-hour times fit.
- The first message of a run shows the avatar node and name on the same line as
  the text. Follow-ups (`msg--cont`) show only text; their time appears on
  hover or focus.
- Your own messages use `avatar--mine`.
- A reply puts `.msg__quote` at the top of `.msg__body`, before the text,
  and always starts a new run.
- Matched mentions are `span.mention` inside the text; a row that is for you
  adds `msg--for-you`.
- Reactions put `.msg__reactions` after the text (after an open inline
  edit, if there is one) and before the action bar.
- Rows are focusable (`tabindex="-1"`, one row `0`) and show an inset
  `--focus-ring` on `:focus-visible`.
- `.transcript` is a size container. Below 420px wide the time gutter is hidden
  and `.msg__inline-time` shows next to the name.

### Icons

Inline SVG partials in `chat/templates/chat/partials/` take a `class`
(default `icon`), use `currentColor` and are `aria-hidden` with
`focusable="false"`; the caller adds the text. `icon_bell_off.html` is a bell
with a slash, for muted chats. `inbox.js` builds the same SVG for rows that
are muted live (`bellOffIcon`); keep the two in step.

## Accessibility

- Every interactive element has a visible focus ring (`--focus-ring`).
- `prefers-reduced-motion` removes movement; short colour fades may stay.
  `relay.css` cuts every transition and animation to almost nothing, and a
  new room-list row skips growing and fading in and only shows the accent
  tint, fading out over 1.2s.
- `base.html` includes a skip link to `#main`; pages put `id="main"` on their
  main landmark.
- Theme controls are real radio inputs inside `fieldset`/`legend`.
- Accent colours carry a matching `--on-accent` text colour chosen for
  contrast in each palette. Slate's is `#0b1424` (4.8:1 on the blue accent),
  and Paper's is white on `#cf2e33` (5.13:1).
