class BusinessError(Exception):
    status = 400
    code = "invalid_request"

    def __init__(self, message, *, details=None):
        super().__init__(message)
        self.details = details

    def body(self):
        result = {"error": self.code, "message": str(self)}
        if self.details is not None:
            result["details"] = self.details
        return result


class Conflict(BusinessError):
    status = 409
    code = "conflict"


class Missing(BusinessError):
    status = 404
    code = "not_found"


class Unauthenticated(BusinessError):
    status = 401
    code = "unauthenticated"


class Forbidden(BusinessError):
    status = 403
    code = "forbidden"


class PayloadTooLarge(BusinessError):
    status = 413
    code = "payload_too_large"


class Unavailable(BusinessError):
    status = 503
    code = "unavailable"
