from django.urls import path

from chat.views import (
    chat,
    group_action,
    mute,
    people,
    room_details,
    room_history,
    room_receipt_view,
    room_summaries_view,
    room_summary_view,
    search,
    start_direct,
    start_group,
)

app_name = "chat"

urlpatterns = [
    path("chat/", chat, name="chat"),
    path("chat/people/", people, name="people"),
    path("chat/search/", search, name="search"),
    path("chat/rooms/summaries/", room_summaries_view, name="summaries"),
    path("chat/rooms/<uuid:room_id>/messages/", room_history, name="history"),
    path("chat/rooms/<uuid:room_id>/details/", room_details, name="details"),
    path("chat/rooms/<uuid:room_id>/mute/", mute, name="mute"),
    path("chat/rooms/<uuid:room_id>/summary/", room_summary_view, name="summary"),
    path("chat/rooms/<uuid:room_id>/receipt/", room_receipt_view, name="room_receipt"),
    path(
        "chat/rooms/<uuid:room_id>/group/<slug:action>/",
        group_action,
        name="group_action",
    ),
    path("chat/new/direct/", start_direct, name="start_direct"),
    path("chat/new/group/", start_group, name="start_group"),
]
