from rest_framework.routers import SimpleRouter

from businesses.views import BusinessProfileViewSet, CategoryViewSet, ServiceViewSet

router = SimpleRouter()
router.register("businesses", BusinessProfileViewSet, basename="business")
router.register("categories", CategoryViewSet, basename="category")
router.register("services", ServiceViewSet, basename="service")

urlpatterns = router.urls
