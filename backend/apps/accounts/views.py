from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.audit import services as audit
from apps.core import storage
from apps.core.email import send_templated
from apps.core.throttling import SensitiveWriteThrottle

from . import cookie_session, gate, roles, services, totp
from .lookup import account_for, accounts_for, email_taken
from .models import EmailCode, Role, User
from .serializers import (ChangePasswordSerializer, CodeSerializer, EmailSerializer, LoginSerializer,
                          PasswordResetConfirmSerializer, ProfileSerializer, RegisterSerializer, UserSerializer)

ACCEPTED = {"detail": "If the details are valid, an email has been sent."}  # same text for every outcome


def error(code: str, message: str, http_status: int):
    return Response({"error": {"code": code, "message": message, "details": None}}, status=http_status)


class PublicView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]


def session_response(user: User, request) -> Response:
    """Tokens for API clients; browsers get the refresh token as an httpOnly cookie instead of in the body."""
    services.note_login_ip(user, request)
    tokens = LoginSerializer.tokens_for(user)
    payload = {**tokens, "user": UserSerializer(user).data}
    if not cookie_session.wants_cookie(request):
        return Response(payload)
    del payload["refresh"]
    response = Response(payload)
    cookie_session.set_cookie(response, tokens["refresh"])
    return response


class LoginView(PublicView):
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        email = str(request.data.get("email", "")).lower()[:254]
        if services.is_locked_out(email) or not serializer.is_valid():
            if email:
                services.register_failed_login(email)
            audit.record("auth.login_failed", request=request, resource_type="User", metadata={"email": email})
            return error("invalid_credentials", "Invalid email or password.", status.HTTP_401_UNAUTHORIZED)
        if "companies" in serializer.validated_data:
            return Response({"error": {"code": "choose_company", "message": "Choose which company to sign in to.",
                                       "details": serializer.validated_data["companies"]}},
                            status=status.HTTP_409_CONFLICT)
        user = serializer.validated_data["user"]
        if serializer.validated_data.get("otp_wrong"):  # the password was right: say it is the code, still count it
            services.register_failed_login(email)
            audit.record("auth.login_failed", request=request, resource_type="User", metadata={"email": email})
            return error("two_factor_required",
                         "That code is not correct or was already used. Wait for your app's next code and try again.",
                         status.HTTP_401_UNAUTHORIZED)
        if serializer.validated_data.get("otp_missing"):
            return error("two_factor_required", "Enter the code from your authenticator app.",
                         status.HTTP_401_UNAUTHORIZED)
        services.clear_failed_logins(email)
        audit.record("auth.login", request=request, user=user, resource=user)
        return session_response(user, request)


class RegisterView(PublicView):
    """Customer self-registration for the company identified by the X-Tenant-Slug header."""

    throttle_scope = "register"

    def post(self, request):
        tenant = request.public_tenant
        if tenant is None:
            return error("unknown_tenant", "Unknown rental company.", status.HTTP_400_BAD_REQUEST)
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        existing = User.objects.filter(email=data["email"], tenant=tenant).first()
        if existing:
            # Do not reveal that the address is registered; tell the owner instead.
            send_templated(to=existing.email, subject="Sign-up attempt", heading="You already have an account",
                           paragraphs=["Someone tried to register with this email. If it was you, sign in or reset "
                                       "your password."], tenant=existing.tenant,
                           link=services.reset_link(existing), link_label="Reset your password")
            return Response(ACCEPTED, status=status.HTTP_202_ACCEPTED)
        user = services.create_customer(
            tenant=tenant, email=data["email"], password=data["password"], full_name=data["full_name"],
            phone=data["phone"], address=data["address"], country=data["country"], request=request,
        )
        services.send_verification_email(user)
        return Response(ACCEPTED, status=status.HTTP_202_ACCEPTED)


class VerifyEmailView(PublicView):
    throttle_scope = "verify"

    def post(self, request):
        serializer = CodeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = services.consume_code_for(
                accounts_for(serializer.validated_data["email"], request.public_tenant),
                EmailCode.Purpose.VERIFY_EMAIL, serializer.validated_data["code"])
        except services.CodeError as exc:
            return error("invalid_code", str(exc), status.HTTP_400_BAD_REQUEST)
        User.objects.filter(pk=user.pk).update(is_email_verified=True)
        audit.record("auth.email_verified", request=request, user=user, resource=user)
        return Response({"detail": "Email verified."})


class ResendCodeView(PublicView):
    throttle_scope = "resend"

    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        for user in accounts_for(serializer.validated_data["email"], request.public_tenant):
            if user.is_active and not user.is_email_verified:
                services.send_verification_email(user)  # cooldown enforced inside
        return Response(ACCEPTED)


class PasswordResetRequestView(PublicView):
    throttle_scope = "reset"

    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Away from a company website, each account with this address gets its own code, named for its company.
        for user in accounts_for(serializer.validated_data["email"], request.public_tenant):
            if user.is_active:
                services.send_password_reset_email(user)
        return Response(ACCEPTED)


