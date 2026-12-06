from django.urls import path
from rest_framework.routers import SimpleRouter

from . import site_feedback, views

router = SimpleRouter()
router.register("reviews", views.ReviewViewSet, basename="review")
router.register("support-tickets", views.TicketViewSet, basename="support-ticket")
router.register("site-feedback", site_feedback.SiteFeedbackViewSet, basename="site-feedback")
urlpatterns = router.urls

public_urlpatterns = [
    path("tenants/<slug:slug>/reviews/", views.PublicReviewList.as_view(), name="public-reviews"),
    path("feedback/", site_feedback.PlatformFeedbackView.as_view(), name="public-feedback"),
    path("tenants/<slug:slug>/feedback/", site_feedback.TenantFeedbackView.as_view(), name="public-tenant-feedback"),
]
