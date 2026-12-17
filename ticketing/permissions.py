from rest_framework.permissions import BasePermission, SAFE_METHODS


class PublicReadStaffWrite(BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or request.user.is_staff


class IsOrderOwner(BasePermission):
    def has_object_permission(self, request, view, order):
        return order.customer.user_id == request.user.pk


class IsCustomerSelf(BasePermission):
    def has_object_permission(self, request, view, customer):
        return customer.user_id == request.user.pk
