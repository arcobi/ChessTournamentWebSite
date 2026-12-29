from django.db import models, transaction
from user.models import Player

import random
import threading
import uuid
import chess
from decimal import Decimal
from django.utils import timezone


TIME_CONTROLS = {
    "60:0": (60, 0, "1+0 (Bullet)"),
    "180:2": (180, 2, "3+2 (Blitz)"),
    "300:0": (300, 0, "5+0 (Blitz)"),
    "600:0": (600, 0, "10+0 (Rapid)"),
    "600:2": (600, 2, "10+2 (Rapid)"),
}

TIME_CONTROL_CHOICES = [(k, v[2]) for k, v in TIME_CONTROLS.items()]
RESULT_CODES = {"1-0": 0, "0-1": 1, "1/2-1/2": 2}
RESULT_LABELS = {0: "1 - 0", 1: "0 - 1", 2: "½ - ½", 3: "In corso"}

_locks_guard = threading.Lock()
_game_locks = {}


def _game_lock(pk):
    with _locks_guard:
        return _game_locks.setdefault(str(pk), threading.Lock())


def parse_time_control(key, default="600:2"):
    duration, increment, _ = TIME_CONTROLS.get(key, TIME_CONTROLS[default])
    return duration, increment


class Move(models.Model):

    text = models.CharField(max_length=8)
    index = models.IntegerField()
    duration = models.DecimalField(max_digits=7, decimal_places=2)
    color = models.IntegerField() #0 -> white, #1 -> black
    date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return "%s. %s" % (self.index, self.text)


