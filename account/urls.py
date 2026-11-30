from django.urls import path

from account.views import (
    appearance,
    notifications,
    recover,
    security_codes,
    security_password,
    settings_password,
    settings_profile,
    settings_security,
    sign_out_others,
    unmute,
    user_login,
    user_logout,
    user_settings,
    user_signup,
)

app_name = "account"

urlpatterns = [
    path("login/", user_login, name="login"),
    path("logout/", user_logout, name="logout"),
    path("signup/", user_signup, name="signup"),
    path("settings/", user_settings, name="settings"),
    path("settings/profile/", settings_profile, name="settings_profile"),
    path("settings/appearance/", appearance, name="appearance"),
    path("settings/notifications/", notifications, name="notifications"),
    path("settings/notifications/unmute/", unmute, name="unmute"),
    path("recover/", recover, name="recover"),
    path("settings/security/", settings_security, name="settings_security"),
    path("settings/security/password/", security_password, name="security_password"),
    path("settings/security/codes/", security_codes, name="security_codes"),
    path(
        "settings/security/sign-out-others/",
        sign_out_others,
        name="sign_out_others",
    ),
    path("settings/password/", settings_password, name="settings_password"),
]
