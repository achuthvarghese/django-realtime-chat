# WebSocket protocol

The chat page opens two sockets:

- a **room socket** for the room you have open (messages, edits, typing,
  and `seen` read receipts for your own messages), and
- an **inbox socket** for everything else (presence of people you share rooms
  with, new messages and unread counts in your other rooms, mutes, and
  browser notifications).

Both pass through `AllowedHostsOriginValidator` and `AuthMiddlewareStack`.

## Room socket

Each open room uses one WebSocket at:

```
ws[s]://<host>/chat/<room_id>
```

`room_id` is the room's UUID. The page picks `wss` when it was loaded over
HTTPS. Connections pass through `AllowedHostsOriginValidator`, so the page's
host must be in `DJANGO_ALLOWED_HOSTS`, and through `AuthMiddlewareStack`, so
the Django session cookie identifies the user.

## Connecting

| Situation | Result |
| --- | --- |
| Not signed in | Accepted, then closed at once with code `4401`. (A refused handshake reaches the browser as a bare `1006`, so the page couldn't tell it was signed out) |
| Malformed or unknown room id | Accepted, sends an `error` with `code: 404`, closes with `4404` |
| Signed in but not a member | Accepted, sends an `error` with `code: 403`, closes with `4403` |
| Member | Accepted and joined to the room's group |

The consumer joins the room's group **before** it checks membership. If you
are removed between the two steps, the revoke event still reaches the socket;
checking first would leave a window where it is missed. When the check fails,
the socket leaves the group again and is refused. A refused socket ignores any
frames the client sends before it sees the close, and any room frames queued
for it before it left the group.

Membership is also checked on **every frame**, and when a member is removed,
leaves, or the group is deleted, their open sockets get an `error` (`403` or
`404`) and close with `4403` or `4404`.

The client redirects to the login page on `4401`. On `4403` it shows the
"You’re no longer in <name>" pane, and on `4404` the "<name> was deleted"
pane (see [screens.md](./screens.md#when-the-open-room-goes-away)). The page stays on that pane;
it doesn't return to the list by itself.

## Close codes

| Code | Meaning | Client behaviour |
| --- | --- | --- |
| `4001` | The user's sessions changed (see below) | Room and inbox sockets: reconnect after 300 ms, with the browser's current cookie. A `1006` close (refused handshake) is retried once more after 600 ms; any other close uses the normal back-off |
| `4401` | Not signed in, or the session was revoked | Room and inbox sockets: the page goes to sign-in. No reconnect |
| `4403` | Not a member of the room any more | Room socket: "You're no longer in" pane |
| `4404` | Room unknown or deleted | Room socket: "was deleted" pane |
| `4429` | Too many refused write frames (flood) | The page shows offline and waits 10 seconds before it reconnects (other closes back off from 1 to 15 seconds) |

### Session changes (`4001`)

Every room and inbox socket of a user joins the group `user_<pk>` when it
connects, before it is accepted (`chat/realtime.py: user_group`). When the
user's sessions are revoked, the server sends `session.revoked` to that group.
Every open socket of the user then closes with `4001`, including the socket
in the browser that made the change. The revoke happens when:

- the password is changed in Settings → Security, or by a recovery code
  reset (the current browser keeps its session);
- "Sign out other devices" is used (the current browser keeps its session);
- the authenticator app is turned on or off in Settings → Security (the
  current browser keeps its session);
- the password is changed or the account is deactivated outside Relay's
  views, for example in the admin or by `reset_password` (also with
  `--remove-2fa`).

Each socket opened with a session cookie also joins `session_<hash>` (a
SHA-256 prefix of the session key, never the key itself:
`chat/realtime.py: session_group`). **Signing out** sends `session.revoked`
to that group only, so the browser's other tabs close with `4001`, reconnect,
get `4401` and go to sign-in. The person's other browsers and devices are not
affected.

The browser reconnects after 300 ms. If its session is still valid, the socket
opens again. If the session was revoked, the socket is accepted and closed
with `4401`, and the page goes to sign-in. Quick reconnects are not repeated
forever: after a `4001` close the browser retries only on a `1006` close, at
most twice. There is no separate frame for this: the close code is the signal.

Codes 4000 to 4999 are reserved for applications, and these are Relay's.

## Rate limits

Each user may send at most 20 write frames (`save_message`, `edit_message`,
`delete_message` and `clear_room`) in 10 seconds. The count covers all the
user's sockets. `react` has its own limit (see [Reactions](#react)), and other
frames, such as `read` and `typing`, are not counted here.

A write frame over the limit is refused. The socket answers with a `429` error
whose `for` is the frame type, and saves nothing:

```json
{"type": "error", "code": 429, "message": "Slow down", "ts": "…", "for": "save_message"}
```

A socket that keeps sending write frames after 20 refused frames in a row is
closed with `4429`. Only an accepted write resets the count, so sending other
frames doesn't clear it. The page waits 10 seconds before it reconnects after
`4429`, so a flood can't keep reopening the socket.

The count lives in the shared Django cache. Set `REDIS_URL` when you run more
than one process, so every process shares it. See
[Rate limits](./architecture.md#rate-limits).

## Client to server

Every frame is a JSON object with a `type`.

### `save_message`

```json
{"type": "save_message", "message": "Hello"}
```

`message` is trimmed and must be 1 to 4000 characters. The message is saved
and made visible to every current member of the room.

To reply to a message, add its id as `reply_to`:

```json
{"type": "save_message", "message": "Sounds good", "reply_to": "3b1d…"}
```

`reply_to` is optional; `null` or no key sends a plain message. Otherwise it
must be a string holding the UUID of a message that is:

- in the same room,
- a text or `/me` message (not a group event),
- not deleted, and
- visible to you (not hidden by your **Clear history**, not sent before you
  joined).

Anything else, including an empty string, a number or an object, is refused
with one fixed error and nothing is saved:

```json
{"type": "error", "code": 400, "message": "You can't reply to that message", "ts": "…", "for": "save_message"}
```

The text is the same for every reason, so the error doesn't reveal whether a
message you can't see exists. The same error is sent if the original is
removed from the database while the reply is being saved.

`@username` in the text mentions a current member (see
[Mentions](#mentions-and-the-mentions-list)). Nothing in the frame marks a
mention: the server finds them in `message`.

`kind` is optional. It is `"text"` (the same as no key) or `"action"`, for a
`/me` line:

```json
{"type": "save_message", "message": "is heading to the war room", "kind": "action"}
```

The server stores `message` as sent. The page strips the `/me ` prefix before
it sends, so the stored text has no prefix. An action shows as `* <name> <message>`.
An action can't be a reply: with `reply_to` set to anything but `null`, it is
refused with this error, and nothing is saved:

```json
{"type": "error", "code": 400, "message": "/me can't be a reply", "ts": "…", "for": "save_message"}
```

Any other `kind` is refused, and nothing is saved:

```json
{"type": "error", "code": 400, "message": "Invalid message kind", "ts": "…", "for": "save_message"}
```

The kind is checked before the text, so an invalid kind wins over an empty
message.

#### Whispers (`whisper_to`)

`whisper_to` is optional: a list of usernames (strings, exact case, at most 50
of them, each at most 150 characters). With at least one name the message is a
**whisper**: only you and those people see it, anywhere (room frames, the
history, search, the room list's counts and preview, notifications, reactions,
edits and deletes). The names must be current members of the group other than
you; your own name is ignored, duplicates collapse, and `null` or `[]` means a
normal message. A whisper can be text or a `/me` action.

Refused with a 400 `error` frame (`"for": "save_message"`), nothing saved:

| Message | When |
| --- | --- |
| `Whispers are for groups` | The room is a direct chat |
| `You can only whisper to people in this chat` | A name is unknown, not a member, wrongly cased or not a string, `whisper_to` isn't a list, or only your own name was given |
| `Send it as a normal message` | The names are every other member of the group |
| `Say who to whisper to, like /whisper @name` | No `whisper_to` (and not a reply to a whisper) but the text still starts with `/whisper` (case-insensitive, after any spaces or zero-width characters, even as `/whisper@arjun`). A safety net: it stops a mistyped command from showing the text to everyone |
| `Replies to a whisper go to the same people` | `reply_to` is a whisper and `whisper_to` is not exactly its other people |

Replying to a whisper always sends a whisper to the same people: the original's
sender and recipients, minus you, who are still members. Leave `whisper_to` out
and the server makes it; if you send it, it must name exactly those people. If
all of them have left, the reply is refused as `You can't reply to that
message`; so is a reply from someone who can't see the whisper (the same answer
as for any hidden message). A whisper may reply to a normal message.

Someone removed from the group and added again regains the whispers they were a recipient of, like every other message (their visibility rows were never removed), and gets replies to them.

Typing frames have no whisper state: the page simply stops sending `typing`
while a whisper is being written, so a whisper never shows "is typing" to
people outside it. The server does not enforce this: suppression is client-side only.

Read receipts attach to the author's newest message. After a whisper, that is the whisper, so reads of the author's earlier messages by people outside the whisper don't show. A `seen` frame for a whisper goes only to its author, `everyone` there means everyone in the audience, and `seen_by` always names the readers, so a client can show names rather than "everyone". The `read_at` of a whisper's `seen` can equal the whisper's own time: a timing hint to the sender only, accepted.

### `edit_message`

```json
{"type": "edit_message", "id": "8f5c…", "message": "Fixed text"}
```

Changes the text of one of your own messages in this room. The same rules as
`save_message` apply to `message`. Deleted messages can't be edited. An edit
never changes what a reply replies to; a `reply_to` key is ignored. The
message's mentions follow the new text. An edit that races a delete of the
same message (from another tab) changes nothing.

### `delete_message`

```json
{"type": "delete_message", "id": "8f5c…"}
```

Deletes one of your own messages for everyone. The text is removed from the
database; the message stays as a "Message deleted" placeholder.

Editing or deleting a message that is not yours, is already deleted, or does
not exist in this room returns an `error` with `code: 403`.

### `read`

```json
{"type": "read"}
```

Marks the room read up to now for you. The page sends it on connect, when a
message from someone else arrives, and when the tab becomes visible again.
Sending a message also marks the room read.

### `typing`

```json
{"type": "typing"}
```

Tells others you are typing. The page sends it at most every 2.5 seconds
while you type; the server forwards at most one per second per socket.
Membership for typing is checked from memory and re-checked against the
database every 5 seconds at most; a removed member's socket is also closed by
the revoke event at once.

### `react`

```json
{"type": "react", "id": "8f5c…", "emoji": "thumbs_up", "on": true}
```

Adds (`"on": true`) or removes (`"on": false`) your reaction `emoji` on a
message. `emoji` is one of the six keys `thumbs_up`, `heart`, `laugh`,
`wow`, `sad`, `party` (see [the data model](./data-model.md#chatreaction)).
You can react to your own messages, and add several different emoji to one
message.

The message must be:

- in this room,
- a text or `/me` message (not a group event),
- not deleted, and
- visible to you (not hidden by your **Clear history**, not sent before you
  joined).

`id` must be a string holding a UUID and `on` must be `true` or `false`.
Anything else, including an unknown emoji, is refused with one fixed error
and nothing is saved:

```json
{"type": "error", "code": 400, "message": "You can't react to that message", "ts": "…", "for": "react"}
```

The text is the same for every reason, so the error doesn't reveal whether a
message you can't see exists.

The frame is idempotent. Turning on a reaction that is already on, or off one
that is already off, is not an error: nothing changes, nobody else is told,
and the socket that sent it alone gets a `reactions_updated` frame with the
message's current state, so the page can settle its chips. A real change
sends `reactions_updated` to everyone who can see the message (see below),
including you.

Each user may send at most 10 `react` frames in 5 seconds, across all their
sockets and reconnects. Frames refused with `400` count too. Past that the
server answers, saves nothing, and doesn't count the frame:

```json
{"type": "error", "code": 429, "message": "Slow down", "ts": "…", "for": "react"}
```

If the database is busy (SQLite locked), the server logs a warning, keeps the
socket open and answers:

```json
{"type": "error", "code": 503, "message": "Try again", "ts": "…", "for": "react"}
```

Reactions don't change the room list, previews, unread counts or the inbox
socket.

### `clear_room`

```json
{"type": "clear_room"}
{"type": "clear_room", "delete_mine": true}
```

Hides every message currently in the room for the requesting user only. Other
members keep their history. Your mentions in those messages stay in the
database, but they stop counting towards your "@" badge, because the messages
are hidden from you.

`delete_mine` is optional and defaults to `false`. When it is `true`, the
server also deletes, for everyone, every message you wrote in the room that
isn't deleted yet, text and `/me` messages alike. That includes messages you
had already cleared from your view. Their reactions and mention rows are
removed. A `delete_mine` that isn't a boolean is refused, and nothing is
cleared:

```json
{"type": "error", "code": 400, "message": "Invalid value", "ts": "…", "for": "clear_room"}
```

The clear is one transaction. After it commits, the people who could see the
deleted messages get a [`messages_deleted`](#messages_deleted-to-people-who-could-see-the-messages)
frame, and their room lists refresh. If nobody can see the deleted messages,
no frame is sent.

Each clear counts as a write frame against the [write limit](#rate-limits).

## Server to client

### Who gets room frames

Frames about messages go only to sockets whose user may see them. The server
attaches a list of user ids to the channel layer event (`visible_to`); each
socket drops the frame if its user isn't in the list. The list is never sent
to the client.

| Frame | Goes to |
| --- | --- |
| `save_message` (a whisper) | Only its audience: the sender and the recipients who were members when it was sent. The same audience gets every later `message_updated`, `reactions_updated` and `messages_deleted` about it; `seen` goes only to the author, as for any message |
| `save_message` (yours) | People who were members when it was sent; a reply is split by who can see the original (see [Replies](#replies-and-the-reply_to-object)) |
| `save_message` (group event) | People who were members when it happened, so a removed member doesn't see "Maya removed Lee" |
| `message_updated` | Current members who can still see the message: not people who cleared their history or joined after it. Edits and deletes of a reply are split the same way as new replies |
| `reactions_updated` | Current members who can still see the message (the same people as `message_updated`). For a `react` frame that changed nothing, only the socket that sent it |
| `room_updated` | Current members |
| `typing` | Every socket in the room |
| `clear_room` | Every socket the requesting user has in the room (all their tabs); nobody else |
| `messages_deleted` | Each person who could see one of the deleted messages, with only the ids they could see |
| `seen` | The sockets of the one author whose message was read; nobody else |
| `error` | The requesting socket only |

Group changes (`chat/groups.py`) send their room events only after the
database change commits, in the order they were queued, and never if it rolls
back. Removing someone sends the group event, then closes their sockets, then
sends `room_updated`. A failed send is logged and skipped.

Ordering: a socket receives frames in the order the server sent them. A
`save_message` sends the room frames first, then the inbox `room_activity`
events (with the counts), then any `notify` frame, so a room socket's
`save_message` never waits for the counts. Frames to different sockets have no
order between them.

### `save_message` (to members, see above)

```json
{
  "type": "save_message",
  "id": "8f5c…",
  "message": "Hello",
  "user": "maya",
  "name": "Maya Rao",
  "initials": "MR",
  "created_at": "2026-11-25T09:41:00.123456+00:00",
  "edited": false,
  "deleted": false,
  "kind": "text",
  "whisper_to": null,
  "reply_to": null,
  "reactions": [],
  "mentions": []
}
```

`whisper_to` is `null` for a normal message. For a whisper it is the list of
recipients, ordered by display name, the sender not included:
`[{"username": "arjun", "name": "Arjun Kumar"}]`. It is a snapshot taken when
the message was sent, so the label keeps the original names if someone later
leaves, and a deleted whisper keeps it (its text is gone). The same field is in
`message_updated`, the history endpoint, and the message in inbox
`room_activity`; message search results carry it too.

`kind` is `text` for messages people write, `action` for a `/me` line, or
`system` for group events ("Maya added Lee"), where `message` is the event
text and `user` is who did it. An `action` message shows as `* <name> <message>`
and works like a text message everywhere, except that it can't be a reply.
System messages can't be edited or deleted and never count as unread.

`user` is the username; `name` is the full name, or the username when no name
is set; `initials` is derived from `name`. The chat page renders its initial
history from the same shape (`chat/presenters.py: message_data`).

`message`, `user` and `name` are plain text. Clients must insert them as text
(`textContent`), never as HTML.

#### Replies and the `reply_to` object

Every message object (the page's initial JSON, `GET /chat/rooms/<uuid>/messages/`,
`save_message` and `message_updated`) has a `reply_to` key. It takes one of
four forms, built for each viewer when the message is sent or loaded:

| Case | `reply_to` |
| --- | --- |
| Plain message, a deleted reply, or the original was removed from the database | `null` |
| You can't see the original (you cleared it, or joined after it) | `{"id": "<uuid>", "available": false}` |
| The original is deleted | `{"id": "<uuid>", "available": true, "deleted": true, "user": "maya", "name": "Maya Rao"}` |
| Otherwise | `{"id": "<uuid>", "available": true, "deleted": false, "user": "maya", "name": "Maya Rao", "excerpt": "Can we keep Graphite + Coral as the default?"}` |

A viewer who can't see the original gets only its id: never its author or
text. `excerpt` is the original's current text with every run of whitespace
collapsed to one space, trimmed, and cut to the first 200 characters (no
ellipsis). `user`, `name` and `excerpt` are plain text.

For a new reply, and for an edit or delete of a reply, the server splits the
recipients in two: people who can see the original get the full quote, the
rest get `{"id": "<uuid>", "available": false}`. Each group gets its own
frame (one extra query to find who can see the original).

When an original is edited or deleted, its `message_updated` frame is the
usual one. Clients update every loaded quote whose `reply_to.id` matches it:
the new excerpt (computed from `message` with the same rule) or the deleted
state. Quotes shown as unavailable stay unavailable.

#### Reactions and the `reactions` list

Every message object (the page's initial JSON, `GET /chat/rooms/<uuid>/messages/`,
`save_message` and `message_updated`) has a `reactions` key:

```json
"reactions": [
  {"emoji": "thumbs_up", "count": 2, "users": [
    {"user": "maya", "name": "Maya Rao"},
    {"user": "lee", "name": "Lee Chen"}
  ]},
  {"emoji": "party", "count": 1, "users": [{"user": "arjun", "name": "Arjun Kumar"}]}
]
```

- Only emoji with at least one reaction are listed, in the fixed order
  (`thumbs_up`, `heart`, `laugh`, `wow`, `sad`, `party`).
- `users` are in the order they reacted; `count` is the length of `users`.
  `user` is the username and `name` the full name, or the username when no
  name is set. Both are plain text.
- Names go to everyone who can see the message.
- Deleted messages, system messages and new messages (`save_message`) have
  `"reactions": []`, and so does the message in inbox `room_activity` frames.
- Clients work out which reactions are yours by comparing `user` with your
  own username.

The page gets the six emoji from `<script id="reaction-emoji">` (Django's
`json_script`): `[{"key": "thumbs_up", "char": "👍", "label": "Thumbs up"}, …]`
in display order.

#### Mentions and the `mentions` list

Every message object (the page's initial JSON, `GET /chat/rooms/<uuid>/messages/`,
`save_message`, `message_updated` and the message in inbox `room_activity`
frames) has a `mentions` key: the members the text names, each once, in the
order they first appear.

```json
"mentions": [{"user": "maya", "name": "Maya Rao"}, {"user": "anika", "name": "Anika Shah"}]
```

- A mention is `@` and a member's exact username in any case, not right after
  a letter, digit or underscore, and not running on into a longer handle. Only
  the room's current members other than the author count. The full rules are
  in [the data model](./data-model.md#chatmention).
- `user` is the username and `name` the full name, or the username when no
  name is set. Both are plain text.
- Text that names nobody, deleted messages and system messages have
  `"mentions": []`. An edit sends the new list in `message_updated`.
- Clients highlight only the names in the list, finding them in `message`
  with the same rules, and insert them as text. There is no other marker in
  `message`.
- Messages from before mentions existed have `[]`.

### `reactions_updated` (to people who can see the message)

```json
{"type": "reactions_updated", "id": "8f5c…", "reactions": [{"emoji": "heart", "count": 1, "users": [{"user": "arjun", "name": "Arjun Kumar"}]}]}
```

Sent after each change made with `react`, once the change commits. It holds
the message's whole `reactions` list (the same shape as above), not just the
change. It goes to current members who can still see the message, so people
who cleared it, joined after it or were removed don't get it. A no-op `react`
sends it to the sender's socket only. It is never sent as `message_updated`,
and nothing goes to the inbox socket.

### `typing` (to every socket in the room, including yours)

```json
{"type": "typing", "user": "maya", "name": "Maya Rao"}
```

Clients ignore their own and show "Maya Rao is typing…" for 4 seconds or
until that person's message arrives.

### `room_updated` (to current members)

```json
{"type": "room_updated", "room": "<room uuid>", "name": "Design crew", "color": "violet", "member_count": 4}
```

`color` is the group's colour key, or `""` for the palette accent.

Sent after any group change (members added or removed, admins changed,
renamed, recoloured). Clients update the header and sidebar and reload the Details panel
if it's open.

### `message_updated` (to people who can see the message)

Sent after an edit or delete, with the same fields as `save_message`. A deleted
message has `"deleted": true`, an empty `message`, `"reply_to": null`,
`"reactions": []` and `"mentions": []` (deleting a message removes its
reactions and mentions); an edited one has `"edited": true`, keeps its
current `reactions` and carries its new `mentions`. The same people also get a `room_refresh` frame on their
inbox socket (see below).

You can only edit or delete your own messages that you can still see. After
you clear your history, your older messages can't be edited or deleted by
you (the server answers `403`).

### `clear_room` (to all of the requesting user's sockets in the room)

```json
{"type": "clear_room", "cleared": true, "for": "maya"}
```

Every tab the user has open on this room gets it, so each one clears its
history. Other members get nothing.

### `messages_deleted` (to people who could see the messages)

```json
{"type": "messages_deleted", "ids": ["8f5c…", "3b1d…"]}
```

Sent after a `clear_room` with `delete_mine` deletes messages. Each socket
gets only the ids of the deleted messages its user could see, so a person who
joined later or cleared the message doesn't learn of it. A frame holds up to
500 ids; a longer list comes in several frames. The page marks each message
"Message deleted" and updates any quote of it. Each person's inbox sockets also
get a [`room_refresh`](#inbox-socket) for the room, since the preview may have
changed.

### `seen` (to the author's sockets only)

Sent when a member reads the room (a `read` frame, opening the room, or
sending) and that moves their read marker past the author's newest
undeleted conversation message. One frame per author, to that author's
sockets only (`visible_to`), after commit.

```json
{"type": "seen", "user": "arjun", "name": "Arjun Rao", "read_at": "2026-01-01T10:00:00+00:00", "message": "<uuid of the author's newest message>", "everyone": false}
```

- Nothing is sent when the reader hides read receipts, when the author hides
  theirs, when the reader can't see the message (joined after it, or
  cleared it), or when the author's newest message is newer than the read
  marker.
- `everyone` is true only when every eligible member has read the message
  and none of them hides receipts. Eligible means a current member who can
  see the message (`visible_for`) and isn't the author, so someone who
  joined later can't influence it. It is never "N of M", which would reveal
  who hides receipts.
- There is no live retraction: turning receipts off later changes the next
  page load, endpoint answer or frame, not what a client already shows.
- Receipts follow a person's reciprocal setting: someone who hides theirs
  gets no `seen` frames and appears in nobody's receipt.
- After the author's newest message is deleted, or after a reconnect, the
  page fetches `GET /chat/rooms/<uuid>/receipt/` (see
  [screens.md](./screens.md)): `{"receipt": null}` or `{"receipt":
  {"message", "seen_by": [{"username", "name", "read_at"}], "everyone"}}`,
  for the viewer's newest undeleted conversation message. Members only
  (404 otherwise, like `summary`); `null` when the viewer hides receipts.

### `error` (to the requesting socket only)

```json
{"type": "error", "code": 400, "message": "Message cannot be empty", "ts": "…", "for": "save_message"}
```

Sent for invalid JSON, a non-object payload, an unknown `type`, an empty or
over-long message, an unknown `kind` or a `/me` that is a reply (`400`), a
`delete_mine` that isn't a boolean (`400`), a refused reply, editing or
deleting a message you can't change, a refused, rate-limited or failed
reaction (`400`, `429`, `503`), a write frame over the
[write limit](#rate-limits) (`429` "Slow down"), and when a connection is
refused (`403`, `404`).

`for` is the `type` of the client frame the error answers (`save_message`,
`edit_message`, `delete_message`, `react`, …), so the page can tell which
request failed: it puts a refused reply's text and target back only for
`"for": "save_message"`, and takes back an unconfirmed reaction only for
`"for": "react"`. `for` is absent when the error doesn't answer a
known frame type: invalid JSON, a non-object payload, an unknown `type`, and
refusals (on connect, or when membership is checked on a frame).


## Inbox socket

```
ws[s]://<host>/inbox/
```

Signed-in users only; otherwise the socket is accepted and closes with `4401`. Each open
inbox socket is recorded as a `Connection`. You are **online** while any of
your connections was seen in the last 90 seconds.

### Client to server

```json
{"type": "ping"}
```

Send every 30 seconds. Refreshes your connection and returns a new
`presence_snapshot`.

### Server to client

**`presence_snapshot`**, on connect and after each ping: the people you share
a room with who are online now.

```json
{"type": "presence_snapshot", "online": ["arjun", "anika"]}
```

Hiding online status is reciprocal: people who hide theirs never appear in
anyone's snapshot or `presence` frames, no `presence` frame is sent about
them, and a viewer who hides theirs gets an empty snapshot and no `presence`
frames. When someone turns the setting on or off while connected, their
contacts who show online get a `presence` frame for them, and their own inbox
sockets get an `inbox.snapshot` event that arrives as a fresh
`presence_snapshot` (empty while hidden), so every tab updates at once.

**`presence`**, when someone you share a room with comes online (their first
connection) or goes offline (their last connection closes).

```json
{"type": "presence", "user": "arjun", "online": false}
```

**`room_activity`**, to every member when a message is sent in one of their
rooms, with their own counts for that room. The page uses it to update the
preview, move the room to the top and show the unread and "@" badges, except
for the room already open. The embedded message always has `"reply_to": null`
and `"reactions": []`: the room list shows a reply's own text, never its
quote, and never shows reactions. It carries the message's `mentions` list.
For a whisper it goes only to the whisper's audience (the sender and the recipients), never to other members, and the message carries `whisper_to`; the room list may preview it as "Whisper: ...". The same audience gets the `room_refresh` for its edits and deletes, and the room objects in `room_added` and the room list carry `last_whisper` (true when the last message the viewer can see is a whisper).

```json
{
  "type": "room_activity",
  "room": "<room uuid>",
  "unread": 3,
  "mentions": 1,
  "for_you": "mention",
  "message": {"id": "…", "message": "@maya standup in 5", "user": "anika", "…": "…", "reply_to": null, "reactions": [], "mentions": [{"user": "maya", "name": "Maya Rao"}]}
}
```

| Key | Value |
| --- | --- |
| `unread` | Your unread messages in the room, up to 100 |
| `mentions` | How many of those mention you or reply to one of your messages that you can still see, up to 100. Always `0` in direct chats |
| `for_you` | This message relative to you: `"mention"` if it names you, `"reply"` if it replies to a message of yours you can still see, else `null`. A reply that also names you is `"mention"`. Always `null` in direct chats and for the author |

The counts are worked out when the message is sent, so they can reach the
page out of order. The page skips the counts (`unread` and `mentions` are
not applied, but the row still moves and shows the preview) when the
message was sent at or before the `read_at` of the room's last `room_read`
frame, or before the newest message whose counts the page already applied.

The channel layer event behind it also holds the room type, the author's id,
the mentioned ids, the replied-to author's id and `counts` (that member's
`[unread, mentions]`), so each inbox socket can set `for_you` without loading
the room or running a query. None of these reach the client.

**`room_read`**: sent to all of your inbox sockets when you mark a room read
(a page load with `?room=`, or the room socket's `read` frame) and messages
from others arrived since your last read. Your other tabs and devices clear
that row's unread and "@" badges and close its notifications. Nothing is sent
when nothing was newly read. It is sent straight away, not after a commit.

`read_at` is the time the room was marked read, as an ISO 8601 string with
the UTC offset. The page uses it to skip older `room_activity` counts (see
above).

```json
{"type": "room_read", "room": "<room uuid>", "read_at": "2026-12-02T10:15:00.123456+00:00"}
```

**`room_added`**, **`room_changed`**, **`room_removed`**, **`room_refresh`**,
**`rooms_muted`**: keep the room list live. All five are sent only after the
database change commits, and none if it rolls back.

| Frame | Sent to | When |
| --- | --- | --- |
| `room_added` | People who gain a room | A direct chat or group is created with them in it, or they're added to a group |
| `room_changed` | Members at commit time, except people just added | A group is renamed or recoloured, or people are added, removed or leave |
| `room_removed` | People who lose a room | They're removed or leave (their other tabs), or the group is deleted |
| `room_refresh` | Current members who can see the message; or only the person who cleared | A message is edited or deleted; or someone clears a chat's history (their other tabs and devices) |
| `rooms_muted` | The person who muted or unmuted (all their tabs) | The Details "Mute notifications" toggle, or Settings "Unmute selected" |

`room_added` carries that person's own view of the room (a direct chat is
titled with the other person's name):

```json
{
  "type": "room_added",
  "room": {
    "id": "<room uuid>", "title": "Launch prep", "initials": "LP", "type": "group",
    "color": "", "member_count": 3, "last_content": "", "last_at": null, "last_is_mine": false,
    "unread": 0, "mentions": 0, "muted": false, "other_username": "",
    "member_usernames": ["arjun", "maya", "sam"]
  },
  "added_by": "Maya Rao"
}
```

`added_by` is always present. It is the display name (full name, or username)
of who started the chat or added you, and `null` on the frame the actor gets.
The chat page announces "Maya Rao added you to Launch prep" (or "… started a
chat with you" for a direct chat) in a visually hidden `#rooms-status` region.

`unread` is your unread messages in the room. `mentions` is how many of those
mention you or reply to one of your messages that you can still see; it is
always `0` for direct chats. Both stop at 100 (the page shows "99+"). There is
no separate read state: opening or reading the room clears both.

`muted` is `true` when you muted the chat. `unread` is still the real count:
the page hides it, dims the row, adds a bell-off icon and leaves the chat out
of the tab title except for its "@" count. Every room object has `muted`
(the page, `room_added`, the summary endpoints); `room_changed` doesn't,
since it is the same for every member.

`room_changed` is one partial room object, the same for every member, and is
only sent for groups. It has only these keys (`color` is the group's colour
key, or `""`); the page applies them and never
touches the preview, time or unread count from it. When the member list
changes, the page asks for a fresh `presence_snapshot` (a `ping`).

```json
{
  "type": "room_changed",
  "room": {
    "id": "<room uuid>", "title": "Launch prep", "initials": "LP",
    "color": "", "member_count": 3, "member_usernames": ["arjun", "maya", "sam"]
  }
}
```

People who are added get `room_added`, not `room_changed`. The person who is
removed or leaves gets only `room_removed`. When the last member leaves, the
group is deleted and no `room_changed` is sent.

```json
{"type": "room_removed", "room": "<room uuid>"}
```

`room_refresh` means the room's preview or counts may have changed (for
example, its last message was deleted, or you cleared its history in another
tab, so its unread and "@" badges drop to zero). The page refetches that row
from `GET /chat/rooms/<uuid>/summary/`.

```json
{"type": "room_refresh", "room": "<room uuid>"}
```

When a single message is deleted, the frame also carries `deleted`, the id of
that message. Pages with another room open close its notification. Edits don't
send it.

```json
{"type": "room_refresh", "room": "<room uuid>", "deleted": "<message uuid>"}
```

`rooms_muted` says you muted (`"muted": true`) or unmuted (`false`) these
rooms. It is one frame however many rooms changed (Settings can unmute up to
500 at once), and only rooms whose state really changed are listed. The page
updates those rows without fetching them, and keeps an open Details panel's
toggle in step. Nobody else is told: other members' lists don't change.

```json
{"type": "rooms_muted", "rooms": ["<room uuid>", "<room uuid>"], "muted": false}
```

**`notify`**: a browser notification for you, built by the server
(`chat/notifications.py`). The server has already applied your settings,
mutes, what you can see and the rate limits; the page decides only whether
this tab shows it (see [Notifications in the browser](#notifications-in-the-browser)).

```json
{
  "type": "notify",
  "kind": "mention",
  "room": "<room uuid>",
  "message": "<message uuid>",
  "tag": "room:<room uuid>",
  "title": "Maya Rao mentioned you in Ops",
  "body": "@lee can you check the deploy?",
  "url": "/chat/?room=<room uuid>",
  "nid": "5f0c2a9e4b7d41c8a3e6f1b2d9c07e54",
  "silent": false
}
```

| Key | Value |
| --- | --- |
| `nid` | A unique id (hex) for this notification. Tabs elect the one that shows it by `nid`, so two notifications with the same tag (two reactions to one message, say) are both shown |
| `silent` | `true` when the sender is over the per-sender limit (below): the page updates the notification with the same tag without a sound or alert (`silent: true`, `renotify: false`). Otherwise `false` |
| `kind` | `direct`, `mention`, `reply` or `reaction` |
| `room` | The room's UUID |
| `message` | The message's UUID, as a string: the new message, or the message that got the reaction |
| `tag` | `room:<room uuid>` for messages, so a newer one replaces the older; `reaction:<message uuid>` for reactions |
| `title` | Who and where (below) |
| `body` | The message text, or a fixed phrase when **Show message text** is off |
| `url` | `/chat/?room=<room uuid>`. The page builds its own link from `room` and doesn't use this |

Who gets one:

| Kind | Sent to | Setting |
| --- | --- | --- |
| `direct` | The other member of a direct chat, for every message, unless they muted it | Direct messages |
| `mention` | Group members the message mentions | Mentions |
| `reply` | In a group, the author of the message it replies to, if they can still see that message | Replies |
| `reaction` | The author of the message, when someone else adds a reaction, if they are still a member who can see the message and haven't muted the chat | Reactions to your messages |

- Never for your own messages or reactions, and never for edits: mentions
  added by an edit don't notify. Removing a reaction doesn't notify.
- A muted group still notifies for mentions and replies ("@" gets through).
  A muted direct chat never notifies, and a muted chat never notifies for
  reactions.
- A reply that also mentions you is `mention`. If Mentions is off and
  Replies is on, it comes as `reply`; nothing comes only when both are off.

Titles and bodies (the sender's name is the full name, or the username):

| Kind | `title` (direct chat) | `title` (group) | `body`, text on | `body`, text off |
| --- | --- | --- | --- | --- |
| `direct` | `Maya Rao` | | The message | `Sent a message` |
| `mention` | | `Maya Rao mentioned you in Ops` | The message | `Mentioned you` |
| `reply` | | `Maya Rao replied to you in Ops` | The message | `Replied to you` |
| `reaction` | `Maya Rao` | `Maya Rao in Ops` | `Reacted 👍: <your message>` | `Reacted 👍 to your message` |

The message text is put on one line (every run of whitespace becomes one
space) and cut to 100 characters (code points), with "…" when it was cut.
`title` and `body` are plain text; the page passes them to the browser's
`Notification`, never as HTML. With **Show message text** off, no message
text is in the frame. (The `room_activity` frame still carries the message
for the room list preview; the setting is about what the operating system
shows.)

Rate limits. The frames that update the room list and its counts always
come.

| Limit | Key | Past the limit |
| --- | --- | --- |
| 3 per 60 seconds from any one sender | Recipient and sender, checked first | Still sent, with `"silent": true`, so a fast conversation keeps the notification's text current without alerting each time |
| 10 per 60 seconds in all | Recipient | Dropped |
| 1 per 5 minutes for the same reaction | Reactor, message and emoji, so turning an emoji on and off doesn't notify each time | Dropped |

The counts live in the Django cache (`core/ratelimit.py`), so every process
sharing the cache uses the same count. Use Redis for that in production (see
[setup.md](./setup.md#notifications)).

After a `room_added` frame the page sends a `ping`, so the next
`presence_snapshot` includes the new room's members.

### Notifications in the browser

Only the chat page opens the inbox socket, so notifications come only while
Relay's chat page is open in a tab. `chat/js/notifications.js` shows a
`notify` frame only when all of these hold:

- the browser supports notifications (`Notification` exists and can be
  constructed; phones say no) and the page is a secure context (HTTPS, or
  localhost),
- permission is `granted` and notifications are on for this device
  (`localStorage` key `relay.notify.device` is `on`, set in
  Settings → Notifications),
- this tab is hidden and no other Relay tab is visible or was in the last
  2 seconds, and
- this tab wins the election among the hidden tabs, so only one alerts.

Tabs talk over the `relay-visibility` BroadcastChannel
(`core/js/tabs.js`, on every signed-in page):

| Message | Meaning |
| --- | --- |
| `{"type": "hello", "id": …}` | A new tab; visible tabs answer `visible` |
| `{"type": "visible", "id": …}` | This tab became visible |
| `{"type": "hidden", "id": …}`, `{"type": "gone", "id": …}` | This tab was hidden, or closed (`pagehide`) |
| `{"type": "claim", "key": …, "at": …, "id": …}` | Election without Web Locks (below) |
| `{"type": "read", "room": "<uuid>"}` | This tab opened or showed the room: close its notifications |
| `{"type": "deleted", "message": "<uuid>"}` | A message was deleted: close its notifications |

The election uses the Web Lock `relay-notify:<nid>`: the first tab
to take it shows the notification and holds it for 5 seconds. Without Web
Locks, tabs post claims for 150 ms and the most recently visible one wins.

The notification uses the frame's `tag` with `renotify: true` and the
system's default sound, or `silent: true` and `renotify: false` when the
frame is `silent`. Clicking it focuses the window, closes it and opens
`/chat/?room=<uuid>` in the same tab, unless that room is already open.
Opening a room, or the tab becoming visible with a room open, closes that
room's notifications (messages and reactions) in every tab. A deleted
message closes its notifications in every open Relay tab, whichever room is
open. A `room_read` frame (you read the chat in another tab or on another device) closes that chat's notifications the same way.

### When the open room goes away

If `room_removed` names the room you have open, or a resync no longer lists
it, the page reconnects that room's socket instead of guessing why:

1. A refusal with `4403` shows the "You’re no longer in <name>" pane; `4404`
   shows "<name> was deleted".
2. If the socket stays open for 1 second, you're still a member (for example,
   you were added back), and the page fetches the room's row again.
3. If neither happens within 3 seconds (for example, you're offline), the page
   shows the "no longer in" pane.

### Missed frames and resync

If a `room_activity` or `room_changed` frame names a room the page doesn't
list (a `room_added` frame was missed), the page fetches the row from
`GET /chat/rooms/<uuid>/summary/`, which returns the same `room` object as
`room_added`.

Every time the inbox socket opens, the page fetches the whole list from
`GET /chat/rooms/summaries/` and makes the page match it: missing rooms are
added, rooms not in the list are removed, and titles, previews, unread and
"@" counts are updated. This includes the first connect after page load: frames
sent between the server rendering the page and the socket joining its group
would otherwise be lost.

```json
{"rooms": [{"id": "<room uuid>", "title": "Launch prep", "…": "…"}]}
```

The rooms are the same objects as `room_added`, most recent first. A row that
a live frame changed after the fetch started keeps the live version, and a
room removed after the fetch started isn't added back.

Presence and activity use the database and the channel layer, so they work
across server processes when `REDIS_URL` is set. Connections left behind by
a crashed process stop counting after 90 seconds and are deleted after an
hour.
