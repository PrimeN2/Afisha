from types import SimpleNamespace

from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from ticketing.filters import StableOrderingFilter
from ticketing.pagination import CollectionPagination


class CollectionPaginationTests(SimpleTestCase):
    def test_requested_page_size_is_capped(self):
        request = APIRequestFactory().get("/", {"page_size": "1000"})
        page = CollectionPagination().paginate_queryset(list(range(150)), request)

        self.assertEqual(len(page), 100)


class StableOrderingTests(SimpleTestCase):
    def test_appends_id_as_a_tiebreaker(self):
        request = SimpleNamespace(query_params={"ordering": "-title"})
        view = SimpleNamespace(ordering_fields=["title", "id"], ordering=["id"])

        self.assertEqual(StableOrderingFilter().get_ordering(request, None, view), ("-title", "id"))

    def test_does_not_duplicate_explicit_id_ordering(self):
        request = SimpleNamespace(query_params={"ordering": "-id"})
        view = SimpleNamespace(ordering_fields=["title", "id"], ordering=["id"])

        self.assertEqual(StableOrderingFilter().get_ordering(request, None, view), ("-id",))
