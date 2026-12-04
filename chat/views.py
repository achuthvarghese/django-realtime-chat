import uuid

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Exists, OuterRef, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from chat import groups, presence, services
from chat.models import Message, Room
from chat.presenters import (
    display_name,
    initials,
    mentions_for_messages,
    message_data,
    reaction_emoji_table,
    reactions_for_messages,
    room_summaries,
    room_summary,
    room_title,
    rooms_for,
    whisper_people,
)
from chat.receipts import receipt_for
from chat.services import (
    MAX_GROUP_NAME,
    RoomError,
    clean_search_query,
    create_group_room,
    get_or_create_direct_room,
    search_excerpt,
    search_messages,
    search_people,
)
from core import ratelimit

User = get_user_model()

PAGE_SIZE = 50

# Message search: at most SEARCH_LIMIT requests per SEARCH_WINDOW seconds per user.
SEARCH_LIMIT = 20
SEARCH_WINDOW = 10


# What message_data reads, so a page doesn't load password hashes and other
# user fields it never shows.
_USER_FIELDS = ("username", "first_name", "last_name")
_MESSAGE_FIELDS = (
    "content",
    "kind",
    "whisper",
    "room_id",
    "created_at",
    "edited_at",
    "deleted_at",
)
MESSAGE_DATA_FIELDS = (
    *_MESSAGE_FIELDS,
    *(f"user__{f}" for f in _USER_FIELDS),
    *(f"reply_to__{f}" for f in _MESSAGE_FIELDS),
    *(f"reply_to__user__{f}" for f in _USER_FIELDS),
)


def history_page(room, user, before=None, limit=PAGE_SIZE):
    """Up to `limit` messages the user can see, oldest first, ending just
    before `before` (a Message) when given. Returns (messages, has_more).

    Three queries per page however many messages are replies or have
    reactions or mentions: each reply's original and its author come joined
    in, whether the user can see the original is an EXISTS on its visibility
    rows, and every reaction and every mention on the page come in one more
    query each."""
    can_see_original = Message.visible_for.through.objects.filter(
        message_id=OuterRef("reply_to_id"),
        message__room_id=OuterRef("room_id"),  # never quote across rooms
        user_id=user.pk,
    )
    qs = (
        Message.objects.filter(room=room, visible_for=user)
        .select_related("user", "reply_to__user")
        .only(*MESSAGE_DATA_FIELDS)
        .annotate(reply_visible=Exists(can_see_original))
    )
    if before is not None:
        qs = qs.filter(
            Q(created_at__lt=before.created_at)
            | Q(created_at=before.created_at, id__lt=before.id)
        )
    page = list(qs.order_by("-created_at", "-id")[: limit + 1])
    has_more = len(page) > limit
    page = page[:limit]
    reactions = reactions_for_messages(
        m.pk for m in page if not m.is_deleted and not m.is_system
    )
    mentioned = mentions_for_messages(page)
    whispers = whisper_people(page)
    return [
        message_data(
            m,
            reactions=reactions.get(m.pk, []),
            mentions=mentioned.get(m.pk, []),
            whisper_to=whispers.get(m.pk),
        )
        for m in reversed(page)
    ], has_more


def room_members(room):
    """The open room's current members for the composer's @ autocomplete:
    [{username, name, initials}] sorted by name (the viewer included; the
    page leaves them out)."""
    members = []
    for user in room.members.only("username", "first_name", "last_name"):
        name = display_name(user)
        members.append(
            {"username": user.username, "name": name, "initials": initials(name)}
        )
    members.sort(key=lambda m: (m["name"].lower(), m["username"].lower()))
    return members


def room_url(room):
    return f"{reverse('chat:chat')}?room={room.id}"


# Shown for a room id the user can't open, whether it never existed, was
# deleted, or they were removed: the same words, so nothing leaks.
ROOM_UNAVAILABLE = (
    "That chat isn’t available. You may have been removed, or it was deleted."
)


