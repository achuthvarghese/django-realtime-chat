from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import (
    password_validators_help_texts,
    validate_password,
)

from account import throttle
from account.usernames import HELP_TEXT as USERNAME_HELP
from account.usernames import MAX_LENGTH as USERNAME_MAX
from account.usernames import tidy, validate_username
from core import theme

User = get_user_model()


def text_input(autocomplete, **attrs):
    return forms.TextInput(
        attrs={"class": "input", "autocomplete": autocomplete, **attrs}
    )


def password_input(autocomplete):
    return forms.PasswordInput(
        attrs={"class": "input", "autocomplete": autocomplete, "data-password": ""}
    )


class BaseForm(forms.Form):
    """Shared behaviour: plain labels, friendly required messages, and
    aria-invalid on fields with errors so CSS and screen readers see them."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label_suffix = ""
        for field in self.fields.values():
            if "required" in field.error_messages:
                field.error_messages["required"] = f"{field.label} is required."

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            field = self.fields.get(name)
            if field is not None:
                field.widget.attrs["aria-invalid"] = "true"
                field.widget.attrs["aria-describedby"] = f"{name}-error"


class UserLoginForm(BaseForm):
    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=text_input("username", autocapitalize="none", autofocus=True),
    )

    def clean_username(self):
        # Usernames are stored lowercase with _ for spaces, so sign-in accepts
        # any letter case and spaces.
        return tidy(self.cleaned_data.get("username"))

    password = forms.CharField(
        label="Password",
        max_length=128,
        strip=False,
        widget=password_input("current-password"),
    )

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")

        if username and password:
            if throttle.is_blocked(self.request, username):
                # Too many recent failures for this name or address: refuse
                # without checking the password, with the usual message.
                self.user = None
            else:
                self.user = authenticate(
                    self.request, username=username, password=password
                )
                if self.user is None:
                    throttle.record_failure(self.request, username)
            if self.user is None:
                # Same message whether the username or the password is wrong,
                # or the sign-in is throttled.
                self.add_error(
                    "password", forms.ValidationError("Please check your credentials.")
                )
        return super().clean()


class UserSignUpForm(BaseForm):
    username = forms.CharField(
        label="Username",
        # Generous limit: spaces collapse to single _ before the 30-character
        # rule is checked.
        max_length=USERNAME_MAX * 2,
        help_text=USERNAME_HELP,
        widget=text_input(
            "username",
            autocapitalize="none",
            spellcheck="false",
            **{"data-username-format": ""},
        ),
    )
    email = forms.EmailField(
        label="Email",
        max_length=254,
        widget=forms.EmailInput(attrs={"class": "input", "autocomplete": "email"}),
    )
    first_name = forms.CharField(
        label="First name", max_length=150, widget=text_input("given-name")
    )
    last_name = forms.CharField(
        label="Last name", max_length=150, widget=text_input("family-name")
    )
    password1 = forms.CharField(
        label="Password",
        max_length=128,
        strip=False,
        widget=password_input("new-password"),
    )
    password2 = forms.CharField(
        label="Confirm password",
        max_length=128,
        strip=False,
        widget=password_input("new-password"),
    )

    # Field groups shown as nodes on the signup spine.
    groups = (
        ("Account", ("username", "email")),
        ("Name", ("first_name", "last_name")),
        ("Password", ("password1", "password2")),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = " ".join(password_validators_help_texts())

    def grouped_fields(self):
        return [(title, [self[name] for name in names]) for title, names in self.groups]

    def clean_username(self):
        username = tidy(self.cleaned_data.get("username"))
        validate_username(username)
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Username already exists.", code="exists")
        return username

    def clean_password1(self):
        password1 = self.cleaned_data.get("password1")
        user = User(
            username=self.cleaned_data.get("username"),
            first_name=self.cleaned_data.get("first_name"),
            last_name=self.cleaned_data.get("last_name"),
            email=self.cleaned_data.get("email"),
        )
        validate_password(password1, user=user)
        return password1

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if not self.errors.get("password1") and password1 != password2:
            raise forms.ValidationError("Passwords do not match.", code="mismatch")
        return password2


class ProfileForm(BaseForm, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {"first_name": "First name", "last_name": "Last name"}
        widgets = {
            "first_name": text_input("given-name"),
            "last_name": text_input("family-name"),
            "email": forms.EmailInput(
                attrs={"class": "input", "autocomplete": "email"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = True


class StyledPasswordChangeForm(PasswordChangeForm):
    """Django's password change form with the design system's widgets."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        autocomplete = {
            "old_password": "current-password",
            "new_password1": "new-password",
            "new_password2": "new-password",
        }
        for name, field in self.fields.items():
            field.widget = password_input(autocomplete[name])
            field.widget.attrs.pop("autofocus", None)
        self.label_suffix = ""

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            if name in self.fields:
                self.fields[name].widget.attrs["aria-invalid"] = "true"
                self.fields[name].widget.attrs["aria-describedby"] = f"{name}-error"


