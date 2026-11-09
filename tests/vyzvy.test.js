'use strict';

/*
 * Challenges: the path to a title (ARAM God = a capstone with points, Arena God
 * = a champion list), the list with filters and how it is rendered. The maths
 * runs on made-up data without a client; the live part checks the server's
 * summary and the points model against the real client.
 */

const { createEnv, clientStatus, suite, sleep, BASE } = require('./harness');

const t = suite('vyzvy');

const th = (level, value, points, title) => ({ level, value, points, ...(title ? { title } : {}) });

// a tree like ARAM Authority: root <- two groups <- leaves
function fakeData() {
  const leaf = (id, parentId, level, value, thresholds, extra = {}) => ({
    id, name: `Leaf ${id}`, desc: 'd', category: 'IMAGINATION', parentId, children: [], capstone: false,
    level, value, points: (thresholds.find((x) => x.level === level) || {}).points || 0,
    percentile: 10, reverse: false, retired: false, modes: [], icon: '', thresholds, ...extra,
  });
  const T = [th('IRON', 10, 5), th('BRONZE', 20, 10), th('SILVER', 40, 15)];
  const leaves = [
    leaf(11, 10, 'IRON', 18, T),      // 80 % to bronze, +5
    leaf(12, 10, 'SILVER', 99, T),    // maxed out
    leaf(13, 10, 'IRON', 11, T),      // 10 %
    leaf(21, 20, 'BRONZE', 39, T, { champions: [1, 2] }),   // 95 %, champion list
    leaf(22, 20, 'IRON', 19, T, { retired: true }),          // retired - never part of the plan
  ];
  // group 10: children 5+15+5 = 25; GOLD at 25, PLATINUM at 30 -> leaf 11 levels the group up
  const g1 = { ...leaf(10, 1, 'GOLD', 25, [th('GOLD', 25, 20), th('PLATINUM', 30, 40)]), capstone: true, children: [11, 12, 13] };
  const g2 = { ...leaf(20, 1, 'IRON', 15, [th('IRON', 10, 5), th('BRONZE', 50, 10)]), capstone: true, children: [21, 22] };
  const root = { ...leaf(1, 0, 'IRON', 25 + 15 + 20 + 5, [th('IRON', 10, 5), th('MASTER', 100, 100, 'ARAM God')]), capstone: true, children: [10, 20], name: 'ARAM Authority' };
  const arena = leaf(30, 0, 'MASTER', 3, [th('IRON', 1, 5), th('MASTER', 3, 100, 'Arena God')], { champions: [1, 3, 4], name: 'Adapt to All Situations', category: 'LEGACY' });
  return {
    summary: { level: 'DIAMOND', points: 1234, untilNext: 50, percentile: 4, title: '', categories: [{ category: 'IMAGINATION', level: 'GOLD', current: 10, max: 100, percentile: 3 }] },
    challenges: [root, g1, g2, ...leaves, arena],
    championNames: { 1: 'Annie', 2: 'Olaf', 3: 'Galio', 4: 'Twisted Fate', 5: 'Xin Zhao' },
  };
}

