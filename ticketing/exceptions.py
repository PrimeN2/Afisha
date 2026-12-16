from django.db import DatabaseError
from django.db.models import ProtectedError

from .constants import DATABASE_ERRORS


def database_error_details(exc):
    if isinstance(exc, ProtectedError):
        return 409, "referenced_row", "?? ?????? ????????? ?????? ??????."
    if isinstance(exc, DatabaseError):
        return DATABASE_ERRORS.get(getattr(exc.__cause__, "sqlstate", None))
    return None
