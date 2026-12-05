from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("reviews", views.ReviewViewSet, basename="review")
router.register("support-tickets", views.TicketViewSet, basename="support-ticket")
urlpatterns = router.urls

public_urlpatterns = [path("tenants/<slug:slug>/reviews/", views.PublicReviewList.as_view(), name="public-reviews")]
