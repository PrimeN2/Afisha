from django.db import DatabaseError
from django.db.models import ProtectedError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


DATABASE_ERRORS = {
    "P1001": (409, "insufficient_capacity", "В выбранной категории недостаточно билетов."),
    "P1002": (404, "not_found", "Заказ или предложение не найдено."),
    "P1003": (409, "order_not_payable", "Бронь больше недоступна для этой операции."),
    "P1004": (409, "idempotency_conflict", "Этот ключ уже использован для другого результата."),
    "P1005": (400, "invalid_order", "Проверьте позиции заказа и параметры операции."),
    "P1006": (409, "sales_closed", "Продажа билетов на мероприятие закрыта."),
    "23502": (400, "invalid_data", "Не заполнено обязательное поле."),
    "23503": (409, "referenced_row", "Операция нарушает связь между записями."),
    "23505": (409, "duplicate", "Запись с такими данными уже существует."),
    "23514": (400, "invalid_data", "Данные нарушают ограничение базы."),
    "55P03": (409, "transaction_conflict", "Ресурс занят. Повторите запрос."),
    "40P01": (409, "transaction_conflict", "Ресурс занят. Повторите запрос."),
    "40001": (409, "transaction_conflict", "Данные изменились. Повторите запрос."),
}


def exception_handler(exc, context):
    if isinstance(exc, ProtectedError):
        return Response(
            {"code": "referenced_row", "detail": "На запись ссылаются другие данные."}, status=409
        )
    if isinstance(exc, DatabaseError):
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        if sqlstate in DATABASE_ERRORS:
            status, code, detail = DATABASE_ERRORS[sqlstate]
            return Response({"code": code, "detail": detail}, status=status)
    return drf_exception_handler(exc, context)
