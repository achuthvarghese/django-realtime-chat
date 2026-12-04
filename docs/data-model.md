# Data model

```mermaid
erDiagram
    User ||--o| Preference : "has"
    User ||--o{ Membership : "has"
    Room ||--o{ Membership : "has"
    Room ||--o{ Message : "contains"
    User ||--o{ Message : "sends"
    User }o--o{ Message : "can see (visible_for)"
    Message |o--o{ Message : "replied to by (reply_to)"
    Message ||--o{ Reaction : "has"
    User ||--o{ Reaction : "reacts with"
    Message ||--o{ Mention : "names"
    User ||--o{ Mention : "is named in"
    User ||--o{ ReadState : "has"
    Room ||--o{ ReadState : "tracked by"
    User ||--o{ Connection : "has open"
```

## `auth.User`

Django's built-in user model. `username` follows the
[username rules](./screens.md#username-rules) (enforced by the signup form and
applied to older accounts by migration `account/0002_conform_usernames`).
`first_name`, `last_name` and `email` are edited in Settings → Profile.

## `chat.Room`

| Field | Notes |
| --- | --- |
| `id` | UUID primary key; used in URLs and the WebSocket path |
| `name` | Up to 50 characters. Groups show it as the title; private rooms show the other person's name instead |
| `type` | `private` (exactly two members, one per pair of people) or `group` |
| `color` | A group's avatar colour: `coral`, `amber`, `lime`, `teal`, `sky`, `indigo`, `violet` or `rose` (`Room.Colors`), or `""` for the palette accent (the default). Admins set it in the Details panel. Always `""` for direct chats |
| `members` | Many-to-many to `User` (`user.rooms`) through `Membership` |
| `created_at` | Set on creation |
| `created_by` | The group's creator (null for direct chats, or if the account is deleted) |

Rooms are created by `chat/services.py`: `get_or_create_direct_room` and
`create_group_room`. Group changes go through `chat/groups.py`; `set_color`
changes `color`.

Migration `chat/0010_room_color` adds `color` (a `CharField`, 10 characters,
blank, default `""`). It changes no data, so every group keeps the palette
accent until an admin picks a colour. On SQLite, Django rebuilds the
`chat_room` table once to add it.

## `chat.Membership`

| Field | Notes |
| --- | --- |
| `room`, `user` | Unique together (`room.memberships`, `user.memberships`) |
| `is_admin` | Admins can rename, colour, remove members, change admins and delete the group |
| `joined_at` | When they joined; decides who becomes admin when the last admin leaves |
| `muted_at` | When the member muted the chat; null when not muted. Muting again keeps the first time. Settings lists muted chats newest first by it |

Stored in `chat_room_members`, the table Django first created for
`Room.members`. Migration `chat/0004_group_admins` adopted it without copying
rows, then made each existing group's earliest-added member its admin and
creator.

