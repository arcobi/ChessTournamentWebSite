from django.urls import path
from django.contrib.auth import views as auth_views

from .views import PlayerDetail, ProfileDetail, SignupView

urlpatterns = [
    path('accounts/login/', auth_views.LoginView.as_view()),
    path('accounts/logout', auth_views.LogoutView.as_view(http_method_names=["post", "options"])),
    path('accounts/register', SignupView.as_view()),
    path('profilo/<int:pk>', PlayerDetail.as_view()),
    path('profilo', ProfileDetail.as_view()),
]
