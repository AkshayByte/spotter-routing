from django.urls import path
from .views import analyze, geocode_view, health

urlpatterns = [
    path("health", health, name="health"),
    path("geocode", geocode_view, name="geocode"),
    path("analyze", analyze, name="analyze"),
]