class Game(models.Model):

    code = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    white_player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name="white")
    black_player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name="black")

    total_duration = models.IntegerField() #seconds
    increment = models.IntegerField() #seconds

    time_remaining_white = models.DecimalField(max_digits=7, decimal_places=2)
    time_remaining_black = models.DecimalField(max_digits=7, decimal_places=2)

    moves = models.ManyToManyField(Move, blank=True)

    is_white_moving = models.BooleanField(default=True)

    start = models.DateTimeField(blank=True, null=True)
    started = models.BooleanField(default=False)
    start_timer = models.IntegerField(default=0)
    is_finished = models.BooleanField(default=False)

    has_time = models.BooleanField(default=True)

    result = models.IntegerField(default=3) #0 -> white, #1 -> black, #2 -> drawn #3 -> not finished

    tournament = models.ForeignKey(
        'tournament.Tournament', null=True, blank=True, on_delete=models.SET_NULL, related_name="games"
    )
    round_number = models.IntegerField(default=0)
    draw_offer_by = models.ForeignKey(
        Player, null=True, blank=True, on_delete=models.SET_NULL, related_name="draw_offers"
    )

    def __str__(self):
        return "%s vs %s" % (self.white_player, self.black_player)

    @classmethod
    def create_match(cls, player, opponent, duration=600, increment=2):
        pair = [player, opponent]
        random.shuffle(pair)
        return cls.objects.create(
            white_player=pair[0],
            black_player=pair[1],
            total_duration=duration,
            increment=increment,
            time_remaining_white=duration,
            time_remaining_black=duration,
        )

    def get_game_object(self):
        board = chess.Board()
        for move in self.moves.order_by("index", "color"):
            board.push_san(move.text)
        return board

    def get_moves_san(self):
        return [move.text for move in self.moves.order_by("index", "color")]

    def _timeout_result(self, flagged_is_white, board=None):
        board = board or self.get_game_object()
        winner_color = chess.BLACK if flagged_is_white else chess.WHITE
        if board.has_insufficient_material(winner_color):
            return 2
        return 1 if flagged_is_white else 0

    def add_move(self, text, index, duration, color, board=None):
        if self.is_finished or (color == 0) != self.is_white_moving:
            return
        was_started = self.started
        move = Move.objects.create(text=text, index=index, duration=Decimal.from_float(float(duration)), color=color)
        self.moves.add(move)
        if self.moves.count() >= 2:
            self.started = True
        if self.has_time and was_started:
            field = "time_remaining_white" if color == 0 else "time_remaining_black"
            remaining = getattr(self, field) - Decimal.from_float(float(duration))
            if remaining <= 0:
                setattr(self, field, Decimal("0.00"))
                self.is_finished = True
                self.result = self._timeout_result(color == 0, board)
            else:
                setattr(self, field, remaining + Decimal(self.increment))
        self.is_white_moving = (color == 1)
        self.draw_offer_by = None
        self.save()
        if self.is_finished and self.tournament:
            self.tournament.check_finished()

    def get_last_move(self):
        return self.moves.order_by("index", "color").last()

    def get_live_times(self):
        time_white = float(self.time_remaining_white)
        time_black = float(self.time_remaining_black)
        if self.has_time and self.started and not self.is_finished:
            last_move = self.get_last_move()
            if last_move is not None:
                elapsed = max(0.0, (timezone.now() - last_move.date).total_seconds())
                if self.is_white_moving:
                    time_white = max(0.0, time_white - elapsed)
                else:
                    time_black = max(0.0, time_black - elapsed)
        return time_white, time_black

    def check_time(self):
        if self.is_finished or not self.has_time or not self.started:
            return False
        last_move = self.get_last_move()
        if last_move is None:
            return False
        field = "time_remaining_white" if self.is_white_moving else "time_remaining_black"
        elapsed = Decimal.from_float((timezone.now() - last_move.date).total_seconds())
        if elapsed >= getattr(self, field):
            setattr(self, field, Decimal("0.00"))
            self.finish(self._timeout_result(self.is_white_moving))
            return True
        return False

    def is_valid_move(self, move_count):
        return move_count == self.moves.count() + 1

    def finish(self, result):
        if self.is_finished:
            return
        self.result = result
        self.is_finished = True
        self.draw_offer_by = None
        self.save()
        if self.tournament:
            self.tournament.check_finished()

    def resign(self, player):
        if self.is_finished or self.check_time() or player not in (self.white_player, self.black_player):
            return False
        self.finish(1 if player == self.white_player else 0)
        return True

    def offer_or_accept_draw(self, player):
        if self.is_finished or self.check_time() or player not in (self.white_player, self.black_player):
            return False
        if self.draw_offer_by and self.draw_offer_by != player:
            self.finish(2)
            return True
        self.draw_offer_by = player
        self.save()
        return True

    @classmethod
    def play_move(cls, pk, player, raw_move, move_count):
        with _game_lock(pk):
            with transaction.atomic():
                game = cls.objects.select_for_update().select_related(
                    "white_player", "black_player", "draw_offer_by", "tournament"
                ).get(code=pk)
                if game.is_finished:
                    return game, False
                if game.check_time():
                    return game, True
                active = game.white_player if game.is_white_moving else game.black_player
                if player != active or not game.is_valid_move(move_count):
                    return game, False
                board = game.get_game_object()
                try:
                    move_obj = board.parse_san(raw_move)
                except ValueError:
                    return game, False
                if move_obj not in board.legal_moves:
                    return game, False
                canonical_san = board.san(move_obj)
                board.push(move_obj)
                color = 0 if game.is_white_moving else 1
                index = game.moves.count() // 2 + 1
                last_move = game.get_last_move() if game.started else None
                duration = max(0.0, (timezone.now() - last_move.date).total_seconds()) if last_move else 0.0
                game.add_move(canonical_san, index, duration, color, board=board)
                if not game.is_finished:
                    if board.is_game_over():
                        game.finish(RESULT_CODES[board.result()])
                    elif board.is_repetition(3) or board.is_fifty_moves():
                        game.finish(2)
                return game, True

    @classmethod
    def apply_action(cls, pk, player, header):
        with _game_lock(pk):
            with transaction.atomic():
                game = cls.objects.select_for_update().select_related(
                    "white_player", "black_player", "draw_offer_by", "tournament"
                ).get(code=pk)
                if game.check_time():
                    return game, True
                if header == "resign":
                    return game, game.resign(player)
                if header == "draw":
                    return game, game.offer_or_accept_draw(player)
                return game, False

    def get_opponent(self, player):
        return self.black_player if player == self.white_player else self.white_player

    def get_result_label(self):
        return RESULT_LABELS.get(self.result, "In corso")

    def get_time_control(self):
        return "%d+%d" % (self.total_duration // 60, self.increment)


class Analysis(models.Model):

    position = models.CharField(max_length=100, default=chess.STARTING_FEN)
    code = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    game = models.ForeignKey(Game, null=True, blank=True, on_delete=models.CASCADE)