@login_required
def chat(request):
    room = None
    summary = None
    jump_message_id = ""
    room_messages = []
    has_more = False
    members = []
    receipt = None

    room_id = request.GET.get("room")
    if room_id:
        try:
            room = request.user.rooms.get(id=uuid.UUID(room_id))
        except (ValueError, request.user.rooms.model.DoesNotExist):
            # Unknown, deleted and forbidden rooms look the same.
            messages.info(request, ROOM_UNAVAILABLE)
            return redirect("chat:chat")
        presence.mark_read(request.user, room, notify=True)
        # A search result opens ?room=<id>&message=<id>: the page scrolls to
        # the message. Only a well-formed id is passed on.
        try:
            jump_message_id = str(uuid.UUID(request.GET.get("message", "")))
        except ValueError:
            jump_message_id = ""

    rooms = rooms_for(request.user)
    if room is not None:
        summary = next((r for r in rooms if r["id"] == str(room.id)), None)
        if summary is None:
            # Removed (or the room deleted) between the two queries.
            messages.info(request, ROOM_UNAVAILABLE)
            return redirect("chat:chat")
        room_messages, has_more = history_page(room, request.user)
        members = room_members(room)
        receipt = receipt_for(request.user, room)

    me = display_name(request.user)
    context = {
        "title": summary["title"] if summary else "Chats",
        "rooms": rooms,
        "room": room,
        "room_summary": summary,
        "room_messages": room_messages,
        "history": {"has_more": has_more, "page_size": PAGE_SIZE},
        "me": {"username": request.user.username, "name": me, "initials": initials(me)},
        "max_group_name": MAX_GROUP_NAME,
        "reaction_emoji": reaction_emoji_table(),
        "room_members": members,
        "jump_message_id": jump_message_id,
        # The viewer's read receipt (chat/receipts.py), or None.
        "receipt": receipt,
    }
    return render(request, "chat/chat.html", context)


@login_required
@require_GET
def people(request):
    """People search for starting chats: JSON list of matching users."""
    results = []
    for user in search_people(request.user, request.GET.get("q")):
        name = display_name(user)
        results.append(
            {"username": user.username, "name": name, "initials": initials(name)}
        )
    return JsonResponse({"results": results})


@login_required
@require_GET
def search(request):
    """Message search for the command palette: JSON, newest first (see
    services.search_messages). Plain text only; the client escapes it."""
    query = clean_search_query(request.GET.get("q"))
    if not query:
        return JsonResponse({"results": []})
    if not ratelimit.hit(f"search:{request.user.pk}", SEARCH_LIMIT, SEARCH_WINDOW):
        return JsonResponse({"error": "Slow down"}, status=429)
    results = []
    found = search_messages(request.user, query)
    whispers = whisper_people(found)
    for message in found:
        name = display_name(message.user)
        title = room_title(message.room, request.user)
        results.append(
            {
                "id": str(message.id),
                "room": {
                    "id": str(message.room_id),
                    "title": title,
                    "initials": initials(title),
                    "is_group": message.room.type == Room.RoomTypes.GROUP,
                    "color": (
                        message.room.color
                        if message.room.type == Room.RoomTypes.GROUP
                        else ""
                    ),
                },
                "user": message.user.username,
                "name": name,
                "initials": initials(name),
                "kind": message.kind,
                # Recipients of a whisper (see presenters.message_data), else null.
                "whisper_to": whispers.get(message.pk) if message.whisper else None,
                "excerpt": search_excerpt(message.content, query),
                "created_at": message.created_at.isoformat(),
                "url": f"{room_url(message.room)}&message={message.id}",
            }
        )
    return JsonResponse({"results": results})


@login_required
@require_POST
def start_direct(request):
    other = get_object_or_404(User, username=request.POST.get("username", ""))
    try:
        room, _created = get_or_create_direct_room(request.user, other)
    except RoomError as error:
        messages.error(request, str(error))
        return redirect("chat:chat")
    return redirect(room_url(room))


@login_required
@require_POST
def start_group(request):
    try:
        room = create_group_room(
            request.user, request.POST.get("name"), request.POST.getlist("members")
        )
    except RoomError as error:
        messages.error(request, str(error))
        return redirect("chat:chat")
    messages.success(request, f"Created {room.name}.")
    return redirect(room_url(room))


@login_required
@require_GET
def room_history(request, room_id):
    """Older messages for infinite scroll: ?before=<message id>&limit=<1..100>."""
    room = get_object_or_404(request.user.rooms, id=room_id)
    before = None
    if request.GET.get("before"):
        try:
            # Only messages the user can see: ids of hidden ones reach the
            # client (as reply_to.id), and must not work as a cursor.
            before = Message.objects.get(
                id=uuid.UUID(request.GET["before"]), room=room, visible_for=request.user
            )
        except (ValueError, Message.DoesNotExist):
            return JsonResponse({"error": "Unknown message"}, status=400)
    try:
        limit = max(1, min(100, int(request.GET.get("limit", PAGE_SIZE))))
    except ValueError:
        limit = PAGE_SIZE
    messages_, has_more = history_page(room, request.user, before, limit)
    return JsonResponse({"messages": messages_, "has_more": has_more})


# Group details and management


def _member_room(request, room_id):
    return get_object_or_404(request.user.rooms, id=room_id)


