from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import cookie_session, views

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("google/", views.GoogleAuthView.as_view(), name="auth-google"),
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("verify-email/", views.VerifyEmailView.as_view(), name="auth-verify-email"),
    path("resend-code/", views.ResendCodeView.as_view(), name="auth-resend-code"),
    path("password-reset/request/", views.PasswordResetRequestView.as_view(), name="auth-reset-request"),
    path("password-reset/confirm/", views.PasswordResetConfirmView.as_view(), name="auth-reset-confirm"),
    path("refresh/", TokenRefreshView.as_view(), name="auth-refresh"),
    path("session/refresh/", cookie_session.SessionRefreshView.as_view(), name="auth-session-refresh"),
    path("session/logout/", cookie_session.SessionLogoutView.as_view(), name="auth-session-logout"),
    path("logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("logout-all/", views.LogoutAllView.as_view(), name="auth-logout-all"),
    path("sessions/", views.SessionsView.as_view(), name="auth-sessions"),
    path("me/", views.MeView.as_view(), name="auth-me"),
    path("me/avatar/", views.AvatarView.as_view(), name="auth-avatar"),
    path("change-password/", views.ChangePasswordView.as_view(), name="auth-change-password"),
    path("change-email/request/", views.EmailChangeRequestView.as_view(), name="auth-email-change-request"),
    path("change-email/confirm/", views.EmailChangeConfirmView.as_view(), name="auth-email-change-confirm"),
    path("deactivate/", views.DeactivateAccountView.as_view(), name="auth-deactivate"),
]
