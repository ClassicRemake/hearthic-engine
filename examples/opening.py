"""Start a deterministic constructed match, keep both hands and play Mana Wyrm."""

from classic import Action, Deck, Game, ids

MAGE = Deck(
    "Mage",
    [
        ids.MANA_WYRM,
        ids.ARCANE_MISSILES,
        ids.MIRROR_IMAGE,
        ids.FROSTBOLT,
        ids.SORCERERS_APPRENTICE,
        ids.LOOT_HOARDER,
        ids.ARCANE_INTELLECT,
        ids.FROST_NOVA,
        ids.COUNTERSPELL,
        ids.FIREBALL,
        ids.POLYMORPH,
        ids.WATER_ELEMENTAL,
        ids.AZURE_DRAKE,
        ids.BLIZZARD,
        ids.FLAMESTRIKE,
    ]
    * 2,
)

WARRIOR = Deck(
    "Warrior",
    [
        ids.EXECUTE,
        ids.WHIRLWIND,
        ids.FIERY_WAR_AXE,
        ids.ARMORSMITH,
        ids.CRUEL_TASKMASTER,
        ids.SLAM,
        ids.BATTLE_RAGE,
        ids.SHIELD_BLOCK,
        ids.FROTHING_BERSERKER,
        ids.KORKRON_ELITE,
        ids.ARATHI_WEAPONSMITH,
        ids.SENJIN_SHIELDMASTA,
        ids.BRAWL,
        ids.ARCANITE_REAPER,
        ids.BOULDERFIST_OGRE,
    ]
    * 2,
)


def opening() -> Game:
    game = Game(MAGE, WARRIOR, seed=42)
    game.step(Action("mulligan", 0))
    game.step(Action("mulligan", 1))
    hand = game.view(0)["players"]["1"]["hand"]
    wyrm = next(card for card in hand if card["card_id"] == ids.MANA_WYRM)
    game.step(Action("play_card", 0, source=wyrm["entity_id"], position=0))
    game.step(Action("end_turn", 0))
    return game


if __name__ == "__main__":
    game = opening()
    print(game.view(1)["players"]["1"]["board"])
