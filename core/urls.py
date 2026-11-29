from django.urls import path

from core.views import healthz, home, styleguide

app_name = "core"

urlpatterns = [
    path("", home, name="home"),
    path("healthz", healthz, name="healthz"),
    path("styleguide/", styleguide, name="styleguide"),
]