@login_required
@require_GET
def room_details(request, room_id):
    """The Details panel for a room, as an HTML fragment."""
    room = _member_room(request, room_id)
    memberships = list(
        room.memberships.select_related("user").order_by("joined_at", "id")
    )
    viewer = next(m for m in memberships if m.user_id == request.user.pk)
    members = []
    for m in memberships:
        name = display_name(m.user)
        members.append(
            {
                "username": m.user.username,
                "name": name,
                "initials": initials(name),
                "is_admin": m.is_admin,
                "is_me": m.user_id == request.user.pk,
            }
        )
    members.sort(key=lambda m: (not m["is_me"], not m["is_admin"], m["name"].lower()))
    summary = room_summary(request.user, room.id)
    if summary is None:
        raise Http404  # removed between the two queries
    context = {
        "room": room,
        "summary": summary,
        "members": members,
        "is_group": room.type == room.RoomTypes.GROUP,
        "viewer_is_admin": viewer.is_admin,
        "admin_count": sum(1 for m in memberships if m.is_admin),
        "created_by": display_name(room.created_by) if room.created_by else None,
        "max_group_name": MAX_GROUP_NAME,
        "colors": Room.Colors.choices,
        "muted": summary["muted"],
    }
    return render(request, "chat/partials/details.html", context)


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def _safe_next(request):
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return None


@login_required
@require_POST
def mute(request, room_id):
    """Mute (muted=1) or unmute (muted=0) a chat for the viewer. JSON for
    scripts; otherwise a redirect back to the chat (or a safe `next`)."""
    room = _member_room(request, room_id)
    value = request.POST.get("muted")
    if value not in ("0", "1"):
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": "Invalid value"}, status=400)
        return redirect(_safe_next(request) or room_url(room))
    muted = value == "1"
    services.set_muted(request.user, room, muted)
    if _wants_json(request):
        return JsonResponse({"ok": True, "muted": muted})
    messages.success(request, "Chat muted." if muted else "Chat unmuted.")
    return redirect(_safe_next(request) or room_url(room))


def _group_response(
    request, room, error=None, gone=False, notice=None, notice_for_json=False
):
    """JSON for the panel's scripts; redirects with a notice otherwise.
    `notice_for_json` also queues the notice for JSON callers, who follow
    the returned redirect and see it on the next page."""
    wants_json = "application/json" in request.headers.get("Accept", "")
    target = reverse("chat:chat") if gone else room_url(room)
    if wants_json:
        if error:
            return JsonResponse({"ok": False, "error": error}, status=400)
        if notice and notice_for_json:
            messages.success(request, notice)
        return JsonResponse({"ok": True, "redirect": target if gone else None})
    if error:
        messages.error(request, error)
    elif notice:
        messages.success(request, notice)
    return redirect(target)


@login_required
@require_POST
def group_action(request, room_id, action):
    room = _member_room(request, room_id)
    user = request.user
    try:
        if action == "add":
            groups.add_members(room, user, request.POST.getlist("members"))
        elif action == "rename":
            groups.rename(room, user, request.POST.get("name"))
        elif action == "color":
            groups.set_color(room, user, request.POST.get("color"))
        elif action in ("remove", "make-admin", "remove-admin"):
            target = get_object_or_404(User, username=request.POST.get("username", ""))
            if action == "remove":
                groups.remove_member(room, user, target)
            else:
                groups.set_admin(room, user, target, action == "make-admin")
        elif action == "leave":
            name = room.name
            groups.leave(room, user)
            return _group_response(
                request,
                room,
                gone=True,
                notice=f"You left {name}.",
                notice_for_json=True,
            )
        elif action == "delete":
            name = room.name
            groups.delete_group(room, user)
            return _group_response(request, room, gone=True, notice=f"Deleted {name}.")
        else:
            raise Http404
    except groups.GroupError as error:
        return _group_response(request, room, error=groups.error_message(error.code))
    return _group_response(request, room)


@login_required
@require_GET
def room_summary_view(request, room_id):
    """One sidebar row as JSON (used when the list hears of a room it lacks)."""
    summary = room_summary(request.user, room_id)
    if summary is None:
        raise Http404("Room not found")
    return JsonResponse(summary)


@login_required
@require_GET
def room_summaries_view(request):
    """Every sidebar row as JSON, most recent first. The list resyncs with it
    after its socket reconnects."""
    return JsonResponse({"rooms": room_summaries(request.user)})


@login_required
@require_GET
@never_cache
def room_receipt_view(request, room_id):
    """The viewer's read receipt for the room as JSON (live re-targeting and
    reconnects): {"receipt": null | {...}}. Members only; null when the
    viewer hides receipts."""
    if room_summary(request.user, room_id) is None:
        raise Http404("Room not found")
    room = get_object_or_404(Room, pk=room_id)
    return JsonResponse({"receipt": receipt_for(request.user, room)})
