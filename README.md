# Hearthic Engine

Hearthic Engine is a headless Python simulator for Hearthstone Classic. Use it
to test card interactions, reproduce a sequence of moves or compare strategies
in offline AI experiments.

**Hearthic Engine is not intended to replace [Hearthstone](https://hearthstone.blizzard.com/).**
This repository provides a Python API. It includes no graphical user interface
(GUI), game client, multiplayer server, artwork or audio. The simulator never
connects to the official client or Blizzard's game servers.

Hearthic is an independent fan project. Blizzard Entertainment has no
affiliation with this project and does not endorse it.

## Run a simulation

Use Python 3.10 or later. From a source checkout, run the following commands
with the Python standard library alone.

```sh
python3 -m hearthic_data
python3 -m examples.opening
python3 -m unittest discover -s tests
```

The first command prepares the [local card data](#card-data-and-licence) once.
The example and tests then run offline. The [example](examples/opening.py)
prints a board containing Mana Wyrm after the first turn. Its two deck lists
come from the source checkout.

To use the engine in another project, run `python3 -m pip install .` in a
virtual environment. The installed package includes `classic` and the
`hearthic_data` setup tool. Both the checkout and the package use the same
local data.

## Inspect an opening turn

This example uses the decks in the checkout. The seed fixes the opening hands
and lets a test reproduce the same play.

```python
from classic import Action, Game, ids
from examples.opening import MAGE, WARRIOR

game = Game(MAGE, WARRIOR, seed=42)
game.step(Action("mulligan", 0))  # Keep the opening hand.
game.step(Action("mulligan", 1))

view = game.view(0)
hand = view["players"]["1"]["hand"]
wyrm = next(card for card in hand if card["card_id"] == ids.MANA_WYRM)
play = next(move for move in view["legal_actions"] if move["source"] == wyrm["entity_id"])
events = game.step(play, detailed=True)
assert events[0]["type"] == "CARD_PLAYED"
game.step(Action("end_turn", 0))
assert game.decision_player_id == 1
```

## Start a match

- `Deck("Mage", card_ids)` validates class, availability, 30 cards and copy
  limits. Use constants such as `ids.FIREBALL` or printed card IDs. For
  example, `lookup("CS2_029")` and `lookup("CORE_CS2_029")` resolve to the
  same Classic definition. `CARDS` maps canonical IDs to immutable definitions.
- All nine original classes are supported. Of 382 collectibles, 380 are
  available for constructed play. `BANNED` contains Gelbin Mekkatorque and
  Elite Tauren Chieftain.
- `Game(deck_a, deck_b, first_player_id=0, seed=None)` deals and waits for
  mulligans. Seat 0 starts by default. An omitted seed generates a fresh
  unsigned 64-bit `game.seed`. To reproduce a match, keep both ordered deck
  lists, the starting seat, the seed, the rules and shuffle versions, and the
  sequence of accepted actions.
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

Player IDs are **0 and 1**. The snapshot's `players` keys are **"1" and "2"**
and `controller` numbers are one-based for compatibility. Actions refer to the
integer `entity_id`, with 0 for no target. The string `card_id` identifies the
printed definition and `instance_id` identifies a physical card in the event
log. A minion's action `position` is a zero-based insertion index. Omitting it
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
  The engine keeps no running match history.

When comparing strategies, give each agent only its own view. Keep the seed,
full snapshot and event log with the experiment runner to avoid revealing
hidden information. The `start_game` shortcut skips both mulligans and is
never offered to a player.

## Working on the rules

The current engine uses Hearthic rules v9 and opening shuffle v2.
Pass `rules_version=8` when restoring a v8 match to reproduce its Enrage
timing. New matches grant Enrage as soon as damage lands, even when the hit
would be lethal. Earlier versions, forced replay outcomes, search and
hidden-card inference are outside this package.

- [game.py](classic/game.py) owns each match. [actions.py](classic/actions.py)
  enumerates choices and validates submissions against the same rules.
- [catalogue.py](classic/catalogue.py) loads printed data.
  [model.py](classic/model.py) computes current stats from physical cards,
  enchantments and live auras.
- [state.py](classic/state.py) centralizes zone moves, damage, healing, draws
  and summons. [deaths.py](classic/deaths.py) processes simultaneous deaths.
- [play.py](classic/play.py), [combat.py](classic/combat.py) and
  [turns.py](classic/turns.py) define trigger order. [effects/](classic/effects/)
  contains individual spell and Battlecry handlers.
- [randomness.py](classic/randomness.py) owns the gameplay random stream.
  [views.py](classic/views.py) and [events.py](classic/events.py) project
  observations without driving the rules.

For a new targeted spell, update the data conversion and ID, specify its
target group in `actions.py`, then register a handler with `@targeted` in
`effects/targeted.py`. Use the shared state operations for effects and
`state.rng` for random choices. Add a small interaction test in
[tests/test_rules.py](tests/test_rules.py). Public API examples and match
tests live in [tests/test_game.py](tests/test_game.py).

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

For offline setup, supply an unchanged copy of
[build 233275, enUS](https://api.hearthstonejson.com/v1/233275/enUS/cards.json).

```sh
python3 -m hearthic_data --source /path/to/cards.json
```
