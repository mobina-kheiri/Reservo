from drf_spectacular.utils import OpenApiExample, extend_schema, extend_schema_view
from rest_framework import generics
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from accounts.serializers import RegisterSerializer, UserSerializer


@extend_schema_view(
    post=extend_schema(
        tags=["Authentication"],
        summary="Register an account",
        description="Create a customer or business owner account. The password is never returned.",
        examples=[
            OpenApiExample(
                "Customer",
                value={
                    "email": "customer@example.com",
                    "username": "customer",
                    "password": "ExamplePass123!",
                    "first_name": "Sara",
                    "last_name": "Example",
                    "role": "customer",
                },
                request_only=True,
            )
        ],
    )
)
class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]


@extend_schema_view(
    get=extend_schema(
        tags=["Authentication"],
        summary="Get the current user",
        description="Returns the profile of the authenticated user.",
    )
)
class MeView(generics.RetrieveAPIView):
    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user


@extend_schema_view(
    post=extend_schema(
        tags=["Authentication"],
        summary="Log in",
        description="Use your email and password to obtain an access token and a refresh token. Enter the access token in Swagger's Authorize dialog.",
        examples=[
            OpenApiExample(
                "Login",
                value={"email": "customer@example.com", "password": "ExamplePass123!"},
                request_only=True,
            )
        ],
    )
)
class LoginView(TokenObtainPairView):
    pass


@extend_schema_view(
    post=extend_schema(
        tags=["Authentication"],
        summary="Refresh an access token",
        description="Exchange a valid refresh token for a new access token.",
    )
)
class RefreshView(TokenRefreshView):
    pass
