"""Small positions for timing rules that are hard to isolate in a full match."""

import unittest

from classic import Action, Game, IllegalAction, ids
from examples.opening import MAGE, WARRIOR


class Position(unittest.TestCase):
    def setUp(self):
        self.game = Game(MAGE, WARRIOR, seed=7)
        self.game.step(Action("start_game", 0))
        self.state = self.game._state
        self.player, self.enemy = self.state.players
        for p in self.state.players:
            for card in p.hand.copy():
                self.state.move(card, "deck")
        self.player.mana = self.player.max_mana = 10

    def place(self, card_id, player=None, zone="board"):
        card = self.state.create(card_id, player or self.player)
        self.state.move(card, zone)
        card.summoning_sick = False
        return card

    def play(self, card_id, target=None, **options):
        card = self.place(card_id, zone="hand")
        self.game.step(
            Action("play_card", 0, card.entity_id, target.entity_id if target else 0, **options)
        )
        return card

    def attack(self, attacker, target):
        self.game.step(Action("attack", 0, attacker.entity_id, target.entity_id))

    def end(self):
        self.game.step(Action("end_turn", self.game.active_player_id))


class Actions(Position):
    def test_taunt_and_stealth(self):
        attacker = self.place(ids.CHILLWIND_YETI)
        defender = self.place(ids.SENJIN_SHIELDMASTA, self.enemy)
        with self.assertRaises(IllegalAction):
            self.attack(attacker, self.enemy.hero)
        defender.tags["STEALTH"] = 1
        with self.assertRaises(IllegalAction):
            self.attack(attacker, defender)
        self.attack(attacker, self.enemy.hero)
        self.assertEqual(self.enemy.hero.health, 26)

    def test_elusive_blocks_spells_but_allows_battlecries(self):
        dragon = self.place(ids.FAERIE_DRAGON, self.enemy)
        with self.assertRaises(IllegalAction):
            self.play(ids.FIREBALL, dragon)
        self.play(ids.ELVEN_ARCHER, dragon)
        self.assertEqual(dragon.damage, 1)

    def test_choose_one_checks_targets_before_cost_is_paid(self):
        card = self.place(ids.KEEPER_OF_THE_GROVE, zone="hand")
        actions = [a for a in self.game.legal_actions() if a["source"] == card.entity_id]
        self.assertEqual([a["choice"] for a in actions], ["damage", "damage"])
        with self.assertRaises(IllegalAction):
            self.game.step(Action("play_card", 0, card.entity_id, choice="silence"))
        self.assertEqual(self.player.mana, 10)
        self.play(ids.DRUID_OF_THE_CLAW, choice="charge")
        self.attack(self.player.board[0], self.enemy.hero)
        self.assertEqual(self.enemy.hero.health, 26)

    def test_slots_and_battlecry_without_target(self):
        self.play(ids.BIG_GAME_HUNTER)
        for _ in range(5):
            self.place(ids.WISP)
        self.place(ids.WISP, self.enemy)
        priest = self.place(ids.CABAL_SHADOW_PRIEST, zone="hand")
        self.assertFalse(any(a["source"] == priest.entity_id for a in self.game.legal_actions()))
        self.place(ids.WISP)
        with self.assertRaises(IllegalAction):
            self.play(ids.FERAL_SPIRIT)

    def test_combo_and_one_shot_spell_discount(self):
        self.play(ids.PREPARATION)
        agent = self.play(ids.SI_7_AGENT, self.enemy.hero)
        self.assertEqual(self.enemy.hero.health, 28)
        self.play(ids.SHADOWSTEP, agent)
        self.assertEqual(agent.cost, 1)
        self.assertEqual(self.place(ids.FIREBALL, zone="hand").cost, 4)

    def test_tracking_exclusively_offers_private_top_three(self):
        top = self.player.deck[:3]
        self.play(ids.TRACKING)
        self.assertEqual(self.game.view(0)["tracking_choices"], [c.entity_id for c in top])
        self.assertNotIn("tracking_cards", self.game.view(1))
        self.assertEqual(self.game.view(1)["tracking_choices"], [])
        with self.assertRaises(IllegalAction):
            self.end()
        self.game.step(self.game.legal_actions()[1])
        self.assertEqual(self.player.hand, [top[1]])
        public = self.game.view(1)["players"]["1"]
        self.assertEqual([c["card_id"] for c in public["graveyard"]], [ids.TRACKING])

    def test_card_cannot_select_random_result(self):
        companion = self.place(ids.ANIMAL_COMPANION, zone="hand")
        before = self.game.snapshot()
        with self.assertRaises(IllegalAction):
            self.game.step(Action("play_card", 0, companion.entity_id, choice=ids.HUFFER))
        self.assertEqual(before, self.game.snapshot())


