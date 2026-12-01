from django.contrib import admin, messages
from django.contrib.admin.utils import unquote
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.db.models import Exists, OuterRef
from django.http import QueryDict
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from account import recovery, sessions, totp
from account.models import Preference, RecoveryCode, TOTPDevice

User = get_user_model()


def admin_login(request, extra_context=None):
    """The admin has no sign-in of its own: it uses the site's two steps
    (password, then authenticator code when 2FA is on), then returns here."""
    index = reverse("admin:index")
    if request.user.is_active and request.user.is_staff:
        return redirect(index)
    next_url = request.GET.get("next") or index
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = index
    query = QueryDict(mutable=True)
    query["next"] = next_url
    return redirect(f"{reverse('account:login')}?{query.urlencode()}")


admin.site.login = admin_login


@admin.register(Preference)
class PreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "palette", "mode", "density", "updated_at")
    list_filter = ("palette", "mode", "density", "notify_show_text")
    search_fields = ("user__username",)


class RevokingUserAdmin(UserAdmin):
    """Setting a password in the admin signs the user out everywhere else,
    like every other password change."""

    list_display = UserAdmin.list_display + ("two_factor",)
    actions = ["remove_totp"]

    def get_queryset(self, request):
        confirmed = TOTPDevice.objects.filter(
            user=OuterRef("pk"), confirmed_at__isnull=False
        )
        return super().get_queryset(request).annotate(_two_factor=Exists(confirmed))

    @admin.display(description="2FA", boolean=True, ordering="_two_factor")
    def two_factor(self, obj):
        return obj._two_factor

    def has_remove_totp_permission(self, request):
        # Taking someone's second step away is for superusers only.
        return request.user.is_superuser

    @admin.action(
        description="Remove authenticator app (of the selected users)",
        permissions=["remove_totp"],
    )
    def remove_totp(self, request, queryset):
        users = list(queryset.filter(totp_device__isnull=False))
        for user in users:
            totp.disable(user)
        self.message_user(
            request,
            f"Removed the authenticator app of {len(users)} user(s).",
            messages.SUCCESS,
        )

    def user_change_password(self, request, id, form_url=""):
        # Changing your own password here keeps your admin session (its key
        # rotates, so other copies of the cookie stop working); changing
        # someone else's signs that person out everywhere.
        with sessions.handling_revocation():
            response = super().user_change_password(request, id, form_url)
        if request.method == "POST" and response.status_code == 302:
            target = self.get_object(request, unquote(id))
            if target is not None:
                own = target == request.user
                if own:
                    request.session.cycle_key()
                keep = request.session.session_key if own else None
                sessions.revoke_sessions(target, keep_session_key=keep)
        return response


admin.site.unregister(User)
admin.site.register(User, RevokingUserAdmin)


@admin.register(RecoveryCode)
class RecoveryCodeAdmin(admin.ModelAdmin):
    """Read-only: who has codes and how many are used. The hash is never
    shown, and codes can't be added or edited by hand."""

    list_display = ("user", "created_at", "used_at")
    list_filter = ("used_at",)
    search_fields = ("user__username",)
    list_select_related = ("user",)
    fields = ("user", "created_at", "used_at")
    readonly_fields = fields
    actions = ["revoke_codes"]

    def has_revoke_permission(self, request):
        # Turning someone's recovery off is for superusers only.
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    @admin.action(
        description="Revoke codes (all codes of the selected users)",
        permissions=["revoke"],
    )
    def revoke_codes(self, request, queryset):
        users = list(User.objects.filter(recovery_codes__in=queryset).distinct())
        for user in users:
            recovery.revoke(user)
        self.message_user(
            request, f"Revoked the codes of {len(users)} user(s).", messages.SUCCESS
        )
