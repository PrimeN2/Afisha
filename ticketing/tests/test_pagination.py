from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from ticketing.pagination import CollectionPagination


class CollectionPaginationTests(SimpleTestCase):
    def test_requested_page_size_is_capped(self):
        request = APIRequestFactory().get("/", {"page_size": "1000"})
        page = CollectionPagination().paginate_queryset(list(range(150)), request)

        self.assertEqual(len(page), 100)
