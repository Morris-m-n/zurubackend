from django.urls import path
from .views import UserProfileView

urlpatterns = [
    path('auth/me/', UserProfileView.as_view(), name='user_profile'),
]