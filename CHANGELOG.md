# Changelog

All notable changes to LootForge are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.1.0] - 2026-12-24

### Added

- **The Shrine shows what you open.** Champion Capsules (and eggs) and orbs
  get their own containers next to the Hextech Chest: a banded capsule whose
  top pops off and spins away, and a golden orb whose plates burst apart while
  its crystal ring turns into a portal and the crystal heart rises. The
  container now materializes on the pedestal at the end of the flight in.
- **The Foundry**, the new reroll: a scene rendered in Blender. Your three
  shards drop into three cauldrons, the molten gold runs down channels carved
  into a great stone, joins into one and pours into a card-shaped mould on the
  anvil. Then you forge it - every click brings a giant drop hammer down on the
  still-glowing card and lifts the rarity one step. The last strike cracks the
  mould and the new skin rises out of it. Without WebGL2 the old altar still
  plays.
- **A dive into the scene.** Opening a chest, rerolling, unlocking or buying
  in the Mythic Shop no longer cuts straight to 3D: a circle of runes draws
  itself round your click, the app breaks into pieces that fly off into the
  depth, and the circle opens onto the scene. When you close it the pieces fly
  back into place. Fast mode keeps the quick gate.
- **A new unlock.** Unlocking a shard or buying in the Mythic Shop needs no
  clicking: the card lies in pieces over the shrine's circle, the pieces with
  the real artwork spiral in and click together, the cracks blaze in the
  rarity colour and heal in a flash, and the finished card is left floating.
- **The Forge behind the app.** While LootForge looks for the client, the three
  rings of a hextech astrolabe turn restlessly round a floating crystal. When it
  connects they lock into one emblem, the crystal flares, a shockwave runs over
  the floor and the app rises out of it. The forge stays dimmed behind the app
  and pauses while a chest opens. It can be turned off in Settings.
- **Own window.** LootForge opens as an app window without the address bar
  and tabs (Chrome / Edge app mode, no extra download). It uses your default
  browser when that is Chrome, Edge, Brave or Vivaldi, otherwise Edge.
  `LOOTFORGE_WINDOW=0` opens a normal tab instead.
- **The Shrine**, the new default way to open chests: a scene rendered in
  Blender that you play with - fly into a night shrine, spin the hovering chest
  with the mouse, click to charge it up through the rarities until its veins and
  the floor blaze, click again and the lid blows off; the cards rise with the
  camera while the shrine sinks into the dark, and turn one by one, the rarest
  last. Click a skin card to see its details. The reels stay as the second
  style in Settings, with previews on the test chest.
- **3D reveals**, all in plain CSS: the roulette runs on a real drum that winds
  back before it spins, a grid floor rushes along under the scene, the whole
  scene leans towards the mouse, cascade cards are dealt out of the depth and
  arc towards you as they turn, the unlock card spins like a coin through tilted
  orbits, and reroll shards circle the core in a tilted 3D orbit.
- **Challenges** tab: your challenge progress read from the client, with
  category totals and a searchable list (in progress, maxed out, with a title).
- **Title goals** for *ARAM God* and *Arena God*: how many points or champions
  are missing, the closest level-ups that bring ARAM Authority points (and which
  of them would be enough), and the champions still missing for champion
  challenges such as *All Random All Champions*.

### Fixed

- Blue Essence from chests and capsules showed up as "champion" in the drops
  summary; currencies now always carry their proper names.
- Chests the client leaves unnamed now show their real name and artwork:
  *Champion Capsule* and *Glorious Champion Capsule* instead of "128" and
  "129", and the Hextech Chest gets its picture. Names and images of other
  unnamed chests come from the client's game data.

### Changed

- **New sound.** Every effect was redone: a reverb of a big stone hall, stereo,
  crystal bells, layered impacts and build-ups, chords that get brighter with
  the rarity, and a quiet ambience with wind in the Shrine that answers how
  fast you spin the chest.

- Turning fast mode off yourself now gives the full animations even when the
  system asks for reduced motion.

## [1.0.0] - 2026-09-17

First public release.

### Added

- **Chests**: open one, all of a kind, or everything at once. *Open all* shows
  its progress and can be stopped after the current batch. Key fragments can be
  forged into keys.
- **Cinematic reveals**: the rarity shows first (official gem and colour), then
  the item. One chest gets a roulette, 2–5 get stacked reels, 6+ get a card
  cascade, and a summary of everything you got comes at the end.
- **Unlock and reroll ceremonies** with the full splash art at full size,
  plus synthesized sound effects and a fast mode.
- **Skin and champion shards**: shards and permanents grouped separately,
  *OWNED* ribbons, search, rarity and ownership filters, sorting.
- **Starred shards**: protected from clean up, *Select all* and reroll
  suggestions.
- **Clean up**: rule-based bulk disenchanting that always keeps one copy of
  extra shards.
- **Skin details**: uncropped splash art, chromas, your other skins for that
  champion and video previews by SkinSpotlights (optional YouTube Data API key).
- **Mythic Shop** with current rotations and purchasing (experimental), skin and
  chroma previews, and a warning when a chroma belongs to a skin you don't own.
- **Collection**: skins, champions, chromas, emotes, icons, wards and Nexus
  Finishers with completion percentages.
- **Stats**: chests opened, rarity distribution, essence gained and spent,
  history and JSON export.
- **Live updates**, new-loot notifications and wallet change highlights.
- **Settings**: YouTube key, optional test items, update check.
- Remembers your last tab, filters and collection view.
- `LootForge.exe`: runs without installing Node.js and without a console window;
  it quits by itself after its browser tab is closed.
- Connection screen that waits for the League client and greets you once connected.
- App icon in the browser tab.
- Update check: tells you when a newer release is available on GitHub, with a
  Check now button in Settings. It never downloads or installs anything by itself.

[Unreleased]: https://github.com/Viktoooooor/LootForge/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/Viktoooooor/LootForge/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Viktoooooor/LootForge/releases/tag/v1.0.0
