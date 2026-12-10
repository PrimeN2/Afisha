from rest_framework.pagination import PageNumberPagination


class CollectionPagination(PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 100