class Timing(Position):
    def test_enrage_applies_before_deaths_and_ends_on_full_healing(self):
        worgen = self.place(ids.RAGING_WORGEN)
        self.state.damage(None, worgen, 3)
        self.assertEqual((worgen.health, worgen.attack, worgen.has("WINDFURY")), (0, 4, True))
        self.state.restore(self.player.hero, worgen, 3)
        self.assertEqual((worgen.health, worgen.attack, worgen.has("WINDFURY")), (3, 3, False))

    def test_swipe_applies_armor_after_splash(self):
        self.place(ids.ARMORSMITH, self.enemy)
        victim = self.place(ids.CHILLWIND_YETI, self.enemy)
        self.play(ids.SWIPE, victim)
        self.assertEqual((self.enemy.hero.health, self.enemy.armor), (29, 2))

    def test_simultaneous_deaths_and_replacement_order(self):
        first = self.place(ids.HARVEST_GOLEM)
        self.place(ids.SAVANNAH_HIGHMANE)
        self.play(ids.ANCESTRAL_SPIRIT, first)
        self.play(ids.TWISTING_NETHER)
        self.assertEqual(
            [m.id for m in self.player.board],
            [ids.HARVEST_GOLEM, ids.DAMAGED_GOLEM, ids.HYENA, ids.HYENA],
        )

    def test_resurrected_observer_misses_own_death(self):
        master = self.place(ids.CULT_MASTER)
        self.place(ids.WISP)
        self.play(ids.ANCESTRAL_SPIRIT, master)
        self.play(ids.TWISTING_NETHER)
        self.assertEqual(len(self.player.hand), 1)

    def test_lost_health_aura_does_not_heal_or_kill(self):
        champion = self.place(ids.STORMWIND_CHAMPION)
        minion = self.place(ids.AMANI_BERSERKER)
        self.state.damage(None, minion, 1)
        self.assertEqual((minion.attack, minion.health), (6, 3))
        self.play(ids.SILENCE, champion)
        self.assertEqual((minion.attack, minion.health), (2, 3))

    def test_temporary_control_ends_on_silence(self):
        minion = self.place(ids.RIVER_CROCOLISK, self.enemy)
        self.play(ids.SHADOW_MADNESS, minion)
        self.attack(minion, self.enemy.hero)
        self.play(ids.SILENCE, minion)
        self.assertEqual(self.enemy.board, [minion])
        self.assertFalse(minion.has("CHARGE"))

    def test_new_deathrattle_after_silence(self):
        golem = self.place(ids.HARVEST_GOLEM)
        self.play(ids.SILENCE, golem)
        self.play(ids.SOUL_OF_THE_FOREST)
        self.play(ids.FIREBALL, golem)
        self.assertEqual([c.id for c in self.player.board], [ids.SOUL_OF_THE_FOREST_TREANT])

    def test_fatigue_draws_can_tie(self):
        for p in self.state.players:
            for card in p.deck.copy():
                self.state.move(card, "removed")
            p.hero.damage = 29
        self.play(ids.COLDLIGHT_ORACLE)
        self.assertTrue(self.game.game_over)
        self.assertIsNone(self.game.winner_id)
        self.assertEqual([p.fatigue for p in self.state.players], [2, 2])

    def test_lethal_start_trigger_precedes_refresh(self):
        minion = self.state.summon(self.enemy, ids.DEMOLISHER)
        self.player.hero.damage = 29
        self.end()
        self.assertEqual(self.game.winner_id, 1)
        self.assertFalse(minion.can_attack(self.game.turn_number))
        self.assertEqual(self.enemy.max_mana, 0)

    def test_returned_minion_waits_for_refresh_after_shadow_madness(self):
        self.place(ids.DEMOLISHER, self.enemy)
        golem = self.place(ids.HARVEST_GOLEM, self.enemy)
        self.play(ids.SHADOW_MADNESS, golem)
        self.assertTrue(golem.can_attack(self.game.turn_number))
        self.player.hero.damage = 29
        self.end()
        self.assertTrue(self.game.game_over)
        self.assertIs(golem.player, self.enemy)
        self.assertEqual(self.game.snapshot()["players"]["2"]["board"][-1]["exhausted"], 1)

    def test_no_turn_ninety_draw(self):
        self.state.turn = 89
        before = len(self.enemy.deck)
        self.end()
        self.assertTrue(self.game.game_over)
        self.assertIsNone(self.game.winner_id)
        self.assertEqual(len(self.enemy.deck), before)


