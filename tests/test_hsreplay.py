"""Rebuild positions from the actual XML, independent of the recorder's delta logic."""

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from classic import Action, IllegalAction, RecordedGame, ids, replay
from classic.hsentities import project
from classic.hsreplay import to_xml

EPOCH = 1_800_000_000_000


def deal(first, second, *, seed=42):
    return RecordedGame.new_game(
        deck_ids=(iter(first), iter(second)),
        hero_ids=("HERO_HUNTER", "HERO_MAGE"),
        hero_power_ids=("HP_HUNTER_STEADY_SHOT", "HP_MAGE_FIREBLAST"),
        names=('Éire & <"α">', "Bob"),
        seed=seed,
        created_ms=EPOCH,
    )


def apply_packet(frame, packet):
    for node in packet.iter():
        if node.tag in ("GameEntity", "Player", "FullEntity", "ChangeEntity", "ShowEntity"):
            entity = int(node.get("id") or node.attrib["entity"])
            tags = {int(tag.attrib["tag"]): int(tag.attrib["value"]) for tag in node.findall("Tag")}
            frame[entity] = node.get("cardID", ""), tags
        elif node.tag == "TagChange":
            entity = int(node.attrib["entity"])
            frame[entity][1][int(node.attrib["tag"])] = int(node.attrib["value"])
        elif node.tag == "HideEntity":
            frame[int(node.attrib["entity"])][1][49] = int(node.attrib["zone"])


def normalized(frame):
    return {
        eid: (card, {k: v for k, v in tags.items() if v and k != 2042})
        for eid, (card, tags) in frame.items()
        if eid < 1_000_000
    }


