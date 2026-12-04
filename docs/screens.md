# Screens and URLs

| URL | Name | Who | Screen |
| --- | --- | --- | --- |
| `/` | `core:home` | Signed out | Home page. Signed-in users are redirected to `/chat/` |
| `/account/login/` | `account:login` | Signed out | Sign in. Accepts a same-site `?next=`. With the authenticator app on, a right password goes to [Two-step sign-in](#two-step-sign-in) instead. After 5 failed sign-ins in 15 minutes for an account, or 20 for an address, further attempts are refused with "Please check your credentials." The name is normalised first (trimmed, lower case) |
| `/account/signup/` | `account:signup` | Signed out | Create account; signs the new user in. Each POST counts; the 11th attempt from one address in an hour gets HTTP `429` and "Too many attempts. Please try again later." |
| `/account/logout/` | `account:logout` | Signed in | POST only; returns to sign in |
| `/account/login/verify/` | `account:login_verify` | Pending sign-in | Second step of sign-in: a 6-digit authenticator code or a recovery code. GET shows the form; POST `code`. Without a pending sign-in, redirects to `/account/login/`. A wrong code re-renders the form with HTTP `400` "That code didn't work."; too many attempts give HTTP `429` "Too many attempts. Please try again later." |
| `/account/login/cancel/` | `account:login_cancel` | Pending sign-in | POST only; drops the pending sign-in and returns to `/account/login/` |
| `/account/recover/` | `account:recover` | Signed out (signed in: redirect to `/chat/`) | Reset a forgotten password with a recovery code (an authenticator code is not accepted). See [Recover account](#recover-account). Failed attempts: 5 per username or 20 per address in 15 minutes, then HTTP `429` "Too many attempts. Please try again later." |
| `/chat/` | `chat:chat` | Signed in | Room list; `?room=<uuid>` opens a room, and `&message=<uuid>` scrolls to that message (a value that isn't a UUID is ignored). A room you can't open (not a member, deleted, unknown or a bad id) redirects to `/chat/` with the notice "That chat isn’t available. You may have been removed, or it was deleted." |
| `/chat/people/?q=` | `chat:people` | Signed in | JSON people search for New chat and the command palette |
| `/chat/search/?q=` | `chat:search` | Signed in | JSON message search for the command palette: `{"results": [...]}`, newest first, at most 20. A query under 2 characters (after trimming) gives `{"results": []}`; longer queries are cut to 100 characters. Only messages in rooms you're in that you can still see, and not deleted or system events. 20 requests per 10 seconds per user, then HTTP `429` with `{"error": "Slow down"}`. Each result: `id`, `room` (`id`, `title`, `initials`, `is_group`, `color`), `user`, `name`, `initials`, `kind`, `excerpt` (plain text, at most 120 characters), `created_at` and `url` (`/chat/?room=<uuid>&message=<uuid>`) |
| `/chat/rooms/<uuid>/messages/` | `chat:history` | Room members | JSON page of older messages: `?before=<message id>&limit=1..100`. `before` must be a message in this room that you can see; otherwise 400 `{"error": "Unknown message"}` |
| `/chat/rooms/summaries/` | `chat:summaries` | Signed in | JSON `{"rooms": [...]}`: every room-list row, most recent first, each with `color` (a group's colour key, or `""`). The list resyncs with it when the inbox socket reconnects |
| `/chat/rooms/<uuid>/summary/` | `chat:summary` | Room members | JSON room-list row (the `room` object of the inbox `room_added` frame) |
| `/chat/rooms/<uuid>/receipt/` | `chat:room_receipt` | Room members (404 otherwise) | JSON `{"receipt": null | {"message", "seen_by": [{"username", "name", "read_at"}], "everyone"}}` for your newest message; `null` when you hide receipts. Never cached |
| `/chat/rooms/<uuid>/details/` | `chat:details` | Room members | HTML for the Details panel |
| `/chat/rooms/<uuid>/mute/` | `chat:mute` | Room members (404 otherwise) | POST `muted=1` (mute) or `muted=0` (unmute). Muting an already muted chat keeps its first mute time. JSON `{"ok": true, "muted": true}` with `Accept: application/json`; otherwise a redirect to the chat (or a same-site `next`) with "Chat muted." or "Chat unmuted.". Any other `muted` value: 400 `{"ok": false, "error": "Invalid value"}` |
| `/chat/rooms/<uuid>/group/<action>/` | `chat:group_action` | Room members | POST; `action` is `add` (`members`), `rename` (`name`), `color` (`color`: one of the colour keys, or blank for the palette accent), `make-admin`, `remove-admin`, `remove` (`username`), `leave` or `delete`. JSON with `Accept: application/json`, otherwise a redirect with a notice |
| `/chat/new/direct/` | `chat:start_direct` | Signed in | POST `username`; opens or creates the direct chat |
| `/chat/new/group/` | `chat:start_group` | Signed in | POST `name` and `members`; creates a group |
| `/account/settings/` | `account:settings` | Signed in | Redirects to the Profile section |
| `/account/settings/profile/` | `account:settings_profile` | Signed in | Name and email |
| `/account/settings/appearance/` | `account:appearance` | Signed in | GET shows the section; POST any of `palette`, `mode`, `density` (JSON when `Accept: application/json`) |
| `/account/settings/notifications/` | `account:notifications` | Signed in | GET shows the section. POST saves the event settings: the no-JS form sends all five (`notify_direct`, `notify_mentions`, `notify_replies`, `notify_reactions`, `notify_show_text`; an unchecked box is off). Scripts send `field=<name>` plus that box's value when ticked, and only that setting is saved. JSON `{"ok": true, "notify_direct": true, …}` (all five) with `Accept: application/json`; an unknown `field` gives 400 `{"ok": false, "error": "Unknown setting"}`. Otherwise a redirect with "Notification settings saved." |
| `/account/settings/notifications/unmute/` | `account:unmute` | Signed in | POST `rooms` (repeated room ids). Unmutes those of your own muted chats; other ids are ignored, and only the first 500 are looked at. JSON `{"ok": true, "unmuted": ["<uuid>", …]}`; otherwise a redirect with "Unmuted 2 chats." (or "Select the chats to unmute first." when nothing was ticked) |
| `/account/settings/security/` | `account:settings_security` | Signed in | Security section: change password, recovery codes, authenticator app, sign out other devices. Shows new recovery codes once, right after they are created |
| `/account/settings/security/password/` | `account:security_password` | Signed in | POST `old_password`, `new_password1`, `new_password2`. Changes the password, signs out other devices and redirects to Security. Errors re-render the page with HTTP `400` |
| `/account/settings/security/codes/` | `account:security_codes` | Signed in | POST `password` (current password) and `action`: `generate` (create or replace the set) or `revoke` (turn off). A wrong password re-renders the page with HTTP `400`. Generating redirects to Security, which shows the codes once |
| `/account/settings/security/authenticator/setup/` | `account:totp_setup` | Signed in | POST `password`. Starts setup, or starts it again with a new key, and shows the QR code and key on the Security page. A wrong password re-renders the page with HTTP `400`. Does nothing when the app is already on |
| `/account/settings/security/authenticator/confirm/` | `account:totp_confirm` | Signed in | POST `code`. Turns the app on with the first code from it. A wrong code re-renders the page with HTTP `400`; too many attempts give HTTP `429` |
| `/account/settings/security/authenticator/cancel/` | `account:totp_cancel` | Signed in | POST; deletes a setup in progress. An app that is on is not changed |
| `/account/settings/security/authenticator/disable/` | `account:totp_disable` | Signed in | POST `password` and `code` (an authenticator or a recovery code). Turns the app off. Errors re-render the page with HTTP `400`, too many attempts with `429` |
| `/account/settings/security/sign-out-others/` | `account:sign_out_others` | Signed in | POST; signs out every other session of your account and keeps this one |
| `/account/settings/password/` | `account:settings_password` | Signed in | Old address of Security. GET redirects (`301`) to `/account/settings/security/`; POST still changes the password |
| `/styleguide/` | `core:styleguide` | Debug only | Component gallery |
| `/healthz` | `core:healthz` | Anyone | JSON `{"status", "version", "db", "redis"}`; `200` when healthy, `503` when the database or Redis is down. No login; see [architecture.md](./architecture.md#health-check) |
| `/<DJANGO_ADMIN_PATH>` | | Staff | Django admin. The path defaults to `/admin/` and is set with `DJANGO_ADMIN_PATH`. Its sign-in is the site sign-in (`/account/login/`), with the second step when the app is on, and shares the limits above |
| `ws(s)://<host>/chat/<uuid>` | | Room members | Live room socket, see [websocket-protocol.md](./websocket-protocol.md) |

## Home

Chrome-coloured page in the active palette.

- **Nav**: wordmark, Theme menu, Sign in, Create account. On phones Sign in
  moves out of the nav and stays in the hero.
- **Hero**: headline, one-line pitch, the two calls to action, and a sample
  conversation drawn with the real transcript components.
- **Features**: four items hanging off a horizontal spine that turns vertical
  below 860px.

Template `core/templates/core/home.html`, styles `core/static/core/css/home.css`.

## Sign in and create account

Both use `account/templates/account/auth_base.html`:

- **Left panel** (hidden below 820px): wordmark, tagline and a short transcript
  that ends with a pulsing "now" node for you ("signing in…", "joining
  relay…"). On phones only that "now" line is shown above the form.
- **Right panel**: Theme menu, notices, the form.

Form behaviour:

- Each field is rendered by `account/partials/field.html`: label, input, then
  either its errors (`id="<field>-error"`, linked with `aria-describedby`) or
  its help text. Inputs with errors get `aria-invalid="true"`.
- Password fields have a Show/Hide toggle.
- Correct `autocomplete` values (`username`, `current-password`,
  `new-password`, `email`, `given-name`, `family-name`) let password managers
  work.
- Sign-in errors are the same for an unknown user, a wrong password and a
  throttled sign-in.

Sign-in has a **Forgot password?** link under the password field, which opens
[Recover account](#recover-account).

### Two-step sign-in

If the account has the [authenticator app](#settings--security) on, a correct
password doesn't sign you in. The page goes to **Enter your code**
(`/account/login/verify/`). The help text names your account (`@lee`).

- Enter the 6-digit code from your app, or a recovery code, in the field
  "Authenticator or recovery code". **Verify** signs you in and opens the page
  you asked for.
- A used recovery code signs you in and says how many are left: "Signed in
  with a recovery code. You have 9 left." With none left, it says so and points
  to Settings → Security.
- A wrong code shows "That code didn't work." The code is cleared from the
  field. Five wrong codes in 15 minutes lock the second step for that account
  (see [Rate limits](./architecture.md#rate-limits)).
- **Cancel** returns to the sign-in form. The sign-in also ends after 5 minutes:
  the form then shows "Sign-in timed out. Please start again."

Create account lays its fields on a spine of four steps: **Account**
(username, email), **Name**, **Password** (with the password rules as help
text) and **Theme**. A step's node fills in once its fields are complete and
valid, and turns red when the server reported an error in it. Picking a palette
in the Theme step applies it immediately and saves it on the device; it is not
sent with the form.

Styles `account/static/account/css/auth.css`, script
`account/static/account/js/auth.js`.

## Recover account

`/account/recover/` (template `account/templates/account/recover.html`) is for
someone who forgot their password and has a recovery code. It asks for a
username, one recovery code and the new password twice. The help text says: "No codes?
Ask the person who runs this Relay to reset it." See
[deploy.md](./deploy.md#reset-a-users-password) for the operator's side.

- The password fields are checked first, against the password rules. Their
  errors show without using up a code and without counting as a failed
  attempt.
- Codes are not case or dash sensitive: `K3M9X-7Q2FH`, `k3m9x7q2fh` and
  `k3m9x-7q2fh` all work.
- Only recovery codes work here. A six-digit code from the authenticator app
  is refused with the same message as any other failure. The authenticator app
  stays on after a reset.
- A correct code is used up and can't be used again. The password is set,
  every other session of the account is signed out, and this browser is
  signed in. The page goes to Settings → Security with "Password reset. You
  have 9 recovery codes left."
- Every other failure (unknown user, wrong, used or missing code) shows the
  same message: "That username and code don't match." The page never says
  which part was wrong. The code is not sent back into the form.
- Failed attempts count per username (5 in 15 minutes) and per address (20 in
  15 minutes). These counters are separate from the sign-in ones.

## Chat

`/chat/` lists your chats; `/chat/?room=<uuid>` opens one. Template
`chat/templates/chat/chat.html`, styles `chat/static/chat/css/chat.css`, script
`chat/static/chat/js/chat.js`.

### Layout by width

| Width | Room list | Open room |
| --- | --- | --- |
| 1024px and up | Names, last-message preview and time | Beside the list |
| 600 to 1023px | Icon rail of initials; name on hover. Screen readers still hear each room's name, preview and unread count, and the New chat button's name. A row with mentions shows only the "@" chip; its unread count stays in the accessible name | Beside the rail |
| Under 600px | Full screen when no room is open | Full screen with a back arrow |

### Room list

- Most recently active first. Each row shows the other person's name (private
  rooms) or the room name (groups), the last message you can still see
  (prefixed "You:" when it was yours; a `/me` line reads "* Name text") and its time: clock time today,
  "Yesterday", or a short date. Previews are cut to 60 characters. Times
  update at local midnight and when you come back to the tab.
- When someone adds you to a chat, a visually hidden status region
  (`#rooms-status`) tells screen readers: "Maya Rao added you to Design team",
  or "Maya Rao started a chat with you" for a direct chat. Your own actions
  aren't announced.
- Group rooms have round avatars; private rooms square, with a dot that turns
  green while the other person is online.
- Rooms with unread messages show a count badge and bold text; the browser
  tab title shows the total, for example "(3) Chats · Relay". Counts stop at
  100 per chat: a badge shows "99+", and the title shows "(99+)" once the
  total reaches 100 or any chat is capped. New messages in other rooms update
  the preview and move the room to the top live.
- **"@" chip**: a group with unread messages that mention you, or reply to a
  message of yours you can still see, shows an outlined "@" chip before the
  unread count. Screen readers hear "Mentions and replies: 2. Unread: 5." The
  chip updates live and clears when you open the chat; there is no separate
  "read" for mentions. Direct chats never show it, since every message there
  is for you. The tab title counts unread messages only, except in muted
  chats (below). Each row carries
  `data-room-type` (`group` or `private`) and `data-mentions` (its count).
- **Muted chats** are dimmed (`.room-link--muted`) and show a small bell-off
  icon before the badges; screen readers hear "Muted." in the row. The
  unread count and bold text are hidden, but the "@" chip still shows. A
  muted chat keeps its place in the list. The tab title counts unread in
  chats you haven't muted plus the "@" count of muted ones. Rows carry
  `data-muted` (`true` or `false`). Muting or unmuting in any tab, or in
  Settings, updates the row in every open tab. On the tablet rail the icon
  sits where the badges go and gives way to the "@" chip.
- The list changes live, without a reload: a chat or group someone starts
  with you grows into place at the top and briefly flashes the accent colour,
  a renamed group updates its title, and a group you're removed from (or
  that's deleted) disappears. Edits, deletes and clearing your history update
  the row's preview. If you have that room open, it shows the
  [gone pane](#when-the-open-room-goes-away).
- If the connection drops, the list fetches every row again when it
  reconnects, so it catches up on anything it missed.
- "Find a chat" filters the list as you type, and keeps filtering as rows
  arrive, change or go. It's hidden while you have no chats. On a desktop
  keyboard it shows the shortcut for the [command palette](#command-palette-and-search)
  (⌘K on Apple devices, Ctrl K elsewhere) until you type in it.
- Below 1024px, a search button sits in the room list header. It opens the
  command palette.
- The footer row (your avatar, name and @username, with a chevron) is the
  **account menu** button: it opens Settings, Keyboard shortcuts and Sign out above it, and the
  chevron flips while it's open. Escape or a click elsewhere closes it. On the
  tablet rail the avatar alone is the button. The theme is changed in
  Settings → Appearance; the chat screen has no Theme button.

### Command palette and search

Press **Ctrl K** (or **⌘K** on Apple devices) on the chat page, or use the
search button on narrower screens, to open the palette: one search over your
chats, people and messages. Its title is "Search chats, people and messages".
The palette is only on the chat page. On phones it fills the screen.

- **Chats**: your chats whose name contains what you typed (the first six
  when the box is empty). Groups say "Group"; direct chats show `@username`.
- **People**: up to five people whose name or username matches, from the same
  search as New chat. Someone whose chat is already in Chats isn't listed
  twice. Picking a person with no chat yet starts a direct chat with them and
  opens it. Picking someone you already talk to opens that chat.
- **Messages**: from two characters on. Up to 20 of your newest matching
  messages, each with its chat, sender and a one-line excerpt. The search
  term is highlighted. Results are plain text.

Searching starts 250 ms after you stop typing. The palette ignores answers to
an older search, and Enter waits while results are still on their way.

Keys: ↑ and ↓ move through the rows, Enter opens the row, Escape closes the
palette and puts focus back on what opened it. Clicking outside also closes
it. The footer shows the keys.

Picking a message in the chat you have open scrolls to it and highlights it
(the same as the [jump to the original](#replies)). Picking a message in
another chat opens that chat at the message, with its URL
`/chat/?room=<uuid>&message=<uuid>`. After the page tries the jump, it drops
`message` from the address, so a reload doesn't jump again. This happens for
an invalid id too.

| Situation | What you see |
| --- | --- |
| Nothing matches | "No matches for “<text>”. Try a name or a word from the message." |
| No chats yet and an empty box | "No chats yet." |
| Too many searches at once | "Slow down a moment, then try again." |
| The search failed | "Search isn’t available right now. Try again." |

### Keyboard shortcuts

Press **?** on the chat page, outside a text box, to open the shortcuts
sheet. Pick **Keyboard shortcuts** in the account menu to open it too. It is
a dialog: Escape, the × button or a click outside it closes it, and focus
goes back to what opened it. On Apple devices, Ctrl shows as ⌘. The
palette's footer also shows "? shortcuts". Typing "?" in a text box types a
question mark.

The sheet lists only shortcuts the app has:

| Area | Keys | What it does |
| --- | --- | --- |
| General | Ctrl K (⌘K) | Open the [command palette](#command-palette-and-search) |
| General | ? | Show the sheet |
| General | Esc | Close a menu, dialog or panel |
| Writing | Enter | Send |
| Writing | Shift Enter | New line |
| Writing | ↑ (empty box) | Edit your last message |
| Writing | @ | Mention someone |
| Writing | / (at the start) | Open the commands |
| Writing | Esc | Cancel a reply or stop whispering |
| Messages | ↑ and ↓ | Move to the previous or next message |
| Messages | Home and End | Go to the first or last loaded message |
| Messages | ← and → | Move between reactions in the picker |
| Messages | Enter and Esc | Save or cancel an edit |

### Open room

- **Back arrow** (phones, under 600px): 44 × 44 px, so it's easy to tap.
- **Header**: avatar, title, connection status (Connecting…, Live,
  Reconnecting…), then "Online"/"Offline" for a private chat or "N members ·
  N online" for a group, a "… is typing…" indicator, and a **Details** button
  (ⓘ) that opens the [Details panel](#group-details). Opening a room marks it
  read.
- **Transcript**: the latest 50 messages you can see; scrolling to the top
  loads 50 more at a time ("Loading earlier messages…") until "Start of the
  conversation". Messages are grouped one line per
  message. A new sender, a gap of more than 5 minutes or a new day starts a new
  group with the avatar and name; day separators read Today, Yesterday or the
  date. A separator keeps its date, so after midnight "Today" becomes
  "Yesterday" and so on, instead of a second "Today" appearing. Times are shown in your local time zone; follow-up times appear on
  hover. Line breaks are kept. New messages keep the view pinned to the bottom
  unless you have scrolled up to read. A reaction keeps the view pinned only when you're right at the bottom, not just near it. A reply always starts a new group.
- **Action bar**: every text or `/me` message (not group events, not deleted ones)
  has a small bar of actions at its top right, shown on hover or when you
  Tab into it, grouped as React · Reply | Edit · Delete. **React** and
  **Reply** are on everyone's messages, including your own; **Edit** and
  **Delete** only on yours, after a thin separator. Each button is named for
  its message ("React to Maya Rao", "Reply to Maya Rao", "Edit your
  message") and described by the message's time. On touch screens, tap any
  text message to select it and show its bar on a line below (it wraps when
  it doesn't fit); tap it again or another message to hide it. Only the
  selected row shows a bar on touch screens.
- **Edit and delete**: Edit opens an inline box: Enter saves, Esc
  cancels. Delete asks for confirmation and leaves "Message deleted" for
  everyone. Edited messages show "(edited)". Changes reach everyone live, and
  the sidebar preview follows edits and deletes of the latest message.
- **Keyboard in the transcript**: the transcript is one Tab stop. Tab lands on
  the newest message (or the one you last moved to); ↑ and ↓ move between
  messages, Home and End go to the first and last loaded. ↑ on the oldest
  loaded message loads the page before it. From a focused message, Tab moves
  into its quote, reaction chips and action buttons, then on out of the
  transcript.
- **Composer**: grows with the text up to about six lines. Enter sends,
  Shift+Enter adds a line, ↑ in an empty composer edits your last message. Send is disabled while disconnected; the text stays
  in the box. Typing `@` opens the [mention list](#mentions), and a `/` at
  the start opens the [slash commands](#slash-commands).
- **Group events** ("Maya added Lee", "Arjun is now an admin") appear as muted
  one-line rows with a small diamond on the spine. They never join a sender's
  group of messages, can't be edited, and don't count as unread or show as the
  room preview.
- **Clear history** (in the Details panel, or `/clear`) asks for confirmation
  (Cancel is the default). The dialog says "This hides the messages in <room>
  for you only. Everyone else still sees them." Below that is a checkbox,
  **Also delete my messages for everyone**, off each time the dialog opens.
  Ticked, the button reads **Delete and clear** and turns solid red, and a
  line under the checkbox reads "Removes them for all members. Can't be
  undone." Without the box, only your view changes. With it, your own text and
  `/me` messages in this room are deleted for everyone, including the ones you
  had already cleared. Their text is replaced by "Message deleted" in every
  open chat, quotes of them included, and their reactions go. Your other tabs
  clear too.
- **`/me` lines**: a message sent with `/me` shows the author's name in
  bold italics, then the text in italics: "* Maya Rao is heading to the war room".
  It works like any text message: it can be mentioned, reacted to, edited,
  deleted and quoted, and it counts as unread. It can't be a reply.
- **Connection**: if the socket drops, the page retries after 1, 2, 4, 8 and
  then every 15 seconds. After reconnecting it offers a Reload, since
  messages sent in between are not replayed. Being signed out sends you to
  sign in. If you're removed from a group, or it's deleted, while it's open,
  the page shows the gone pane below and stays on it.

#### Replies

- **Reply** (in the action bar) opens a "Replying to <name>" bar on top of
  the composer, joined to it as one unit, with a one-line excerpt of the
  message and a × button ("Cancel reply"). Replying to your own message reads
  "Replying to yourself". Focus moves to the composer; screen readers hear
  "Replying to <name>". While replying, the placeholder reads "Reply to
  <name>" and the hint "Esc cancel reply · Shift ↵ new line". If you were at
  the bottom of the transcript, it stays there as the bar opens and closes.
- **Sending** sends the reply and closes the bar. Esc in the composer or the
  bar, or ×, cancels the reply ("Reply cancelled"). Escape closes the
  innermost thing first: the mention list, an open dialog, menu, reaction
  picker or the tooltip of a chip with keyboard focus, then the reply, then
  the Details panel. A tooltip shown only by mouse hover hides on Escape but doesn't
  hold it back. If the message you're replying to is deleted, the bar closes
  with "The message you were replying to was deleted."
- If the server refuses the reply (the message was deleted or hidden
  meanwhile), the toast says "You can't reply to that message" and your text
  comes back, with the bar if the message can still be replied to. It doesn't
  come back over something new you've started typing.
- **Quotes**: a reply shows a one-line quote of its original above its text,
  with an accent rule on the left: the original's author ("You" for yours)
  and the start of its text. The quote is live: it follows edits of the
  original, and reads "Message deleted" (in italics) once the original is
  deleted. If you can't see the original (you cleared your history, or joined
  after it), the quote reads "Original message unavailable", isn't a button,
  and its tooltip says "Sent before you joined, or not visible to you". A
  deleted reply shows no quote; if the original is removed from the database,
  the reply shows as a plain message.
- **Jump to the original**: click a quote (or Enter on it) to scroll the
  original to the middle of the view, tint it in the accent colour for about
  1.6 seconds and focus it. With reduced motion it doesn't animate the scroll
  and shows a still tint. If the original isn't loaded yet, the page loads
  older messages 100 at a time, up to 10 pages, then jumps. If it still isn't
  found, a toast says "That message is too far back." ("Couldn't find that
  message." when the start of the conversation was reached). Deleted
  originals can still be jumped to.
- The room list's preview of a reply is the reply's own text, never the quote.

#### Reactions

- **Chips**: a text or `/me` message with reactions shows a row of chips under its
  text, one per emoji, in the fixed order 👍 ❤️ 😂 😮 😢 🎉. Each chip shows
  the emoji and how many people reacted. Chips you reacted with are
  highlighted (a darker accent edge, a tinted fill and a bolder count).
  Click a chip to add or remove your reaction. Changes from others appear
  live, for everyone who can see the message.
- **Who reacted**: hovering a chip with a mouse, or focusing it with the
  keyboard, shows a tooltip with the names, for example "Maya Rao, Lee Chen
  and you". After ten names it ends "… and 4 others". On touch screens,
  selecting the row shows a muted line under the chips instead:
  "👍 Lee Chen and you · 🎉 Arjun Kumar, Lee Chen and you".
- **React** (first in the action bar) opens a small picker with the six
  emoji. It opens above the bar, or below it when the bar is near the top of
  the view. ← and → move between the emoji (Home and End go to the first and
  last), Enter or a click picks one and closes the picker, and focus goes back
  to React. Picking an emoji you already reacted with removes it. Escape (in
  the picker or on React), a click elsewhere, or moving focus away from the
  picker and React closes it. Tab from the picker moves on to Reply.
- **Touch screens**: chips are 32px tall with a 44px tap area, at least 44px
  wide, with 12px between wrapped lines. Tapping a chip toggles your reaction
  and doesn't select or deselect the row. React in a selected row's bar
  opens the picker on its own line inside the bar, with 44px emoji.
- **Screen readers**: each chip is a toggle button named like "Thumbs up, 3
  reactions, including you" and described by its names. Only your own
  changes are announced, once the server confirms them: "Reacted with
  Thumbs up" or "Removed Thumbs up". Other people's reactions are silent.
- **Errors**: your change shows at once and is taken back if the server
  refuses it. The toast shows the server's message ("You can't react to that
  message", "Slow down" after more than 10 reactions in 5 seconds, or "Try
  again"), and screen readers hear "Couldn’t react with Thumbs up" (or
  "Couldn’t remove Thumbs up"). Unconfirmed changes are also taken back if
  the connection drops. While disconnected, a click shows "Not connected yet.
  Try again in a moment."
- Reactions don't change the room list, previews or unread counts. Group
  events and deleted messages have no reactions; deleting a message removes
  its reactions. A reaction that adds or removes a line of chips keeps the
  messages you're reading in place.

#### Mentions

- **Highlights**: `@username` naming a current member shows as a bold
  accent-coloured name; its tooltip is the person's name ("You" for you). A
  mention of you is stronger: a tinted fill with an accent edge. Only the names
  the server matched are highlighted (see
  [the data model](./data-model.md#chatmention)), so `x@maya`, `@mayabee`
  or a non-member stay plain text, and the sender isn't told.
- **For you**: in a group, a message from someone else that mentions you, or
  replies to a message of yours you can still see, gets a 3px accent edge on
  the left and a faint tint. Direct chats don't, since every message there is
  for you.
- **Edits and deletes**: an edit updates the highlights for everyone live;
  a deleted message has none.
- **Autocomplete**: typing `@` (not right after a letter, digit or
  underscore) and the start of a name opens a list above the composer (and
  above the reply bar when replying). It shows up to 8 members, not you, each
  with initials, name and @username. Usernames that start with what you typed
  come first, then names where the whole name, any word of it or any part of a
  hyphenated word starts with it: "@ch" finds Lee Chen, and "@smith" would
  find "Jo Lee-Smith". Case doesn't matter, and names in any script work.
- **Keys** while the list is open: ↑ and ↓ move (wrapping round), Enter or Tab
  inserts `@username ` in place of what you typed, and Escape closes it (it
  stays closed for that `@` until you type again). Those keys do nothing else
  meanwhile: Enter doesn't send, ↑ doesn't edit your last message, Escape
  doesn't cancel the reply. Ctrl, Cmd or Alt+Enter closes the list and sends
  as usual. A click or tap picks a person; moving focus away closes the list.
  The composer hint reads "↑↓ choose · ↵ insert · Esc close" while it's open.
- **Screen readers**: the composer points at the active option
  (`aria-activedescendant`). A polite status says "3 people match. Up and down
  to choose, Enter to insert." when the list opens or the number changes,
  "No one matches" when typing narrows it to nobody, and clears when it closes.
- **Escape order**: the mention or command list first, then an open dialog,
  menu or reaction picker, then the reply, then the Details panel.
- Touch screens: options are 44px tall and the list is at most four and a half
  rows (or 45% of the screen) high. Members who join while the room is open
  appear in the list by username until the page reloads.

#### Slash commands

Type `/` as the first character of the composer to list the commands. Keep
typing to narrow them (`/c` leaves `/clear`). Up and down choose, Enter or Tab
picks, Escape closes the list, and the hint reads "↑↓ choose · ↵ select · Esc
close". The list is only for the command name; a command that takes words
(`/invite`, `/me`) puts its name in the composer for you to finish.

| Command | Where | What it does |
| --- | --- | --- |
| `/clear` | Any chat | Opens the [Clear history](#open-room) dialog |
| `/invite @name` | Groups only | Adds the person to the group at once. After `/invite `, the list shows people who aren't members yet. Without a name, the notice reads "Say who to invite, like /invite @name." |
| `/leave` | Groups only | Asks the same question as the Details panel's Leave button, then leaves |
| `/me text` | Any chat | Sends `text` as a `/me` line. Empty text gets "Add some words after /me." |
| `/whisper @a @b text` | Groups only | Sends `text` privately to the people named; see [Whispers](#whispers). With no text it only starts whisper mode |

- Commands are not case sensitive: `/ME` works.
- In a direct chat, `/invite`, `/leave` and `/whisper` aren't in the list.
  Typing `/invite` or `/leave` and pressing Enter shows "/invite works in
  groups only." (or `/leave`) and sends nothing; `/whisper` shows "Whispers are
  for groups."
- A `/word` that isn't a command is **not sent**: the box keeps your text and
  an alert reads "Unknown command /wisper. Start with // to send it as text."
  So does a command followed by words it doesn't take, such as `/clear now`
  ("/clear doesn’t take any words. Send it on its own."). To send a message
  that starts with a slash, start it with two: `//usr/bin` is sent as
  `/usr/bin`. A lone `/` or a slash followed by a non-letter (`/ 5`, `/2`) is
  plain text. Anything that starts like `/whisper` (even `/whisper@maya hi`, or
  after spaces or zero-width characters) is always the whisper command, never
  a plain message.
- While you're writing a reply, `/me` can't be a reply. The reply bar closes,
  the toast says "/me can’t be a reply.", and the action is sent without a reply.

#### Whispers

A whisper is a message in a **group** that only you and the people you pick
can see. It never appears for anyone else: no row, no placeholder, no unread
count, no notification, no search hit.

- **Whisper button**: in a group, others' messages have a **Whisper** button
  in the action bar (also on tap on a touch screen). It puts
  `/whisper @username ` in the composer and focuses it. `/whisper` is also in
  the keyboard shortcuts list.
- **Sending**: type `/whisper `, then `@` and a name. The same `@` list as for
  mentions opens, but only members other than you are offered. Pick one or
  more (`/whisper @maya @lee`), then the text: `/whisper @maya @lee meet at
  two`. `/whisper @maya /me waves` sends a `/me` action as a whisper. You
  can't whisper to yourself, to someone who isn't in the chat ("@name isn’t in
  this chat."), or to everyone else in the group ("That’s everyone here. Send
  it as a normal message."); in a direct chat you get "Whispers are for
  groups." These refusals, and the server's own, show as an alert (red left
  edge) that says what to do, e.g. "That’s everyone here. Pick fewer people,
  or send it as a normal message." Your typed text stays in the box (or comes
  back into it, with the reply you were writing, when the server refuses).
- **Whisper mode**: once a whisper you sent with `/whisper` is delivered (not
  before, so a refusal never leaves it on), a chip above the composer reads
  "Whispering to Maya, Lee" (names in alphabetical order everywhere) with a × button ("Stop whispering"). While it is
  there, normal text (and `/me`) is sent as a whisper to those people, and the
  placeholder reads "Whisper to Maya, Lee". `/whisper @a @b` with no text
  starts the mode without sending. × or Esc in an empty composer ends it
  ("Stopped whispering"; Esc cancels a reply first, and closes the Details
  panel only after that). The mode is kept in the page for this chat only. If
  someone in it leaves the group, they drop out of the chip.
- **Replying to a whisper** makes a whisper to the same people. The reply bar
  reads "Whisper reply to Maya, Lee" (the sender and the other recipients,
  not you) and the placeholder "Whisper reply to ...". The chip isn't needed
  and the typed names aren't sent; the server sets the audience.
- **No typing indicator** is sent while whisper mode is on, while writing a
  whisper reply, or while the line starts with `/` (so a `/whisper` line never
  shows "is typing").
- **In the transcript** a whisper is a dashed, tinted box with a label line in
  real text: "Whisper to Maya, Lee" for the sender, "Whisper to you, Lee" for a
  recipient. A run of whispers from one person to the same people shows the
  label once (the later rows keep it as screen-reader-only text). The label
  keeps the names from when it was sent. A deleted whisper keeps its style.
  The style uses only theme tokens, so it follows every palette, light and
  dark, and the dashed edge doesn't depend on colour alone.
- **Read receipt**: under your newest whisper, "Seen by everyone" never shows.
  When its whole audience has read it, it names them: "Seen by Maya" for one
  person, "Seen by both" for two, "Seen by Maya, Lee, Sam" for more; until then
  "Seen by N".
- **Room list**: when the latest message you can see is a whisper (the
  room summary's `last_whisper`), its preview starts "Whisper: " (instead of
  "You: "). Other people's lists don't change.
- **Search and palette**: a whisper hit (the result's `whisper_to`) starts with
  "Whisper to ...: " before the excerpt.

#### When the open room goes away

When you're removed from the open group, leave it in another tab, or it's
deleted, the room is replaced by a pane that names the chat:

| | Removed or left | Deleted |
| --- | --- | --- |
| Header | Muted avatar and title, "Not a member" instead of the member count | Muted avatar and title, "Deleted" |
| Heading | "You’re no longer in <name>" | "<name> was deleted" |
| Text | "You were removed or left, so you can’t read or send messages here any more. Ask a member to add you back." | "An admin deleted it, so its messages are gone for everyone." |
| Tab title | "No longer in <name> · Relay" | "<name> was deleted · Relay" |

- The Details button goes and the Details panel closes; on phones the back
  arrow stays. A **Back to chats** button returns to `/chat/` (at least 44px
  tall on touch screens and phones).
- Focus moves to the heading, which is the page's only `h1`. The room title
  in the header becomes a plain paragraph.
- The unread count prefix in the tab title, for example "(2)" or "(99+)",
  still works.
- Which copy you see comes from the room socket: the page reconnects it and
  the server's close code (`4403` or `4404`) picks the text. If there's no
  answer within 3 seconds (for example, you're offline), it shows the
  "no longer in" copy. See
  [websocket-protocol.md](./websocket-protocol.md#when-the-open-room-goes-away).

#### With no room open

The pane shows a short welcome with a New chat button: "Pick a chat" and
"Choose a conversation from the list, or start a new one." when you have
chats, or "Welcome, <your name>" and "You’re not in any chats yet. Message
someone or start a group." when you don't. The text switches as the first
room arrives or the last one goes.

Notices, such as "That chat isn’t available…" or "You left <group>.", show
above the welcome on desktop and tablet. On phones, where that pane is
hidden, they show at the top of the room list instead.

### Group details

The **Details** button in the room header opens a panel: a third column on
desktop and tablet, full screen on phones. Escape closes the innermost open
thing first (the mention list, then a menu or dialog, then a reply you're
writing when focus is in the composer, then the panel). Escape in an inline message edit cancels the
edit and leaves the panel open.

| Part | Who sees it | What it does |
| --- | --- | --- |
| Name, member count, "Created by" | Everyone | Direct chats show the other person's @username instead |
| Rename group | Admins | Inline form; the new name reaches everyone's header and sidebar live |
| Colour | Admins | Radio buttons: Default (the palette accent, with a dashed ring) and eight colours, each shown on a sample avatar; the label names the chosen one ("Colour · Violet"). Picking one saves it at once; with arrow keys, it saves once the arrows stop for 350 ms. The avatar colour changes for everyone live. Without JavaScript a **Save colour** button appears |
| Members | Everyone | You first, then admins, then others; Admin badge and online dot |
| + Add people | Any member | Search by name or username, pick people as chips, **Add to group** |
| Member menu (⋯) | Admins | **Make admin** / **Remove admin**, **Remove from group** (asks first) |
| Your own menu (⋯) | Admins | **Step down as admin** when other admins exist; otherwise a note says to make someone else admin first |
| Mute notifications / Unmute notifications | Everyone | In "This chat". The button's label says what pressing it does. In a group, while muted, a hint reads "You'll still be notified about mentions and replies." (direct chats have no hint: a muted direct chat never notifies). See [Notifications and mute](#notifications-and-mute) |
| Clear history (for you) | Everyone | Hides the room's messages for you. The dialog can also delete your own messages for everyone. Same as the `/clear` command |
| Leave group | Everyone in a group | Asks first; warns the only admin that the longest-standing member will become admin. Returns to the list with "You left <group>." |
| Delete group | Admins | Asks first; deletes the group and its messages for everyone |

#### Group permissions

| Action | Admins | Members |
| --- | --- | --- |
| Add people | ✅ | ✅ |
| Rename, colour, remove members, delete the group | ✅ | ❌ |
| Make someone admin, remove admin | ✅ | ❌ |
| Leave | ✅ | ✅ |

- The person who creates a group is its first admin; a group can have several.
- The only admin can't remove their own admin role: they make someone else
  admin, then step down.
- When the last admin leaves, the member who joined earliest becomes admin.
- When the last member leaves, the group is deleted.
- Groups hold up to 50 members. Direct chats have no admins or members to
  manage.

Every change is announced in the chat as a group event. The rules live in
`chat/groups.py`. When a change isn't allowed, the panel shows a fixed
sentence from `GROUP_ERROR_MESSAGES` there (for example "Only admins can do
that."); error responses never include exception text.

### New chat

The **New chat** button (top of the sidebar, and on the welcome pane) opens a
dialog with two tabs:

- **Direct**: search by name or username (`@` optional). Picking a person
  opens your existing private chat with them, or creates one. You can't start
  a chat with yourself.
- **Group**: give the group a name (up to 50 characters), search and add
  people as chips (click again or × to remove), then **Create group**. You are
  added automatically. Groups hold up to 50 members.

Search matches usernames, first names, last names and "first last", ignores
inactive accounts and returns up to 20 people. Errors (unknown people, missing
name) appear as a notice above the chat.

## Settings

Reached from the account menu in the chat sidebar. A chrome
side menu (a scrolling tab strip on phones) lists the sections; each has its
own URL, and `/account/settings/` opens Profile.

| Section | URL | Contents |
| --- | --- | --- |
| **Profile** | `/account/settings/profile/` | Your initials avatar, name and read-only @username ("usernames can't be changed"); first name, last name and email (required, validated). Saving shows "Profile saved." |
| **Appearance** | `/account/settings/appearance/` | The full theme picker. Each change applies at once and is saved to your account, so every device you sign in on uses it. "Saved." confirms; if saving fails the choice still applies on this device. Without JavaScript, a Save button posts the form |
| **Notifications** | `/account/settings/notifications/` | This device's on/off switch, the events that notify you, and your muted chats (see [below](#settings--notifications)) |
| **Privacy** | `/account/settings/privacy/` | Share read receipts and Show when I'm online (see [below](#settings--privacy)) |
| **Security** | `/account/settings/security/` | Change password, recovery codes and sign out of other devices (see [below](#settings--security)) |

The bottom of the Settings side menu shows the release, "Relay 1.2.3"
(`RELAY_VERSION`, or "Relay dev" outside the image). On phones it is hidden.

More sections are added with the features that need them. The palette picked during signup is saved as your first preference.

### Settings → Notifications

Template `account/templates/account/settings/notifications.html`, script
`account/static/account/js/settings-notifications.js`.

**This device** turns browser notifications on or off for this browser only
(stored in `localStorage` as `relay.notify.device`). The state line
(`data-notify-device`, with `data-device-state`) reads:

| State | Text | Button |
| --- | --- | --- |
| `unsupported` | "Not supported in this browser" (phones, and browsers without `Notification`) | None |
| `insecure` | "Needs HTTPS" (not HTTPS and not localhost) | None |
| `denied` | "Blocked in your browser settings", with "Allow notifications for this site in your browser to turn them on." | None |
| `on` | "On for this browser" | Turn off |
| `off` | "Off for this browser" | Turn on |
| `nojs` | "Needs JavaScript" | None |

Only **Turn on** asks the browser for permission. If you dismiss the prompt,
the note says "Notifications stay off until you allow them." The state is
checked again when you come back to the tab, since permission can change in
the browser's site settings.

**Notify me about** follows your account to every device: Direct messages,
Mentions, Replies, Reactions to your messages, and Show message text (all on
by default). With Show message text off, notifications say only who wrote
and what they did ("Sent a message", "Mentioned you"). Each checkbox saves
when it changes, only that setting, and "Saved." confirms; if saving fails
the box goes back and an error shows. Without JavaScript, a **Save
notifications** button posts the form.

**Muted chats** lists your muted chats, most recently muted first, each with
its avatar (in the group's colour), title and "Muted <date>", and a checkbox. **Unmute selected**
unmutes the ticked ones (there is no "unmute all"); with JavaScript the
button waits until something is ticked, the rows go in place, "Unmuted 2
chats." shows and focus moves to the next row (or to "No muted chats." when
the list is empty). Without JavaScript it is a plain form that redirects
back.

### Settings → Privacy

Template `account/templates/account/settings/privacy.html`, script
`account/static/account/js/settings-privacy.js`. Two checkboxes (both on by
default), laid out like Notifications:

| Setting (`name`) | Help text |
| --- | --- |
| **Share read receipts** (`read_receipts`) | "When off, people won't see when you've read their messages, and you won't see when they've read yours." |
| **Show when I'm online** (`show_online`) | "When off, you appear offline to everyone, and you won't see who else is online." |

Each box saves when it changes, sending only that field (`field=<name>`);
"Saved." confirms and the server's answer sets both boxes. If saving fails
the box goes back and an error shows. Without JavaScript, a **Save privacy
settings** button posts the form.

### Settings → Security

Template `account/templates/account/settings/security.html`. The page has
four cards:

| Card | Contents |
| --- | --- |
| **Change password** | Current password, then the new one twice, checked against the password rules. Success shows "Password changed. Other devices were signed out." and signs out every other session. Your browser stays signed in |
| **Recovery codes** | Create, regenerate or turn off recovery codes (below) |
| **Authenticator app** | Turn the second sign-in step on or off (below) |
| **Sign out other devices** | One button. Signs out every other browser of your account and keeps this one. Shows "Signed out of other devices." |

Recovery codes are opt-in. Each set has 10 one-time codes such as `k3m9x-7q2fh`.

- **Off**: a short explanation and a password field with **Create recovery
  codes**.
- **On**: "N of 10 codes left · created <date>". At 2 or fewer codes left, a
  warning asks you to regenerate. **Regenerate codes** (ghost button) replaces
  the set, so the old codes stop working. **Turn off recovery codes** (danger
  button) deletes all codes. Both need your current password.
- **New codes** show once, right after you create or regenerate them, in a
  numbered list under "Your new recovery codes". Save them now: they won't be
  shown again. **Copy**, **Download** (`relay-recovery-codes.txt`, with the
  username and date) and **Print** need JavaScript; the codes are readable
  without it. Refreshing the page doesn't show them again.

A wrong current password in the codes form counts as a failed sign-in.

On every other Settings page, a "Set up recovery codes" banner appears while
the account has no codes. **Dismiss** hides it in this browser only
(`localStorage` key `relay.recoveryBanner.dismissed`). The Security page
doesn't show the banner.

The old `/account/settings/password/` address redirects here.

The **Authenticator app** card turns on an optional second step at sign-in: a
6-digit code from an app such as Google Authenticator, 1Password or Aegis. The
code is a 30-second, SHA-1 TOTP. Setup and turning it off need your current
password.

- **Off**: a short explanation and a password field with **Set up**. Setup shows
  a QR code, and the key in groups of four with **Copy key**, then a field
  "Enter the 6-digit code" with **Turn on**. **Cancel setup** drops the setup.
  A setup that isn't finished within 1 hour expires. Starting setup again makes
  a new key.
- **On**: "On since <date>" and a form to **Turn off**. It needs your current
  password and a code from the app or a recovery code. Recovery codes stay.
- Turning it on signs out your other devices. If you have no recovery codes,
  a new set is made and shown once, as on the Recovery codes card. Turning it
  off signs out your other devices too.

Wrong codes count towards the second-step limit for this account (5 in 15 minutes), the same as at sign-in.
A lost phone with no recovery code can't be fixed here: an operator removes the
app (see [deploy.md](./deploy.md#reset-a-users-password)).

## Read receipts

Chat page only, and only if you share receipts (the server sends nothing
otherwise). One muted line sits right after **your newest own message** (not
deleted, not a group event) and lines up with the message text. It stays
absent until someone has read the message:

| Chat | Line |
| --- | --- |
| Direct | "Seen" (`<time class="receipt__time" datetime title>`, the full date and time in the tooltip) |
| Group | A button `.receipt__more`, "Seen by 3" (or "Seen by everyone"), that opens a popover `.receipt__popover` (`role="group"`, opens down when there is room, else up) listing each reader's name and time |

Markup: `<p class="receipt" data-receipt-for="<message id>">`, inside the
transcript but outside the rows the arrow keys walk. The state comes from the
`#receipt-data` JSON (`receipt`: `{message, seen_by[], everyone}` or null);
the room's `seen` frame adds a reader (deduped by username, `everyone` taken
from the frame) and shows it after a 250 ms pause. A new message from you
moves the line to it (empty until read), deleting it or clearing history
removes the line, and loading older history keeps it in place. If someone
turns receipts off, the line goes away on the next load, not live.

Keyboard: the popover button is in the tab order after the transcript's
current row; Enter or Space opens the popover and focus moves into it, Escape
closes it (and only it) and returns focus to the button, as does clicking
elsewhere or tabbing out. The polite status `#receipt-status` says "Message
seen" or "Seen by 3" when a live frame changes the line (not on page load).
On phones and touch screens the button is a 44 px target.

## Notifications and mute

**Mute** is quiet, not silent. A muted chat keeps counting unread, but hides
the count, stays out of the tab title and notifies only when someone
mentions you or replies to you in a group. A muted direct chat never
notifies, and reactions in a muted chat never notify. Mute lasts until you
unmute; leaving or being removed from a group resets it. Mute from the
Details panel; unmute there or in Settings → Notifications.

**Browser notifications** appear while Relay's chat page is open in a tab
that is hidden (another tab or window is in front). You get them for:

- every message in a direct chat,
- mentions of you in a group, and replies to your messages you can still
  see,
- someone else's reaction to your message.

Never for your own messages and reactions, and never for edits. A group
notification is titled "Maya Rao mentioned you in Ops" or "Maya Rao replied
to you in Ops"; a direct one with the sender's name. A newer message in the
same chat replaces the older notification. Clicking one brings Relay to the
front and opens the chat. Opening the chat closes its notifications, and so does reading the chat in another tab or on another device. With
several Relay tabs open, only one of them alerts, and none while any Relay
tab is visible. At most 10 notifications a minute reach you; the rest are
dropped (the room list still updates). Past 3 a minute from one person, the
notification's text still updates but it doesn't alert again.
The frame and rules are in
[websocket-protocol.md](./websocket-protocol.md#notifications-in-the-browser).

### Known limits

- Desktop browsers only. Phones show "Not supported in this
  browser" (they need a service worker, which Relay doesn't have).
- Notifications come only while Relay's chat page is open in a tab. Closed
  tabs, and tabs on other Relay pages, get none.
- They need HTTPS outside localhost.
- "Show message text" off keeps message text out of notifications, but the
  room list preview still shows it.
- Muting needs JavaScript, since the Details panel opens with JavaScript.
  Unmuting from Settings works without it.
- The command palette searches the message text with `LIKE`. On SQLite, case
  is folded for ASCII letters only, so `É` doesn't find `é`. Search reads every
  message you can see, with no index, so a user with very many messages gets a
  slower search (about 0.2 to 0.4 seconds with 140,000 visible messages in
  testing).
- When a message is deleted, the operating system's notification centre may
  keep its notification. Any open Relay tab closes the notification for a deleted message, whichever room
  it shows.

## Username rules

Usernames are chosen at signup and can't be changed.

| Rule | Valid | Rejected |
| --- | --- | --- |
| 3 to 30 characters | `lee`, `maya_rao2` | `al` |
| Lowercase letters, numbers and `_` only | `lee2` | `Lee`, `lee.chen`, `lee-chen` |
| Starts with a letter | `lee` | `2fast`, `_sam` |
| No `_` at the end or twice in a row | `a_b_c`, `sam_2` | `sam_`, `a__b` |
| Unique | | an existing name, in any letter case |

While you type, the signup field formats for you: capitals become lowercase
and spaces become a single `_` ("Maya Rao" → `maya_rao`). Other characters stay
so the error under the field can say what's wrong. Sign-in applies the same
formatting, so `MAYA` or `Maya Rao` find `maya` and `maya_rao`.

Rules live in `account/usernames.py`. Accounts created before these rules were
renamed by migration `account/0002_conform_usernames` (see
[setup.md](./setup.md#upgrading)).
