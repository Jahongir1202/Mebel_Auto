from django.urls import path, include
from django.contrib import admin

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("kitchen.urls")),
    path("", include("kitchen.frontend_urls")),
]
