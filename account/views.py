import time

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from account import recovery, sessions, throttle, totp
from account.forms import (
    AppearanceForm,
    LoginVerifyForm,
    NotificationsForm,
    PrivacyForm,
    ProfileForm,
    RecoverForm,
    RecoveryCodesForm,
    StyledPasswordChangeForm,
    TOTPConfirmForm,
    TOTPDisableForm,
    TOTPStartForm,
    UserLoginForm,
    UserSignUpForm,
)
from account.models import Preference
from account.usernames import tidy
from chat import presence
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
            if totp.is_enabled(form.user):
                return _begin_two_step(request, form.user)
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


PENDING_KEY = "2fa_pending"
# Time to finish step two after the password was accepted.
PENDING_TTL = 5 * 60
CODE_FAILED = "That code didn't work."
TOO_MANY = "Too many attempts. Please try again later."
TWO_FA_SCOPE = "2fa"
MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


def _begin_two_step(request, user):
    """The password was right but the account has 2FA: remember who, but
    don't sign in (sockets and pages see an anonymous session) until the
    code is checked."""
    request.session.cycle_key()
    request.session[PENDING_KEY] = {
        "user": user.pk,
        # Ties the pending step to this password: a reset in between ends it.
        "auth": user.get_session_auth_hash(),
        "at": time.time(),
        "next": _safe_next(request),
    }
    return redirect("account:login_verify")


def _pending(request):
    """(user, next) for a live pending sign-in, else (None, None). Expired or
    broken state is dropped."""
    stored = request.session.get(PENDING_KEY)
    if not isinstance(stored, dict):
        return None, None
    user = None
    if time.time() - stored.get("at", 0) <= PENDING_TTL:
        user = User.objects.filter(pk=stored.get("user"), is_active=True).first()
    if user is not None and not constant_time_compare(
        stored.get("auth", ""), user.get_session_auth_hash()
    ):
        user = None
    if user is None:
        request.session.pop(PENDING_KEY, None)
        return None, None
    return user, stored.get("next")


def _check_second_factor(user, code):
    """Use an authenticator code or a recovery code. Returns "totp",
    "recovery" or None."""
    if totp.looks_like_code(code):
        return "totp" if totp.verify(user, code) else None
    if recovery.verify_and_consume(user.username, code) is not None:
        return "recovery"
    return None


def _recovery_notice(request, user):
    left = recovery.remaining(user)
    if left:
        messages.info(request, f"Signed in with a recovery code. You have {left} left.")
    else:
        messages.warning(
            request,
            "Signed in with a recovery code. You have no recovery codes left. "
            "Make a new set in Settings → Security.",
        )


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def login_verify(request):
    """Step two of sign-in: an authenticator code or a recovery code."""
    if request.user.is_authenticated:
        return redirect("chat:chat")
    had_pending = PENDING_KEY in request.session
    user, next_url = _pending(request)
    if user is None:
        if had_pending:
            messages.error(request, "Sign-in timed out. Please start again.")
        return redirect("account:login")

    status = 200
    if request.method == "POST":
        form = LoginVerifyForm(request.POST)
        status = 400
        if form.is_valid():
            if throttle.is_blocked(request, user.username, scope=TWO_FA_SCOPE):
                form.add_error("code", TOO_MANY)
                status = 429
            else:
                used = _check_second_factor(user, form.cleaned_data["code"])
                if used is not None:
                    throttle.clear_account(user.username, TWO_FA_SCOPE)
                    request.session.pop(PENDING_KEY, None)
                    login(request, user, backend=MODEL_BACKEND)
                    if used == "recovery":
                        _recovery_notice(request, user)
                    return redirect(next_url or "chat:chat")
                throttle.record_failure(request, user.username, scope=TWO_FA_SCOPE)
                form.add_error("code", CODE_FAILED)
        # Never send the code back.
        form.data = form.data.copy()
        form.data["code"] = ""
    else:
        form = LoginVerifyForm()
    context = {
        "title": "Two-step sign-in",
        "now_text": "verifying…",
        "form": form,
        "username": user.username,
    }
    return render(request, "account/login_verify.html", context, status=status)