class PasswordResetConfirmView(PublicView):
    throttle_scope = "verify"

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        candidates = [u for u in accounts_for(data["email"], request.public_tenant) if u.is_active]
        try:
            user = services.consume_code_for(candidates, EmailCode.Purpose.PASSWORD_RESET, data["code"])
        except services.CodeError as exc:
            return error("invalid_code", str(exc), status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            user.set_password(data["new_password"])
            user.must_change_password = False
            user.temp_password_expires_at = None
            user.is_email_verified = True  # proved control of the mailbox
            user.save()
            services.revoke_all_sessions(user)
            audit.record("auth.password_reset", request=request, user=user, resource=user)
        services.clear_failed_logins(user.email)
        send_templated(to=user.email, subject="Your password was changed", heading="Password changed",
                       paragraphs=["Your password was just changed. If this was not you, contact support."],
                       tenant=user.tenant, link=services.reset_link(user), link_label="Reset your password")
        return Response({"detail": "Password updated."})


class GoogleAuthView(PublicView):
    """Google sign-in for everyone with an account, and registration for customers of a company.

    Google only proves who owns the email address. Everything else is as for a password: the same company rules,
    the same lockout, and the authenticator-app code where two-step sign-in is on. Staff and administrators are
    never created from here, only recognised."""

    throttle_scope = "login"

    def post(self, request):
        raw = request.data.get("id_token")
        if not raw or not isinstance(raw, str):
            raise ValidationError({"id_token": "This field is required."})
        try:
            claims = services.verify_google_token(raw)
        except Exception:  # invalid signature/audience/expiry or not configured
            return error("invalid_google_token", "Google sign-in failed.", status.HTTP_401_UNAUTHORIZED)
        if not claims.get("email_verified") or not claims.get("email"):
            return error("invalid_google_token", "Google sign-in failed.", status.HTTP_401_UNAUTHORIZED)
        email, sub = claims["email"].lower(), claims["sub"]
        tenant = request.public_tenant
        user = (User.objects.filter(google_sub=sub, tenant=tenant).first() if tenant else None) or account_for(email, tenant)

        if user is None:
            if tenant is None:
                return error("unknown_tenant", "Unknown rental company.", status.HTTP_400_BAD_REQUEST)
            # Google sign-up has no agreement box. Consent is only recorded if it was really given.
            user = services.create_customer(
                tenant=tenant, email=email, password=None, full_name=claims.get("name") or email,
                google_sub=sub, verified=True, request=request,
                record_terms=request.data.get("accept_terms") is True,
            )
        else:
            if not user.is_active or (user.google_sub and user.google_sub != sub) or services.is_locked_out(email):
                return error("invalid_google_token", "Google sign-in failed.", status.HTTP_401_UNAUTHORIZED)
            if user.is_platform_admin and not gate.allows(request):
                return error("invalid_google_token", "Google sign-in failed.", status.HTTP_401_UNAUTHORIZED)
            if (tenant and user.tenant_id != tenant.id) or (user.tenant and not user.tenant.may_sign_in(user)):
                return error("invalid_google_token", "Google sign-in failed.", status.HTTP_401_UNAUTHORIZED)
            if totp.enabled(user):  # a Google sign-in must not skip the second step
                code = str(request.data.get("otp") or "").strip()
                if not code:
                    return error("two_factor_required", "Enter the code from your authenticator app.",
                                 status.HTTP_401_UNAUTHORIZED)
                if not totp.verify(user, code):
                    services.register_failed_login(email)
                    audit.record("auth.login_failed", request=request, resource_type="User", metadata={"email": email})
                    return error("two_factor_required",
                                 "That code is not correct or was already used. Wait for your app's next code and try again.",
                                 status.HTTP_401_UNAUTHORIZED)
            if not user.google_sub or not user.is_email_verified:
                User.objects.filter(pk=user.pk).update(google_sub=sub, is_email_verified=True)
                user.refresh_from_db()
        audit.record("auth.login_google", request=request, user=user, resource=user)
        return session_response(user, request)


class MeView(APIView):
    allow_password_change_pending = True  # the client must learn it has to change the password
    allow_unverified = True

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        serializer = ProfileSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        before = ProfileSerializer(request.user).data
        serializer.save()
        audit.record("account.profile_updated", request=request, resource=request.user,
                     before=dict(before), after=dict(serializer.data))
        return Response(UserSerializer(request.user).data)


class AvatarView(APIView):
    """The signed-in user's own profile picture. There is no way to set anyone else's."""

    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "avatar"

    def post(self, request):
        file = request.FILES.get("file")
        if file is None:
            raise ValidationError({"file": "Choose an image to upload."})
        try:
            public_id = storage.upload_avatar(file, user=request.user)
        except storage.UploadError as exc:
            raise ValidationError({"file": str(exc)})
        return self._replace(request, public_id, "account.avatar_updated")

    def delete(self, request):
        return self._replace(request, "", "account.avatar_removed")

    def _replace(self, request, public_id, action):
        user = request.user
        old = user.profile_picture
        user.profile_picture = public_id
        user.save(update_fields=["profile_picture", "updated_at"])
        if old:
            storage.delete_asset(old)
        audit.record(action, request=request, resource=user)
        return Response(UserSerializer(user).data)

class SwitchRoleView(APIView):
    """Use another of the roles you already hold. From the next request on, only that role's permissions apply."""

    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]

    def post(self, request):
        user = roles.switch(request.user.pk, str(request.data.get("role", "")), request=request)
        if user is None:
            return error("role_not_held", "You do not hold that role.", status.HTTP_403_FORBIDDEN)
        return Response(UserSerializer(user).data)


