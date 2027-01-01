# Hearthic Engine

Hearthic is a standalone, headless Python rules engine for
[Hearthstone Classic](https://hearthstone.blizzard.com/). It validates decks,
deals hands and resolves each action you submit. A match runs entirely
offline and uses only the Python standard library.

Hearthic is an independent fan project. Blizzard Entertainment has no
affiliation with this project and does not endorse it.

## Setup

Use Python 3.10 or later. From the repository root, install the package in
a virtual environment and prepare the [local card data](#card-data-and-licence).

```sh
python3 -m pip install .
python3 -m hearthic_data
```

You can skip the installation step when importing directly from the checkout.
The checkout and installed package share the same local catalogue. Only the
one-time data setup needs a download unless you supply a local file.

## Start a match

Pass two lists of 30 card IDs to create a constructed match. Both players
choose which cards to replace before the first turn begins.

```python
from classic import Deck, Game

def start_match(mage_cards: list[str], warrior_cards: list[str]) -> Game:
    mage = Deck("Mage", mage_cards)
    warrior = Deck("Warrior", warrior_cards)
    return Game(mage, warrior)
```

- `Deck("Mage", card_ids)` validates class, availability, 30 cards and copy
  limits. Use constants such as `ids.FIREBALL` or printed card IDs. For
  example, `lookup("CS2_029")` and `lookup("CORE_CS2_029")` resolve to the
  same Classic definition. `CARDS` maps canonical IDs to immutable definitions.
- All nine original classes and all 382 Classic collectibles are available
  for constructed play.
- `Game(deck_a, deck_b, first_player_id=0, seed=None)` deals and waits for
  mulligans. Seat 0 starts by default. An omitted seed generates a fresh
  unsigned 64-bit `game.seed`. To reproduce a match, use the same ordered
  decks, starting seat and seed, then submit the same actions in order.
- `Game.new_game(deck_ids=(...), hero_ids=(...), hero_power_ids=(...), ...)`
  accepts explicit pairs of decks and loadouts for custom matches. It bypasses
  constructed restrictions. For example, a Mage loadout uses `"HERO_MAGE"`
  and `"HP_MAGE_FIREBLAST"`.

## Take a turn

Read `game.decision_player_id` for the seat that needs to act. This can
differ from `game.active_player_id` during the mulligan. Obtain concrete moves
with `game.legal_actions()`. Each dictionary is a complete, JSON-serializable
input to `game.step(move)`. The engine also accepts an `Action` or a compact
dictionary omitting fields with default values.

| Action type | Fields in addition to `type` and `player_id` |
| --- | --- |
| `mulligan` | `choices` lists the entity IDs to replace. Empty keeps all. The second submission begins play. |
| `play_card` | `source` selects the hand card. Use the offered `target`, `position` and Choose One `choice` when present. |
| `attack` | `source` is the attacking character and `target` is the defender. Heroes attack with their own ID. |
| `hero_power` | `source` is the power and `target` is the selected character if required. |
| `tracking_choice` | `source` selects one of the offered cards. Other plays wait until this is resolved. |
| `end_turn` | No extra fields. End and start triggers, refresh and draw resolve automatically. |
| `concede` | Either seat can concede before completion. This action is separate from the offered moves. |

Player IDs are **0 and 1**. The snapshot uses **"1" and "2"** as `players`
keys and counts `controller` values from 1. Actions use integer `entity_id`
values, with 0 for no target. The string `card_id` identifies the printed
definition and `instance_id` identifies a physical card in the event log.
A minion's action `position` is a zero-based insertion index. Omitting it
appends the minion. The resulting `zone_position` starts at 1.

Invalid actions raise `IllegalAction` before any rules or randomness run.
Check `game.game_over` before requesting another decision. A completed game
has a `winner_id` of 0 or 1, or `None` for a tie. During play `winner_id` is
also `None`.

## Read a position and events

- `game.view(player_id)` returns a detached player view. It excludes both
  decks, removed cards, opposing hands and Secrets, and the opponent's private
  Tracking choices and discards. It includes zone counts and the viewer's
  available moves.
- `game.snapshot()` returns a detached, full gameplay projection including
  hidden cards and deck order. It is for the match owner. It does not contain
  all internal timers, enchantments or random state needed to resume a game.
- `game.step(move)` returns the core fatigue and discard events for one
  action. An empty list is normal. `game.step(move, detailed=True)` also
  reports the action, overdraws, net health changes, lost Divine Shields
  and minion deaths. This log summarizes the before and after positions.
  A plain `Game` keeps no running history. Use `RecordedGame` to save a replay.

Use `game.view(player_id)` to share a position with a player. Keep the seed,
full snapshot and detailed events private because they can reveal hidden
cards. The `start_game` shortcut skips both mulligans and is never offered
to a player.

## Record and export a match

`RecordedGame` accepts the same decks and actions as `Game`. It keeps each
accepted move in memory. Call `save` after the match ends to create a compact
`.hcr` file. This example plays a complete game using two legal neutral decks.

```python
import random

from classic import CARDS, Deck, RecordedGame

neutral = sorted(
    card.card_id for card in CARDS.values()
    if card.collectible and card.card_class == "NEUTRAL"
)
game = RecordedGame(
    Deck("Mage", neutral[:30]),
    Deck("Warrior", neutral[-30:]),
    seed=42,
    names=("Alice", "Bob"),
)
rng = random.Random(7)
while not game.game_over:
    game.step(rng.choice(game.legal_actions()))
game.save("match.hcr")
```

Convert the match to [HSReplay 1.8 XML](https://github.com/HearthSim/hsreplay-xml/blob/master/hsreplay.dtd)
using either command. Both require a new output path.

```sh
hearthic-replay match.hcr match.hsreplay.xml
# Equivalent from a source checkout
python3 -m classic.hsreplay match.hcr match.hsreplay.xml
```

The same operations work without writing files.

```python
from classic import hsreplay, replay

data = game.to_bytes()
record = replay.loads(data)
xml_bytes = hsreplay.to_xml(record)
assert xml_bytes == hsreplay.to_xml(game.record())
```

- **Timing.** The default clock records UTC Unix milliseconds. For a supplied
  timeline, set `created_ms` on construction and pass `at_ms` to each `step`.
  Equal timestamps are allowed. Earlier timestamps and illegal actions are
  rejected before recording. Synchronous effects share their action's time.
- **Storage.** HCR version 1 stores ordered decks, heroes and powers, player
  names, the starting seat, seed, rules and shuffle versions, timed actions,
  match ID, result and a final snapshot hash. It packs IDs, choices and elapsed
  times into a checksummed zlib stream. The target is under 1,000 bytes per
  match. Long games, custom decks and extra metadata can exceed it. Keep a
  copy of the matching engine release and catalogue for later reconstruction.
- **Export.** The converter replays the moves, checks the turn count, winner
  and final hash, then emits both decks, entity changes, choices, options,
  targets, nested effects and the result. It reconstructs Hearthic gameplay.
  Client network packets and animations have no separate timestamps here.
- **Optional data.** `save`, `to_bytes` and `record` accept a `metadata` JSON
  object. Use numeric `build`, `game_type`, `scenarioID` and a two-entry
  `players` list of objects with optional `accountHi`, `accountLo`, `rank`,
  `legendRank` and `cardback` fields. The default game type is Friendly.
  Additional metadata and decision times are preserved in XML processing
  instructions named `hearthic` and `hearthic-action`.
- **Privacy.** Both formats reveal the seed, hidden cards and any supplied
  identifiers. Keep them private. Files are created exclusively, with
  owner-only permissions on Unix.

Run the standalone tests from the checkout after setting up the card data.

```sh
python3 -m unittest discover -s tests
```

## Engine structure

- [game.py](classic/game.py) owns each match. [actions.py](classic/actions.py)
  enumerates choices and validates submissions against the same rules.
- [catalogue.py](classic/catalogue.py) loads printed data.
  [model.py](classic/model.py) computes current stats from physical cards,
  enchantments and live auras.
- [state.py](classic/state.py) centralizes zone moves, damage, healing, draws
  and summons. [deaths.py](classic/deaths.py) removes each wave of casualties
  together and resolves the individual deaths in play order.
- [listeners.py](classic/listeners.py) checks that the original ability is
  still present when its turn comes. [triggers.py](classic/triggers.py)
  captures play and summon listeners before placement. A Battlecry can change
  the entering minion or summon another one before the first summon finishes.
- [play.py](classic/play.py), [combat.py](classic/combat.py) and
  [turns.py](classic/turns.py) define trigger order. [effects/](classic/effects/)
  contains individual spell and Battlecry handlers.
- [randomness.py](classic/randomness.py) owns the gameplay random stream.
  [views.py](classic/views.py) and [events.py](classic/events.py) project
  observations without driving the rules.
- [recording.py](classic/recording.py) captures matches.
  [replay.py](classic/replay.py) encodes and decodes HCR files.
  [hsreplay.py](classic/hsreplay.py) observes a fresh simulation and emits
  the XML using the entity tags in [hsentities.py](classic/hsentities.py).

## Card data and licence

The engine code and documentation are available under the [MIT licence](LICENSE).
Hearthstone and its game content belong to Blizzard Entertainment. The MIT
licence does not grant rights to third-party data or trademarks.

The repository and Python packages exclude the card catalogue.
[`hearthic_data`](hearthic_data.py) downloads the English card records from
[HearthstoneJSON](https://hearthstonejson.com/), verifies the SHA-256 digest
and extracts the fields used for simulation. It applies Classic rules
corrections and maps alternate card IDs to their Classic equivalents.
The local file lives under `~/.cache/hearthic-engine/`. To choose another
directory, set `HEARTHIC_DATA_DIR` for both setup and simulation.

For offline setup, save a copy of the
[English card data](https://api.hearthstonejson.com/v1/233275/enUS/cards.json)
and pass the unmodified file to the setup tool.

```sh
python3 -m hearthic_data --source /path/to/cards.json
```