class RecoverForm(BaseForm):
    """Reset a forgotten password with a recovery code. This only checks the
    fields; the view checks the rate limit and the code (account/recovery.py)."""

    username = forms.CharField(
        label="Username",
        max_length=USERNAME_MAX * 2,
        widget=text_input("username", autocapitalize="none", autofocus=True),
    )
    code = forms.CharField(
        label="Recovery code",
        max_length=64,
        widget=text_input(
            "one-time-code",
            autocapitalize="none",
            spellcheck="false",
            placeholder="xxxxx-xxxxx",
        ),
    )
    new_password1 = forms.CharField(
        label="New password",
        max_length=128,
        strip=False,
        widget=password_input("new-password"),
    )
    new_password2 = forms.CharField(
        label="Confirm new password",
        max_length=128,
        strip=False,
        widget=password_input("new-password"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].help_text = " ".join(
            password_validators_help_texts()
        )

    def clean_username(self):
        return tidy(self.cleaned_data.get("username"))

    def clean_new_password1(self):
        password = self.cleaned_data.get("new_password1")
        # No lookup of the real user here (that would leak whether the name
        # exists); the similarity check runs against the typed name only.
        validate_password(
            password, user=User(username=self.cleaned_data.get("username") or "")
        )
        return password

    def clean_new_password2(self):
        password1 = self.cleaned_data.get("new_password1")
        password2 = self.cleaned_data.get("new_password2")
        if not self.errors.get("new_password1") and password1 != password2:
            raise forms.ValidationError("Passwords do not match.", code="mismatch")
        return password2


class PasswordConfirmForm(BaseForm):
    """A form that needs the current password. Guessing it here would
    otherwise bypass the sign-in limit, so failures share its counters."""

    password = forms.CharField(
        label="Current password",
        max_length=128,
        strip=False,
        widget=password_input("current-password"),
    )

    def __init__(self, *args, user=None, request=None, **kwargs):
        self.user = user
        self.request = request
        # Set when a limit refused the attempt (the view answers 429).
        self.throttled = False
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password and self.user is not None:
            if throttle.is_blocked(self.request, self.user.username):
                self.add_error(
                    "password",
                    forms.ValidationError("Too many attempts. Please try again later."),
                )
            elif not self.user.check_password(password):
                throttle.record_failure(self.request, self.user.username)
                self.add_error(
                    "password", forms.ValidationError("That password isn't correct.")
                )
        return cleaned


class RecoveryCodesForm(PasswordConfirmForm):
    """Turn recovery codes on (or replace them) or off. Both need the
    current password."""

    ACTIONS = ("generate", "revoke")

    action = forms.ChoiceField(
        choices=[(a, a) for a in ACTIONS],
        widget=forms.HiddenInput,
        error_messages={"invalid_choice": "Choose what to do with your codes."},
    )


class TOTPStartForm(PasswordConfirmForm):
    """Set up the authenticator app: needs the current password."""


class TOTPConfirmForm(BaseForm):
    """The first code from the app, to finish setup. The view checks it."""

    code = forms.CharField(
        label="Enter the 6-digit code",
        max_length=16,
        widget=text_input(
            "one-time-code",
            inputmode="numeric",
            pattern="[0-9 ]*",
            spellcheck="false",
            autofocus=True,
        ),
    )

    def clean_code(self):
        return "".join(self.cleaned_data["code"].split())


class TOTPDisableForm(PasswordConfirmForm):
    """Turn the authenticator app off: password and a current code (from
    the app, or a recovery code). The code is checked after the password,
    with the same 2FA limits as sign-in."""

    code = forms.CharField(
        label="Authenticator or recovery code",
        max_length=64,
        widget=text_input(
            "one-time-code",
            autocapitalize="none",
            spellcheck="false",
        ),
    )


class LoginVerifyForm(BaseForm):
    """Step two of sign-in: an authenticator code or a recovery code."""

    code = forms.CharField(
        label="Authenticator or recovery code",
        max_length=64,
        widget=text_input(
            "one-time-code",
            autocapitalize="none",
            spellcheck="false",
            autofocus=True,
        ),
    )


class AppearanceForm(forms.Form):
    """Any subset of palette, mode and density."""

    palette = forms.ChoiceField(
        required=False, choices=[(p.key, p.name) for p in theme.PALETTES]
    )
    mode = forms.ChoiceField(required=False, choices=theme.MODES)
    density = forms.ChoiceField(required=False, choices=theme.DENSITIES)

    def changes(self):
        return {k: v for k, v in self.cleaned_data.items() if v}


class NotificationsForm(forms.Form):
    """The notification events. A box left unchecked turns its event off."""

    notify_direct = forms.BooleanField(required=False, label="Direct messages")
    notify_mentions = forms.BooleanField(required=False, label="Mentions")
    notify_replies = forms.BooleanField(required=False, label="Replies")
    notify_reactions = forms.BooleanField(
        required=False, label="Reactions to your messages"
    )
    notify_show_text = forms.BooleanField(required=False, label="Show message text")


class PrivacyForm(forms.Form):
    """The privacy switches. A box left unchecked turns its switch off."""

    read_receipts = forms.BooleanField(required=False, label="Share read receipts")
    show_online = forms.BooleanField(required=False, label="Show when I'm online")