@require_POST
def login_cancel(request):
    request.session.pop(PENDING_KEY, None)
    return redirect("account:login")


@require_POST
def user_logout(request):
    # Other tabs of this browser keep their sockets open after the session is
    # gone; close them so they reconnect, get 4401 and go to sign-in too.
    session_key = request.session.session_key
    logout(request)
    sessions.close_session_sockets(session_key)
    return redirect("account:login")


SIGNUP_LIMIT = 5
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
    ("privacy", "Privacy", "account:settings_privacy"),
    ("security", "Security", "account:settings_security"),
]


def render_settings(request, section, **context):
    if section != "security":
        # Codes not shown on the redirect are dropped by any other page.
        request.session.pop(NEW_CODES_KEY, None)
    # Settings pages other than Security nudge people without codes to set
    # them up (the banner is in settings/base.html).
    recovery_status = context.get("recovery") or recovery.status(request.user)
    context.update(
        {
            "recovery_missing": not recovery_status["enabled"],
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


def _plural(count, noun):
    return f"{count} {noun}{'' if count == 1 else 's'}"


NEW_CODES_KEY = "recovery_new_codes"
# New codes wait in the session only for the redirect after generating;
# older ones are dropped unseen, so plaintext codes don't linger there.
NEW_CODES_TTL = 5 * 60


def _pop_new_codes(request):
    stored = request.session.pop(NEW_CODES_KEY, None)
    if not isinstance(stored, dict):
        return None
    if time.time() - stored.get("at", 0) > NEW_CODES_TTL:
        return None
    return stored.get("codes") or None


def _security_page(request, status=200, **context):
    """The Security section. Pass `new_codes` to show a fresh set once."""
    context.setdefault("password_form", StyledPasswordChangeForm(request.user))
    context.setdefault("codes_form", RecoveryCodesForm(user=request.user))
    context.setdefault("new_codes", None)
    context.setdefault("recovery", recovery.status(request.user))
    context.setdefault("totp", totp.status(request.user))
    if "totp_setup" not in context:
        device = None
        if context["totp"]["pending"]:
            device = totp.pending_device(request.user)
        context["totp_setup"] = totp.setup_details(device) if device else None
    context.setdefault("totp_start_form", TOTPStartForm(user=request.user))
    context.setdefault("totp_confirm_form", TOTPConfirmForm())
    context.setdefault("totp_disable_form", TOTPDisableForm(user=request.user))
    response = render_settings(request, "security", **context)
    response.status_code = status
    if context["totp_setup"]:
        # The page shows the key: don't let it be cached or stored.
        response["Cache-Control"] = "no-store"
    return response


@login_required
@require_http_methods(["GET"])
def settings_security(request):
    codes = _pop_new_codes(request)
    response = _security_page(request, new_codes=codes)
    if codes:
        response["Cache-Control"] = "no-store"
    return response


def _change_password(request):
    form = StyledPasswordChangeForm(request.user, request.POST)
    if not form.is_valid():
        return _security_page(request, status=400, password_form=form)
    with sessions.handling_revocation(), transaction.atomic():
        user = form.save()
    # Rotates this session's key (the old key stops working), then every
    # other session goes and every socket closes; this browser's sockets
    # reconnect with the new key.
    update_session_auth_hash(request, user)
    sessions.revoke_sessions(user, keep_session_key=request.session.session_key)
    messages.success(request, "Password changed. Other devices were signed out.")
    return redirect("account:settings_security")


@sensitive_post_parameters()
@login_required
@require_POST
def security_password(request):
    return _change_password(request)


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def settings_password(request):
    """The old Password section. Its address moved to Security; a POST
    still changes the password so forms from an open old page keep working."""
    if request.method == "GET":
        return redirect("account:settings_security", permanent=True)
    return _change_password(request)


@sensitive_post_parameters()
@login_required
@require_POST
def security_codes(request):
    """Generate (or regenerate) or turn off recovery codes. Needs the
    current password. New codes are in this response only."""
    form = RecoveryCodesForm(request.POST, user=request.user, request=request)
    if not form.is_valid():
        return _security_page(request, status=400, codes_form=form)
    if form.cleaned_data["action"] == "revoke":
        recovery.revoke(request.user)
        messages.success(request, "Recovery codes turned off.")
        return redirect("account:settings_security")
    # Post/redirect/get: a refresh must not generate another set. The codes
    # wait in the session for the next GET, which shows them once.
    request.session[NEW_CODES_KEY] = {
        "codes": recovery.generate(request.user),
        "at": time.time(),
    }
    return redirect("account:settings_security")


def _sign_out_others(request):
    # New key for this session, so a copy of the old cookie stops working.
    request.session.cycle_key()
    sessions.revoke_sessions(request.user, keep_session_key=request.session.session_key)


def _blank_code(form):
    # Never send a code back after a failed attempt.
    form.data = form.data.copy()
    form.data["code"] = ""


@sensitive_post_parameters()
@login_required
@require_POST
def totp_setup(request):
    """Start (or restart) authenticator setup; needs the current password."""
    form = TOTPStartForm(request.POST, user=request.user, request=request)
    if not form.is_valid():
        return _security_page(request, status=400, totp_start_form=form)
    try:
        totp.start_setup(request.user)
    except ValueError:
        messages.info(request, "Authenticator app is already on.")
    return redirect("account:settings_security")


def _confirm_with_codes(user, code):
    """Turn 2FA on and, if the user has no recovery codes, make a set, in
    one transaction: 2FA is never left on without a way back in. Returns
    (True, codes or None), or None when the code is wrong."""
    with transaction.atomic():
        if not totp.confirm(user, code):
            return None
        codes = None if recovery.status(user)["enabled"] else recovery.generate(user)
    return True, codes


@sensitive_post_parameters()
@login_required
@require_POST
def totp_confirm(request):
    """Finish setup with the first code. Turns 2FA on, makes recovery codes
    if there are none, and signs out other devices."""
    form = TOTPConfirmForm(request.POST)
    status = 400
    if form.is_valid():
        if throttle.is_blocked(request, request.user.username, scope=TWO_FA_SCOPE):
            form.add_error(None, TOO_MANY)
            status = 429
        elif confirmed := _confirm_with_codes(request.user, form.cleaned_data["code"]):
            _, codes = confirmed
            throttle.clear_account(request.user.username, TWO_FA_SCOPE)
            message = "Authenticator app turned on. Other devices were signed out."
            if codes:
                request.session[NEW_CODES_KEY] = {"codes": codes, "at": time.time()}
                message += " Save your new recovery codes below."
            _sign_out_others(request)
            messages.success(request, message)
            return redirect("account:settings_security")
        else:
            throttle.record_failure(request, request.user.username, scope=TWO_FA_SCOPE)
            form.add_error(None, CODE_FAILED)
    _blank_code(form)
    return _security_page(request, status=status, totp_confirm_form=form)


@login_required
@require_POST
def totp_cancel(request):
    totp.cancel_setup(request.user)
    return redirect("account:settings_security")


@sensitive_post_parameters()
@login_required
@require_POST
def totp_disable(request):
    """Turn the authenticator app off: password plus a current code (app or
    recovery). Recovery codes stay."""
    if not totp.is_enabled(request.user):
        return redirect("account:settings_security")
    form = TOTPDisableForm(request.POST, user=request.user, request=request)
    status = 400
    if form.is_valid():
        if throttle.is_blocked(request, request.user.username, scope=TWO_FA_SCOPE):
            form.add_error(None, TOO_MANY)
            status = 429
        elif _check_second_factor(request.user, form.cleaned_data["code"]):
            throttle.clear_account(request.user.username, TWO_FA_SCOPE)
            totp.disable(request.user)
            _sign_out_others(request)
            messages.success(
                request, "Authenticator app turned off. Other devices were signed out."
            )
            return redirect("account:settings_security")
        else:
            throttle.record_failure(request, request.user.username, scope=TWO_FA_SCOPE)
            form.add_error(None, CODE_FAILED)
    if form.is_bound:
        _blank_code(form)
    return _security_page(request, status=status, totp_disable_form=form)


@login_required
@require_POST
def sign_out_others(request):
    # New key for this session, so a copy of the old cookie stops working.
    request.session.cycle_key()
    sessions.revoke_sessions(request.user, keep_session_key=request.session.session_key)
    messages.success(request, "Signed out of other devices.")
    return redirect("account:settings_security")


RECOVER_FAILED = "That username and code don't match."


@sensitive_post_parameters()
@never_cache
def recover(request):
    """Set a new password with a recovery code, when signed out. Success
    uses up the code, signs out every other session and signs this browser
    in. Every failure shows the same message."""
    if request.user.is_authenticated:
        return redirect("chat:chat")

    def page(form, status=200):
        if form.is_bound:
            # Never send the code back after a failed attempt.
            form.data = form.data.copy()
            form.data["code"] = ""
        context = {"title": "Recover account", "now_text": "recovering…", "form": form}
        return render(request, "account/recover.html", context, status=status)

    if request.method != "POST":
        return page(RecoverForm())

    form = RecoverForm(request.POST)
    # Password mistakes are fixed before the code is looked at, and they
    # neither use up the code nor count as failed attempts.
    if not form.is_valid():
        return page(form)
    data = form.cleaned_data
    if throttle.is_blocked(request, data["username"], scope="recover"):
        form.add_error(None, TOO_MANY)
        return page(form, status=429)

    with sessions.handling_revocation(), transaction.atomic():
        user = recovery.verify_and_consume(data["username"], data["code"])
        if user is not None:
            user.set_password(data["new_password1"])
            user.save(update_fields=["password"])
    if user is None:
        throttle.record_failure(request, data["username"], scope="recover")
        form.add_error(None, RECOVER_FAILED)
        return page(form)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.save()
    sessions.revoke_sessions(user, keep_session_key=request.session.session_key)
    left = _plural(recovery.remaining(user), "recovery code")
    messages.success(request, f"Password reset. You have {left} left.")
    return redirect("account:settings_security")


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


@login_required
@require_http_methods(["GET", "POST"])
def settings_privacy(request):
    """GET shows the Privacy section. POST saves the two switches (an
    unchecked box is off): JSON for scripts, a redirect back otherwise.
    Scripts save one switch at a time (`field`); the no-JS form saves both."""
    if request.method == "GET":
        return render_settings(
            request, "privacy", pref=Preference.for_user(request.user)
        )
    form = PrivacyForm(request.POST)
    form.is_valid()  # booleans: always valid; missing means off
    field = request.POST.get("field")
    if field is not None and field not in Preference.PRIVACY_FIELDS:
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": "Unknown setting"}, status=400)
        return redirect("account:settings_privacy")
    fields = [field] if field else Preference.PRIVACY_FIELDS
    before = Preference.for_user(request.user).show_online
    pref = save_preference(request.user, {f: form.cleaned_data[f] for f in fields})
    if pref.show_online != before:
        # Contacts and the user's own tabs learn the new state now.
        presence.visibility_changed(request.user)
    if _wants_json(request):
        return JsonResponse(
            {"ok": True, **{f: getattr(pref, f) for f in Preference.PRIVACY_FIELDS}}
        )
    messages.success(request, "Privacy settings saved.")
    return redirect("account:settings_privacy")