class ReplayXML(unittest.TestCase):
    def test_optional_protocol_attributes_and_annotations(self):
        game = deal([], [])
        game.step(Action("concede", 0), at_ms=EPOCH + 1)
        metadata = {
            "build": 12345,
            "game_type": 7,
            "scenarioID": 2,
            "players": [
                {"rank": 0, "legendRank": 1, "cardback": 2, "accountHi": 3, "accountLo": 4},
                {},
            ],
            "note": "☘",
        }
        restored = replay.loads(game.to_bytes(metadata=metadata))
        self.assertEqual(restored, game.record(metadata=metadata))
        root = ET.fromstring(to_xml(restored))
        self.assertEqual(root.get("build"), "12345")
        self.assertEqual(root.find("Game").get("type"), "7")
        self.assertEqual(root.find("Game").get("scenarioID"), "2")
        first, second = root.findall("Game/Player")
        for field, value in metadata["players"][0].items():
            self.assertEqual(first.get(field), str(value))
            self.assertIsNone(second.get(field))
        metadata["players"][1]["rank"] = "bad"
        with self.assertRaisesRegex(ValueError, "rank"):
            to_xml(game.record(metadata=metadata))

    def test_xml_matches_every_decision_and_nested_effect(self):
        deck = [
            ids.TRACKING,
            ids.ARCANE_MISSILES,
            ids.HARVEST_GOLEM,
            ids.MANA_WYRM,
            ids.STONETUSK_BOAR,
            ids.POWER_OF_THE_WILD,
            ids.SWIPE,
            ids.FIREBALL,
            ids.POLYMORPH,
            ids.KNIFE_JUGGLER,
        ] * 3
        game = deal(deck, deck)
        rng = random.Random(12)
        expected = [normalized(project(game._state))]
        now = EPOCH
        while not game.game_over:
            offered = game.legal_actions()
            move = rng.choice(offered[1:] or offered)
            now += rng.randrange(1, 20000)
            game.step(move, at_ms=now)
            expected.append(normalized(project(game._state)))
        record = replay.loads(game.to_bytes())
        xml = to_xml(record)
        self.assertEqual(xml, to_xml(game.record()))
        root = ET.fromstring(xml)
        self.assertEqual(root.attrib, {"version": "1.8"})
        match = root.find("Game")
        self.assertEqual(match.attrib["ts"], "2027-01-15T08:00:00.000Z")
        self.assertEqual(match.find("Player").get("name"), 'Éire & <"α">')
        self.assertEqual(match.find("GameEntity/Tag[@tag='2042']").get("value"), "42")
        self.assertEqual(len(match.findall("Player/Deck/Card")), 60)
        self.assertTrue(match.findall(".//Block/Block"))
        self.assertTrue(match.findall(".//MetaData[@meta='1']/Info"))
        self.assertTrue(match.findall(".//Block[@type='6']"))
        self.assertTrue(match.findall(".//ShowEntity"))
        self.assertTrue(match.findall(".//Option/SubOption"))
        frame = {}
        index = 0
        for packet in match:
            if packet.tag == "Block":
                self.assertEqual(normalized(frame), expected[index], index)
                index += 1
            apply_packet(frame, packet)
        self.assertEqual(index, len(record["actions"]))
        self.assertEqual(normalized(frame), expected[-1])
        self.assertEqual(frame[1][1][204], 3)
        self.assertEqual(frame[2 + game.winner_id][1][17], 4)
        self.assertEqual(len(match.findall("Options")), len(match.findall("SendOption")))
        for options, sent in zip(match.findall("Options"), match.findall("SendOption")):
            selected = options[int(sent.get("option"))]
            if sent.get("subOption") != "-1":
                selected = selected[int(sent.get("subOption"))]
            if sent.get("target") != "0":
                self.assertIn(sent.get("target"), {t.get("entity") for t in selected})

    def test_tracking_choices_and_timestamps(self):
        game = deal([ids.TRACKING] * 10, [ids.FIREBALL] * 5)
        game.step(
            Action("mulligan", 1, choices=(game._state.players[1].hand[0].entity_id,)),
            at_ms=EPOCH + 2,
        )
        game.step(Action("mulligan", 0), at_ms=EPOCH + 10)
        play = next(a for a in game.legal_actions() if a["type"] == "play_card")
        game.step(play, at_ms=EPOCH + 1234)
        pick = game.legal_actions()[-1]
        game.step(pick, at_ms=EPOCH + 71000)
        game.step(Action("concede", 1), at_ms=EPOCH + 72123)
        xml = to_xml(replay.loads(game.to_bytes()))
        match = ET.fromstring(xml).find("Game")
        offer = match.find("Choices[@type='2']")
        self.assertEqual(len(offer), 3)
        self.assertEqual(offer.get("source"), str(play["source"] + 3))
        self.assertEqual(
            match.find("SendChoices[@type='2']/Choice").get("entity"), str(pick["source"] + 3)
        )
        self.assertEqual(match.find("SendOption").get("ts"), "2027-01-15T08:00:01.234Z")
        self.assertEqual(match.findall("Block")[-1].get("ts"), "2027-01-15T08:01:12.123Z")
        self.assertTrue(match.findall(".//HideEntity"))
        self.assertTrue(match.findall(".//TagChange[@tag='17'][@value='8']"))
        self.assertEqual([x.get("id") for x in match.findall("ChosenEntities")], ["2", "1", "3"])

    def test_empty_decks_fatigue_and_failed_decisions(self):
        game = deal([], [], seed=0)
        with self.assertRaises(ValueError):
            game.to_bytes()
        with self.assertRaises(IllegalAction):
            game.step(Action("attack", 0), at_ms=EPOCH)
        game.step(Action("start_game", 0), at_ms=EPOCH + 1)
        with self.assertRaises(ValueError):
            game.step(Action("end_turn", 0), at_ms=EPOCH)
        self.assertEqual(game.turn_number, 1)
        while not game.game_over:
            game.step(Action("end_turn", game.active_player_id), at_ms=EPOCH + game.turn_number)
        detached = game.record()
        self.assertEqual(len(detached["actions"]), game.turn_number)
        detached["result"]["winner_seat"] = None
        with self.assertRaisesRegex(ValueError, "differs"):
            to_xml(detached)
        xml = to_xml(replay.loads(game.to_bytes()))
        self.assertTrue(ET.fromstring(xml).findall(".//Block[@type='8']/MetaData"))
        self.assertNotIn(b"<Deck", xml)
        with self.assertRaisesRegex(ValueError, "rules version"):
            to_xml({**game.record(), "rules_version": -1})

    def test_cli_and_safe_publication(self):
        game = deal([], [], seed=2**64 - 1)
        game.step(Action("concede", 0), at_ms=EPOCH)
        saved = game.record()
        saved["metadata"] = {"note": "literal ?> & <x>"}
        document = to_xml(saved)
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_pis=True))
        annotation = ET.fromstring(document, parser=parser).find("Game")[0].text
        self.assertEqual(json.loads(annotation.split(" ", 1)[1])["metadata"], saved["metadata"])
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "game.hcr"
            out = Path(tmp) / "game.hsreplay.xml"
            game.save(src)
            with self.assertRaises(FileExistsError):
                game.save(src)
            command = [sys.executable, "-B", "-m", "classic.hsreplay", str(src), str(out)]
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(out.read_bytes(), to_xml(game.record()))
            if sys.platform != "win32":
                for path in (src, out):
                    self.assertFalse(path.stat().st_mode & 0o077)
            self.assertNotEqual(
                subprocess.run(command, check=False, capture_output=True).returncode, 0
            )
            out.unlink()
            src.write_bytes(src.read_bytes()[:-1])
            self.assertNotEqual(
                subprocess.run(command, check=False, capture_output=True).returncode, 0
            )
            self.assertFalse(out.exists())