class ChangePasswordView(APIView):
    allow_password_change_pending = True
    allow_unverified = True

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        with transaction.atomic():
            user.set_password(serializer.validated_data["new_password"])
            user.must_change_password = False
            user.temp_password_expires_at = None
            user.save(update_fields=["password", "must_change_password", "temp_password_expires_at", "updated_at"])
            services.revoke_all_sessions(user)  # anyone else signed in with the old password is signed out
            audit.record("auth.password_changed", request=request, resource=user)
        send_templated(to=user.email, subject="Your password was changed", heading="Password changed",
                       paragraphs=["Your password was just changed. If this was not you, reset it now."],
                       tenant=user.tenant)
        response = Response({"detail": "Password updated."})
        if cookie_session.COOKIE_NAME in request.COOKIES:  # keep this browser signed in
            cookie_session.set_cookie(response, str(RefreshToken.for_user(user)))
        return response


class LogoutView(APIView):
    allow_password_change_pending = True
    allow_unverified = True

    def post(self, request):
        try:
            token = RefreshToken(request.data.get("refresh", ""))
            if str(token["user_id"]) != str(request.user.pk):
                raise TokenError("mismatch")
            token.blacklist()
            gate.revoke(gate.from_request(request))
        except TokenError:
            return error("invalid_token", "Invalid token.", status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class LogoutAllView(APIView):
    allow_password_change_pending = True
    allow_unverified = True

    def post(self, request):
        services.revoke_all_sessions(request.user)
        gate.revoke(gate.from_request(request))
        audit.record("auth.logout_all", request=request, resource=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SessionsView(APIView):
    allow_unverified = True

    def get(self, request):
        rows = OutstandingToken.objects.filter(user=request.user, blacklistedtoken__isnull=True).order_by("-created_at")
        return Response([{"created_at": t.created_at, "expires_at": t.expires_at} for t in rows[:50]])


class EmailChangeRequestView(APIView):
    allow_unverified = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "resend"

    def post(self, request):
        new_email = str(request.data.get("new_email", "")).lower().strip()
        EmailSerializer(data={"email": new_email}).is_valid(raise_exception=True)
        if not request.user.check_password(str(request.data.get("password", ""))):
            return error("invalid_password", "Password is incorrect.", status.HTTP_400_BAD_REQUEST)
        if email_taken(new_email, request.user.tenant):
            return error("email_unavailable", "That email address cannot be used.", status.HTTP_400_BAD_REQUEST)
        code = services.issue_code(request.user, EmailCode.Purpose.EMAIL_CHANGE, new_email)
        if code:
            send_templated(to=new_email, subject="Confirm your new email", heading="Confirm your new email",
                           paragraphs=["Enter this code to confirm your new email address."],
                           tenant=request.user.tenant, code=code)
        return Response(ACCEPTED)


class EmailChangeConfirmView(APIView):
    allow_unverified = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "verify"

    def post(self, request):
        try:
            rec = services.consume_code(request.user, EmailCode.Purpose.EMAIL_CHANGE,
                                        str(request.data.get("code", "")))
        except services.CodeError as exc:
            return error("invalid_code", str(exc), status.HTTP_400_BAD_REQUEST)
        user, old = request.user, request.user.email
        if email_taken(rec.new_email, user.tenant, exclude=user.pk):
            return error("email_unavailable", "That email address cannot be used.", status.HTTP_400_BAD_REQUEST)
        user.email, user.is_email_verified = rec.new_email, True
        user.save(update_fields=["email", "is_email_verified", "updated_at"])
        services.revoke_all_sessions(user)
        audit.record("account.email_changed", request=request, resource=user, metadata={"old": old, "new": user.email})
        send_templated(to=old, subject="Your email address was changed", heading="Email changed",
                       paragraphs=["The email on your account was changed. If this was not you, contact support."],
                       tenant=user.tenant)
        return Response({"detail": "Email updated. Please sign in again."})


class DeactivateAccountView(APIView):
    allow_unverified = True

    def post(self, request):
        user = request.user
        if user.role != Role.CUSTOMER:
            return error("forbidden", "Only customer accounts can be self-deactivated.", status.HTTP_403_FORBIDDEN)
        if not user.check_password(str(request.data.get("password", ""))):
            return error("invalid_password", "Password is incorrect.", status.HTTP_400_BAD_REQUEST)
        user.is_active = False
        user.save(update_fields=["is_active", "updated_at"])
        services.revoke_all_sessions(user)
        audit.record("account.deactivated", request=request, resource=user)
        return Response(status=status.HTTP_204_NO_CONTENT)
