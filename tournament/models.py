import threading
import uuid

from django.db import models, transaction
from user.models import Player


_locks_guard = threading.Lock()
_tournament_locks = {}


def _tournament_lock(pk):
    key = str(pk)
    with _locks_guard:
        lock = _tournament_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _tournament_locks[key] = lock
        return lock


class Tournament(models.Model):

    code = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    description = models.TextField(max_length=500, blank=True)

    creator = models.ForeignKey(Player, on_delete=models.CASCADE, related_name="created_tournaments")
    players = models.ManyToManyField(Player, blank=True, related_name="tournaments")

    total_duration = models.IntegerField(default=300) #seconds
    increment = models.IntegerField(default=2) #seconds
    max_players = models.IntegerField(default=8)

    is_started = models.BooleanField(default=False)
    is_finished = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    def get_time_control(self):
        return "%d+%d" % (int(self.total_duration / 60), self.increment)

    def can_join(self, player):
        if self.is_started or self.is_finished:
            return False
        if self.players.filter(id=player.id).exists():
            return False
        return self.players.count() < self.max_players

    def add_player(self, player):
        with _tournament_lock(self.code):
            with transaction.atomic():
                locked = Tournament.objects.select_for_update().get(code=self.code)
                if not locked.can_join(player):
                    return False
                locked.players.add(player)
                return True

    def remove_player(self, player):
        with _tournament_lock(self.code):
            with transaction.atomic():
                locked = Tournament.objects.select_for_update().get(code=self.code)
                if locked.is_started or locked.is_finished:
                    return False
                if not locked.players.filter(id=player.id).exists():
                    return False
                locked.players.remove(player)
                return True

    def start_tournament(self):
        from game.models import Game

        with _tournament_lock(self.code):
            with transaction.atomic():
                locked = Tournament.objects.select_for_update().get(code=self.code)
                if locked.is_started or locked.is_finished:
                    return False
                roster = list(locked.players.order_by("id"))
                if len(roster) < 2:
                    return False

                # Round-robin (Berger circle method with fixed bye at seat 0 for odd rosters)
                if len(roster) % 2 == 1:
                    roster.insert(0, None)
                n = len(roster)
                half = n // 2
                rotation = list(roster)
                for round_idx in range(1, n):
                    for i in range(half):
                        p1 = rotation[i]
                        p2 = rotation[n - 1 - i]
                        if p1 is None or p2 is None:
                            continue
                        if i == 0:
                            white, black = (p1, p2) if round_idx % 2 == 1 else (p2, p1)
                        else:
                            white, black = (p1, p2) if i % 2 == 1 else (p2, p1)
                        Game.objects.create(
                            white_player=white,
                            black_player=black,
                            total_duration=locked.total_duration,
                            increment=locked.increment,
                            time_remaining_white=locked.total_duration,
                            time_remaining_black=locked.total_duration,
                            tournament=locked,
                            round_number=round_idx,
                        )
                    rotation = [rotation[0]] + [rotation[-1]] + rotation[1:-1]

                locked.is_started = True
                locked.save()
                self.is_started = True
                return True

    def check_finished(self):
        if self.is_started and not self.is_finished:
            if self.games.exists() and not self.games.filter(is_finished=False).exists():
                self.is_finished = True
                self.save()
        return self.is_finished

    def get_rounds(self):
        rounds = {}
        for g in self.games.select_related("white_player", "black_player").order_by("round_number", "code"):
            rounds.setdefault(g.round_number, []).append(g)
        return sorted(rounds.items())

    def get_standings(self):
        players = list(self.players.order_by("username"))
        table = {}
        for p in players:
            table[p.id] = {
                "player": p,
                "points": 0.0,
                "played": 0,
                "wins": 0,
                "draws": 0,
                "losses": 0,
                "sb": 0.0,
            }
        finished = list(self.games.filter(is_finished=True).select_related("white_player", "black_player"))
        for g in finished:
            w = table.get(g.white_player_id)
            b = table.get(g.black_player_id)
            if w is None or b is None:
                continue
            w["played"] += 1
            b["played"] += 1
            if g.result == 0:
                w["points"] += 1.0
                w["wins"] += 1
                b["losses"] += 1
            elif g.result == 1:
                b["points"] += 1.0
                b["wins"] += 1
                w["losses"] += 1
            elif g.result == 2:
                w["points"] += 0.5
                b["points"] += 0.5
                w["draws"] += 1
                b["draws"] += 1
        # Sonneborn-Berger tiebreak
        for g in finished:
            w = table.get(g.white_player_id)
            b = table.get(g.black_player_id)
            if w is None or b is None:
                continue
            if g.result == 0:
                w["sb"] += b["points"]
            elif g.result == 1:
                b["sb"] += w["points"]
            elif g.result == 2:
                w["sb"] += b["points"] * 0.5
                b["sb"] += w["points"] * 0.5
        rows = list(table.values())
        rows.sort(key=lambda r: (-r["points"], -r["sb"], -r["wins"], r["player"].username))
        return rows
