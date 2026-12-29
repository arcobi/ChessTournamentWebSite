from django.urls import path
from django.contrib.auth import views as auth_views

from .views import LogoutView, PlayerDetail, ProfileDetail, SignupView

urlpatterns = [
    path('accounts/login/', auth_views.LoginView.as_view()),
    path('accounts/logout', LogoutView.as_view()),
    path('accounts/register', SignupView.as_view()),
    path('profilo/<int:pk>', PlayerDetail.as_view()),
    path('profilo', ProfileDetail.as_view()),
]
