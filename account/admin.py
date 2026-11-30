from django.contrib import admin, messages
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.admin.utils import unquote
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import ValidationError

from account import recovery, sessions, throttle
from account.models import Preference, RecoveryCode

User = get_user_model()


class ThrottledAdminLoginForm(AdminAuthenticationForm):
    """The admin sign-in shares the site's failure counters, so it can't be
    used to guess passwords around the limit."""

    def clean(self):
        username = self.cleaned_data.get("username")
        if username and self.cleaned_data.get("password"):
            if throttle.is_blocked(self.request, username):
                raise self.get_invalid_login_error()
            try:
                return super().clean()
            except ValidationError:
                throttle.record_failure(self.request, username)
                raise
        return super().clean()


admin.site.login_form = ThrottledAdminLoginForm


@admin.register(Preference)
class PreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "palette", "mode", "density", "updated_at")
    list_filter = ("palette", "mode", "density", "notify_show_text")
    search_fields = ("user__username",)


class RevokingUserAdmin(UserAdmin):
    """Setting a password in the admin signs the user out everywhere else,
    like every other password change."""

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
