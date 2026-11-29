from django.contrib import admin

from chat.models import Membership, Mention, Message, Reaction, Room


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    date_hierarchy = "created_at"
    list_display = ("id", "room", "user", "created_at")
    list_filter = ("user", "room")
    ordering = ("-created_at",)
    readonly_fields = ("created_at",)
    search_fields = ("id", "room__name", "user__username")


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    date_hierarchy = "created_at"
    list_display = ("id", "name", "type", "members_count", "created_at")
    list_filter = ("type",)
    ordering = ("created_at",)
    search_fields = ("id", "name")

    @admin.display(description="Count members")
    def members_count(self, obj):
        return obj.members.count()


@admin.register(Reaction)
class ReactionAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "user", "emoji", "created_at")
    list_filter = ("emoji",)
    list_select_related = ("user",)
    ordering = ("-created_at",)
    raw_id_fields = ("message", "user")
    readonly_fields = ("created_at",)
    search_fields = ("message__id", "user__username")


@admin.register(Mention)
class MentionAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "user")
    list_select_related = ("user",)
    raw_id_fields = ("message", "user")
    search_fields = ("message__id", "user__username")


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("id", "room", "user", "is_admin", "joined_at", "muted_at")
    list_filter = ("is_admin",)
    list_select_related = ("room", "user")
    raw_id_fields = ("room", "user")
    search_fields = ("room__name", "user__username")
