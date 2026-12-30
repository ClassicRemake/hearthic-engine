import json
import unittest

from classic import BANNED, CARDS, Action, Deck, Game, IllegalAction, ids, lookup
from classic.catalogue import POWERS
from classic.effects.registry import TARGETED, UNTARGETED
from examples.opening import MAGE, WARRIOR, opening


class CatalogueTests(unittest.TestCase):
    def test_classic_membership_and_effects(self):
        collectibles = [d for d in CARDS.values() if d.collectible]
        self.assertEqual(len(collectibles), 382)
        self.assertEqual(len(POWERS), 9)
        self.assertEqual(BANNED, {ids.GELBIN_MEKKATORQUE, ids.ELITE_TAUREN_CHIEFTAIN})
        for d in collectibles:
            self.assertIn(d.card_id, vars(ids).values())
            if d.type == "SPELL" and "SECRET" not in d.keywords:
                self.assertIn(d.card_id, TARGETED.keys() | UNTARGETED.keys())
        for card_id in TARGETED.keys() | UNTARGETED.keys():
            self.assertIn(card_id, CARDS)

    def test_aliases_share_definition_and_copy_limit(self):
        self.assertIs(lookup("CS2_029"), lookup("CORE_CS2_029"))
        self.assertEqual(lookup("AV_COIN1").card_id, ids.THE_COIN)
        with self.assertRaisesRegex(ValueError, "Too many"):
            Deck("Mage", ["CORE_CS2_029", *MAGE.cards[1:]])

    def test_constructed_deck_validation(self):
        for invalid in (ids.FIERY_WAR_AXE, ids.THE_COIN, ids.GELBIN_MEKKATORQUE, "unknown"):
            with self.subTest(invalid), self.assertRaises(ValueError):
                Deck("Mage", [invalid, *MAGE.cards[1:]])
        with self.assertRaisesRegex(ValueError, "Too many"):
            Deck("Mage", [ids.YSERA, ids.YSERA, *MAGE.cards[2:]])
        with self.assertRaises(ValueError):
            Deck("Mage", MAGE.cards[:-1])


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.game = Game(MAGE, WARRIOR, seed=42)

    def test_reference_deal_and_replacement_order(self):
        game = self.game
        self.assertEqual(len(game.legal_actions()), 8)
        first = game.view(0)["players"]["1"]
        self.assertEqual(
            [c["name"] for c in first["hand"]],
            ["Mana Wyrm", "Water Elemental", "Sorcerer's Apprentice"],
        )
        game.step(Action("mulligan", 0, choices=(3, 5)))
        self.assertEqual(game.decision_player_id, 1)
        self.assertEqual(len(game.legal_actions()), 16)
        game.step(game.legal_actions()[0])
        players = game.snapshot()["players"]
        self.assertEqual([c["entity_id"] for c in players["1"]["hand"]], [6, 4, 7, 29])
        self.assertEqual([c["entity_id"] for c in players["1"]["deck"]][:4], [20, 12, 14, 25])
        self.assertEqual(players["2"]["hand"][-1]["instance_id"], "n65")
        self.assertEqual(players["1"]["mana"], 1)

    def test_second_seat_can_go_first(self):
        game = Game(MAGE, WARRIOR, seed=42, first_player_id=1)
        self.assertEqual(game.decision_player_id, 1)
        game.step(Action("mulligan", 0))
        game.step(Action("mulligan", 1))
        self.assertEqual(game.active_player_id, 1)
        self.assertEqual(game.view(0)["players"]["1"]["hand"][-1]["card_id"], ids.THE_COIN)

    def test_rejected_input_preserves_game_and_randomness(self):
        game = self.game
        before = game.snapshot()
        for bad in (
            Action("mulligan", 0, choices=(3, 3)),
            Action("attack", 0),
            Action("mulligan", 1, choices=(3,)),
            {},
            {"type": "mulligan", "player_id": True},
        ):
            with self.subTest(bad), self.assertRaises(IllegalAction):
                game.step(bad)
            self.assertEqual(game.snapshot(), before)
        baseline = Game(MAGE, WARRIOR, seed=42)
        for move in [Action("mulligan", 0, choices=(4,)), Action("mulligan", 1)]:
            game.step(move)
            baseline.step(move)
        self.assertEqual(game.snapshot(), baseline.snapshot())

    def test_player_views_are_private_and_detached(self):
        game = self.game
        view = json.loads(json.dumps(game.view(1)))
        self.assertEqual(view["legal_actions"], [])
        self.assertNotIn("deck", view["players"]["2"])
        self.assertNotIn("hand", view["players"]["1"])
        self.assertNotIn("secrets", view["players"]["1"])
        view["players"]["2"]["hand"].clear()
        self.assertEqual(len(game.view(1)["players"]["2"]["hand"]), 4)

    def test_opening_example_and_concession(self):
        game = opening()
        self.assertEqual(game.turn_number, 2)
        self.assertEqual(game.active_player_id, 1)
        self.assertEqual(game.snapshot()["players"]["1"]["board"][0]["card_id"], ids.MANA_WYRM)
        game.step(Action("concede", 0))
        self.assertEqual(game.winner_id, 1)
        self.assertEqual(game.legal_actions(), [])
        with self.assertRaises(IllegalAction):
            game.step(Action("end_turn", 1))

    def test_play_to_fatigue(self):
        game = Game.new_game(
            deck_ids=([], []),
            hero_ids=("HERO_MAGE", "HERO_WARRIOR"),
            hero_power_ids=("HP_MAGE_FIREBLAST", "HP_WARRIOR_ARMOR_UP"),
        )
        game.step(Action("mulligan", 0))
        self.assertEqual(
            game.step(Action("mulligan", 1)),
            [{"type": "FATIGUE", "player_id": 0, "amount": 1, "health_loss": 1, "armor_loss": 0}],
        )
        while not game.game_over:
            game.step(Action("end_turn", game.active_player_id))
        self.assertEqual((game.turn_number, game.winner_id), (15, 1))

    def test_every_class_can_complete_a_match_from_json_moves(self):
        for hero_class in POWERS:
            with self.subTest(hero_class):
                deck = Deck(
                    hero_class,
                    [
                        d.card_id
                        for d in CARDS.values()
                        if d.card_class == hero_class and d.collectible and d.limit == 2
                    ][:15]
                    * 2,
                )
                game = Game(deck, WARRIOR, seed=3)
                for _ in range(500):
                    if game.game_over:
                        break
                    game.step(json.loads(json.dumps(game.legal_actions()[-1])))
                self.assertTrue(game.game_over)
                self.assertLessEqual(game.turn_number, 89)
