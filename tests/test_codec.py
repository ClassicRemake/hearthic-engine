"""Exercise the standalone compact replay format."""

import random
import unittest
import zlib
from unittest.mock import patch

from classic import CARDS, Action, Deck, Game, RecordedGame, ids, replay


def deck(hero: str, cards: str) -> Deck:
    return Deck(hero, [getattr(ids, name) for name in cards.split()] * 2)


DRUID = deck(
    "Druid",
    """
    INNERVATE WILD_GROWTH WRATH POWER_OF_THE_WILD HARVEST_GOLEM SAVAGE_ROAR
    KEEPER_OF_THE_GROVE SWIPE CHILLWIND_YETI DRUID_OF_THE_CLAW AZURE_DRAKE
    FORCE_OF_NATURE SUNWALKER ANCIENT_OF_LORE ANCIENT_OF_WAR
""",
)
MAGE = deck(
    "Mage",
    """
    MANA_WYRM ARCANE_MISSILES MIRROR_IMAGE FROSTBOLT SORCERERS_APPRENTICE
    LOOT_HOARDER ARCANE_INTELLECT HARVEST_GOLEM COUNTERSPELL FIREBALL POLYMORPH
    WATER_ELEMENTAL AZURE_DRAKE BLIZZARD FLAMESTRIKE
""",
)
CREATED = 1_800_000_000_000


class ReplayCodec(unittest.TestCase):
    def setUp(self):
        game = RecordedGame(
            DRUID, MAGE, names=("Éire ☘", "相手"), seed=2**64 - 1, created_ms=CREATED
        )
        game.step(Action("start_game", 0), at_ms=CREATED + 1337)
        game.step(Action("concede", 1), at_ms=CREATED + 1444)
        self.saved = game.record()

    def test_complete_match_with_millisecond_timestamps_under_1000_bytes(self):
        game = RecordedGame(DRUID, MAGE, seed=0, first_player_id=1, created_ms=CREATED)
        rng = random.Random(0)
        now = CREATED
        while not game.game_over:
            offers = game.legal_actions()
            now += rng.randrange(100, 6501)
            game.step(rng.choice(offers[1:] or offers), at_ms=now)
        data = game.to_bytes()
        restored = replay.loads(data)
        self.assertGreaterEqual(len(restored["actions"]), 80)
        self.assertTrue(any(step["action"]["choice"] for step in restored["actions"]))
        self.assertLess(len(data), 1000)
        self.assertEqual(restored, game.record())

        players = restored["players"]
        check = Game.new_game(
            deck_ids=tuple(p["deck"] for p in players),
            hero_ids=tuple(p["hero_id"] for p in players),
            hero_power_ids=tuple(p["hero_power_id"] for p in players),
            first_player_id=restored["starter"],
            seed=restored["seed"],
        )
        for step in restored["actions"]:
            check.step(step["action"])
        self.assertEqual(check.snapshot(), game.snapshot())

    def test_unicode_max_seed_and_optional_metadata(self):
        self.assertEqual(replay.loads(replay.dumps(self.saved)), self.saved)
        for metadata in ({}, {"x": [None, -1, 0.1, True, {"a": "🎲"}]}):
            record = {**self.saved, "metadata": metadata}
            self.assertEqual(replay.loads(replay.dumps(record)), record)

    def test_calendar_boundaries(self):
        for elapsed in (0, 65534, 65535, 65536, 2**40):
            with self.subTest(elapsed=elapsed):
                first, second = self.saved["actions"]
                second["at_unix_ms"] = first["at_unix_ms"] + elapsed
                self.assertEqual(replay.loads(replay.dumps(self.saved)), self.saved)

    def test_packed_ids_and_custom_literals_do_not_depend_on_catalogue_order(self):
        first = self.saved["players"][0]
        first["hero_id"] = "HERO_08"
        first["hero_power_id"] = "CS2_034"
        first["deck"] = sorted(c.card_id for c in CARDS.values() if c.collectible)
        first["deck"].extend(["VAN_PRO_047", "VAN_NEW1_999", "VAN_CS1_999", "other_007", "custom"])
        self.saved["actions"][0]["action"] = Action(
            "play_card", 1, source=255, position=6, choice="unlisted"
        ).to_dict()
        self.assertEqual(replay.loads(replay.dumps(self.saved)), self.saved)

    def test_explicit_decks_and_entity_ids(self):
        # Exercise the wire format independently of action legality and card data.
        self.saved["players"][0]["deck"] = []
        self.saved["players"][1]["deck"] = ["custom_card", ids.FIREBALL] * 500
        self.saved["result"]["winner_seat"] = None
        self.saved["rules_version"] = 8
        actions = [
            Action("mulligan", 0, choices=(6, 3, 5, 4)),
            Action("tracking_choice", 1, source=520),
            Action("attack", 0, source=129, target=130),
        ]
        self.saved["actions"] = [{"at_unix_ms": CREATED, "action": a.to_dict()} for a in actions]
        self.assertEqual(replay.loads(replay.dumps(self.saved)), self.saved)
        self.saved["players"][1]["deck"].append(ids.FIREBALL)
        with self.assertRaises(ValueError):
            replay.dumps(self.saved)

    def test_no_silent_loss(self):
        for fields in (
            {"schema": 2},
            {"other": 1},
            {"metadata": []},
            {"metadata": {"delta": float("inf")}},
            {"actions": []},
            {"starter": 2},
            {"seed": 2**64},
            {"game_id": "bad"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replay.dumps({**self.saved, **fields})
        self.saved["actions"][0]["at_unix_ms"] = CREATED - 1
        with self.assertRaises(ValueError):
            replay.dumps(self.saved)

    def test_bad_version_checksum_truncation_and_trailing_data(self):
        data = replay.dumps(self.saved)
        raw = zlib.decompress(data[len(replay.MAGIC) :])
        for broken in (
            b"HCR\x02" + data[4:],
            data[:-1] + bytes([data[-1] ^ 1]),
            data[:-1],
            data + data[4:],
            replay.MAGIC + zlib.compress(raw[:-1]),
            replay.MAGIC + zlib.compress(raw + b"\x00"),
        ):
            with self.assertRaises(ValueError):
                replay.loads(broken)

    def test_expanded_payload_limit(self):
        self.saved["metadata"] = {"x": "a" * 2048}
        data = replay.dumps(self.saved)
        self.assertLess(len(data), 1024)
        with patch.object(replay, "MAX_REPLAY_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "size limit"):
                replay.loads(data)
            with self.assertRaisesRegex(ValueError, "size limit"):
                replay.dumps(self.saved)
