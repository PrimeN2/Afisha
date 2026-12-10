from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .catalog import CategoryViewSet, EventViewSet, OfferViewSet, VenueViewSet
from .checkout import OrderViewSet, TicketViewSet
from .customers import ProfileView, RegisterView
from .reports import ReportDetailView, ReportListView


router = DefaultRouter()
router.register("venues", VenueViewSet)
router.register("ticket-categories", CategoryViewSet)
router.register("events", EventViewSet, basename="event")
router.register("offers", OfferViewSet, basename="offer")
router.register("orders", OrderViewSet, basename="order")
router.register("tickets", TicketViewSet, basename="ticket")

urlpatterns = [
    path("customers/", RegisterView.as_view(), name="register"),
    path("customers/me/", ProfileView.as_view(), name="profile"),
    path("reports/", ReportListView.as_view(), name="reports"),
    path("reports/<slug:name>/", ReportDetailView.as_view(), name="report"),
    path("", include(router.urls)),
]
