from django.urls import path
from .views import RouteView, HealthView, StationsView

urlpatterns = [
    path('route/', RouteView.as_view(), name='route'),
    path('health/', HealthView.as_view(), name='health'),
    path('stations/', StationsView.as_view(), name='stations'),
]