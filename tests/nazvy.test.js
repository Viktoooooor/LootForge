'use strict';

/*
 * Names and images of loot the client leaves empty: no itemDesc or
 * localizedName, and an image only under /fe/... (404 from the LCU). The
 * Hextech Chest gets them from loot.json via /api/loot-meta, the level-up
 * capsules (CHEST_128/129, not in loot.json) from LOOT_NAMES and LOOT_ART.
 */

const { createEnv, clientStatus, suite, sleep, BASE } = require('./harness');

const t = suite('nazvy');

const bare = (lootId, storeItemId) => ({
  lootId, lootName: lootId, itemDesc: '', localizedName: '', type: 'CHEST', displayCategories: 'CHEST',
  tilePath: `/fe/lol-loot/assets/loot_item_icons/${lootId.toLowerCase()}.png`, storeItemId, count: 1,
});

(async () => {
  // the live data before createEnv - it replaces fetch
  const status = await clientStatus();
  let meta = null;
  let metaRaw = '';
  if (status.client) {
    const res = await fetch(BASE + '/api/loot-meta');
    if (res.ok) { metaRaw = await res.text(); meta = JSON.parse(metaRaw); }
  }

  const env = createEnv();
  const app = env.load(['reel.js', 'simulator.js', 'app.js'], ['state', 'nameOf', 'imgUrl', 'isIcon']);
  await sleep(50);

  t.section('bez dat ze serveru');
  app.state.lootMeta = {};
  t.ok(app.nameOf(bare('CHEST_128', 128)) === 'Champion Capsule', 'CHEST_128 = Champion Capsule (ne "128")');
  t.ok(app.nameOf(bare('CHEST_129', 129)) === 'Glorious Champion Capsule', 'CHEST_129 = Glorious Champion Capsule');
  t.ok(/champion_capsule\.png$/i.test(app.imgUrl(bare('CHEST_128'))) && /Glorious_Champion_Capsule\.png$/.test(app.imgUrl(bare('CHEST_129'))),
    'kapsle maji obrazek z hernich dat misto /fe/');
  t.ok(app.imgUrl(bare('CHEST_999')) === '', 'nezname /fe/ = zadny obrazek (ne 404)');
  t.ok(app.nameOf(bare('CHEST_999')) === '999', 'nezname bez dat = jako driv');
  t.ok(app.nameOf({ ...bare('CURRENCY_champion'), localizedName: 'champion', itemDesc: 'champion' }) === 'Blue Essence',
    'esence z bedny = Blue Essence, ne "champion" od klienta');
  t.ok(app.nameOf({ ...bare('CURRENCY_cosmetic'), localizedName: 'cosmetic' }) === 'Orange Essence', 'oranzova esence taky');
  t.ok(!app.isIcon(bare('CHEST_128')) && !app.isIcon(bare('CHEST_generic')), 'kapsle a bedny vyplni kartu jako ostatni bedny (ne male s okrajem)');

  t.section('s daty z loot.json');
  app.state.lootMeta = { CHEST_generic: { name: 'Hextech Chest', img: '/lol-game-data/assets/ASSETS/Loot/chest_generic.png' } };
  const generic = { ...bare('CHEST_generic', 1), localizedName: 'Hextech Chest' };
  t.ok(app.imgUrl(generic) === '/lcu/lol-game-data/assets/ASSETS/Loot/chest_generic.png', 'Hextech Chest: obrazek z loot.json');
  t.ok(app.nameOf(bare('CHEST_generic')) === 'Hextech Chest', 'jmeno z loot.json, kdyz ho klient neda');
  t.ok(app.nameOf({ ...bare('CHEST_generic'), localizedName: 'Klient' }) === 'Klient', 'jmeno od klienta ma prednost');
  t.ok(app.imgUrl({ ...bare('CHEST_generic'), tilePath: '/lol-game-data/assets/x.png' }) === '/lcu/lol-game-data/assets/x.png', 'funkcni obrazek od klienta ma prednost');

  t.section('zive proti klientovi');
  if (!status.client) t.skip('zbytek potrebuje bezici server a prihlaseneho klienta');
  if (!meta) t.skip('server bezi ve starsi verzi - restartuj node server.js');
  t.ok(metaRaw.length < 200000, `GET /api/loot-meta: ${Object.keys(meta).length} polozek, ${Math.round(metaRaw.length / 1024)} kB`);
  t.ok(meta.CHEST_generic && meta.CHEST_generic.name === 'Hextech Chest' && meta.CHEST_generic.img, 'Hextech Chest ma jmeno i obrazek');
  t.ok(Object.values(meta).every((m) => !m.img || m.img.startsWith('/lol-game-data/assets/')), 'obrazky jen z hernich dat (jdou pres proxy)');
  for (const p of [meta.CHEST_generic.img, '/lol-game-data/assets/ASSETS/Loot/champion_capsule.png', '/lol-game-data/assets/ASSETS/Loot/Glorious_Champion_Capsule.png']) {
    // after createEnv the harness fetch adds BASE itself
    const head = await fetch('/lcu' + p, { method: 'HEAD' }).catch(() => null);
    t.ok(head && head.ok, `obrazek se nacte: ${p.split('/').pop()}`);
  }

  t.done();
})().catch((err) => t.crash(err));
