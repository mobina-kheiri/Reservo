from rest_framework.routers import SimpleRouter

from businesses.views import BusinessProfileViewSet, CategoryViewSet

router = SimpleRouter()
router.register("businesses", BusinessProfileViewSet, basename="business")
router.register("categories", CategoryViewSet, basename="category")

urlpatterns = router.urls
