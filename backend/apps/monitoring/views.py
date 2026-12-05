"""Platform administrator only: how the system is doing."""
from datetime import timedelta

from django.db.models import Max, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.views import PLATFORM_ONLY

from .capture import counter
from .models import ErrorEvent, RequestStat


def _summary(rows) -> dict:
    totals = {r["status_class"]: r for r in rows.values("status_class").annotate(n=Sum("count"), ms=Sum("total_ms"))}
    count = sum(r["n"] for r in totals.values())
    return {"requests": count,
            "failed": totals.get(5, {}).get("n", 0),
            "refused": totals.get(4, {}).get("n", 0),
            "average_ms": round(sum(r["ms"] for r in totals.values()) / count) if count else 0,
            "slowest_ms": rows.aggregate(m=Max("slowest_ms"))["m"] or 0}


class MonitoringView(APIView):
    permission_classes = PLATFORM_ONLY

    def get(self, request):
        counter.flush()
        now = timezone.now()
        week = RequestStat.objects.filter(hour__gte=now - timedelta(days=7))
        daily = (week.annotate(day=TruncDate("hour")).values("day").annotate(n=Sum("count")).order_by("day"))
        return Response({
            "last_24_hours": _summary(RequestStat.objects.filter(hour__gte=now - timedelta(hours=24))),
            "last_7_days": _summary(week),
            "daily": [{"day": r["day"].isoformat(), "requests": r["n"]} for r in daily],
            "errors": list(ErrorEvent.objects.values("id", "kind", "source", "location", "method", "path", "trace",
                                                     "count", "first_seen", "last_seen", "resolved")[:50]),
        })


class ResolveErrorView(APIView):
    permission_classes = PLATFORM_ONLY

    def post(self, request, pk):
        event = get_object_or_404(ErrorEvent, pk=pk)
        ErrorEvent.objects.filter(pk=event.pk).update(resolved=True)
        return Response({"resolved": True})
