import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

import chess
from channels.testing import WebsocketCommunicator
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from chess_tournaments.asgi import application
from user.models import Player
from .models import Game, Move, parse_time_control


class GameModelTests(TestCase):

    def setUp(self):
        self.white = Player.objects.create_user(username="alice", password="password123")
        self.black = Player.objects.create_user(username="bob", password="password123")

    def _new_game(self, duration=300, increment=2):
        return Game.objects.create(
            white_player=self.white,
            black_player=self.black,
            total_duration=duration,
            increment=increment,
            time_remaining_white=duration,
            time_remaining_black=duration,
        )

    def test_create_match_and_time_controls(self):
        self.assertEqual(parse_time_control("180:2"), (180, 2))
        self.assertEqual(parse_time_control("unknown"), (600, 2))
        game = Game.create_match(self.white, self.black, duration=180, increment=2)
        self.assertEqual({game.white_player, game.black_player}, {self.white, self.black})
        self.assertEqual(game.get_time_control(), "3+2")
        self.assertEqual(game.get_result_label(), "In corso")

    def test_play_move_validates_turn_legality_and_canonical_san(self):
        game = self._new_game()

        # Wrong player's turn
        _, changed = Game.play_move(game.code, self.black, "e5", 1)
        self.assertFalse(changed)

        # Illegal null move "--" accepted by python-chess parse_san must be rejected
        _, changed = Game.play_move(game.code, self.white, "--", 1)
        self.assertFalse(changed)

        # Illegal chess move
        _, changed = Game.play_move(game.code, self.white, "Ke2", 1)
        self.assertFalse(changed)

        # Coordinate notation is normalized to canonical SAN for chess.js compatibility
        game, changed = Game.play_move(game.code, self.white, "e2e4", 1)
        self.assertTrue(changed)
        self.assertEqual(game.get_moves_san(), ["e4"])
        self.assertFalse(game.is_white_moving)

        # Duplicate / stale move_count rejected
        _, changed = Game.play_move(game.code, self.black, "e5", 1)
        self.assertFalse(changed)

        game, changed = Game.play_move(game.code, self.black, "e5", 2)
        self.assertTrue(changed)
        self.assertTrue(game.started)
        self.assertTrue(game.is_white_moving)

    def test_checkmate_finishes_game(self):
        game = self._new_game()
        moves = [
            (self.white, "f3", 1),
            (self.black, "e5", 2),
            (self.white, "g4", 3),
            (self.black, "Qh4#", 4),
        ]
        for player, san, count in moves:
            game, changed = Game.play_move(game.code, player, san, count)
            self.assertTrue(changed)
        self.assertTrue(game.is_finished)
        self.assertEqual(game.result, 1)
        self.assertEqual(game.get_result_label(), "0 - 1")

    def test_threefold_repetition_auto_draws(self):
        game = self._new_game()
        seq = ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1", "Ng8"]
        for idx, san in enumerate(seq, start=1):
            player = self.white if idx % 2 == 1 else self.black
            game, changed = Game.play_move(game.code, player, san, idx)
            self.assertTrue(changed)
        self.assertTrue(game.is_finished)
        self.assertEqual(game.result, 2)
        self.assertEqual(game.get_result_label(), "½ - ½")

    def test_fifty_move_rule_auto_draws(self):
        game = self._new_game()
        # Open files for a-rooks so they can execute 100 reversible half-moves without 3-fold repetition
        opening = ["a4", "a5", "Ra3", "Ra6"]
        ply = 0
        for san in opening:
            ply += 1
            player = self.white if ply % 2 == 1 else self.black
            game, changed = Game.play_move(game.code, player, san, ply)
            self.assertTrue(changed)

        # Coprime 7-cycle and 8-cycle of distinct rook squares: lcm = 56 full moves (112 plies) > 100
        w_cycle = ["Rb3", "Rc3", "Rd3", "Re3", "Rf3", "Rg3", "Ra3"]
        b_cycle = ["Rb6", "Rc6", "Rd6", "Re6", "Rf6", "Rg6", "Rh6", "Ra6"]
        step = 0
        while not game.is_finished and step < 60:
            w_san = w_cycle[step % len(w_cycle)]
            ply += 1
            game, changed = Game.play_move(game.code, self.white, w_san, ply)
            self.assertTrue(changed)
            if game.is_finished:
                break
            b_san = b_cycle[step % len(b_cycle)]
            ply += 1
            game, changed = Game.play_move(game.code, self.black, b_san, ply)
            self.assertTrue(changed)
            step += 1

        self.assertTrue(game.is_finished)
        self.assertEqual(game.result, 2)
        # 2 opening pawn moves + 100 reversible rook half-moves = 102 plies
        self.assertEqual(game.moves.count(), 102)
        board = game.get_game_object()
        self.assertTrue(board.is_fifty_moves())
        self.assertFalse(board.is_repetition(3))

    def test_clock_deduction_increment_and_timeout_win(self):
        game = self._new_game(duration=60, increment=5)
        game, _ = Game.play_move(game.code, self.white, "e4", 1)
        game, _ = Game.play_move(game.code, self.black, "e5", 2)
        self.assertTrue(game.started)

        # Simulate 10 seconds elapsed before white plays move 3
        last_move = game.get_last_move()
        Move.objects.filter(pk=last_move.pk).update(date=timezone.now() - timedelta(seconds=10))
        game, changed = Game.play_move(game.code, self.white, "Nf3", 3)
        self.assertTrue(changed)
        # 60 - 10 + 5 = ~55 seconds remaining
        self.assertLess(float(game.time_remaining_white), 56.0)
        self.assertGreater(float(game.time_remaining_white), 53.0)

        # Simulate black flagging
        last_move = game.get_last_move()
        Move.objects.filter(pk=last_move.pk).update(date=timezone.now() - timedelta(seconds=120))
        game, changed = Game.apply_action(game.code, self.white, "request-result")
        self.assertTrue(changed)
        self.assertTrue(game.is_finished)
        self.assertEqual(game.result, 0)
        self.assertEqual(game.time_remaining_black, Decimal("0.00"))

    def test_timeout_insufficient_material_draws(self):
        game = self._new_game(duration=60, increment=0)
        # White has bare king; Black has king + pawn. If Black flags, result must be draw (2).
        board_bare_white = chess.Board("8/8/8/8/8/4k3/4p3/4K3 b - - 0 1")
        self.assertEqual(game._timeout_result(flagged_is_white=False, board=board_bare_white), 2)
        # If White flags against Black's pawn, Black has mating material -> Black wins (1).
        self.assertEqual(game._timeout_result(flagged_is_white=True, board=board_bare_white), 1)

    def test_expired_player_cannot_accept_draw_or_resign(self):
        game = self._new_game(duration=30, increment=0)
        game, _ = Game.play_move(game.code, self.white, "e4", 1)
        game, _ = Game.play_move(game.code, self.black, "e5", 2)

        # White offers draw on White's turn, then Black's turn starts after White moves?
        # Even simpler: White offers draw, then White's clock expires before Black accepts!
        game, changed = Game.apply_action(game.code, self.white, "draw")
        self.assertTrue(changed)
        self.assertEqual(game.draw_offer_by, self.white)

        # White's clock runs out
        last_move = game.get_last_move()
        Move.objects.filter(pk=last_move.pk).update(date=timezone.now() - timedelta(seconds=60))

        # Black attempts to accept draw after White already flagged -> must award Black timeout win (1), not draw (2)
        game, changed = Game.apply_action(game.code, self.black, "draw")
        self.assertTrue(changed)
        self.assertTrue(game.is_finished)
        self.assertEqual(game.result, 1)

        # Same check for expired player trying to accept draw when Black expired
        game2 = self._new_game(duration=30, increment=0)
        game2, _ = Game.play_move(game2.code, self.white, "e4", 1)
        game2, _ = Game.play_move(game2.code, self.black, "e5", 2)
        game2, _ = Game.play_move(game2.code, self.white, "Nf3", 3)
        game2, _ = Game.apply_action(game2.code, self.white, "draw")
        last_move = game2.get_last_move()
        Move.objects.filter(pk=last_move.pk).update(date=timezone.now() - timedelta(seconds=60))
        game2, changed = Game.apply_action(game2.code, self.black, "draw")
        self.assertTrue(changed)
        self.assertTrue(game2.is_finished)
        self.assertEqual(game2.result, 0)

    def test_resign_and_draw_offer_flow(self):
        game = self._new_game()
        game, changed = Game.apply_action(game.code, self.white, "draw")
        self.assertTrue(changed)
        self.assertEqual(game.draw_offer_by, self.white)

        # Making a move clears any pending draw offer
        game, _ = Game.play_move(game.code, self.white, "e4", 1)
        self.assertIsNone(game.draw_offer_by)

        # Re-offer and accept
        game, _ = Game.apply_action(game.code, self.white, "draw")
        game, changed = Game.apply_action(game.code, self.black, "draw")
        self.assertTrue(changed)
        self.assertTrue(game.is_finished)
        self.assertEqual(game.result, 2)

        # Resign
        game2 = self._new_game()
        game2, changed = Game.apply_action(game2.code, self.white, "resign")
        self.assertTrue(changed)
        self.assertTrue(game2.is_finished)
        self.assertEqual(game2.result, 1)


