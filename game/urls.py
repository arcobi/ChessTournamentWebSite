from django.urls import path

from .views import AnalysisView, CreateGame, GameView, Home

urlpatterns = [
    path("", Home.as_view()),
    path("sfida/", CreateGame.as_view()),
    path("sfida/<int:pk>", CreateGame.as_view()),
    path("gioco/<pk>", GameView.as_view()),
    path("analisi/", AnalysisView.as_view()),
    path("analisi/<pk>", AnalysisView.as_view()),
]
