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

_locks_guard = threading.Lock()
_game_locks = {}


def _game_lock(pk):
    key = str(pk)
    with _locks_guard:
        lock = _game_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _game_locks[key] = lock
        return lock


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
        if bool(random.getrandbits(1)):
            white_player, black_player = player, opponent
        else:
            white_player, black_player = opponent, player
        return cls.objects.create(
            white_player=white_player,
            black_player=black_player,
            total_duration=duration,
            increment=increment,
            time_remaining_white=duration,
            time_remaining_black=duration,
        )

    def get_game_object(self):
        moves = self.moves.order_by("index", "color")
        board = chess.Board()
        for move in moves:
            board.push_san(move.text)
        return board

    def get_moves_san(self):
        return [move.text for move in self.moves.order_by("index", "color")]

    def _timeout_result(self, flagged_is_white, board=None):
        if board is None:
            board = self.get_game_object()
        winner_chess_color = chess.BLACK if flagged_is_white else chess.WHITE
        if board.has_insufficient_material(winner_chess_color):
            return 2
        return 1 if flagged_is_white else 0

    def add_move(self, text, index, duration, color, board=None):
        if self.is_finished:
            return
        if (color == 0 and not self.is_white_moving) or (color == 1 and self.is_white_moving):
            return
        was_started = self.started
        move = Move.objects.create(text=text, index=index, duration=Decimal.from_float(float(duration)), color=color)
        self.moves.add(move)
        if self.moves.count() >= 2:
            self.started = True
        if color == 0:
            if self.has_time and was_started:
                self.time_remaining_white = self.time_remaining_white - Decimal.from_float(float(duration))
                if self.time_remaining_white <= 0:
                    self.time_remaining_white = Decimal("0.00")
                    self.is_finished = True
                    self.result = self._timeout_result(True, board)
                else:
                    self.time_remaining_white = self.time_remaining_white + Decimal(self.increment)
            self.is_white_moving = False
        elif color == 1:
            if self.has_time and was_started:
                self.time_remaining_black = self.time_remaining_black - Decimal.from_float(float(duration))
                if self.time_remaining_black <= 0:
                    self.time_remaining_black = Decimal("0.00")
                    self.is_finished = True
                    self.result = self._timeout_result(False, board)
                else:
                    self.time_remaining_black = self.time_remaining_black + Decimal(self.increment)
            self.is_white_moving = True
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
        if self.is_white_moving:
            time_remaining = self.time_remaining_white
        else:
            time_remaining = self.time_remaining_black
        elapsed = Decimal.from_float((timezone.now() - last_move.date).total_seconds())
        if elapsed >= time_remaining:
            if self.is_white_moving:
                self.time_remaining_white = Decimal("0.00")
            else:
                self.time_remaining_black = Decimal("0.00")
            self.result = self._timeout_result(self.is_white_moving)
            self.is_finished = True
            self.draw_offer_by = None
            self.save()
            if self.tournament:
                self.tournament.check_finished()
            return True
        return False

    def is_valid_move(self, move_count):
        if move_count != self.moves.count() + 1:
            return False
        return True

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
        self.check_time()
        if self.is_finished:
            return False
        if player == self.white_player:
            self.finish(1)
            return True
        elif player == self.black_player:
            self.finish(0)
            return True
        return False

    def offer_or_accept_draw(self, player):
        self.check_time()
        if self.is_finished:
            return False
        if player != self.white_player and player != self.black_player:
            return False
        if self.draw_offer_by is not None and self.draw_offer_by != player:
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
                if not game.is_valid_move(move_count):
                    return game, False
                if game.white_player == player:
                    color = 0
                elif game.black_player == player:
                    color = 1
                else:
                    return game, False
                if (color == 0 and not game.is_white_moving) or (color == 1 and game.is_white_moving):
                    return game, False
                board = game.get_game_object()
                try:
                    move_obj = board.parse_san(raw_move)
                except ValueError:
                    return game, False
                if not move_obj or move_obj not in board.legal_moves:
                    return game, False
                canonical_san = board.san(move_obj)
                board.push(move_obj)
                index = int(game.moves.count() / 2) + 1
                duration = 0.0
                if game.started:
                    last_move = game.get_last_move()
                    if last_move is not None:
                        duration = max(0.0, (timezone.now() - last_move.date).total_seconds())
                game.add_move(canonical_san, index, duration, color, board=board)
                if not game.is_finished:
                    if board.is_game_over():
                        result = board.result()
                        if result == "1-0":
                            game.finish(0)
                        elif result == "0-1":
                            game.finish(1)
                        elif result == "1/2-1/2":
                            game.finish(2)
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
                if header == "request-result":
                    changed = game.check_time()
                    return game, changed
                if header == "resign":
                    flagged = game.check_time()
                    if flagged:
                        return game, True
                    return game, game.resign(player)
                if header == "draw":
                    flagged = game.check_time()
                    if flagged:
                        return game, True
                    return game, game.offer_or_accept_draw(player)
                return game, False

    def get_opponent(self, player):
        if player == self.white_player:
            return self.black_player
        return self.white_player

    def get_result_label(self):
        if self.result == 0:
            return "1 - 0"
        if self.result == 1:
            return "0 - 1"
        if self.result == 2:
            return "½ - ½"
        return "In corso"

    def get_time_control(self):
        return "%d+%d" % (int(self.total_duration / 60), self.increment)


class Analysis(models.Model):

    position = models.CharField(max_length=100, default=chess.STARTING_FEN)
    code = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    game = models.ForeignKey(Game, null=True, blank=True, on_delete=models.CASCADE)
