"""Settings → Privacy: the view, the saved fields and the query helpers."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from account import privacy
from account.models import Preference

User = get_user_model()
JSON = {"HTTP_ACCEPT": "application/json"}


@pytest.fixture
def maya(db):
    return User.objects.create_user("maya", password="pw")


@pytest.fixture
def signed_in(client, maya):
    client.force_login(maya)
    return client


@pytest.mark.django_db
class TestPrivacyPage:
    def test_requires_login(self, client):
        response = client.get(reverse("account:settings_privacy"))
        assert response.status_code == 302
        assert reverse("account:login") in response.url

    def test_url(self):
        assert reverse("account:settings_privacy") == "/account/settings/privacy/"

    def test_get_shows_defaults_without_a_row(self, signed_in, maya):
        response = signed_in.get(reverse("account:settings_privacy"))
        assert response.status_code == 200
        assert response.context["section"] == "privacy"
        pref = response.context["pref"]
        assert (pref.read_receipts, pref.show_online) == (True, True)
        assert not Preference.objects.filter(user=maya).exists()

    def test_section_follows_notifications_in_the_menu(self, signed_in):
        response = signed_in.get(reverse("account:settings_privacy"))
        keys = [key for key, _label, _url in response.context["sections"]]
        assert keys.index("privacy") == keys.index("notifications") + 1

    def test_json_save_one_field_at_a_time(self, signed_in, maya):
        response = signed_in.post(
            reverse("account:settings_privacy"), {"field": "read_receipts"}, **JSON
        )
        assert response.json() == {
            "ok": True,
            "read_receipts": False,
            "show_online": True,
        }
        response = signed_in.post(
            reverse("account:settings_privacy"),
            {"field": "show_online", "show_online": "on"},
            **JSON,
        )
        # Saving one switch leaves the other alone.
        assert response.json() == {
            "ok": True,
            "read_receipts": False,
            "show_online": True,
        }
        pref = Preference.objects.get(user=maya)
        assert (pref.read_receipts, pref.show_online) == (False, True)

    def test_unknown_field_is_refused_and_nothing_saved(self, signed_in, maya):
        for field in ("notify_direct", "palette", "bogus"):
            response = signed_in.post(
                reverse("account:settings_privacy"), {"field": field}, **JSON
            )
            assert response.status_code == 400
            assert response.json() == {"ok": False, "error": "Unknown setting"}
        assert not Preference.objects.filter(user=maya).exists()

    def test_no_js_form_saves_both(self, signed_in, maya):
        response = signed_in.post(
            reverse("account:settings_privacy"), {"show_online": "on"}
        )
        assert response.status_code == 302
        assert response.url == reverse("account:settings_privacy")
        pref = Preference.objects.get(user=maya)
        assert (pref.read_receipts, pref.show_online) == (False, True)

    def test_get_only_and_post_only(self, signed_in):
        assert signed_in.put(reverse("account:settings_privacy")).status_code == 405

    def test_other_preferences_untouched(self, signed_in, maya):
        Preference.objects.create(user=maya, palette="plum", notify_direct=False)
        signed_in.post(
            reverse("account:settings_privacy"), {"field": "read_receipts"}, **JSON
        )
        pref = Preference.objects.get(user=maya)
        assert (pref.palette, pref.notify_direct) == ("plum", False)

    def test_anonymous_post_changes_nothing(self, client, maya):
        client.post(reverse("account:settings_privacy"), {"field": "show_online"})
        assert not Preference.objects.filter(user=maya).exists()


@pytest.mark.django_db
class TestPredicates:
    def test_missing_row_counts_as_on(self, maya):
        assert privacy.shares_receipts(maya) is True
        assert privacy.shows_online(maya) is True
        assert User.objects.filter(privacy.shares_receipts_q()).filter(pk=maya.pk)
        assert User.objects.filter(privacy.shows_online_q()).filter(pk=maya.pk)

    def test_saved_values_win(self, maya):
        Preference.objects.create(user=maya, read_receipts=False)
        assert privacy.shares_receipts(maya) is False
        assert privacy.shows_online(maya) is True
        assert not User.objects.filter(privacy.shares_receipts_q()).filter(pk=maya.pk)
        assert User.objects.filter(privacy.shows_online_q()).filter(pk=maya.pk)

    def test_prefixed_for_related_models(self, maya):
        from django.utils import timezone

        from chat.models import Connection

        Connection.objects.create(user=maya, channel_name="x", last_seen=timezone.now())
        Preference.objects.create(user=maya, show_online=False)
        assert not Connection.objects.filter(privacy.shows_online_q("user__"))
        Preference.objects.filter(user=maya).update(show_online=True)
        assert Connection.objects.filter(privacy.shows_online_q("user__"))

    def test_fresh_read_not_a_cached_relation(self, maya):
        pref = Preference.objects.create(user=maya, show_online=False)
        maya = User.objects.get(pk=maya.pk)
        assert maya.preference.show_online is False  # now cached on the object
        Preference.objects.filter(pk=pref.pk).update(show_online=True)
        assert privacy.shows_online(maya) is True
