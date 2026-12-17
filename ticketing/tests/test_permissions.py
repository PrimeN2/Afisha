from types import SimpleNamespace

from django.test import SimpleTestCase

from ticketing.permissions import IsCustomerSelf, IsOrderOwner, PublicReadStaffWrite


class PermissionTests(SimpleTestCase):
    def test_catalog_reads_are_public_and_writes_require_staff(self):
        permission = PublicReadStaffWrite()
        for method, staff, allowed in [
            ("GET", False, True), ("OPTIONS", False, True),
            ("POST", False, False), ("PATCH", True, True),
        ]:
            request = SimpleNamespace(method=method, user=SimpleNamespace(is_staff=staff))
            self.assertEqual(permission.has_permission(request, None), allowed)

    def test_order_and_profile_belong_to_the_customer(self):
        customer = SimpleNamespace(user_id=10)
        order = SimpleNamespace(customer=customer)
        for user_id in (10, 11):
            request = SimpleNamespace(user=SimpleNamespace(pk=user_id))
            for permission, obj in [(IsOrderOwner(), order), (IsCustomerSelf(), customer)]:
                self.assertEqual(permission.has_object_permission(request, None, obj), user_id == 10)
