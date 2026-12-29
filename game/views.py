import json

from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from tournament.models import Tournament
from user.models import Player
from .models import Game, TIME_CONTROL_CHOICES, parse_time_control


class Home(View):
    def get(self, request):
        user_games = Game.objects.filter(
            Q(white_player=request.user) | Q(black_player=request.user)
        ).select_related("white_player", "black_player", "tournament")
        active_games = user_games.filter(is_finished=False)
        finished_games = user_games.filter(is_finished=True)[:10]
        opponents = Player.objects.exclude(id=request.user.id).order_by("-online", "username")
        tournaments = Tournament.objects.filter(is_finished=False).order_by("-created_at")[:5]
        return render(request, 'home.html', {
            'active_games': active_games,
            'finished_games': finished_games,
            'opponents': opponents,
            'tournaments': tournaments,
            'time_controls': TIME_CONTROL_CHOICES,
        })


class CreateGame(View):
    def post(self, request, pk=None):
        opponent_id = pk if pk is not None else request.POST.get("opponent")
        opponent = get_object_or_404(Player, id=opponent_id)
        if opponent == request.user:
            return redirect("/")
        duration, increment = parse_time_control(request.POST.get("time_control", "600:2"))
        game = Game.create_match(request.user, opponent, duration, increment)
        return redirect("/gioco/%s" % game.code)


class GameView(View):
    def get(self, request, pk):
        game = get_object_or_404(Game.objects.select_related("white_player", "black_player", "tournament"), code=pk)
        return render(request, "game.html", {"game": game})


class AnalysisView(View):
    def get(self, request, pk=None):
        game = None
        moves = []
        if pk is not None:
            game = get_object_or_404(Game.objects.select_related("white_player", "black_player"), code=pk)
            moves = game.get_moves_san()
        return render(request, "analysis.html", {
            "game": game,
            "moves_json": json.dumps(moves),
        })