(async () => {
  // the live data before createEnv - it replaces fetch and the timers
  const status = await clientStatus();
  let res = null;
  let raw = '';
  if (status.client) { res = await fetch(BASE + '/api/challenges'); raw = await res.text(); }

  const env = createEnv();
  const app = env.load(['reel.js', 'simulator.js', 'app.js'], [
    'state', 'titleGoal', 'challengeItems', 'challengeProgress', 'levelForValue', 'renderChallenges',
    'setChallengeFilter', 'switchTab', 'saveUi',
  ]);
  const $ = env.pick;
  await sleep(50);

  t.section('ARAM God: body z kapstounu');
  const data = fakeData();
  const aram = app.titleGoal(data, 'ARAM God');
  t.ok(aram && aram.ch.id === 1 && aram.target === 100 && !aram.earned, 'titul najde podle odmeny v prahu, ne podle jmena');
  t.ok(aram.missing === 100 - 65, `chybi ${aram.missing} bodu`);
  const ids = aram.steps.map((s) => s.ch.id);
  t.ok(!ids.includes(12) && !ids.includes(22), 'bez vymaxovanych a vyrazenych vyzev');
  t.ok(!ids.includes(10) && !ids.includes(20), 'skupiny nejsou kroky, jen jejich listy');
  t.ok(ids.join(',') === '21,11,13', `serazene od nejblizsiho postupu (${ids.join(',')})`);
  const s11 = aram.steps.find((s) => s.ch.id === 11);
  t.ok(s11.gain === 5 + 20 && s11.groupGain === 20, 'postup listu, ktery zvedne i skupinu, pocita body skupiny');
  const s13 = aram.steps.find((s) => s.ch.id === 13);
  t.ok(s13.gain === 5 + 20 && s13.remaining === 9, 'zbyva do dalsi urovne');
  t.ok(aram.steps.find((s) => s.ch.id === 21).champions.map((c) => c.name).join(',') === 'Galio,Twisted Fate,Xin Zhao', 'u sampionske vyzvy chybejici sampioni podle abecedy');
  t.ok(aram.steps.filter((s) => s.needed).map((s) => s.ch.id).join(',') === '21,11,13', 'oznaci jen tolik nejblizsich, kolik na titul staci');
  t.ok(app.levelForValue(data.challenges[1], 30) === 'PLATINUM' && app.levelForValue(data.challenges[1], 3) === 'NONE', 'uroven podle hodnoty');

  t.section('Arena God: sampioni');
  const arena = app.titleGoal(data, 'Arena God');
  t.ok(arena.earned && arena.missing === 0 && !arena.steps.length, 'ziskany titul nic nechybi');
  t.ok(arena.champions.map((c) => c.id).join(',') === '2,5', 'chybejici sampioni = vsichni krome splnenych');
  t.ok(app.titleGoal(data, 'Nonexistent') === null, 'neznamy titul = null, ne pad');

  t.section('vykresleni');
  app.state.challenges.data = data;
  app.state.challenges.loadedAt = Date.now();
  app.switchTab('challenges');
  const goals = $('#ch-goals').innerHTML;
  t.ok((goals.match(/class="goal[ "]/g) || []).length === 2, 'dve karty titulu');
  t.ok(/ARAM God/.test(goals) && /35<\/b><em>points to go/.test(goals), 'ARAM God: kolik bodu chybi');
  t.ok(/is-earned/.test(goals) && /Earned/.test(goals), 'Arena God: ziskano');
  t.ok((goals.match(/goal-step is-needed/g) || []).length === 3, 'oznacene kroky');
  t.ok(/champion-icons\/5\.png/.test(goals), 'ikony chybejicich sampionu');
  t.ok(/1,234/.test($('#ch-summary').innerHTML), 'souhrn bodu v en-US');

  const rows = () => ($('#grid-challenges').innerHTML.match(/class="ch-row/g) || []).length;
  t.ok(rows() === 6, `vychozi filtr: jen rozpracovane i se skupinami (${rows()})`);
  app.setChallengeFilter('status', 'done');
  t.ok(rows() === 2, `jen vymaxovane (${rows()})`);
  app.setChallengeFilter('status', 'titles');
  t.ok(rows() === 2 && /&ldquo;Arena God&rdquo;/.test($('#grid-challenges').innerHTML), 'jen s titulem');
  app.setChallengeFilter('status', 'all');
  app.setChallengeFilter('q', 'adapt');
  t.ok(rows() === 1, 'hledani');
  app.setChallengeFilter('q', '');
  app.setChallengeFilter('cat', 'LEGACY');
  t.ok(rows() === 1, 'kategorie');
  const ui = JSON.parse(env.mem['lootforge.ui']);
  t.ok(ui.tab === 'challenges' && ui.challenges.cat === 'LEGACY' && ui.challenges.status === 'all', 'filtry se pamatuji');
  t.ok(!env.posts.length, 'zadny POST - tab jen cte');

  t.section('zive proti klientovi');
  if (!status.client) t.skip('zbytek potrebuje bezici server a prihlaseneho klienta');
  if (res.status === 404) t.skip('server bezi ve starsi verzi - restartuj node server.js');
  const live = JSON.parse(raw);
  t.ok(res.ok && live.challenges.length > 100, `GET /api/challenges: ${live.challenges.length} vyzev, ${Math.round(raw.length / 1024)} kB`);
  t.ok(raw.length < 600000, 'do prohlizece jde prehled, ne 2 MB z klienta');
  t.ok(!/friendsAtLevels|"friends"/.test(raw), 'bez seznamu pratel');

  const byId = new Map(live.challenges.map((c) => [c.id, c]));
  const auth = live.challenges.find((c) => c.thresholds.some((x) => x.title === 'ARAM God'));
  t.ok(auth && auth.capstone, `ARAM God dava kapstoun ${auth && auth.name}`);
  if (auth) {
    // the points model the plan relies on: capstone = sum of children's pointsAwarded (+ the groups' own)
    const sum = (node) => node.children.reduce((s, id) => {
      const c = byId.get(id);
      if (!c) return s;
      return s + (c.capstone && c.children.length ? sum(c) + c.points : c.points);
    }, 0);
    t.ok(sum(auth) === auth.value, `body ARAM Authority sedi s modelem (${sum(auth)} = ${auth.value})`);
  }
  const arenaLive = live.challenges.find((c) => c.thresholds.some((x) => x.title === 'Arena God'));
  t.ok(arenaLive && Array.isArray(arenaLive.champions), `Arena God dava ${arenaLive && arenaLive.name} se seznamem sampionu`);
  t.ok(Object.keys(live.championNames).every((id) => id < 1000), 'sampioni bez Jade');
  t.ok(live.challenges.filter((c) => c.icon).every((c) => c.icon.startsWith("/lol-game-data/assets/")), 'ikony jen z hernich assetu (jdou pres proxy)');

  t.done();
})().catch((err) => t.crash(err));
