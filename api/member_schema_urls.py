"""Focused OpenAPI export; runtime routing remains in api.urls."""
from django.urls import include, path, URLPattern
from api.urls import urlpatterns as api_patterns

urlpatterns = [path('api/', include([
    route for route in api_patterns
    if isinstance(route, URLPattern) and str(route.pattern).startswith('member/')
]))]
