from django.urls import path

from .views import (
    TournamentCreate,
    TournamentDetail,
    TournamentJoin,
    TournamentLeave,
    TournamentList,
    TournamentStart,
)

urlpatterns = [
    path("tornei/", TournamentList.as_view()),
    path("tornei/crea/", TournamentCreate.as_view()),
    path("tornei/<pk>/", TournamentDetail.as_view()),
    path("tornei/<pk>/iscriviti/", TournamentJoin.as_view()),
    path("tornei/<pk>/abbandona/", TournamentLeave.as_view()),
    path("tornei/<pk>/avvia/", TournamentStart.as_view()),
]
