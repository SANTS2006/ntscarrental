from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import gate


class OpenGateView(APIView):
    """Called by the hidden five-click gesture. Anyone may ask; the console still needs a platform administrator's
    password. The secret is returned once and never logged."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "gate"

    def post(self, request):
        try:
            secret = gate.open_gate(request.META.get("REMOTE_ADDR", ""))
        except gate.TooManyOpen:
            return Response({"detail": "Try again later."}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        response = Response({"secret": secret}, status=status.HTTP_201_CREATED)
        response["Cache-Control"] = "no-store"
        return response
