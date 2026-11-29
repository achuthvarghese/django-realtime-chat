from django.contrib import admin
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError

from account import throttle
from account.models import Preference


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
