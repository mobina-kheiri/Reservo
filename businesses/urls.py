from rest_framework.routers import SimpleRouter

from businesses.views import (
    BusinessProfileViewSet,
    CategoryViewSet,
    ServiceViewSet,
    TimeSlotViewSet,
)

router = SimpleRouter()
router.register("businesses", BusinessProfileViewSet, basename="business")
router.register("categories", CategoryViewSet, basename="category")
router.register("services", ServiceViewSet, basename="service")
router.register("time-slots", TimeSlotViewSet, basename="time-slot")

urlpatterns = router.urls
