# Reservo

Reservo is a Django REST API for booking services. Customers can discover businesses and services, book available time slots, and review completed bookings. Business owners can manage their businesses, services, and availability.

## Run locally

You need Docker and Docker Compose. Copy `.env.example` to `.env`, set a unique `SECRET_KEY` and a database password, then start the project:

```bash
docker compose up --build -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_categories
```

The API is available at `http://localhost:8000/api/v1/`. The starter categories command can be run again safely.

## API documentation

Open the interactive Swagger page at `http://localhost:8000/api/docs/`. The OpenAPI schema is at `http://localhost:8000/api/schema/`.

Register through the authentication endpoints, then log in with your email and password. Copy the `access` token from the response, click **Authorize** in Swagger, and paste the token. Use a customer account for bookings and reviews, and a business-owner account for managing businesses, services, and slots. Example IDs and timestamps in Swagger must be replaced with actual values.

Access tokens last 15 minutes. Use the refresh endpoint with the `refresh` token to get a new access token. Lists are paginated; prices are in whole toman.

To validate the API schema or run the tests:

```bash
docker compose exec web python manage.py spectacular --validate --file /tmp/schema.yaml
docker compose exec web pytest
```

The project is under development. The wallet and payment features in the project reference have not been implemented yet.
