from rest_framework import serializers

from apps.fleet.models import VehicleCategory

from .models import PricingRule, RentalExtra, Reservation, ReservationStatusHistory


class ExtraSerializer(serializers.ModelSerializer):
    class Meta:
        model = RentalExtra
        fields = ["id", "name", "kind", "price", "charged", "max_quantity", "is_active"]
        read_only_fields = ["id"]
        extra_kwargs = {"price": {"min_value": 0}, "max_quantity": {"min_value": 1, "max_value": 20}}

    def validate_name(self, value):
        value = value.strip()
        qs = RentalExtra.objects.for_tenant(self.context["request"].user.tenant).filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("An extra with this name already exists.")
        return value


class PublicExtraSerializer(serializers.ModelSerializer):
    class Meta:
        model = RentalExtra
        fields = ["id", "name", "kind", "price", "charged", "max_quantity"]


class PricingRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = PricingRule
        fields = ["id", "name", "kind", "adjustment_percent", "start_date", "end_date", "min_days", "category",
                  "is_active"]
        read_only_fields = ["id"]
        extra_kwargs = {"adjustment_percent": {"min_value": -90, "max_value": 300}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            self.fields["category"].queryset = VehicleCategory.objects.for_tenant(request.user.tenant)

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        kind = get("kind")
        if kind in ("seasonal", "holiday", "promo") and not (get("start_date") and get("end_date")):
            raise serializers.ValidationError("This rule type needs a start and end date.")
        if get("start_date") and get("end_date") and get("end_date") < get("start_date"):
            raise serializers.ValidationError({"end_date": "End date must not be before the start date."})
        if kind == "long_term":
            if not get("min_days"):
                raise serializers.ValidationError({"min_days": "Set the minimum number of days."})
            if get("adjustment_percent") is not None and get("adjustment_percent") > 0:
                raise serializers.ValidationError({"adjustment_percent": "A long-term rule must be a discount."})
        return attrs


class ExtraRequestSerializer(serializers.Serializer):
    extra = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1, max_value=20, default=1)


class QuoteInputSerializer(serializers.Serializer):
    vehicle = serializers.UUIDField()
    pickup = serializers.CharField()
    return_at = serializers.CharField()
    extras = ExtraRequestSerializer(many=True, required=False, default=list)

    def to_internal_value(self, data):
        data = {**data, "return_at": data.get("return_at", data.get("return"))} if hasattr(data, "get") else data
        return super().to_internal_value(data)


class ReservationInputSerializer(QuoteInputSerializer):
    return_branch = serializers.UUIDField()
    accept_terms = serializers.BooleanField()
    customer = serializers.UUIDField(required=False)  # staff walk-in only
    expected_total = serializers.CharField(required=False)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class HistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ReservationStatusHistory
        fields = ["from_status", "to_status", "note", "created_at"]


class ReservationSerializer(serializers.ModelSerializer):
    vehicle_name = serializers.CharField(source="vehicle.name", read_only=True)
    pickup_branch_name = serializers.CharField(source="pickup_branch.name", read_only=True)
    return_branch_name = serializers.CharField(source="return_branch.name", read_only=True)
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)
    balance_due = serializers.SerializerMethodField()
    deposit_due = serializers.SerializerMethodField()
    history = HistorySerializer(many=True, read_only=True)

    class Meta:
        model = Reservation
        fields = ["id", "reference", "status", "source", "customer", "customer_name", "vehicle", "vehicle_name",
                  "pickup_branch", "pickup_branch_name", "return_branch", "return_branch_name", "start_at", "end_at",
                  "currency", "total_amount", "deposit_amount", "amount_paid", "extra_charges", "balance_due",
                  "deposit_due", "pricing_snapshot",
                  "hold_expires_at", "notes", "cancelled_at", "cancel_reason", "created_at", "history"]
        read_only_fields = fields

    def get_balance_due(self, obj):
        """Everything still owed: rental, charges and any unpaid deposit. Nothing on a closed-off booking."""
        from apps.payments import services as payments  # payments imports this app
        if obj.status not in payments.PAYABLE_STATES | {Reservation.Status.PENDING}:
            return "0.00"
        return f"{payments.total_due(obj):.2f}"

    def get_deposit_due(self, obj):
        from apps.payments import services as payments
        if obj.status not in payments.PAYABLE_STATES | {Reservation.Status.PENDING}:
            return "0.00"
        return f"{payments.deposit_due(obj):.2f}"
