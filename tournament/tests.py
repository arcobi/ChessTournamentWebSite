from concurrent.futures import ThreadPoolExecutor

from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase

from user.models import Player
from .models import Tournament


class TournamentModelTests(TestCase):

    def _make_players(self, count, prefix="p"):
        return [
            Player.objects.create_user(username=f"{prefix}{i}", password="password123")
            for i in range(1, count + 1)
        ]

    def test_berger_pairings_color_balance_and_coverage(self):
        for n in range(2, 10):
            players = self._make_players(n, prefix=f"t{n}_p")
            tournament = Tournament.objects.create(
                name=f"Torneo {n}",
                creator=players[0],
                max_players=n,
                total_duration=300,
                increment=2,
            )
            for p in players:
                self.assertTrue(tournament.add_player(p))
            self.assertTrue(tournament.start_tournament())

            games = list(tournament.games.all())
            self.assertEqual(len(games), n * (n - 1) // 2)

            pairs = set()
            whites = {p.id: 0 for p in players}
            blacks = {p.id: 0 for p in players}
            rounds = {}
            for g in games:
                pair = tuple(sorted([g.white_player_id, g.black_player_id]))
                self.assertNotIn(pair, pairs)
                pairs.add(pair)
                whites[g.white_player_id] += 1
                blacks[g.black_player_id] += 1
                rounds.setdefault(g.round_number, set())
                self.assertNotIn(g.white_player_id, rounds[g.round_number])
                self.assertNotIn(g.black_player_id, rounds[g.round_number])
                rounds[g.round_number].add(g.white_player_id)
                rounds[g.round_number].add(g.black_player_id)

            for p in players:
                self.assertEqual(whites[p.id] + blacks[p.id], n - 1)
                self.assertLessEqual(abs(whites[p.id] - blacks[p.id]), 1)

    def test_join_leave_and_start_guards(self):
        p1, p2, p3 = self._make_players(3, prefix="guard_")
        tournament = Tournament.objects.create(
            name="Guardia",
            creator=p1,
            max_players=2,
        )
        self.assertTrue(tournament.add_player(p1))
        # Duplicate join fails
        self.assertFalse(tournament.add_player(p1))
        # Cannot start with only 1 player
        self.assertFalse(tournament.start_tournament())

        self.assertTrue(tournament.add_player(p2))
        # Capacity reached
        self.assertFalse(tournament.can_join(p3))
        self.assertFalse(tournament.add_player(p3))

        # Leave and rejoin before start
        self.assertTrue(tournament.remove_player(p2))
        self.assertTrue(tournament.add_player(p3))

        # Start succeeds once, then locks join/leave/start
        self.assertTrue(tournament.start_tournament())
        self.assertFalse(tournament.start_tournament())
        self.assertFalse(tournament.add_player(p2))
        self.assertFalse(tournament.remove_player(p3))

    def test_standings_sonneborn_berger_and_auto_finish(self):
        p1, p2, p3, p4 = self._make_players(4, prefix="sb_")
        tournament = Tournament.objects.create(name="Classifica", creator=p1, max_players=4)
        for p in (p1, p2, p3, p4):
            tournament.add_player(p)
        tournament.start_tournament()

        # Assign deterministic outcomes:
        # p1 beats p2, p3; loses to p4 -> 2.0 pts
        # p4 beats p1, p3; loses to p2 -> 2.0 pts
        # p2 beats p4; loses to p1; draws p3 -> 1.5 pts
        # p3 draws p2; loses to p1, p4 -> 0.5 pts
        # SB tiebreak:
        # p1 beat p2 (1.5) + p3 (0.5) => SB = 2.0
        # p4 beat p1 (2.0) + p3 (0.5) => SB = 2.5 -> p4 finishes 1st!
        winners = {
            frozenset([p1.id, p2.id]): p1.id,
            frozenset([p1.id, p3.id]): p1.id,
            frozenset([p1.id, p4.id]): p4.id,
            frozenset([p2.id, p4.id]): p2.id,
            frozenset([p3.id, p4.id]): p4.id,
            frozenset([p2.id, p3.id]): None,  # draw
        }
        games = list(tournament.games.all())
        for idx, g in enumerate(games):
            winner_id = winners[frozenset([g.white_player_id, g.black_player_id])]
            if winner_id is None:
                g.finish(2)
            elif winner_id == g.white_player_id:
                g.finish(0)
            else:
                g.finish(1)
            tournament.refresh_from_db()
            if idx < len(games) - 1:
                self.assertFalse(tournament.is_finished)

        self.assertTrue(tournament.is_finished)
        standings = tournament.get_standings()
        self.assertEqual([r["player"] for r in standings], [p4, p1, p2, p3])
        self.assertEqual(standings[0]["points"], 2.0)
        self.assertEqual(standings[0]["sb"], 2.5)
        self.assertEqual(standings[1]["points"], 2.0)
        self.assertEqual(standings[1]["sb"], 2.0)
        self.assertEqual(len(tournament.get_rounds()), 3)


class TournamentConcurrencyTests(TransactionTestCase):

    def test_concurrent_join_respects_max_players(self):
        creator = Player.objects.create_user(username="cj_0", password="password123")
        candidates = [
            Player.objects.create_user(username=f"cj_{i}", password="password123")
            for i in range(1, 6)
        ]
        tournament = Tournament.objects.create(name="Cap", creator=creator, max_players=3)
        tournament.add_player(creator)

        def joiner(player):
            close_old_connections()
            try:
                return tournament.add_player(player)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(joiner, candidates))

        self.assertEqual(sum(results), 2)
        self.assertEqual(tournament.players.count(), 3)

    def test_concurrent_start_creates_fixtures_once(self):
        players = [
            Player.objects.create_user(username=f"cs_{i}", password="password123")
            for i in range(1, 5)
        ]
        tournament = Tournament.objects.create(name="StartRace", creator=players[0], max_players=4)
        for p in players:
            tournament.add_player(p)

        def starter(_):
            close_old_connections()
            try:
                return tournament.start_tournament()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(starter, range(4)))

        self.assertEqual(sum(results), 1)
        self.assertEqual(tournament.games.count(), 6)


