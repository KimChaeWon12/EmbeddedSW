import unittest
from contextlib import ExitStack
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from game import PINS, handle_presses, listen_for_buttons
from game_state import Customer, Game, Mold, score_database
from game_view import ready_pastry_glow, render


class GameTests(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        with patch("game_state.random.randrange", return_value=0):
            self.game.press("A", 0)

    def test_independent_molds_and_first_sale(self):
        g = self.game
        for key, now in [
            ("A", 1), ("A", 2), ("right", 3), ("A", 3),
            ("right", 3.5), ("A", 4), ("left", 4.5),
        ]:
            g.press(key, now)
        self.assertEqual(g.molds[0].side, "front")
        g.press("A", 5)
        self.assertEqual(g.molds[1].doneness(5), "raw")
        self.assertEqual(g.molds[1].flavor, 1)
        g.press("B", 8)
        self.assertEqual((g.sold, g.revenue), (1, 1000))
        g.tick(8)
        g.tick(9.99)
        self.assertEqual(len(g.customers), 2)
        for now in [13, 18, 23]:
            g.tick(now)
        self.assertEqual(len(g.customers), 3)

    def test_kimchi_selection_and_mixed_order(self):
        g = self.game
        g.next_arrival = 7
        g.press("A", 0)
        g.press("left", 0)
        self.assertEqual(g.molds[0].flavor, 2)
        g.press("A", 0)
        g.press("A", 3)
        g.press("B", 6)
        self.assertEqual(g.stock, [0, 0, 1])
        g.depart(g.customers[0], 7, True)
        with patch("game_state.random.randint", return_value=3), \
                patch("game_state.random.randrange", side_effect=[0, 1, 2]):
            g.tick(7)
        customer, = g.customers
        self.assertEqual(customer.remaining, [1, 1, 1])
        self.assertEqual(render(g, 7).size, (240, 240))
        g.tick(8)
        self.assertEqual(customer.remaining, [1, 1, 0])
        self.assertEqual(g.stock, [0, 0, 0])

    def test_early_flip_discards_only_selected_pastry(self):
        g = self.game
        g.press("A", 0)
        g.press("A", 0)
        g.press("right", 0)
        g.press("A", 0)
        g.press("A", 1)
        g.press("A", 3.999)
        self.assertEqual(g.molds[1], Mold())
        self.assertEqual(g.molds[0].side, "front")
        self.assertEqual((g.revenue, g.stock, g.customers[0].remaining), (0, [0, 0, 0], [1, 0, 0]))
        g.press("A", 4)
        self.assertEqual(g.molds[1].side, "choose")

    def test_customer_moods_and_departure(self):
        g = self.game
        c, = g.customers
        self.assertEqual([c.mood(t) for t in (0, 9.99, 10, 19.99, 20, 24.99)],
                         ["기본", "기본", "떨떠름", "떨떠름", "슬픈", "슬픈"])
        g.tick(24.99)
        self.assertIn(c, g.customers)
        g.tick(25)
        self.assertEqual(g.departures[0].until, 26.5)
        self.assertEqual((g.departures[0].kind, g.departures[0].mood), (c.kind, "화난"))
        new, = g.customers
        self.assertNotEqual(new.kind, c.kind)
        g.depart(new, 31, True)
        self.assertEqual(g.departures[new.slot].until, 32)
        self.assertEqual((g.departures[new.slot].kind, g.departures[new.slot].mood),
                         (new.kind, "기쁜"))

    def test_random_customers_are_unique_per_set_and_on_screen(self):
        g = self.game
        current, = g.customers
        kinds = [current.kind]
        for i in range(1, 21):
            now = i * 3
            g.depart(current, now, True)
            g._admit_customer(now, 75)
            current, = g.customers
            kinds.append(current.kind)
            self.assertNotIn(current.kind, [d.kind for d in g.departures.values() if now < d.until])
        for start in (0, 10):
            self.assertEqual(set(kinds[start:start+10]), set(range(10)))

    def test_partial_order_happiness_refreshes_on_each_delivery(self):
        g = self.game
        customer = Customer(0, [3, 1, 0], 0, shelf_service_at=20)
        g.customers = [customer]
        g.stock = [1, 0, 0]
        g.tick(20)
        self.assertEqual(customer.mood(20), "기쁜")
        g.molds[0] = Mold("back", 0, 17)
        g.press("B", 20.25)
        self.assertEqual(customer.remaining, [1, 1, 0])
        self.assertEqual(customer.mood(20.74), "기쁜")
        self.assertEqual(customer.mood(20.75), "슬픈")

    def test_delayed_tick_preserves_sale_and_expiration_order(self):
        for times in ((24.5, 25), (25,)):
            with self.subTest(times=times):
                game = Game(screen="playing", next_arrival=30, combo=2, stock=[0, 1, 0])
                game.customers = [
                    Customer(0, [1, 0, 0], 0),
                    Customer(23.5, [0, 1, 0], 1, shelf_service_at=24.5),
                ]
                for now in times:
                    game.tick(now)
                self.assertEqual((game.revenue, game.fever_until, game.lost), (1000, 39.5, 1))

    def test_combo_and_fever(self):
        g = self.game
        def order(now, sold=True):
            customer = Customer(now, [1, 0, 0], 1)
            g.customers.append(customer)
            if sold:
                g.deliver(customer, 0, 1, now)
            else:
                g.depart(customer, now, False)

        order(1)
        order(2, False)
        self.assertEqual(g.combo, 0)
        for t in (3, 4, 5):
            order(t)
        self.assertEqual((g.revenue, g.combo, g.fever_until), (4000, 0, 20))
        order(6, False)
        g.press("center", 7)
        g.press("B", 27)
        g.customers = [Customer(3, [1, 0, 0], 0)]
        g.molds[0] = Mold("back", 0, 13)
        g.press("B", 36)
        self.assertEqual((g.revenue, g.combo, g.fever_until), (5500, 0, 20))
        order(19.99)
        self.assertEqual((g.revenue, g.combo), (7000, 0))
        order(20)
        self.assertEqual((g.revenue, g.combo), (8000, 1))
        g.start(40)
        self.assertEqual((g.combo, g.fever_until, g.revenue), (0, 0, 0))

    def test_fever_threshold_is_fixed_when_each_side_starts(self):
        g = self.game
        g.press("A", 0)
        g.press("A", 0)
        g.fever_until = 4
        self.assertEqual(g.molds[0].doneness(2.5), "raw")
        g.press("A", 3)
        self.assertEqual(g.molds[0].doneness(5.49), "raw")
        self.assertEqual(g.molds[0].doneness(5.5), "golden")
        self.assertEqual(g.molds[0].doneness(8), "burnt")
        g.press("B", 5.5)
        self.assertEqual(g.revenue, 1000)

    def test_stock_limit_and_sale_at_closing(self):
        g = self.game
        g.next_arrival = 74.5
        for _ in range(4):
            g.molds[0] = Mold("back", 2, 0)
            g.press("B", 3)
        self.assertEqual((g.stock, g.revenue), ([0, 0, 3], 0))
        g.customers.clear()
        with patch("game_state.random.randint", return_value=2), patch("game_state.random.randrange", return_value=2):
            g.tick(74.5)
        self.assertEqual(g.customers[0].shelf_service_at, 75)
        g.tick(75)
        self.assertEqual((g.screen, g.stock[2], g.revenue), ("result", 1, 2000))

    def test_arrival_after_full_board(self):
        g = self.game
        for now in (3, 6, 9):
            g.tick(now)
        self.assertEqual([c.arrived for c in g.customers], [0, 3, 6])
        g.tick(25)
        self.assertEqual(len(g.customers), 2)
        g.tick(26.49)
        self.assertEqual(len(g.customers), 2)
        g.tick(26.5)
        self.assertEqual((g.customers[-1].arrived, g.next_arrival), (26.5, 29.5))

    def test_fifo_and_discard(self):
        g = self.game
        g.next_arrival = 30
        older = Customer(5, [1, 1, 0], 2)
        younger = Customer(7, [1, 0, 0], 0)
        g.customers = [older, younger]
        for age in [2.999, 6]:
            g.molds[0] = Mold("back", 1, 12-age)
            g.press("B", 12)
            self.assertEqual(older.remaining, [1, 1, 0])
            self.assertEqual(g.molds[0].side, "empty")
        for flavor in [0, 1, 1]:
            g.molds[0] = Mold("back", flavor, 10)
            g.press("B", 13)
        self.assertEqual(younger.remaining, [1, 0, 0])
        self.assertEqual((g.sold, g.lost), (1, 0))

    def test_discard_returns_to_board_without_message(self):
        g = self.game
        before = render(g, 2)
        g.press("A", 1)
        g.press("A", 1)
        g.press("B", 2)
        self.assertEqual(render(g, 2).tobytes(), before.tobytes())

    def test_pastry_browns_gradually_and_keeps_its_color_when_turn_starts(self):
        g = self.game
        g.press("A", 0)
        g.press("A", 0)
        def pastry(now):
            return render(g, now).crop((33, 167, 44, 178)).tobytes()

        for boundary in (3, 4, 6):
            before, after = pastry(boundary - 0.01), pastry(boundary)
            self.assertLessEqual(max(abs(a-b) for a, b in zip(before, after)), 2)
        self.assertNotEqual(pastry(1), pastry(2))
        self.assertEqual(pastry(3), pastry(4))
        self.assertNotEqual(pastry(4), pastry(4.5))
        front = pastry(4.5)
        g.press("A", 4.5)
        self.assertEqual(pastry(4.5), front)
        self.assertNotEqual(pastry(5.5), pastry(6.5))
        self.assertEqual(pastry(7.5), pastry(8.5))
        self.assertNotEqual(pastry(8.5), pastry(9))

    def test_pastry_outline_matches_action_window_on_each_face(self):
        g = self.game
        g.press("A", 0)
        g.press("A", 0)
        for start in (0, 4):
            if start:
                g.press("A", start)
            for elapsed in (2.99, 3, 4, 5, 5.99, 6):
                with patch("game_view.ready_pastry_glow", wraps=ready_pastry_glow) as glow:
                    render(g, start + elapsed)
                self.assertEqual(glow.called, 3 <= elapsed < 6)

    def test_bake_windows_and_indicators_for_every_filling(self):
        for flavor in range(3):
            for ready in (2.5, 3):
                with self.subTest(flavor=flavor, ready=ready):
                    g = Game()
                    g.start(0)
                    g.fever_until = 15 if ready == 2.5 else 0
                    g.press("A", 0)
                    for _ in range(flavor):
                        g.press("right", 0)
                    g.press("A", 0)
                    for start in (0, ready):
                        if start:
                            g.press("A", start)
                        mold = g.molds[0]
                        self.assertEqual((mold.flavor, mold.started), (flavor, start))
                        burnt = 5 if ready == 2.5 else 6
                        for elapsed, state in ((ready-.01, "raw"), (ready, "golden"),
                                               (burnt-.01, "golden"), (burnt, "burnt")):
                            self.assertEqual(mold.doneness(start+elapsed), state)
                            with patch("game_view.ready_pastry_glow", wraps=ready_pastry_glow) as glow:
                                frame = render(g, start+elapsed)
                            self.assertEqual(glow.called, state == "golden")
                            color = {"raw": (244, 205, 138), "golden": (255, 183, 46),
                                     "burnt": (207, 73, 49)}[state]
                            self.assertEqual(frame.getpixel((68, 193)), color)
                    g.press("B", 2 * ready)
                    self.assertEqual(g.molds[0].side, "empty")
                    self.assertTrue(g.revenue or g.stock[flavor])

    def test_flip_restarts_gauge_and_reverses_pastry(self):
        g = self.game
        g.press("A", 0)
        g.press("A", 0)
        front = render(g, 3)
        self.assertEqual(front.size, (240, 240))
        footer = (0, 218, 240, 240)
        self.assertEqual(front.crop(footer).tobytes(), render(Game(screen="playing"), 0).crop(footer).tobytes())
        self.assertEqual(front.getpixel((64, 198)), (89, 64, 50))
        ring = (55, 190, 73, 208)
        full = render(g, 6).crop(ring)
        self.assertEqual(full.getpixel((13, 3)), (207, 73, 49))
        self.assertEqual(full.getpixel((3, 13)), (207, 73, 49))
        g.press("A", 3)
        after_flip = render(g, 3)
        self.assertEqual(after_flip.crop(footer).tobytes(), front.crop(footer).tobytes())
        back = render(g, 6)
        gauge = (59, 191, 69, 205)
        self.assertNotEqual(front.crop(gauge).tobytes(), after_flip.crop(gauge).tobytes())
        self.assertEqual(front.crop(gauge).tobytes(), back.crop(gauge).tobytes())
        fish = (8, 152, 71, 187)
        self.assertNotEqual(front.crop(fish).tobytes(), back.crop(fish).tobytes())

    def test_display_stock_serves_future_orders(self):
        g = self.game
        g.next_arrival = 5
        for flavor in (1, 1, 1, 0):
            g.molds[0] = Mold("back", flavor, 1)
            g.press("B", 4)
        self.assertEqual((g.stock, g.sold), ([0, 3, 0], 1))
        with patch("game_state.random.randint", side_effect=[2, 3]), \
                patch("game_state.random.randrange", side_effect=[1, 1, 0, 1, 1]):
            g.tick(5)
            customer, = g.customers
            self.assertEqual((customer.remaining, g.stock, g.revenue), ([0, 2, 0], [0, 3, 0], 1000))
            face_x = (5, 82, 158)[customer.slot]
            face_box = (face_x, 66, face_x+33, 95)
            waiting = render(g, 5).crop(face_box)
            g.tick(6)
            self.assertEqual((g.stock, g.sold, g.customers), ([0, 1, 0], 2, []))
            self.assertNotEqual(waiting.tobytes(), render(g, 6).crop(face_box).tobytes())
            g.tick(6)
            self.assertEqual((g.stock, g.revenue), ([0, 1, 0], 3000))
            g.tick(10)
            self.assertEqual(g.customers[0].remaining, [1, 2, 0])
            g.tick(11)
        self.assertEqual(g.stock, [0, 0, 0])
        self.assertEqual(g.customers[0].remaining, [1, 1, 0])
        self.assertEqual(g.revenue, 4000)

    def test_each_delivery_earns_revenue(self):
        for size in range(1, 5):
            with self.subTest(size=size):
                g = Game()
                g.start(0)
                g.customers = [Customer(0, [size - 1, 1, 0], 0, shelf_service_at=1)]
                g.stock = [size - 1, 0, 0]
                g.tick(1)
                self.assertEqual(g.revenue, (size - 1) * 1000)
                g.molds[0] = Mold("back", 1, 0)
                g.press("B", 3)
                self.assertEqual((g.revenue, g.sold), (size * 1000, 1))

    def test_deadlines_and_restart(self):
        g = self.game
        g.next_arrival = 25
        g.tick(24.999)
        self.assertEqual(len(g.customers), 1)
        g.molds[0] = Mold("back", 0, 22)
        # 새 손님은 슈를 주문했고 팥 손님은 떠났으니 팥은 진열대로 가야 함
        with patch("game_state.random.randint", return_value=1), patch("game_state.random.randrange", return_value=1):
            g.press("B", 25)
        self.assertEqual((g.sold, g.lost), (0, 1))
        self.assertEqual(g.stock, [1, 0, 0])
        g.customers = [Customer(45, [1, 0, 0], 0)]
        g.molds[0] = Mold("back", 0, 72)
        g.press("B", 75)
        self.assertEqual((g.screen, g.revenue), ("result", 0))
        self.assertEqual(render(g, 75).size, (240, 240))
        with patch("game_state.random.randrange", return_value=2):
            g.press("A", 76)
        self.assertEqual((g.sold, g.lost, g.opened), (0, 0, 76))
        self.assertEqual([(c.arrived, c.remaining, c.slot) for c in g.customers], [(76, [0, 0, 1], 0)])
        self.assertEqual(g.stock, [0, 0, 0])
        self.assertEqual(g.molds, [Mold(), Mold(), Mold()])

    @unittest.skipUnless(find_spec("gpiozero"), "GPIO simulation requires gpiozero")
    def test_presses_during_drawing_keep_order_and_bake_time(self):
        from gpiozero import Device
        from gpiozero.pins.mock import MockFactory

        factory = MockFactory()
        with patch.object(Device, "pin_factory", factory), ExitStack() as stack:
            presses = listen_for_buttons(stack)
            for key in PINS:
                pin = factory.pin(PINS[key])
                pin.drive_low()
                pin.drive_high()
            self.assertEqual([key for key, _ in presses], list(PINS))
            presses.clear()

            # 화면 한 장 그리는 사이에 네 번 다 눌렀다 뗀 상황임
            for key, when in (("A", 1), ("A", 2), ("A", 5), ("B", 8)):
                pin = factory.pin(PINS[key])
                with patch("game.time", **{"monotonic.return_value": when}):
                    pin.drive_low()
                    pin.drive_high()
            handle_presses(self.game, presses)
            self.assertEqual((self.game.sold, self.game.revenue), (1, 1000))

    def test_existing_extra_scores_are_outside_the_ranking(self):
        db = score_database(":memory:")
        self.addCleanup(db.close)
        db.executemany("INSERT INTO earnings(revenue) VALUES (?)", [(i,) for i in range(5)])
        game = Game(database=db)
        game.press("left", 0)
        game.press("center", 0)
        for _ in range(5):
            game.press("down", 1)
        self.assertEqual([amount for _, amount in game.records], [4, 3, 2])
        self.assertEqual(game.record_item, 2)

    def test_simultaneous_inputs_stop_at_screen_transition(self):
        g = self.game
        handle_presses(g, [("right", 1), ("A", 1)])
        self.assertEqual((g.selected, g.molds[1].side), (1, "choose"))
        handle_presses(g, [("right", 75), ("A", 75)])
        self.assertEqual(g.screen, "result")
        handle_presses(g, [("center", 76), ("A", 76), ("B", 76)])
        self.assertEqual(g.screen, "playing")
        handle_presses(g, [("center", 77), ("A", 77)])
        self.assertEqual(g.screen, "paused")

    def test_title_ignores_b_on_every_menu_item(self):
        for item in range(3):
            game = Game(title_item=item)
            game.press("B", 0)
            self.assertEqual(game, Game(title_item=item))

    def test_title_help_and_empty_records_navigation(self):
        g = Game()
        g.press("down", 0)
        g.press("center", 0)
        self.assertEqual((g.screen, g.help_step), ("help", 0))
        g.press("right", 1)
        self.assertEqual(g.help_step, 1)
        g.press("B", 2)
        g.press("right", 3)
        g.press("A", 4)
        self.assertEqual((g.screen, g.record_item), ("records", -1))
        g.press("A", 5)
        self.assertEqual(g.screen, "title")

    def test_confirm_closes_round_once_without_penalty(self):
        db = score_database(":memory:")
        self.addCleanup(db.close)
        game = Game(database=db)
        game.press("A", 0)
        game.molds[0] = Mold("back", game.customers[0].remaining.index(1), 2)
        game.press("B", 5)
        game.tick(6)
        self.assertTrue(game.customers)
        game.press("center", 7)
        game.press("up", 8)
        game.tick(75)
        self.assertEqual(game.screen, "paused")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM earnings").fetchone(), (0,))
        game.press("center", 75)
        self.assertEqual((game.screen, game.revenue, game.lost), ("result", 1000, 0))
        self.assertEqual(db.execute("SELECT revenue FROM earnings").fetchall(), [(1000,)])
        game.press("A", 76)
        self.assertEqual((game.screen, game.revenue), ("playing", 0))

    def test_cancel_resumes_all_timers(self):
        g = self.game
        g.press("A", 2)
        g.press("A", 3)
        g.press("center", 5)
        g.press("A", 5)
        g.tick(85)
        self.assertEqual(g.screen, "paused")
        paused = render(g, 5)
        self.assertEqual(paused.tobytes(), render(g, 85).tobytes())
        g.press("up", 85)
        self.assertNotEqual(paused.tobytes(), render(g, 85).tobytes())
        g.press("down", 85)
        g.press("center", 85)
        g.press("A", 86)
        self.assertEqual(g.molds[0].side, "back")
        g.press("center", 87)
        g.press("B", 97)
        g.tick(114.99)
        self.assertEqual(g.lost, 0)
        g.tick(115)
        self.assertEqual(g.lost, 1)
        g.tick(164.99)
        self.assertEqual(g.screen, "playing")
        g.tick(165)
        self.assertEqual(g.screen, "result")

    def test_top_three_revenues_persist_and_favor_earlier_ties(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scores.sqlite3"
            db = score_database(path)
            self.addCleanup(db.close)
            game = Game(database=db)
            for revenue in (2000, 0, 3000, 2000, 2000):
                game.press("A", 0)
                game.revenue = revenue
                game.tick(75)
                game.tick(76)
            self.assertEqual(db.execute("SELECT id FROM earnings ORDER BY id").fetchall(),
                             [(1,), (3,), (4,)])
            db.close()
            db = score_database(path)
            self.addCleanup(db.close)
            reopened = Game(database=db)
            reopened.press("left", 0)
            reopened.press("A", 0)
            self.assertEqual([amount for _, amount in reopened.records], [3000, 2000, 2000])
            reopened.press("down", 0)
            self.assertEqual(reopened.record_item, 1)
            reopened.press("A", 0)
            self.assertEqual(reopened.screen, "record_detail")
            self.assertEqual(render(reopened, 0).size, (240, 240))
            reopened.press("A", 0)
            self.assertEqual(reopened.record_item, 1)
            reopened.press("right", 0)
            self.assertEqual(reopened.record_item, 1)
            self.assertEqual(render(reopened, 0).size, (240, 240))
            reopened.press("B", 0)
            self.assertEqual(reopened.screen, "title")

    def test_order_size_depends_on_arrival_time(self):
        for now, minimum, maximum in [(24.999, 1, 2), (25, 2, 3), (49.999, 2, 3), (50, 2, 4)]:
            with self.subTest(now=now):
                g = Game()
                g.start(0)
                g.depart(g.customers[0], 5, True)
                with patch("game_state.random.randint", return_value=maximum) as rng:
                    g.tick(now)
                self.assertEqual(rng.call_args_list[0].args, (minimum, maximum))
                self.assertEqual(sum(g.customers[0].remaining), maximum)


if __name__ == "__main__":
    unittest.main()
