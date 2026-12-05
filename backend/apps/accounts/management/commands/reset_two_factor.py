"""For someone who lost both their phone and their backup codes. Run only after checking who is asking."""
from django.core.management.base import BaseCommand, CommandError

from apps.accounts import totp
from apps.accounts.models import User
from apps.audit import services as audit


class Command(BaseCommand):
    help = "Turn two-factor sign-in off for every account with this email address."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, email, **options):
        users = list(User.objects.filter(email__iexact=email))
        if not users:
            raise CommandError("No account has that email address.")
        for user in users:
            totp.switch_off(user)
            audit.record("auth.two_factor_reset", user=user, resource=user, metadata={"by": "management command"})
        self.stdout.write(f"Two-factor sign-in is off for {len(users)} account(s).")