class GameConcurrencyTests(TransactionTestCase):

    def test_concurrent_play_move_serializes_cleanly(self):
        white = Player.objects.create_user(username="c_white", password="password123")
        black = Player.objects.create_user(username="c_black", password="password123")
        game = Game.objects.create(
            white_player=white,
            black_player=black,
            total_duration=300,
            increment=0,
            time_remaining_white=300,
            time_remaining_black=300,
        )

        def worker(san):
            close_old_connections()
            try:
                _, ok = Game.play_move(game.code, white, san, 1)
                return ok
            finally:
                close_old_connections()

        candidates = ["e4", "d4", "c4", "Nf3"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(worker, candidates))

        self.assertEqual(sum(results), 1)
        game.refresh_from_db()
        self.assertEqual(game.moves.count(), 1)
        # Replaying board must succeed with zero IllegalMoveError
        board = game.get_game_object()
        self.assertEqual(board.ply(), 1)


class GameHttpViewTests(TestCase):

    def setUp(self):
        self.alice = Player.objects.create_user(username="alice", password="password123")
        self.bob = Player.objects.create_user(username="bob", password="password123")

    def test_login_required_middleware(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/accounts/login/", res["Location"])
        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        self.assertEqual(self.client.get("/accounts/register").status_code, 200)

    def test_logout_and_challenge_require_post(self):
        self.client.force_login(self.alice)

        # GET must not mutate state
        self.assertEqual(self.client.get("/accounts/logout").status_code, 405)
        self.assertEqual(self.client.get("/sfida/").status_code, 405)
        self.assertEqual(self.client.get(f"/sfida/{self.bob.pk}").status_code, 405)
        self.assertEqual(Game.objects.count(), 0)

        # POST /sfida/ creates a game and redirects
        res = self.client.post("/sfida/", {"opponent": self.bob.pk, "time_control": "180:2"})
        self.assertEqual(res.status_code, 302)
        self.assertEqual(Game.objects.count(), 1)
        game = Game.objects.first()
        self.assertEqual(game.total_duration, 180)
        self.assertEqual(game.increment, 2)
        self.assertEqual(res["Location"], f"/gioco/{game.code}")

        # Self-challenge is rejected via queryset exclusion
        res_self = self.client.post(f"/sfida/{self.alice.pk}")
        self.assertEqual(res_self.status_code, 404)
        self.assertEqual(Game.objects.count(), 1)

        # POST /accounts/logout logs out
        res_out = self.client.post("/accounts/logout")
        self.assertEqual(res_out.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_home_game_profile_and_analysis_views(self):
        self.client.force_login(self.alice)
        game = Game.objects.create(
            white_player=self.alice,
            black_player=self.bob,
            total_duration=300,
            increment=2,
            time_remaining_white=300,
            time_remaining_black=300,
        )
        Game.play_move(game.code, self.alice, "e4", 1)

        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get(f"/gioco/{game.code}").status_code, 200)
        self.assertEqual(self.client.get("/profilo").status_code, 200)
        self.assertEqual(self.client.get(f"/profilo/{self.bob.pk}").status_code, 200)
        self.assertEqual(self.client.get("/analisi/").status_code, 200)
        res_analysis = self.client.get(f"/analisi/{game.code}")
        self.assertEqual(res_analysis.status_code, 200)
        self.assertContains(res_analysis, '"e4"')


class GameWebSocketTests(TransactionTestCase):

    def setUp(self):
        self.white = Player.objects.create_user(username="ws_white", password="password123")
        self.black = Player.objects.create_user(username="ws_black", password="password123")
        self.game = Game.objects.create(
            white_player=self.white,
            black_player=self.black,
            total_duration=300,
            increment=2,
            time_remaining_white=300,
            time_remaining_black=300,
        )

    def _ws_headers(self, user=None):
        headers = [(b"host", b"localhost"), (b"origin", b"http://localhost")]
        if user is not None:
            client = Client()
            client.force_login(user)
            session_id = client.cookies["sessionid"].value
            headers.append((b"cookie", f"sessionid={session_id}".encode()))
        return headers

    def test_anonymous_and_unknown_game_websocket_rejected(self):
        anon_headers = self._ws_headers(None)
        white_headers = self._ws_headers(self.white)

        async def run():
            anon = WebsocketCommunicator(
                application, f"/gioco/{self.game.code}", headers=anon_headers
            )
            connected, code = await anon.connect()
            self.assertFalse(connected)
            self.assertEqual(code, 4401)

            # Unauthenticated request to any path is rejected before URLRouter / GameConsumer
            anon_missing = WebsocketCommunicator(
                application, "/nonexistent/", headers=anon_headers
            )
            connected, code = await anon_missing.connect()
            self.assertFalse(connected)
            self.assertEqual(code, 4401)

            missing = WebsocketCommunicator(
                application,
                "/gioco/00000000-0000-0000-0000-000000000000",
                headers=white_headers,
            )
            connected, code = await missing.connect()
            self.assertFalse(connected)
            self.assertEqual(code, 4404)

        asyncio.run(run())

    def test_two_player_fools_mate_over_websocket(self):
        w_headers = self._ws_headers(self.white)
        b_headers = self._ws_headers(self.black)

        async def run():
            c_white = WebsocketCommunicator(application, f"/gioco/{self.game.code}", headers=w_headers)
            c_black = WebsocketCommunicator(application, f"/gioco/{self.game.code}", headers=b_headers)
            ok_w, _ = await c_white.connect()
            ok_b, _ = await c_black.connect()
            self.assertTrue(ok_w)
            self.assertTrue(ok_b)

            init_w = await c_white.receive_json_from()
            init_b = await c_black.receive_json_from()
            self.assertTrue(init_w["initial"])
            self.assertTrue(init_b["initial"])
            self.assertEqual(init_w["white"], "ws_white")
            self.assertEqual(init_w["black"], "ws_black")

            sequence = [
                (c_white, "f3", 1),
                (c_black, "e5", 2),
                (c_white, "g4", 3),
                (c_black, "Qh4#", 4),
            ]
            last_msg = None
            for comm, san, count in sequence:
                await comm.send_json_to({"last_move": san, "move_count": count})
                msg_w = await c_white.receive_json_from()
                msg_b = await c_black.receive_json_from()
                self.assertEqual(msg_w["moves"], msg_b["moves"])
                last_msg = msg_w

            self.assertEqual(last_msg["moves"], ["f3", "e5", "g4", "Qh4#"])
            self.assertEqual(last_msg["result"], 1)

            await c_white.disconnect()
            await c_black.disconnect()

        asyncio.run(run())
        self.game.refresh_from_db()
        self.assertTrue(self.game.is_finished)
        self.assertEqual(self.game.result, 1)

    def test_websocket_draw_resign_and_no_stale_profile_overwrite(self):
        w_headers = self._ws_headers(self.white)
        b_headers = self._ws_headers(self.black)

        async def run_draw():
            c_white = WebsocketCommunicator(application, f"/gioco/{self.game.code}", headers=w_headers)
            c_black = WebsocketCommunicator(application, f"/gioco/{self.game.code}", headers=b_headers)
            await c_white.connect()
            await c_black.connect()
            await c_white.receive_json_from()
            await c_black.receive_json_from()

            # Simulate concurrent profile update while white is connected
            await asyncio.to_thread(
                lambda: Player.objects.filter(pk=self.white.pk).update(first_name="Aggiornato")
            )

            await c_white.send_json_to({"header-content": "draw"})
            msg_w = await c_white.receive_json_from()
            await c_black.receive_json_from()
            self.assertEqual(msg_w["draw_offer_by"], "ws_white")
            self.assertEqual(msg_w["result"], 3)

            await c_black.send_json_to({"header-content": "draw"})
            msg_w = await c_white.receive_json_from()
            msg_b = await c_black.receive_json_from()
            self.assertEqual(msg_w["result"], 2)
            self.assertEqual(msg_b["result"], 2)

            await c_white.disconnect()
            await c_black.disconnect()

        asyncio.run(run_draw())
        self.white.refresh_from_db()
        self.assertFalse(self.white.online)
        self.assertEqual(self.white.first_name, "Aggiornato")
