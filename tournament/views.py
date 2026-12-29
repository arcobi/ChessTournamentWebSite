from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic.edit import CreateView
from django.views.generic.list import ListView

from game.models import parse_time_control
from .forms import TournamentForm
from .models import Tournament


class TournamentList(ListView):
    template_name = "tournament/list.html"
    model = Tournament
    context_object_name = "tournaments"
    ordering = ["-created_at"]


class TournamentCreate(CreateView):
    template_name = "tournament/create.html"
    form_class = TournamentForm

    def form_valid(self, form):
        tournament = form.save(commit=False)
        duration, increment = parse_time_control(form.cleaned_data["time_control"], default="300:0")
        tournament.total_duration = duration
        tournament.increment = increment
        tournament.creator = self.request.user
        tournament.save()
        tournament.add_player(self.request.user)
        return redirect("/tornei/%s/" % tournament.code)


class TournamentDetail(View):
    def get(self, request, pk):
        tournament = get_object_or_404(Tournament.objects.select_related("creator"), code=pk)
        tournament.check_finished()
        is_joined = tournament.players.filter(id=request.user.id).exists()
        return render(request, "tournament/detail.html", {
            "tournament": tournament,
            "is_joined": is_joined,
            "can_join": tournament.can_join(request.user),
            "standings": tournament.get_standings(),
            "rounds": tournament.get_rounds(),
        })


class TournamentJoin(View):
    def post(self, request, pk):
        tournament = get_object_or_404(Tournament, code=pk)
        tournament.add_player(request.user)
        return redirect("/tornei/%s/" % tournament.code)


class TournamentLeave(View):
    def post(self, request, pk):
        tournament = get_object_or_404(Tournament, code=pk)
        tournament.remove_player(request.user)
        return redirect("/tornei/%s/" % tournament.code)


class TournamentStart(View):
    def post(self, request, pk):
        tournament = get_object_or_404(Tournament, code=pk)
        if tournament.creator == request.user:
            tournament.start_tournament()
        return redirect("/tornei/%s/" % tournament.code)
