from django.core.management.base import BaseCommand

from apps.reports import schedules


class Command(BaseCommand):
    help = "Email every scheduled report that is due (use with a task scheduler when Celery beat is not running)."

    def handle(self, *args, **options):
        self.stdout.write(f"Sent {schedules.send_due()} report(s).")
