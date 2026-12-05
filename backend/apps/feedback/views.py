"""Reviews and support tickets. A customer sees only their own; staff only their company's (and branch's)."""
import secrets

from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Q
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.accounts.rbac import has_perm
from apps.audit import services as audit
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired
from apps.notifications import services as notifications
from apps.reservations.models import Reservation
from apps.tenants.models import Tenant

from .models import Review, SupportTicket, TicketMessage

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified]
R = Reservation.Status
REVIEWABLE = (R.RETURNED, R.INSPECTION_COMPLETED, R.COMPLETED)
MAX_OPEN_TICKETS = 5


def _first_name(user) -> str:
    parts = (user.full_name or "").split()
    return parts[0] if parts else "Customer"


class PublicReviewSerializer(serializers.ModelSerializer):
    """What anyone may see: no surname, email, booking reference or registration number."""
    name = serializers.SerializerMethodField()
    vehicle = serializers.CharField(source="reservation.vehicle.name", read_only=True)

    class Meta:
        model = Review
        fields = ["id", "name", "vehicle", "rating", "comment", "reply", "created_at"]

    def get_name(self, obj):
        return _first_name(obj.customer)


class ReviewSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)
    reservation_reference = serializers.CharField(source="reservation.reference", read_only=True)
    vehicle = serializers.CharField(source="reservation.vehicle.name", read_only=True)

    class Meta:
        model = Review
        fields = ["id", "reservation", "reservation_reference", "vehicle", "customer_name", "rating", "comment",
                  "is_published", "reply", "replied_at", "created_at"]
        read_only_fields = ["id", "is_published", "reply", "replied_at", "created_at"]
        extra_kwargs = {"rating": {"min_value": 1, "max_value": 5}, "reservation": {"validators": []}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:  # only one's own rentals can be chosen
            self.fields["reservation"].queryset = Reservation.objects.filter(customer=request.user,
                                                                             tenant=request.user.tenant)

    def validate_reservation(self, value):
        if value.status not in REVIEWABLE:
            raise serializers.ValidationError("You can review a rental after the vehicle has been returned.")
        if Review.objects.filter(reservation=value).exists():
            raise serializers.ValidationError("You have already reviewed this rental.")
        return value


def _staff_scope(user, permission: str, qs, branch_field: str):
    if user.role == Role.CUSTOMER:
        return qs.filter(customer=user, tenant=user.tenant)
    if user.tenant is None or not has_perm(user, permission):
        raise PermissionDenied("You do not have permission to view this.")
    qs = qs.filter(tenant=user.tenant)
    if user.is_branch_restricted:  # their branch's, plus anything that belongs to no booking
        mine = Q(**{branch_field: user.branch_id}) if user.branch_id else Q(pk__in=[])
        qs = qs.filter(mine | Q(reservation__isnull=True))
    return qs


class ReviewViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = BASE
    serializer_class = ReviewSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["rating", "is_published", "reservation"]

    def get_queryset(self):
        qs = Review.objects.select_related("customer", "reservation__vehicle")
        return _staff_scope(self.request.user, "reviews.manage", qs, "reservation__pickup_branch_id")

    def create(self, request):
        if request.user.role != Role.CUSTOMER:
            raise PermissionDenied("Only customers can write reviews.")
        data = ReviewSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                review = data.save(tenant=request.user.tenant, customer=request.user)
        except IntegrityError:
            raise ValidationError({"reservation": "You have already reviewed this rental."})
        for person in notifications.staff_audience(review.tenant, "reviews.manage", branch_bound=False,
                                                   branch_id=review.reservation.pickup_branch_id):
            notifications.deliver(person, category="requests", title=f"New {review.rating}-star review",
                                  body=review.comment, link="/company/reviews", dedupe_key=f"review:{review.pk}")
        return Response(ReviewSerializer(review).data, status=status.HTTP_201_CREATED)

    def _moderate(self, request, action_name: str, **changes):
        if request.user.role == Role.CUSTOMER:
            raise PermissionDenied("You do not have permission to perform this action.")
        review = self.get_object()
        for field, value in changes.items():
            setattr(review, field, value)
        review.save(update_fields=[*changes, "updated_at"])
        audit.record(action_name, request=request, resource=review)
        return Response(ReviewSerializer(review).data)

    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        text = str(request.data.get("reply", "")).strip()
        if len(text) > 2000:
            raise ValidationError({"reply": "At most 2000 characters."})
        return self._moderate(request, "review.replied", reply=text, replied_at=timezone.now() if text else None)

    @action(detail=True, methods=["post"])
    def hide(self, request, pk=None):
        return self._moderate(request, "review.hidden", is_published=False)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        return self._moderate(request, "review.published", is_published=True)


class PublicReviewList(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, slug):
        tenant = get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)
        qs = Review.objects.filter(tenant=tenant, is_published=True).select_related("customer", "reservation__vehicle")
        summary = qs.aggregate(average=Avg("rating"), total=Count("id"))
        paginator = PageNumberPagination()
        paginator.page_size = 10
        page = paginator.paginate_queryset(qs, request)
        response = paginator.get_paginated_response(PublicReviewSerializer(page, many=True).data)
        response.data["average"] = round(float(summary["average"]), 1) if summary["total"] else None
        return response


class MessageSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = TicketMessage
        fields = ["id", "author_name", "from_staff", "body", "created_at"]

    def get_author_name(self, obj):
        return obj.author.full_name if obj.author else "Former user"


class TicketSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)
    reservation_reference = serializers.CharField(source="reservation.reference", read_only=True, default=None)

    class Meta:
        model = SupportTicket
        fields = ["id", "reference", "subject", "status", "customer_name", "reservation", "reservation_reference",
                  "created_at", "updated_at"]


class TicketDetailSerializer(TicketSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(TicketSerializer.Meta):
        fields = [*TicketSerializer.Meta.fields, "messages"]


class BodySerializer(serializers.Serializer):
    body = serializers.CharField(max_length=3000)


class NewTicketSerializer(BodySerializer):
    subject = serializers.CharField(max_length=150)
    reservation = serializers.UUIDField(required=False, allow_null=True)


class TicketViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = BASE
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["status"]

    def get_serializer_class(self):
        return TicketDetailSerializer if self.action == "retrieve" else TicketSerializer

    def get_queryset(self):
        qs = SupportTicket.objects.select_related("customer", "reservation").prefetch_related("messages__author")
        return _staff_scope(self.request.user, "support.manage", qs, "reservation__pickup_branch_id")

    def create(self, request):
        user = request.user
        if user.role != Role.CUSTOMER:
            raise PermissionDenied("Only customers can open support tickets.")
        data = NewTicketSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        reservation = None
        if v.get("reservation"):
            reservation = get_object_or_404(Reservation.objects.filter(customer=user, tenant=user.tenant),
                                            pk=v["reservation"])
        with transaction.atomic():
            if SupportTicket.objects.filter(customer=user).exclude(status=SupportTicket.Status.CLOSED
                                                                   ).count() >= MAX_OPEN_TICKETS:
                raise ValidationError({"detail": f"You already have {MAX_OPEN_TICKETS} open tickets. "
                                                 "Add to one of those instead."})
            ticket = SupportTicket.objects.create(
                tenant=user.tenant, customer=user, reservation=reservation, subject=v["subject"],
                reference=f"TKT-{timezone.now():%y%m%d}-{secrets.token_hex(3).upper()}")
            message = TicketMessage.objects.create(tenant=user.tenant, ticket=ticket, author=user, body=v["body"])
        self._tell_staff(ticket, message, f"New support ticket {ticket.reference}")
        return Response(TicketSerializer(ticket).data, status=status.HTTP_201_CREATED)

    def _tell_staff(self, ticket, message, title: str) -> None:
        branch = ticket.reservation.pickup_branch_id if ticket.reservation else None
        for person in notifications.staff_audience(ticket.tenant, "support.manage", branch_id=branch,
                                                   branch_bound=False):
            notifications.deliver(person, category="requests", title=title, body=ticket.subject,
                                  link="/company/support", dedupe_key=f"ticket:{message.pk}")

    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        ticket = self.get_object()
        data = BodySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        staff = request.user.role != Role.CUSTOMER
        message = TicketMessage.objects.create(tenant=ticket.tenant, ticket=ticket, author=request.user,
                                               from_staff=staff, body=data.validated_data["body"])
        ticket.status = SupportTicket.Status.ANSWERED if staff else SupportTicket.Status.OPEN  # reopens if closed
        ticket.save(update_fields=["status", "updated_at"])
        if staff:
            notifications.deliver(
                ticket.customer, category="requests", title=f"Reply to your ticket {ticket.reference}",
                body=ticket.subject, link=f"/rentals/{ticket.tenant.slug}/account/support",
                dedupe_key=f"ticket:{message.pk}")
        else:
            self._tell_staff(ticket, message, f"Customer replied on {ticket.reference}")
        ticket = self.get_queryset().get(pk=ticket.pk)
        return Response(TicketDetailSerializer(ticket).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        ticket = self.get_object()
        ticket.status = SupportTicket.Status.CLOSED
        ticket.save(update_fields=["status", "updated_at"])
        audit.record("support.ticket_closed", request=request, resource=ticket)
        return Response(TicketSerializer(ticket).data)
