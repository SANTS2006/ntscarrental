"""Automatic report emails. Permissions are checked again every time an email is about to be sent."""
import base64
import logging
from datetime import date, datetime, timedelta

from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.rbac import has_perm
from apps.accounts.roles import as_each
from apps.audit import services as audit
from apps.core.email import send_templated
from apps.fleet.services import tenant_zone
from apps.tenants.models import Tenant

from . import export, library
from .models import ReportSchedule

logger = logging.getLogger(__name__)
SEND_FROM_HOUR = 6  # company local time
MAX_PER_PERSON = 10
MAX_ATTACHMENT_BYTES = 4 * 1024 * 1024


class ScheduleError(ValueError):
    pass


def payroll_allowed(user) -> bool:
    return user.role in (Role.COMPANY_ADMIN, Role.ACCOUNTANT) or has_perm(user, "payroll.manage")


def period_for(frequency: str, today: date) -> tuple[date, date]:
    """The newest finished period before `today`."""
    if frequency == ReportSchedule.Frequency.DAILY:
        return today - timedelta(days=1), today - timedelta(days=1)
    if frequency == ReportSchedule.Frequency.WEEKLY:
        end = today - timedelta(days=today.weekday() + 1)  # last Sunday
        return end - timedelta(days=6), end
    end = today.replace(day=1) - timedelta(days=1)
    return end.replace(day=1), end


def create(*, request, user, report, frequency, fmt, branch) -> ReportSchedule:
    mine = ReportSchedule.objects.for_tenant(user.tenant).filter(owner=user)
    if mine.count() >= MAX_PER_PERSON:
        raise ScheduleError(f"You can have at most {MAX_PER_PERSON} scheduled reports.")
    if mine.filter(report=report, frequency=frequency, format=fmt, branch=branch).exists():
        raise ScheduleError("You already receive this report.")
    today = timezone.now().astimezone(tenant_zone(user.tenant)).date()
    schedule = ReportSchedule.objects.create(
        tenant=user.tenant, owner=user, report=report, frequency=frequency, format=fmt, branch=branch,
        last_period_end=period_for(frequency, today)[1])  # the first email comes when the current period ends
    audit.record("report.scheduled", request=request, tenant=user.tenant, resource=schedule,
                 metadata={"report": report, "frequency": frequency})
    return schedule


def _refusal(schedule, owner) -> str:
    if not owner.is_active or owner.tenant_id != schedule.tenant_id or owner.role == Role.CUSTOMER:
        return "The account is no longer active."
    if not has_perm(owner, "reports.view"):
        return "You no longer have access to reports."
    if schedule.report not in library.REPORTS or (schedule.report == "payroll" and not payroll_allowed(owner)):
        return "You no longer have access to this report."
    if owner.is_branch_restricted and schedule.branch_id != owner.branch_id:
        return "Your branch changed. Set the schedule up again."
    return ""


def _send(schedule, owner, start: date, end: date) -> None:
    tenant = schedule.tenant
    title, _section, build, _grouped = library.REPORTS[schedule.report]
    group = "day" if schedule.frequency != ReportSchedule.Frequency.MONTHLY else "week"
    report = build(library.Scope(tenant=tenant, start=start, end=end, group=group,
                                 branch_id=str(schedule.branch_id) if schedule.branch_id else None,
                                 include_payroll=payroll_allowed(owner)))
    branch = schedule.branch.name if schedule.branch else "All branches"
    if schedule.format == ReportSchedule.Format.CSV:
        data = export.to_csv(report)
    else:
        data = export.to_pdf(report, title=title, company=tenant.name, subtitle=f"{start} to {end} · {branch}")
    paragraphs = [f"{title} for {start} to {end} ({branch}).",
                  "You can stop these emails on the Reports page."]
    attachments = [{"name": f"{schedule.report}-{start}-{end}.{schedule.format}",
                    "content": base64.b64encode(data).decode("ascii")}]
    if len(data) > MAX_ATTACHMENT_BYTES:
        attachments = []
        paragraphs.insert(1, "The file is too large to email. Open the Reports page to download it.")
    send_templated(to=owner.email, tenant=tenant, subject=f"{title}: {start} to {end}", heading=title,
                   paragraphs=paragraphs, attachments=attachments,
                   dedupe_key=f"report:{schedule.pk}:{end.isoformat()}")
    audit.record("report.emailed", user=owner, tenant=tenant, resource=schedule,
                 metadata={"report": schedule.report, "from": str(start), "to": str(end)})


def send_due(now: datetime | None = None) -> int:
    """Send every schedule whose period has finished. Safe to run as often as you like."""
    now = now or timezone.now()
    sent = 0
    qs = ReportSchedule.objects.filter(tenant__status__in=Tenant.LIVE_STATUSES).select_related(
        "tenant", "owner", "branch")
    for schedule in qs.iterator(chunk_size=100):
        local = now.astimezone(tenant_zone(schedule.tenant))
        if local.hour < SEND_FROM_HOUR:
            continue
        start, end = period_for(schedule.frequency, local.date())
        previous = schedule.last_period_end
        if end <= previous:
            continue
        # Claim the period first so that two workers cannot both send it.
        row = ReportSchedule.objects.filter(pk=schedule.pk)
        if not row.filter(last_period_end=previous).update(last_period_end=end):
            continue
        # A report is still owed to someone who has switched to another of their roles.
        owner, refusal = schedule.owner, _refusal(schedule, schedule.owner)
        for view in as_each(schedule.owner):
            if not _refusal(schedule, view):
                owner, refusal = view, ""
                break
        if refusal:
            row.update(last_error=refusal)
            continue
        try:
            _send(schedule, owner, start, end)
        except Exception:
            logger.exception("Scheduled report %s could not be sent", schedule.pk)
            row.update(last_period_end=previous, last_error="Sending failed. It will be tried again.")
            continue
        row.update(last_sent_at=now, last_error="")
        sent += 1
    return sent