class SecretsAndCombat(Position):
    def test_counterspell_consumes_discount_and_prevents_overload(self):
        self.play(ids.PREPARATION)
        self.place(ids.COUNTERSPELL, self.enemy, "secrets")
        self.play(ids.LIGHTNING_BOLT, self.enemy.hero)
        self.assertEqual(self.player.next_spell_discount, 0)
        self.assertEqual(self.player.overload_owed, 0)
        self.assertEqual(self.enemy.hero.health, 30)

    def test_duplicate_secret_rejected(self):
        self.play(ids.ICE_BARRIER)
        with self.assertRaises(IllegalAction):
            self.play(ids.ICE_BARRIER)

    def test_ice_block_expires_before_owner_turn(self):
        self.place(ids.ICE_BLOCK, self.enemy, "secrets")
        self.enemy.hero.damage = 29
        self.play(ids.FIREBALL, self.enemy.hero)
        self.assertEqual(self.enemy.hero.health, 1)
        self.assertTrue(self.enemy.hero.has("IMMUNE"))
        self.end()
        self.assertFalse(self.enemy.hero.has("IMMUNE"))

    def test_mirror_copies_battlecry_before_sword(self):
        self.state.equip(self.player, ids.SWORD_OF_JUSTICE)
        self.place(ids.MIRROR_ENTITY, self.enemy, "secrets")
        played = self.play(ids.INJURED_BLADEMASTER)
        (copy,) = self.enemy.board
        self.assertEqual((played.attack, played.health), (5, 4))
        self.assertEqual((copy.attack, copy.health), (4, 3))

    def test_snipe_prevents_after_summon(self):
        self.place(ids.KNIFE_JUGGLER)
        self.place(ids.SNIPE, self.enemy, "secrets")
        minion = self.play(ids.BLOODFEN_RAPTOR)
        self.assertIn(minion, self.player.graveyard)
        self.assertEqual(self.enemy.hero.health, 30)

    def test_explosive_trap_keeps_queued_damage_after_bounce(self):
        self.place(ids.FREEZING_TRAP, self.enemy, "secrets")
        self.place(ids.EXPLOSIVE_TRAP, self.enemy, "secrets")
        attacker = self.place(ids.CHILLWIND_YETI)
        self.attack(attacker, self.enemy.hero)
        self.assertEqual((attacker.zone, attacker.cost), ("hand", 6))
        self.assertEqual(self.player.hero.health, 28)

    def test_hero_and_weapon_share_attack_limit(self):
        self.state.equip(self.player, ids.FIERY_WAR_AXE)
        self.attack(self.player.hero, self.enemy.hero)
        self.play(ids.DOOMHAMMER)
        self.attack(self.player.hero, self.enemy.hero)
        with self.assertRaises(IllegalAction):
            self.attack(self.player.hero, self.enemy.hero)
        self.assertEqual(self.enemy.hero.health, 25)

    def test_redemption_sets_health_without_a_damage_event(self):
        self.place(ids.ARMORSMITH, self.enemy)
        self.place(ids.REDEMPTION, self.enemy, "secrets")
        berserker = self.place(ids.AMANI_BERSERKER, self.enemy)
        self.play(ids.ASSASSINATE, berserker)
        revived = self.enemy.board[-1]
        self.assertEqual((revived.health, revived.attack, self.enemy.armor), (1, 5, 0))


class MatchLog(Position):
    def test_draw_and_discard_during_same_action(self):
        self.place(ids.GADGETZAN_AUCTIONEER)
        spell = self.place(ids.SOULFIRE, zone="hand")
        drawn = self.player.deck[0]
        events = self.game.step(
            Action("play_card", 0, spell.entity_id, self.enemy.hero.entity_id), detailed=True
        )
        self.assertEqual([e["type"] for e in events], ["CARD_PLAYED", "CARD_DISCARDED", "DAMAGE"])
        self.assertEqual(events[1]["target_id"], drawn.instance_id)
        self.assertTrue(events[1]["drawn_this_action"])

    def test_overdraw_reveals_only_printed_id(self):
        for _ in range(9):
            self.place(ids.WISP, zone="hand")
        spell = self.place(ids.ARCANE_INTELLECT, zone="hand")
        lost = self.player.deck[1]
        events = self.game.step(Action("play_card", 0, spell.entity_id), detailed=True)
        self.assertEqual(
            events[1:], [{"type": "CARD_BURNED", "player_id": 0, "meta": {"card_id": lost.id}}]
        )

    def test_damage_shields_and_deaths_ignore_weapon_durability(self):
        self.state.equip(self.player, ids.FIERY_WAR_AXE)
        shield = self.place(ids.ARGENT_SQUIRE, self.enemy)
        events = self.game.step(
            Action("attack", 0, self.player.hero.entity_id, shield.entity_id), detailed=True
        )
        self.assertEqual(
            [e["type"] for e in events], ["ATTACK_DECLARED", "DAMAGE", "DIVINE_SHIELD_LOST"]
        )
        self.assertEqual(events[1]["target_id"], self.player.hero.instance_id)
        spell = self.place(ids.FIREBALL, zone="hand")
        events = self.game.step(
            Action("play_card", 0, spell.entity_id, shield.entity_id), detailed=True
        )
        self.assertEqual(events[-1]["type"], "MINION_DIED")
        self.assertEqual(events[-1]["meta"]["snapshot"]["card_id"], ids.ARGENT_SQUIRE)
        self.assertEqual(events[-1]["meta"]["snapshot"]["current_health"], 0)
