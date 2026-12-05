from django.contrib.auth.backends import ModelBackend

from . import totp


class PlatformBackend(ModelBackend):
    """Used by Django's admin site only. An email alone names the platform account (see the user manager).

    The API signs people in itself, because one email can have an account with several companies.
    The admin site has no place to enter a two-factor code, so an account that uses one cannot open it.
    """

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and not totp.enabled(user)
