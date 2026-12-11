from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, override_settings
from django.urls import reverse


@override_settings(ALLOWED_HOSTS=["testserver"])
class ApiDocumentationTests(SimpleTestCase):
    def test_swagger_page_is_public_and_uses_local_assets(self):
        response = self.client.get(reverse("swagger-ui"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("schema"))
        self.assertContains(response, "swagger-ui")
        self.assertIsNotNone(
            finders.find("drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js")
        )

    def test_schema_documents_authentication_actions_and_errors(self):
        response = self.client.get(
            reverse("schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        self.assertEqual(schema["info"]["title"], "Reservo API")
        self.assertEqual(
            schema["components"]["securitySchemes"]["jwtAuth"]["scheme"], "bearer"
        )
        paths = schema["paths"]
        self.assertIn("/api/v1/auth/login/", paths)
        self.assertIn("/api/v1/reviews/", paths)
        for path in (
            "/api/v1/bookings/{id}/cancel/",
            "/api/v1/bookings/{id}/complete/",
            "/api/v1/time-slots/{id}/close/",
            "/api/v1/time-slots/{id}/reopen/",
        ):
            operation = paths[path]["post"]
            self.assertNotIn("requestBody", operation)
            self.assertIn("400", operation["responses"])
            self.assertIn("401", operation["responses"])
        self.assertIn(
            "examples",
            paths["/api/v1/bookings/"]["post"]["requestBody"]["content"][
                "application/json"
            ],
        )
