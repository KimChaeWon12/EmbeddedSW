import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from game import Customer, Game, Mold, render, score_database


class GameTests(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        self.game.press("A", 0)

    def test_independent_molds_and_first_sale(self):
        g = self.game
        for key, now in [
            ("A", 1), ("A", 2), ("right", 3), ("A", 3),
            ("right", 3.5), ("A", 4), ("left", 4.5), ("A", 4.99),
        ]:
            g.press(key, now)
        self.assertEqual(g.molds[0].side, "front")
        g.press("A", 5)
        self.assertEqual(g.molds[1].doneness(5), "raw")
        self.assertEqual(g.molds[1].flavor, 1)
        g.press("B", 8)
        self.assertEqual((g.sold, g.score), (1, 2))
        self.assertIn("+2", g.notices[0][0])
        g.tick(8)
        g.tick(12.99)
        self.assertEqual(len(g.customers), 1)
        for now in [13, 18, 23]:
            g.tick(now)
        self.assertEqual(len(g.customers), 3)

    def test_fifo_and_discard(self):
        g = self.game
        g.first = False
        g.next_arrival = 30
        older = Customer(5, [1, 1], 2)
        younger = Customer(7, [1, 0], 0)
        g.customers = [older, younger]
        for age in [2.999, 5]:
            g.molds[0] = Mold("back", 1, 12-age)
            g.press("B", 12)
            self.assertEqual(older.remaining, [1, 1])
            self.assertEqual(g.molds[0].side, "empty")
        for flavor in [0, 1, 1]:
            g.molds[0] = Mold("back", flavor, 10)
            g.press("B", 13)
        self.assertEqual(younger.remaining, [1, 0])
        self.assertEqual((g.sold, g.lost), (1, 0))

    def test_display_stock_serves_future_orders(self):
        g = self.game
        for flavor in (1, 1, 1, 0):
            g.molds[0] = Mold("back", flavor, 1)
            g.press("B", 4)
        self.assertEqual((g.stock, g.sold), ([0, 3], 1))
        with patch("game.random.randint", side_effect=[2, 0, 3, 1]):
            g.tick(5)
            self.assertEqual((g.stock, g.sold, g.customers), ([0, 1], 2, []))
            g.tick(10)
        self.assertEqual(g.stock, [0, 0])
        self.assertEqual(g.customers[0].remaining, [1, 1])
        self.assertEqual(g.score, 4)

    def test_deadlines_and_restart(self):
        g = self.game
        g.tick(24.999)
        self.assertEqual(len(g.customers), 1)
        g.molds[0] = Mold("back", 0, 22)
        # The new arrival orders custard, so the expired red-bean order has no recipient.
        with patch("game.random.randint", side_effect=[1, 0]):
            g.press("B", 25)
        self.assertEqual((g.sold, g.lost), (0, 1))
        self.assertEqual(g.stock, [1, 0])
        g.customers = [Customer(35, [1, 0], 0)]
        g.molds[0] = Mold("back", 0, 57)
        g.press("B", 60)
        self.assertEqual((g.screen, g.score), ("result", -1))
        self.assertEqual(render(g, 60).size, (240, 240))
        g.press("A", 61)
        self.assertEqual((g.sold, g.lost, g.opened), (0, 0, 61))
        self.assertEqual(g.customers, [Customer(61, [1, 0], 0)])
        self.assertEqual(g.stock, [0, 0])
        self.assertEqual(g.molds, [Mold(), Mold(), Mold()])

    def test_confirm_closes_round_once_without_penalty(self):
        db = score_database(":memory:")
        self.addCleanup(db.close)
        game = Game(database=db)
        game.press("A", 0)
        game.molds[0] = Mold("back", 0, 2)
        game.press("B", 5)
        game.tick(6)
        self.assertTrue(game.customers)
        game.press("center", 7)
        game.press("center", 8)
        game.tick(60)
        self.assertEqual(game.screen, "paused")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM scores").fetchone(), (0,))
        game.press("A", 60)
        self.assertEqual((game.screen, game.score, game.lost), ("result", 2, 0))
        self.assertEqual(db.execute("SELECT score, sold FROM scores").fetchall(), [(2, 1)])
        game.press("A", 61)
        self.assertEqual((game.screen, game.score), ("playing", 0))

    def test_cancel_resumes_all_timers(self):
        g = self.game
        g.press("A", 2)
        g.press("A", 3)
        g.press("center", 5)
        g.press("A", 5)
        g.tick(85)
        self.assertEqual(g.screen, "paused")
        g.press("B", 85)
        g.press("A", 86)
        self.assertEqual(g.molds[0].side, "back")
        g.press("center", 87)
        g.press("B", 97)
        g.tick(114.99)
        self.assertEqual(g.lost, 0)
        g.tick(115)
        self.assertEqual(g.lost, 1)
        g.tick(149.99)
        self.assertEqual(g.screen, "playing")
        g.tick(150)
        self.assertEqual(g.screen, "result")

    def test_scores_persist_and_page_after_restart(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scores.sqlite3"
            db = score_database(path)
            self.addCleanup(db.close)
            game = Game(database=db)
            for sold in range(4):
                game.press("A", 0)
                game.sold = sold
                game.tick(60)
                game.tick(61)
            db.close()
            db = score_database(path)
            self.addCleanup(db.close)
            reopened = Game(database=db)
            reopened.press("B", 0)
            self.assertEqual([(s, n) for _, s, n in reopened.records],
                             [(5, 3), (3, 2), (1, 1), (-1, 0)])
            reopened.press("right", 0)
            self.assertEqual(reopened.record_page, 1)
            self.assertEqual(render(reopened, 0).size, (240, 240))
            reopened.press("B", 0)
            self.assertEqual(reopened.screen, "title")

    def test_order_size_depends_on_arrival_time(self):
        for now, maximum in [(29.999, 3), (30, 5)]:
            with self.subTest(now=now):
                g = Game()
                g.start(0)
                with patch("game.random.randint", side_effect=[maximum, 0]) as rng:
                    g.tick(now)
                self.assertEqual(rng.call_args_list[0].args, (1, maximum))
                self.assertEqual(g.customers[0].remaining, [0, maximum])


if __name__ == "__main__":
    unittest.main()
