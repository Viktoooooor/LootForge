'use strict';

/*
 * Controls and the shell around the reveal: the gate opening and closing, the
 * scroll lock, the keys and which animation is picked for how much dropped.
 * The client is not needed.
 */

const { createEnv, suite, sleep } = require('./harness');

const t = suite('ovladani');
const env = createEnv();
const app = env.load(['reel.js', 'simulator.js', 'app.js'],
  ['state', 'showReveal', 'closeReveal', 'revealDrops', 'containerOf']);
const $ = env.pick;
const Reel = globalThis.Reel;
const drop = (name, rarity) => ({ name, img: `/lcu/${name}.jpg`, rarity: rarity || 'DEFAULT', count: 1, type: 'SKIN_RENTAL' });

(async () => {
  env.mem['lootforge.fast'] = '1';

  t.section('brana a zamek rolovani');
  t.ok($('#reveal').hidden && $('#modal').hidden, 'na startu je odhaleni i potvrzeni schovane');
  app.showReveal('test');
  t.ok(!$('#reveal').hidden && $('#reveal').classList.contains('is-entering'), 'otevreni rozjede branu');
  t.ok(document.body.classList.contains('reveal-open'), 'pozadi se pod odhalenim neroluje');
  await sleep(1000);
  t.ok(!$('#reveal').classList.contains('is-entering'), 'po dojeti se trida uklidi');

  $('#reveal-close').hidden = false;
  app.closeReveal();
  t.ok(!$('#reveal').hidden && $('#reveal').classList.contains('is-leaving'), 'zavreni nejdriv prehraje branu');
  await sleep(450);
  t.ok($('#reveal').hidden && !$('#reveal').classList.contains('is-leaving'), 'pak se schova');
  t.ok(!document.body.classList.contains('reveal-open'), 'rolovani se vrati');
  app.closeReveal();
  await sleep(450);
  t.ok($('#reveal').hidden, 'dvoji zavreni neublizi');

  t.section('klavesy');
  app.showReveal('klavesy');
  $('#reveal-close').hidden = true;
  let skipped = false;
  const realSkip = Reel.skip;
  Reel.skip = () => { skipped = true; realSkip(); };
  env.press('Escape');
  t.ok(skipped && !$('#reveal').hidden, 'Esc behem animace preskoci, nezavre');
  Reel.skip = realSkip;
  $('#reveal-close').hidden = false;
  env.press(' ');
  await sleep(450);
  t.ok($('#reveal').hidden, 'mezernik po dojeti zavre');

  $('#modal').hidden = false;
  let cancel = 0; let confirm = 0;
  env.autoConfirm = false;
  $('#modal-cancel').onclick = () => cancel++;
  $('#modal-ok').onclick = () => confirm++;
  env.press('Escape'); env.press('Enter');
  t.ok(cancel === 1 && confirm === 1, 'v potvrzeni: Esc zrusi, Enter potvrdi');
  $('#modal').hidden = true;

  t.section('rezim odhaleni podle poctu odmen');
  // which animation ran - with several items a summary replaces it afterwards
  let called = '';
  for (const fn of ['play', 'playMulti', 'cascade', 'unlock', 'reroll', 'shrine']) {
    const real = Reel[fn];
    Reel[fn] = (...args) => { called = fn; return real(...args); };
  }
  const cases = [
    ['1 vec', 1, { reel: true }, 'play'],
    ['3 veci', 3, { reel: true }, 'playMulti'],
    ['5 veci', 5, { reel: true }, 'playMulti'],
    ['9 veci', 9, { reel: true }, 'cascade'],
    ['odemknuti', 1, { unlock: true }, 'unlock'],
    ['reroll', 1, { reroll: [drop('A'), drop('B'), drop('C')] }, 'reroll'],
  ];
  for (const [label, n, opts, expected] of cases) {
    called = '';
    app.showReveal(label);
    const drops = Array.from({ length: n }, (_, i) => drop('Vec' + i, i === 1 ? 'EPIC' : 'DEFAULT'));
    await app.revealDrops(drops, label, opts);
    t.ok(called === expected && $('#reveal').classList.contains('is-cinematic'), `${label} -> ${called}`);
  }

  // the opening style from Settings: chests only - unlocking and rerolling keep their ceremonies
  const fastBefore = env.mem['lootforge.fast'];
  env.mem['lootforge.fast'] = '1';
  for (const [style, n, opts, expected] of [
    ['shrine', 2, { reel: true }, 'playMulti'],   // no video in the tests -> the reels
    ['reels', 1, { reel: true }, 'play'],
    ['reels', 9, { reel: true }, 'cascade'],
    ['shrine', 1, { unlock: true }, 'unlock'],
    ['shrine', 1, { reroll: [drop('A'), drop('B'), drop('C')] }, 'reroll'],
    ['vault', 1, { reel: true }, 'play'],          // stara volba -> svatyne -> bez videa bubny
    ['nesmysl', 1, { reel: true }, 'play'],
  ]) {
    called = '';
    env.mem['lootforge.revealStyle'] = style;
    app.showReveal(style);
    const drops = Array.from({ length: n }, (_, i) => drop('Vec' + i, i === 1 ? 'EPIC' : 'DEFAULT'));
    const run = app.revealDrops(drops, style, opts);
    await run;
    t.ok(called === expected, `styl ${style}, ${Object.keys(opts)[0]} -> ${called}`);
  }
  // svatyne dostane nadobu podle otevrene veci (truhla / kapsle / orb)
  let gotContainer = null;
  const realShrine = Reel.shrine;
  Reel.shrine = (d, f, h, container) => { gotContainer = container; return Reel.play(d[0], f, h); };
  env.mem['lootforge.revealStyle'] = 'shrine';
  app.showReveal('nadoba');
  await app.revealDrops([drop('Vec')], 'nadoba', { reel: true, container: 'orb' });
  t.ok(gotContainer === 'orb', `svatyne dostane nadobu z revealDrops (${gotContainer})`);
  Reel.shrine = realShrine;
  delete env.mem['lootforge.revealStyle'];
  if (fastBefore === undefined) delete env.mem['lootforge.fast']; else env.mem['lootforge.fast'] = fastBefore;
  const kinds = [
    [{ lootId: 'CHEST_generic', itemDesc: 'Hextech Chest' }, 'chest'],
    [{ lootId: 'CHEST_128' }, 'capsule'],
    [{ lootId: 'CHEST_129' }, 'capsule'],
    [{ lootId: 'CHEST_9001', itemDesc: 'Prestige Orb' }, 'orb'],
    [{ lootId: 'CHEST_9002', itemDesc: 'Little Legend Egg' }, 'capsule'],
    [{ lootId: 'CHEST_9003', itemDesc: 'Masterwork Chest' }, 'chest'],
  ];
  t.ok(kinds.every(([item, want]) => app.containerOf(item) === want),
    'nadoba podle bedny: ' + kinds.map(([item]) => `${item.itemDesc || item.lootId} ${app.containerOf(item)}`).join(', '));

  t.section('souhrn');
  // one item: no summary, just the banner
  app.showReveal('jedna');
  await app.revealDrops([drop('Samotna', 'EPIC')], 'jedna', { reel: true });
  let html = $('#reveal-cards').innerHTML + $('#reveal-cards').children.map((c) => c.innerHTML).join('');
  t.ok(!/class="summary"/.test(html) && /reel-win-name/.test(html), 'jedna vec = cedule, bez souhrnu');

  // several items: a summary with merging, totals and ordering
  const mixed = [
    { name: 'Orange Essence', img: '/lcu/oe.png', icon: true, rarity: 'DEFAULT', count: 270, type: 'CURRENCY' },
    { name: 'Star Guardian Kaisa', img: '/lcu/k.jpg', rarity: 'LEGENDARY', count: 1, type: 'SKIN_RENTAL' },
    { name: 'Orange Essence', img: '/lcu/oe.png', icon: true, rarity: 'DEFAULT', count: 150, type: 'CURRENCY' },
    { name: 'Annie', img: '/lcu/a.jpg', rarity: 'DEFAULT', count: 1, type: 'CHAMPION_RENTAL' },
    { name: 'Dawnbringer Renekton', img: '/lcu/r.jpg', rarity: 'EPIC', count: 1, type: 'SKIN_RENTAL' },
    { name: 'Bez obrazku', img: '', rarity: 'EPIC', count: 1, type: 'SKIN_RENTAL' },
  ];
  app.showReveal('souhrn');
  await app.revealDrops(mixed, 'souhrn', { reel: true });
  const host = $('#reveal-cards').children[0];
  html = host ? host.innerHTML : '';
  t.ok(/class="summary"/.test(html), 'vic veci = souhrn misto animace');
  t.ok(/YOUR DROPS/.test(html) && /6 items/.test(html), 'nadpis a pocet');
  t.ok(/3 skin shards/.test(html) && /1 champion shard</.test(html), 'soucty podle druhu (jednotne a mnozne cislo)');
  t.ok(/\+420 orange essence/.test(html), 'stejna esence z vice beden se secte (270 + 150)');
  const order = [...html.matchAll(/sum-card rare-(\w+)/g)].map((m) => m[1]);
  t.ok(order[0] === 'LEGENDARY' && order.indexOf('DEFAULT') > order.lastIndexOf('EPIC'), `serazene od nejvzacnejsiho: ${order.join(' > ')}`);
  t.ok((html.match(/sum-card /g) || []).length === 5, 'esence slouceny do jedne karty (5 karet ze 6 dropu)');
  t.ok(/sum-card rare-LEGENDARY is-top/.test(html), 'nejlepsi kus vyzdvizeny');
  t.ok(/rarity-gem-icons\/legendary\.png/.test(html), 'u vzacnych drahokam rarity');
  t.ok(/sum-glyph/.test(html), 'polozka bez obrazku nerozbije kartu');
  t.ok(!$('#reveal-close').hidden, 'po souhrnu jde odhaleni zavrit');

  app.showReveal('rozlozeni');
  await app.revealDrops([drop('Esence'), drop('Esence2')], 'rozlozeni');
  t.ok(!$('#reveal').classList.contains('is-cinematic'), 'rozlozeni bez animace, uzky sloupec');

  t.done();
})().catch(t.crash);
