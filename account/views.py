from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from account.forms import (
    AppearanceForm,
    NotificationsForm,
    ProfileForm,
    StyledPasswordChangeForm,
    UserLoginForm,
    UserSignUpForm,
)
from account.models import Preference
from chat import services as chat_services
from chat.presenters import display_name, initials
from core import ratelimit, theme
from core.clientip import client_ip

User = get_user_model()


def _safe_next(request):
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return None


def user_login(request):
    if request.user.is_authenticated:
        return redirect("chat:chat")

    if request.method == "POST":
        form = UserLoginForm(request.POST, request=request)
        if form.is_valid():
            login(request, form.user)
            return redirect(_safe_next(request) or "chat:chat")
    else:
        form = UserLoginForm(request=request)

    context = {
        "title": "Sign in",
        "now_text": "signing in…",
        "form": form,
        "next": _safe_next(request) or "",
    }
    return render(request, "account/login.html", context)


@require_POST
def user_logout(request):
    logout(request)
    return redirect("account:login")


SIGNUP_LIMIT = 10
SIGNUP_WINDOW = 3600


def user_signup(request):
    if request.user.is_authenticated:
        return redirect("chat:chat")

    if request.method == "POST":
        form = UserSignUpForm(request.POST)
        # Every attempt counts, so the form can't be used to probe which
        # usernames exist.
        if not ratelimit.hit(
            f"signup:{client_ip(request)}", SIGNUP_LIMIT, SIGNUP_WINDOW
        ):
            form.add_error(None, "Too many attempts. Please try again later.")
            context = {
                "title": "Create account",
                "now_text": "joining relay…",
                "form": form,
            }
            return render(request, "account/signup.html", context, status=429)
        if form.is_valid():
            data = form.cleaned_data
            user = User.objects.create_user(
                username=data["username"],
                email=data["email"],
                password=data["password1"],
                first_name=data["first_name"],
                last_name=data["last_name"],
            )
            palette = request.POST.get("signup_palette")
            if palette in theme.PALETTE_KEYS:
                Preference.objects.create(user=user, palette=palette)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("chat:chat")
    else:
        form = UserSignUpForm()

    context = {"title": "Create account", "now_text": "joining relay…", "form": form}
    return render(request, "account/signup.html", context)


# Settings sections, in menu order: (key, label, url name).
SETTINGS_SECTIONS = [
    ("profile", "Profile", "account:settings_profile"),
    ("appearance", "Appearance", "account:appearance"),
    ("notifications", "Notifications", "account:notifications"),
    ("password", "Password", "account:settings_password"),
]


def render_settings(request, section, **context):
    context.update(
        {
            "title": f"{dict((k, l) for k, l, _ in SETTINGS_SECTIONS)[section]} · Settings",
            "section": section,
            "sections": SETTINGS_SECTIONS,
            "me_initials": initials(display_name(request.user)),
        }
    )
    return render(request, f"account/settings/{section}.html", context)


@login_required
def user_settings(request):
    return redirect("account:settings_profile")


@login_required
def settings_profile(request):
    form = ProfileForm(instance=request.user)
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile saved.")
            return redirect("account:settings_profile")
    return render_settings(request, "profile", form=form)


@login_required
def settings_password(request):
    form = StyledPasswordChangeForm(request.user)
    if request.method == "POST":
        form = StyledPasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Password changed.")
            return redirect("account:settings_password")
    return render_settings(request, "password", form=form)


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def save_preference(user, changes):
    """Save only the given Preference fields, so two forms saving at once
    (Appearance in one tab, Notifications in another) can't undo each other.
    Creates the row with the defaults on first save. Returns the row."""
    if not changes:
        return Preference.for_user(user)
    # update_or_create writes only `changes` (and updated_at) to an existing
    # row, and creates a missing one with the defaults plus `changes`.
    pref, _created = Preference.objects.update_or_create(user=user, defaults=changes)
    return pref


@login_required
@require_http_methods(["GET", "POST"])
def appearance(request):
    """GET shows the Appearance section. POST saves any of palette, mode and
    density: JSON for scripts, a redirect back for the no-JavaScript form."""
    if request.method == "GET":
        return render_settings(request, "appearance")
    form = AppearanceForm(request.POST)
    wants_json = _wants_json(request)
    if not form.is_valid():
        if wants_json:
            return JsonResponse({"ok": False, "errors": form.errors}, status=400)
        messages.error(request, "That appearance option isn't available.")
        return redirect("account:appearance")

    pref = save_preference(request.user, form.changes())

    if wants_json:
        return JsonResponse(
            {
                "ok": True,
                "palette": pref.palette,
                "mode": pref.mode,
                "density": pref.density,
            }
        )
    messages.success(request, "Appearance saved.")
    return redirect("account:appearance")


def _notifications_page(request, pref=None, form=None):
    return render_settings(
        request,
        "notifications",
        pref=pref or Preference.for_user(request.user),
        muted_rooms=chat_services.muted_rooms(request.user),
        form=form,
    )


@login_required
@require_http_methods(["GET", "POST"])
def notifications(request):
    """GET shows the Notifications section: the account's event settings
    and the muted chats. POST saves the five event settings (an unchecked
    box is off): JSON for scripts, a redirect back otherwise."""
    if request.method == "GET":
        return _notifications_page(request)
    form = NotificationsForm(request.POST)
    form.is_valid()  # booleans: always valid; missing means off
    # Scripts save one checkbox at a time (`field`), so a tab with stale
    # boxes can't overwrite the others; the no-JS form saves all five.
    field = request.POST.get("field")
    if field is not None and field not in Preference.NOTIFY_FIELDS:
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": "Unknown setting"}, status=400)
        return redirect("account:notifications")
    fields = [field] if field else Preference.NOTIFY_FIELDS
    pref = save_preference(request.user, {f: form.cleaned_data[f] for f in fields})
    if _wants_json(request):
        return JsonResponse(
            {"ok": True, **{f: getattr(pref, f) for f in Preference.NOTIFY_FIELDS}}
        )
    messages.success(request, "Notification settings saved.")
    return redirect("account:notifications")


@login_required
@require_POST
def unmute(request):
    """Unmute the selected chats (`rooms`, repeated ids). Ids that aren't
    the user's own muted chats are ignored."""
    selected = request.POST.getlist("rooms")
    unmuted = chat_services.unmute_rooms(request.user, selected)
    if _wants_json(request):
        return JsonResponse({"ok": True, "unmuted": unmuted})
    if not selected:
        messages.info(request, "Select the chats to unmute first.")
    if unmuted:
        count = len(unmuted)
        messages.success(request, f"Unmuted {count} chat{'s' if count != 1 else ''}.")
    return redirect("account:notifications")
