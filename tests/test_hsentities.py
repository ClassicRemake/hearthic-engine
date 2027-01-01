"""Verify the HSReplay wire values independently of XML serialization."""

import unittest

from classic import CARDS, Action, Game, ids
from classic.effects.common import replace_power
from classic.hsentities import card_id, project
from classic.state import State


class ProjectEntities(unittest.TestCase):
    def setUp(self):
        # Repeated cards make entity identity and hand positions unambiguous.
        self.game = Game.new_game(
            deck_ids=([ids.FIREBALL] * 30, [ids.FIERY_WAR_AXE] * 30),
            hero_ids=("HERO_MAGE", "HERO_WARRIOR"),
            hero_power_ids=("HP_MAGE_FIREBLAST", "HP_WARRIOR_ARMOR_UP"),
            seed=7,
            first_player_id=1,
        )
        self.state = self.game._state
        self.player = self.state.active

    def test_initial_deal_and_turns(self):
        initial = project(self.state)
        self.assertEqual(len(initial), 67)
        self.assertEqual(initial[1][1][19], 4)
        self.assertEqual(initial[3][1][24], 1)
        self.assertEqual(initial[2][1][27], 4)
        self.assertEqual(initial[4][0], "HERO_08")
        self.assertEqual(initial[5][0], "VAN_HERO_08bp")
        self.assertEqual(initial[6][1][49], 3)
        self.assertEqual(initial[6][1][263], 1)
        for i, card in enumerate(self.player.deck, 1):
            _, tags = initial[card.entity_id + 3]
            self.assertEqual((tags[49], tags[50], tags[263]), (2, 2, i))
        self.game.step(Action("start_game", 1))
        self.game.step(Action("end_turn", 1))
        main = project(self.state)
        self.assertEqual((main[1][1][19], main[1][1][20]), (10, 2))
        self.assertEqual((main[3][1][24], main[3][1][23]), (1, 0))
        self.game.step(Action("concede", 0))
        end = project(self.state)
        self.assertEqual((end[1][1][204], end[2][1][17], end[3][1][17]), (3, 5, 4))

    def test_status_changes_and_control_preserve_identity(self):
        card = self.state.summon(self.player, ids.SCARLET_CRUSADER)
        entity = card.entity_id + 3
        before = project(self.state)
        self.state.damage(None, card, 2)
        self.state.grant(card, "ANCESTRAL_SPIRIT")
        self.state.take_control(card, self.player.enemy)
        after = project(self.state)[entity][1]
        self.assertEqual(before[entity][1][194], 1)
        self.assertEqual(after.get(194, 0), 0)
        self.assertEqual((after[217], after[50], after[51]), (1, 1, 2))
        self.state.transform(card, ids.SHEEP)
        changed, tags = project(self.state)[entity]
        self.assertEqual((changed, tags[47], tags[45]), (ids.SHEEP, 1, 1))
        self.assertEqual(before[entity][0], ids.SCARLET_CRUSADER)

    def test_deal_gap_and_replacement_powers(self):
        partial = State(0, 0)
        partial.create("HERO_MAGE", partial.active)
        self.assertEqual(project(partial)[2][1][27], 0)
        old_power = self.player.hero_power
        self.state.move(self.player.hero, "graveyard")
        self.assertEqual(project(self.state)[3][1][27], 0)
        self.state.move(self.state.create("HERO_JARAXXUS", self.player), "hero")
        replace_power(self.state, self.player, "HERO_JARAXXUS_HP")
        self.state.equip(self.player, ids.BLOOD_FURY)
        frame = project(self.state)
        self.assertEqual(frame[old_power.entity_id + 3][1][49], 5)
        power, tags = frame[frame[3][1][1646]]
        self.assertEqual((power, tags[49], tags[313]), ("EX1_tk33", 1, frame[3][1][27]))
        self.assertEqual(frame[frame[3][1][334]][0], "EX1_323w")

    def test_tracking_secrets_and_token_aliases(self):
        offer = self.player.deck[0]
        self.state.move(offer, "tracking")
        secret = self.state.create(ids.COUNTERSPELL, self.player)
        self.state.move(secret, "secrets")
        projection = project(self.state)
        self.assertEqual(projection[offer.entity_id + 3][1][49], 6)
        self.assertEqual(projection[secret.entity_id + 3][1][49], 7)
        self.assertEqual(card_id(ids.HOMING_CHICKEN), "Mekka1")
        self.assertEqual(card_id("HP_SHADOWFORM_3"), "EX1_625t2")
        self.assertEqual(card_id("HERO_08a"), "HERO_08a")

    def test_stats_resources_and_silence(self):
        self.game.step(Action("start_game", 1))
        self.player.max_mana = 7
        self.player.overload_locked = 2
        self.player.mana = 3
        self.player.armor = 5
        drake = self.state.summon(self.player, ids.AZURE_DRAKE)
        self.state.damage(None, drake, 1)
        drake.tags["FROZEN"] = 1
        entity = drake.entity_id + 3
        frame = project(self.state)
        tags = frame[entity][1]
        self.assertEqual((tags[202], tags[200], tags[218]), (4, 24, 1))
        self.assertEqual((tags[47], tags[45], tags[44], tags[260]), (4, 4, 1, 1))
        self.assertEqual((tags[192], frame[3][1][291]), (1, 1))
        player = frame[3][1]
        self.assertEqual((player[26], player[25], player[393]), (7, 2, 2))
        self.assertEqual(frame[player[27]][1][292], 5)
        self.state.silence(drake)
        after = project(self.state)
        self.assertEqual(after[entity][1][188], 1)
        self.assertEqual(after[entity][1].get(218, 0), 0)
        self.assertEqual(after[3][1][291], 0)
        self.assertEqual(tags[218], 1)

    def test_all_catalogue_entities_are_independent(self):
        state = State(3, 0)
        for key in CARDS:
            state.create(key, state.active)
        frame = project(state)
        self.assertEqual(len(frame), len(CARDS) + 3)
        for card in state.cards.values():
            entity = card.entity_id + 3
            printed, tags = frame[entity]
            self.assertTrue(printed)
            self.assertFalse(printed.startswith(("HP_", "HERO_JARAXXUS", "JARAXXUS_")))
            self.assertEqual((tags[53], tags[49]), (entity, 6))
        frame[4][1].clear()
        self.assertEqual(project(state)[4][1][53], 4)
