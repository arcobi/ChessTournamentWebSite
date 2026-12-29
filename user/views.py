from django.db.models import Q
from django.shortcuts import redirect
from django.views import View
from django.views.generic.edit import FormView
from django.views.generic.detail import DetailView
from django.contrib.auth import login, logout, authenticate

from game.models import Game
from .models import Player
from .forms import SignupForm


class SignupView(FormView):
    form_class = SignupForm
    template_name = "registration/register.html"

    def form_valid(self, form):
        form.save()
        cleaned_data = form.cleaned_data
        user = authenticate(username=cleaned_data.get("username"), password=form.cleaned_data.get("password1"))
        login(self.request, user)
        return redirect("/")


class LogoutView(View):
    def post(self, request):
        logout(request)
        return redirect("/accounts/login/")


class PlayerDetail(DetailView):
    template_name = "profile.html"
    model = Player

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        player = self.object
        context["record"] = player.get_record()
        context["recent_games"] = Game.objects.filter(
            Q(white_player=player) | Q(black_player=player)
        ).select_related("white_player", "black_player")[:10]
        return context


class ProfileDetail(PlayerDetail):
    def get_object(self, queryset=None):
        return self.request.user
