from rest_framework.routers import SimpleRouter

from businesses.views import BusinessProfileViewSet

router = SimpleRouter()
router.register("businesses", BusinessProfileViewSet, basename="business")

urlpatterns = router.urls
