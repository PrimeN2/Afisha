from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .exceptions import database_error_details


def exception_handler(exc, context):
    details = database_error_details(exc)
    if details is None:
        return drf_exception_handler(exc, context)
    status, code, detail = details
    return Response({"code": code, "detail": detail}, status=status)