A muted chat keeps counting unread, but the room list hides the count,
leaves it out of the tab title except for its "@" count, and it notifies
only for mentions and replies (see
[screens.md](./screens.md#notifications-and-mute)). Leaving or being removed
deletes the row, so rejoining starts unmuted. Migration
`chat/0008_membership_muted_at` adds the nullable column (a plain
`ADD COLUMN` on SQLite, no table rebuild). Mute changes go through
`chat/services.py`: `set_muted`, `muted_rooms` and `unmute_rooms` (at most
`MAX_UNMUTE` = 500 ids per call). Memberships are in the Django admin.

## `chat.Message`

| Field | Notes |
| --- | --- |
| `id` | UUID primary key |
| `content` | Text, 1 to 4000 characters after trimming (enforced by the consumer) |
| `kind` | `text`, `action` for a `/me` line (shown as "* Name text"), or `system` for group events written by the server |
| `room`, `user` | Where and by whom |
| `created_at` | Set on creation; messages are ordered by it (indexed with `room`) |
| `edited_at` | Set when the author edits the text |
| `deleted_at` | Set when the author deletes it; `content` is emptied at the same time |
| `visible_for` | Members who can still see the message. Set to all room members on send; **Clear history** removes the requesting user. Search and every "for you" count need the viewer to be here |
| `whisper` | True for a whisper (a group message only the sender and chosen recipients see). Plain boolean, default false; set together with `whisper_to` when the message is saved and never changed |
| `whisper_to` | The recipient snapshot of a whisper (the sender isn't in it). Many-to-many to `User` (`user.whispered_in`); empty for normal messages. Used only for the label ("Whisper to A, B"); never derived from `visible_for`, which clearing history shrinks. If a recipient's account is deleted their row goes and the label shows fewer names |
| `reply_to` | The message this one replies to, or null. Foreign key to `Message` (`message.replies`), `on_delete=SET_NULL`, indexed. Never changed by an edit |
| `mentions` | Members named with `@username` in the text. Many-to-many to `User` (`user.mentioned_in`) through [`Mention`](#chatmention); no column of its own |

### Whispers

A whisper is a message with `whisper = true` in a **group** room. Its
`visible_for` is its audience: the sender plus the recipients who were members
when it was sent. Every query that shows messages, counts unread, searches,
quotes, reacts, notifies or builds a preview already works from `visible_for`,
so a non-recipient gets nothing from a whisper: no history row, no frame, no
unread or mention count, no notification, no search hit, no preview, no
receipt. Late joiners are never added, so they never see it. Recipients are
fixed at send time. Rules enforced when saving (`services.resolve_whisper`):
recipients are current members other than the sender, at least one, and not
every other member; direct chats can't carry a whisper, and neither can system
events (the check constraint `message_system_not_whisper` guards the latter);
a reply to a whisper is always a whisper to the same people. Mention rows of a
whisper only name its audience, on save and on edit. Admins get no extra access
through the app; Django `/admin` shows `content` as for any message.

A member who is removed and added again regains the whispers they were a recipient of (and gets replies to them), as with every message: `visible_for` rows are not removed when someone leaves. A `/whisper` text sent without `whisper_to` is refused ("Say who to whisper to, like /whisper @name"), so it can't be stored as a normal message. Typing suppression while whispering is client-side only; the server has no typing state per audience. Receipts follow the author's newest message, so after a whisper it is the receipt of the whisper (audience only).

Migration `chat/0011_message_whisper` adds both fields and the constraint. It
needs no data migration (existing messages are not whispers).

Room summaries carry `last_whisper`: whether the last message the viewer can
see is a whisper (the room list may preview it as "Whisper: ...").

One check constraint, `message_reply_valid`, guards replies:
`reply_to` is null, or the message is a `text` message and doesn't reply to
itself. So an `action` message can't be a reply. The consumer also checks that
the original is in the same room, is a text or action message, isn't deleted
and is visible to the sender (see
[the protocol](./websocket-protocol.md#save_message)).

Quotes are live: the reply stores only the original's id, never a copy of its
text. Each time a reply is shown, the server reads the original and builds the
quote for that viewer: its author and an excerpt of its current text, "Message
deleted" once the original is deleted, or nothing but the id for a viewer who
can't see the original. If the original row is removed from the database, the
reply's `reply_to` becomes null and it shows as a plain message. A deleted
reply shows no quote.

Migration `chat/0005_message_reply_to` adds the field and the constraint. It
needs no data migration.

An `action` message is a text message written with `/me`. It works like a
text message for mentions, reactions, edits, deletes, unread counts and
notifications, and can't be a reply. The constant `Message.CONVERSATION_KINDS`
holds the kinds people write (`text` and `action`), and every "is this a
conversation message" filter uses it. `system` events are never in it.
Migration `chat/0009_message_action_kind` only changes the `choices` of `kind`
(an `AlterField`): no column changes and no data is touched.

**Also delete my messages** (the Clear history option, `delete_own_messages`)
sets `deleted_at` and empties `content` on every undeleted `text` or `action`
message you wrote in the room, including ones you cleared from your view. It
then deletes the reactions and mention rows of those messages, in the same
transaction, with a fixed number of queries.

Message search (`GET /chat/search/`) reads `content` with `icontains` and
keeps only messages in your `visible_for`, not deleted, of kind `text` or
`action`, in rooms you're a member of now. A message can't be found by someone
who cleared it, joined after it or left the room. On SQLite, `LIKE` folds case
for ASCII letters only, so `É` doesn't match `é`. There is no index for search,
so it reads the messages you can see.

`chat/presenters.py: message_data` turns a message into the JSON shape used by
the page and the socket.

## `chat.Reaction`

One person's emoji on one text or action message. A person can add several emoji to a
message, but only one of each.

| Field | Notes |
| --- | --- |
| `message` | Foreign key to `Message` (`message.reactions`), `on_delete=CASCADE`. No separate index: the unique constraint starts with `message` |
| `user` | Foreign key to `User` (`user.reactions`), `on_delete=CASCADE` |
| `emoji` | One of the six `ReactionEmoji` keys, up to 16 characters. The key is stored, never the character |
| `created_at` | Set on creation; reactions are ordered by it (then `id`) |

`ReactionEmoji` (in `chat/models.py`) is the fixed set, in display order. Its
label is the emoji character; the names used in labels and tooltips live in
`chat/presenters.py: REACTION_NAMES`.

| Key | Character | Name |
| --- | --- | --- |
| `thumbs_up` | 👍 | Thumbs up |
| `heart` | ❤️ | Heart |
| `laugh` | 😂 | Laughing |
| `wow` | 😮 | Surprised |
| `sad` | 😢 | Sad |
| `party` | 🎉 | Party |

Two constraints:

- `unique_reaction`: one row per `message`, `user` and `emoji`.
- `reaction_emoji_valid`: `emoji` is one of the six keys.

Reactions stay when the person who reacted leaves the room, is removed or
clears their history (after clearing, they can no longer change a reaction on
a message they cleared). Deleting a message removes its reactions in the same
transaction. Deleting the user, or removing the message row, removes them
through the cascade. Only text and action messages can have reactions;
system and deleted messages never do.

`chat/presenters.py: reactions_for_messages` builds the `reactions` list of
every message object (see
[the protocol](./websocket-protocol.md#reactions-and-the-reactions-list)) for
a page of messages in one query.

Migration `chat/0006_reaction` creates the table and its constraints. It
changes no data and can be reversed.

## `chat.Mention`

One member named with `@username` in one message.

| Field | Notes |
| --- | --- |
| `message` | Foreign key to `Message` (`message.mention_rows`), `on_delete=CASCADE`. No separate index: the unique constraint starts with `message` |
| `user` | Foreign key to `User` (`user.mention_rows`), `on_delete=CASCADE` |

One constraint, `unique_mention`: one row per `message` and `user`.
`Message.mentions` reaches the same rows as a many-to-many field.

`chat/mentions.py` finds mentions in the text when the message is saved, in
the same transaction:

- A mention is `@` followed by a candidate's exact username. Candidates are
  the room's current members other than the author. Anyone else (yourself,
  an unknown name, a non-member, someone who left) stays plain text, and the
  author isn't told.
- Case doesn't matter: both sides are compared with `casefold()`, so
  `@MAYA` names `maya`.
- The `@` must not follow a letter, digit or underscore, so `x@maya`
  names nobody. The username must not run on into a longer word or handle:
  `@mayabee` and `@lee.chen` don't name `lee`, but `@lee,` and `@lee.` do.
- Where two usernames both fit at the same `@` (`lee` and `lee.chen`), the
  longer one wins.
- Each person counts once per message, in order of their first mention.
- Only the first 200 eligible `@` signs of a message are looked at, so a
  message made of `@` signs costs no more than a normal one.

Usernames are matched directly rather than with a username pattern, so
accounts made with `createsuperuser` (which may contain `@`, `+` or `.`) can
be mentioned too.

When the author edits the text, the mentions are worked out again against
the current members other than the author, and rows are added or removed to
match. Who has cleared their history isn't consulted, so the edit can't tell
the author who did. An unchanged edit keeps the rows as they are. Deleting a
message removes its mentions in the same transaction, as with reactions.
**Clear history** leaves the rows alone: a Mention records what the text
says, so the author's view of their own message never changes when someone
clears (which would reveal who did). **Also delete my messages** is the one
exception: it deletes the mention rows of the messages it deletes, because
those messages no longer exist. Everything that is "for you" (the "@"
count, `for_you`, and anything added later such as notifications) also
requires the message to be in your `visible_for`, so cleared messages never
count or surface for you. Deleting the user, or removing the
message row, removes them through the cascade. Direct chats store mentions
too, but they never count towards the "@" badge.

`chat/presenters.py: mentions_for_messages` builds the `mentions` list of
every message object (see
[the protocol](./websocket-protocol.md#mentions-and-the-mentions-list)) for a
page of messages in one query.

Migration `chat/0007_mention` creates the table with its constraint. It adds
`Message.mentions` to the model state only
(`SeparateDatabaseAndState`): the field has no column, and adding it as a
normal field would make SQLite rebuild the whole `chat_message` table. It
fills in nothing for older messages (they show no mentions) and can be
reversed.

## `chat.ReadState`

| Field | Notes |
| --- | --- |
| `user`, `room` | Unique together |
| `last_read_at` | Messages from others after this are unread. No row means everything from others is unread |

Updated when the user opens the room, sends a `read` frame, or sends a
message. `chat/presence.py: unread_and_mentions` counts, for many rooms in one
grouped query, the unread messages (text and action messages from others after
`last_read_at` that you can see and that aren't deleted) and how many of
those are "for you": they mention you or reply to one of your messages that
you can still see (groups only). Each room's `last_read_at` comes from a correlated subquery. Both
counts stop at 100 per room. `unread_counts` returns just the unread part.
There is no separate read state for mentions: reading the room clears both.

## `chat.Connection`

| Field | Notes |
| --- | --- |
| `channel_name` | The inbox socket's channel; unique |
| `user` | Whose socket it is |
| `created_at`, `last_seen` | `last_seen` is refreshed by the 30-second ping |

A user is online while any connection has `last_seen` within 90 seconds.
Rows older than an hour are removed when anyone connects.

## `account.Preference`

| Field | Values | Default |
| --- | --- | --- |
| `user` | One-to-one (`user.preference`) | |
| `palette` | `graphite`, `midnight`, `slate`, `plum`, `moss`, `paper` | `graphite` |
| `mode` | `light`, `dark`, `system` | `system` |
| `density` | `compact`, `comfortable` | `compact` |
| `notify_direct` | Notify for direct messages | `True` |
| `notify_mentions` | Notify for mentions of you in groups | `True` |
| `notify_replies` | Notify for replies to your messages in groups | `True` |
| `notify_reactions` | Notify for reactions to your messages | `True` |
| `notify_show_text` | Put the message text in notifications; off sends a fixed phrase instead | `True` |
| `read_receipts` | Share read receipts (and see other people's); reciprocal | `True` |
| `show_online` | Show when I'm online (and see who else is); reciprocal | `True` |
| `updated_at` | Set on save | |

`Preference.NOTIFY_FIELDS` lists the five `notify_*` fields. They follow the
account; whether notifications are on at all is a per-device choice kept in
the browser. Migration `account/0003_notification_preferences` adds them
(SQLite rebuilds the small preference table).

`Preference.PRIVACY_FIELDS` lists the two privacy switches. Migration
`account/0006_privacy_preferences` adds them (both default to on, so
existing users are unchanged). Query helpers live in `account/privacy.py`;
a user with no row has both on.

A row is created the first time a user saves an appearance or notification
choice (or picks a palette during signup). Saves write only the fields that
changed (`update_or_create`), so Appearance in one tab and Notifications in
another can't undo each other. `Preference.for_user(user)` returns the saved row or an
unsaved one holding the defaults.

## `account.RecoveryCode`

One one-time [recovery code](./architecture.md#recovery-codes). Only a keyed
hash is stored; the code itself is shown once, when it is generated. Migration
`account/0004_recoverycode` creates the table and changes no data.

| Field | Values | Default |
| --- | --- | --- |
| `user` | Foreign key to `auth.User`, `related_name="recovery_codes"`, `CASCADE` (deleting the user deletes the codes) | |
| `code_hash` | 64 hex characters: HMAC-SHA256 of the normalised code (lower case, no spaces or dashes) | |
| `created_at` | When the set was made. The ten codes of one set share it | now |
| `used_at` | When the code was used | null (unused) |

Constraints and index:

- `UniqueConstraint` on `code_hash` (`recoverycode_hash_uniq`), so one hash
  can't appear twice.
- Index on `(user, used_at)` (`recoverycode_user_used`) for the counts and the
  lookup of unused codes.

The key is `RECOVERY_CODE_KEY` (env `DJANGO_RECOVERY_CODE_KEY`) when it is set.
Otherwise the key is derived from `SECRET_KEY`. Codes are hashed with the key in
force when they are made, so **rotating `SECRET_KEY` without a set
`RECOVERY_CODE_KEY` invalidates every code**. Setting the key for the first time
does the same for codes made before it.

State rules:

- A user is opted in while they have any rows, used or not. No rows means
  recovery codes are off.
- "N left" counts the rows with `used_at` null.
- Generating a set replaces the user's rows in one transaction, after locking
  the user row. Turning codes off deletes them all.
- A code is used with one conditional update (`used_at` is null), so two
  requests with the same code can't both succeed.
- Codes are never shown in the admin. The admin list is read-only
  (see [deploy.md](./deploy.md#reset-a-users-password)).

## `account.TOTPDevice`

A user's [authenticator app](./architecture.md#authenticator-app), used for the
second step of sign-in. Migration `account/0005_totpdevice` creates the table
and changes no data: nobody has 2FA until they turn it on.

| Field | Values | Default |
| --- | --- | --- |
| `user` | `OneToOneField` to `auth.User`, `related_name="totp_device"`, `CASCADE` | |
| `secret` | Fernet token of the base32 key (max 200 characters). The plain key is never stored | |
| `created_at` | When the row was made (setup start). Setups older than 1 hour expire | now |
| `confirmed_at` | When the first code was checked. Set means 2FA is on | null |
| `last_used_step` | Newest 30-second time step whose code was accepted | `0` |

Constraints:

- `CheckConstraint` `totp_step_nonneg`: `last_used_step >= 0`.
- One row per user, through the `OneToOneField`.

State rules:

- **2FA on** is a row with `confirmed_at` set. Every check filters on it.
- A row with `confirmed_at` null is a setup in progress. It never lets anyone
  sign in. Setup rows older than 1 hour are ignored. Starting setup again
  deletes the user's unconfirmed row and makes a new one.
- Turning 2FA off deletes the row. Recovery codes are not touched.
- A code is accepted for the previous, current and next 30-second step (about
  30 seconds of clock drift each way). Each step is accepted once: a claim is
  one conditional `UPDATE ... WHERE last_used_step < <step>`, so of two
  requests with the same code, only one wins. Setup confirmation claims the step in the same update
  that sets `confirmed_at`.

Encryption key:

- `secret` is encrypted with the keys in `DJANGO_TOTP_KEY` (env, comma-separated
  Fernet keys). The first key encrypts. All keys decrypt, so you can rotate:
  put the new key first and keep the old one after it. Stored values are not
  re-encrypted when read, so keep an old key as long as any row still needs it.
- Unset, one key is derived from `SECRET_KEY`. Rotating `SECRET_KEY` then makes
  stored keys unreadable.
- A value that can't be decrypted is logged and treated as no usable device.
  Sign-in then accepts recovery codes only. It never causes a 500 error.
- Generate a key with
  `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

See [setup.md](./setup.md#environment-variables) for the variables.