class TournamentViewTests(TestCase):

    def setUp(self):
        self.alice = Player.objects.create_user(username="tv_alice", password="password123")
        self.bob = Player.objects.create_user(username="tv_bob", password="password123")

    def test_tournament_lifecycle_views(self):
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get("/tornei/").status_code, 200)
        self.assertEqual(self.client.get("/tornei/crea/").status_code, 200)

        res = self.client.post("/tornei/crea/", {
            "name": "Coppa Primavera",
            "description": "Torneo lampo",
            "time_control": "180:2",
            "max_players": 4,
        })
        self.assertEqual(res.status_code, 302)
        tournament = Tournament.objects.get(name="Coppa Primavera")
        self.assertEqual(tournament.total_duration, 180)
        self.assertEqual(tournament.increment, 2)
        self.assertTrue(tournament.players.filter(id=self.alice.id).exists())

        # Bob joins, tries to start (not creator -> 404), leaves, rejoins
        self.client.force_login(self.bob)
        self.assertEqual(self.client.post(f"/tornei/{tournament.code}/iscriviti/").status_code, 302)
        self.assertEqual(tournament.players.count(), 2)
        self.assertEqual(self.client.post(f"/tornei/{tournament.code}/avvia/").status_code, 404)
        tournament.refresh_from_db()
        self.assertFalse(tournament.is_started)

        self.client.post(f"/tornei/{tournament.code}/abbandona/")
        self.assertEqual(tournament.players.count(), 1)
        self.client.post(f"/tornei/{tournament.code}/iscriviti/")
        self.assertEqual(tournament.players.count(), 2)

        # Creator starts tournament
        self.client.force_login(self.alice)
        self.client.post(f"/tornei/{tournament.code}/avvia/")
        tournament.refresh_from_db()
        self.assertTrue(tournament.is_started)
        self.assertEqual(tournament.games.count(), 1)

        detail = self.client.get(f"/tornei/{tournament.code}/")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Coppa Primavera")
        self.assertContains(detail, "Turno 1")
