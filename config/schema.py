from drf_spectacular.openapi import AutoSchema


class ReservoAutoSchema(AutoSchema):
    """Include the API's shared error envelope on documented operations."""

    def get_operation(self, *args, **kwargs):
        operation = super().get_operation(*args, **kwargs)
        if operation is None:
            return None

        error_schema = {
            "type": "object",
            "required": ["error"],
            "properties": {
                "error": {
                    "type": "object",
                    "required": ["code", "message"],
                    "properties": {
                        "code": {"type": "string"},
                        "message": {"type": "string"},
                        "details": {
                            "description": "Validation or other error details."
                        },
                    },
                }
            },
        }
        descriptions = {
            "401": "Authentication is missing or the token is invalid.",
        }
        if self.method in {"POST", "PUT", "PATCH", "DELETE"} or operation.get(
            "parameters"
        ):
            descriptions["400"] = (
                "Invalid input or an operation that violates a business rule."
            )
        if operation.get("security") and {} not in operation["security"]:
            descriptions["403"] = "The authenticated user does not have permission."
        if "{" in self.path:
            descriptions["404"] = (
                "The requested object was not found or is not visible to the user."
            )
        for code, description in descriptions.items():
            operation["responses"].setdefault(
                code,
                {
                    "description": description,
                    "content": {
                        "application/json": {
                            "schema": error_schema,
                            "example": {
                                "error": {
                                    "code": {
                                        "400": "validation_error",
                                        "401": "not_authenticated",
                                        "403": "permission_denied",
                                        "404": "not_found",
                                    }[code],
                                    "message": {
                                        "400": "Invalid input.",
                                        "401": "Authentication credentials were not provided.",
                                        "403": "You do not have permission to perform this action.",
                                        "404": "Not found.",
                                    }[code],
                                }
                            },
                        }
                    },
                },
            )
        return operation
