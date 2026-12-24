/* LootForge - the full-screen reward animations.
 *
 * The mode depends on how much dropped:
 *   play()     1 item     - one big roulette across the full width
 *   playMulti()2-5 items  - that many reels, each landing a moment later
 *   cascade()  6+ items   - a grid face down, cards turning one by one
 *   unlock()   unlocking  - a ceremony, nothing spins (the result is known)
 *
 * requestAnimationFrame drives the animation (not CSS transitions), because
 * only then do I know in every frame how fast the reel is going - and the blur
 * and the sound follow from that. JS computes the tile sizes and hands them to
 * CSS through --tw/--th, so it adapts to the screen and cannot drift apart
 * from the stylesheet.
 *
 * All sound is synthesized with WebAudio; no mp3 is ever downloaded.
 */

'use strict';

// The app used to be called "Hextech Gamba" and saved under "gamba.*". Settings
// and statistics are migrated once so nobody loses them. reel.js loads first,
// so this runs before anything reads localStorage.
(function migrateStorage() {
  try {
    for (const k of ['mute', 'fast', 'history', 'stats', 'cleanup']) {
      const old = localStorage.getItem('gamba.' + k);
      if (old !== null && localStorage.getItem('lootforge.' + k) === null) localStorage.setItem('lootforge.' + k, old);
    }
  } catch (_) { /* without localStorage there is nothing to migrate */ }
})();

globalThis.Reel = (function () {

  const TILES = 58;
  const WIN_AT = 50;           // which tile the reel stops on
  const CHARGE = 750;          // ms of charging before the start
  const SPIN_BASE = 4300;      // ms of travel for the first reel
  const SPIN_STEP = 430;       // how much later each following reel lands
  const CLOSING_FROM = 0.82;   // from where the reel takes on the winner's rarity colour
  const MAX_ROWS = 5;

  const RARITY_LABEL = {
    DEFAULT: 'REWARD', EPIC: 'EPIC', LEGENDARY: 'LEGENDARY',
    MYTHIC: 'MYTHIC', ULTIMATE: 'ULTIMATE', TRANSCENDENT: 'TRANSCENDENT', EXALTED: 'EXALTED',
  };
  const RARITY_RANK = ['DEFAULT', 'EPIC', 'LEGENDARY', 'MYTHIC', 'ULTIMATE', 'TRANSCENDENT', 'EXALTED'];

  let skipRequested = false;

  /**
   * Fast mode. Six seconds per chest is great once, not for the fiftieth time.
   * Until the user picks for themselves, the system's reduce-motion setting decides.
   */
  const Motion = {
    get reduced() {
      return typeof window.matchMedia === 'function'
        && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    },
    get fast() {
      const v = localStorage.getItem('lootforge.fast');
      return v === null ? this.reduced : v === '1';
    },
    set fast(v) {
      localStorage.setItem('lootforge.fast', v ? '1' : '0');
      this.sync();
    },
    /**
     * The CSS for reduced motion switches off flashes, shaking and the 3D. When
     * the user turned fast mode off themselves, they asked for the full show -
     * the class `motion-full` on <html> lifts those CSS limits.
     */
    sync() {
      const root = typeof document !== 'undefined' && document.documentElement;
      if (root && root.classList) root.classList.toggle('motion-full', localStorage.getItem('lootforge.fast') === '0');
    },
    /** Shortens the timing when fast mode is on. */
    t(ms) { return this.fast ? Math.max(60, Math.round(ms * 0.26)) : ms; },
  };

  try { Motion.sync(); } catch (_) { /* without localStorage the defaults stay */ }

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const rank = (r) => Math.max(0, RARITY_RANK.indexOf(r || 'DEFAULT'));
  const rarityVar = (r) => `var(--r-${String(r || 'DEFAULT').toLowerCase()}, var(--r-default))`;

  /** A wait that the "Skip animation" button can cut short at any moment. */
  function wait(ms) {
    return new Promise((resolve) => {
      if (skipRequested || ms <= 0) return resolve();
      const t0 = performance.now();
      (function step() {
        const left = ms - (performance.now() - t0);
        if (skipRequested || left <= 0) return resolve();
        // polled every 40 ms for the skip, but short waits must not stretch to 40
        setTimeout(step, Math.min(40, left));
      })();
    });
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  }

  const viewport = () => ({
    w: (typeof window !== 'undefined' && window.innerWidth) || 1280,
    h: (typeof window !== 'undefined' && window.innerHeight) || 800,
  });

  // ======================================================================
  //  SOUND
  // ======================================================================

  /*
   * Zvuk je cely syntetizovany (nula souboru, nula zavislosti), ale uz ne holymi
   * oscilatory: vsechno jde pres spolecny dozvuk (konvoluce s vyrobenou odezvou
   * mistnosti), kompresor a stereo. Stavebni kameny jsou zvon (FM), dopad
   * (sinus s padajici vyskou + praskot), plocha (rozladene pily pres dolni
   * propust) a narust (sum + pily, ktere se otviraji). Hudebne vse sedi do D,
   * akordy se se vzacnosti rozjasnuji (kvinta -> dur -> maj7 -> maj9 -> lydicka).
   */
  const NOTE = (semi) => 293.66 * Math.pow(2, semi / 12);   // D4 = 0
  const CHORDS = {
    DEFAULT:      [-12, 0, 7],
    EPIC:         [-12, 0, 7, 12, 16],
    LEGENDARY:    [-12, 0, 7, 11, 16, 19],
    MYTHIC:       [-12, -5, 0, 7, 14, 16, 23],
    ULTIMATE:     [-17, -12, 0, 7, 14, 19, 23, 28],
    TRANSCENDENT: [-12, -5, 0, 7, 14, 18, 21, 26, 30],
    EXALTED:      [-17, -12, -5, 0, 7, 14, 18, 23, 26, 31],
  };
  // stoupani rarit: kazdy stupen o kus vys, od napeti (moll) k vitezstvi
  const CLIMB_STEPS = [0, 3, 7, 10, 12, 16, 19, 24];
  const SPARKLE = [12, 14, 16, 19, 21, 24, 26, 28, 31, 33];

  const Sfx = {
    ctx: null, master: null, verb: null, _noise: null,

    get enabled() { return localStorage.getItem('lootforge.mute') !== '1'; },
    set enabled(v) { localStorage.setItem('lootforge.mute', v ? '0' : '1'); },

    /** An AudioContext may only be created after a click - we always get here from one. */
    wake() {
      if (!this.enabled) return null;
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!this.ctx) {
        const ctx = new AC();
        this.ctx = ctx;
        // master: mekky kompresor (vrstvy se scitaji, nesmi to praskat) a lehce ubrane vysky
        this.master = ctx.createGain();
        this.master.gain.value = 0.8;
        const air = ctx.createBiquadFilter();
        air.type = 'lowpass';
        air.frequency.value = 12500;
        air.Q.value = 0.4;
        this.master.connect(air);
        if (ctx.createDynamicsCompressor) {
          const comp = ctx.createDynamicsCompressor();
          comp.threshold.value = -18;
          comp.knee.value = 14;
          comp.ratio.value = 4;
          comp.attack.value = 0.004;
          comp.release.value = 0.25;
          air.connect(comp).connect(ctx.destination);
        } else {
          air.connect(ctx.destination);
        }
        // dozvuk: spolecny send, basy do nej nejdou (jinak duni)
        if (ctx.createConvolver) {
          this.verb = ctx.createGain();
          const cut = ctx.createBiquadFilter();
          cut.type = 'highpass';
          cut.frequency.value = 220;
          const conv = ctx.createConvolver();
          conv.buffer = this.impulse(ctx, 3.4);
          this.verb.connect(cut).connect(conv).connect(this.master);
        }
      }
      if (this.ctx.state === 'suspended') this.ctx.resume();
      return this.ctx;
    },

    /** The room: stereo noise that decays and darkens - a big stone hall. */
    impulse(ctx, sec) {
      const len = Math.floor(ctx.sampleRate * sec);
      const buf = ctx.createBuffer(2, len, ctx.sampleRate);
      for (let ch = 0; ch < 2; ch++) {
        const d = buf.getChannelData(ch);
        let y = 0;
        for (let i = 0; i < len; i++) {
          const p = i / len;
          // cim pozdeji, tim tmavsi (jednopolova dolni propust se zavira)
          const a = 0.85 - 0.78 * p;
          y += a * ((Math.random() * 2 - 1) - y);
          d[i] = y * Math.pow(1 - p, 3.4) * (i < 90 ? i / 90 : 1);
        }
      }
      return buf;
    },

    /** The noise buffer is built once - there are over forty ticks per run. */
    noiseBuffer(ctx) {
      if (!this._noise) {
        const len = Math.floor(ctx.sampleRate * 2);
        const buf = ctx.createBuffer(1, len, ctx.sampleRate);
        const data = buf.getChannelData(0);
        for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;
        this._noise = buf;
      }
      return this._noise;
    },

    /** Routes a voice out: stereo position (a number or [from, to] over `dur`) and the reverb send. */
    out(node, t, dur, o) {
      const ctx = this.ctx;
      let n = node;
      const pan = o && o.pan;
      if (pan && ctx.createStereoPanner) {
        const p = ctx.createStereoPanner();
        if (Array.isArray(pan)) {
          p.pan.setValueAtTime(clamp(pan[0], -1, 1), t);
          if (p.pan.linearRampToValueAtTime) p.pan.linearRampToValueAtTime(clamp(pan[1], -1, 1), t + dur);
        } else {
          p.pan.value = clamp(pan, -1, 1);
        }
        n.connect(p);
        n = p;
      }
      n.connect(this.master);
      const wet = o && o.wet != null ? o.wet : 0.2;
      if (wet > 0 && this.verb) {
        const send = ctx.createGain();
        send.gain.value = wet;
        n.connect(send).connect(this.verb);
      }
    },

    /** An envelope: from silence to `peak` in `attack`, then down to silence at `dur`. */
    env(param, t, peak, attack, dur) {
      param.setValueAtTime(0.0001, t);
      param.exponentialRampToValueAtTime(Math.max(0.0002, peak), t + Math.max(0.002, attack));
      param.exponentialRampToValueAtTime(0.0001, t + Math.max(attack + 0.01, dur));
    },

    tone(freq, dur, gain, type, slideTo, delay, o) {
      const ctx = this.wake();
      if (!ctx) return;
      const t = ctx.currentTime + (delay || 0);
      const osc = ctx.createOscillator();
      const vol = ctx.createGain();
      osc.type = type || 'sine';
      osc.frequency.setValueAtTime(freq, t);
      if (slideTo) osc.frequency.exponentialRampToValueAtTime(slideTo, t + dur);
      this.env(vol.gain, t, gain, (o && o.attack) || Math.min(0.03, dur / 3), dur);
      osc.connect(vol);
      this.out(vol, t, dur, o);
      osc.start(t);
      osc.stop(t + dur + 0.05);
    },

    noise(dur, gain, filter, freq, sweepTo, delay, o) {
      const ctx = this.wake();
      if (!ctx) return;
      const t = ctx.currentTime + (delay || 0);
      const src = ctx.createBufferSource();
      src.buffer = this.noiseBuffer(ctx);
      const biq = ctx.createBiquadFilter();
      biq.type = filter || 'bandpass';
      biq.Q.value = (o && o.q) || 1;
      biq.frequency.setValueAtTime(freq, t);
      if (sweepTo) biq.frequency.exponentialRampToValueAtTime(sweepTo, t + dur);
      const vol = ctx.createGain();
      this.env(vol.gain, t, gain, (o && o.attack) || 0.003, dur);
      src.connect(biq).connect(vol);
      this.out(vol, t, dur, o);
      src.start(t, Math.random() * 1.2);
      src.stop(t + dur + 0.05);
    },

    /** A glassy bell (FM): the brightness fades faster than the note, like struck crystal. */
    bell(freq, dur, gain, delay, o) {
      const ctx = this.wake();
      if (!ctx) return;
      const t = ctx.currentTime + (delay || 0);
      const car = ctx.createOscillator();
      const mod = ctx.createOscillator();
      const depth = ctx.createGain();
      const vol = ctx.createGain();
      car.frequency.value = freq;
      mod.frequency.value = freq * ((o && o.ratio) || 2.76);
      const idx = (o && o.index) || 1.8;
      depth.gain.setValueAtTime(freq * idx, t);
      depth.gain.exponentialRampToValueAtTime(Math.max(1, freq * 0.04), t + dur * 0.45);
      mod.connect(depth).connect(car.frequency);
      this.env(vol.gain, t, gain, 0.004, dur);
      car.connect(vol);
      this.out(vol, t, dur, Object.assign({ wet: 0.45 }, o));
      car.start(t); mod.start(t);
      car.stop(t + dur + 0.05); mod.stop(t + dur + 0.05);
    },

    /** An impact: a sine whose pitch drops fast (the body) plus a short crack on top. */
    kick(from, to, dur, gain, delay, o) {
      const ctx = this.wake();
      if (!ctx) return;
      const t = ctx.currentTime + (delay || 0);
      const osc = ctx.createOscillator();
      const vol = ctx.createGain();
      osc.frequency.setValueAtTime(from, t);
      osc.frequency.exponentialRampToValueAtTime(to, t + Math.min(dur, 0.06 + dur * 0.3));
      this.env(vol.gain, t, gain, 0.003, dur);
      osc.connect(vol);
      this.out(vol, t, dur, Object.assign({ wet: 0.12 }, o));
      osc.start(t);
      osc.stop(t + dur + 0.05);
      this.noise(0.035, gain * 0.35, 'lowpass', 3200, 600, delay, { wet: 0.1 });
    },

    /** A warm chord: two detuned saws per note through a low-pass that opens and closes. */
    pad(freqs, dur, gain, delay, o) {
      const ctx = this.wake();
      if (!ctx) return;
      const t = ctx.currentTime + (delay || 0);
      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.Q.value = 0.7;
      const cut = (o && o.cutoff) || 1800;
      lp.frequency.setValueAtTime(cut * 0.3, t);
      lp.frequency.exponentialRampToValueAtTime(cut, t + dur * 0.25);
      lp.frequency.exponentialRampToValueAtTime(cut * 0.25, t + dur);
      const vol = ctx.createGain();
      this.env(vol.gain, t, gain, (o && o.attack) || 0.08, dur);
      lp.connect(vol);
      this.out(vol, t, dur, Object.assign({ wet: 0.35 }, o));
      freqs.forEach((f) => {
        [-7, 7].forEach((cents) => {
          const osc = ctx.createOscillator();
          osc.type = 'sawtooth';
          osc.frequency.value = f * Math.pow(2, cents / 1200);
          osc.connect(lp);
          osc.start(t);
          osc.stop(t + dur + 0.05);
        });
      });
    },

    /**
     * A build-up over `sec`: noise opening upwards, detuned saws an octave up
     * through an opening filter, a sub underneath and quickening blips.
     */
    riser(sec, gain, o) {
      const ctx = this.wake();
      if (!ctx) return;
      const g = gain || 0.12;
      const t = ctx.currentTime;
      // sum se otvira nahoru a sili
      const src = ctx.createBufferSource();
      src.buffer = this.noiseBuffer(ctx);
      src.loop = true;
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.Q.value = 1.6;
      bp.frequency.setValueAtTime(260, t);
      bp.frequency.exponentialRampToValueAtTime(7500, t + sec);
      const nv = ctx.createGain();
      nv.gain.setValueAtTime(0.0001, t);
      nv.gain.exponentialRampToValueAtTime(g * 0.8, t + sec * 0.95);
      nv.gain.exponentialRampToValueAtTime(0.0001, t + sec + 0.18);
      src.connect(bp).connect(nv);
      this.out(nv, t, sec, { pan: [-0.4, 0.4], wet: 0.35 });
      src.start(t);
      src.stop(t + sec + 0.25);
      // pily o oktavu nahoru, filtr se otvira
      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.Q.value = 4;
      lp.frequency.setValueAtTime(180, t);
      lp.frequency.exponentialRampToValueAtTime(4200, t + sec);
      const sv = ctx.createGain();
      sv.gain.setValueAtTime(0.0001, t);
      sv.gain.exponentialRampToValueAtTime(g * 0.6, t + sec * 0.9);
      sv.gain.exponentialRampToValueAtTime(0.0001, t + sec + 0.15);
      lp.connect(sv);
      this.out(sv, t, sec, { wet: 0.3 });
      [1, 1.007, 1.5].forEach((m) => {
        const osc = ctx.createOscillator();
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(NOTE(-24) * m, t);
        osc.frequency.exponentialRampToValueAtTime(NOTE(-12) * m, t + sec);
        osc.connect(lp);
        osc.start(t);
        osc.stop(t + sec + 0.2);
      });
      this.tone(NOTE(-36), sec, g * 0.9, 'sine', NOTE(-24), 0, { attack: sec * 0.8, wet: 0 });
      // zrychlujici se cinknuti
      if (!(o && o.quiet)) {
        for (let i = 0; i < 7; i++) {
          const at = sec * (1 - Math.pow(0.72, i + 1));
          this.bell(NOTE(CLIMB_STEPS[i] + 12), 0.25, g * 0.18, at, { wet: 0.4, pan: i % 2 ? 0.3 : -0.3 });
        }
      }
    },

    /** A tick under the marker. `slow` 0 = the reel flies, 1 = it barely crawls. */
    clack(slow) {
      const pan = (Math.random() - 0.5) * 0.2;
      this.noise(0.012 + 0.03 * slow, 0.15 + 0.14 * slow, 'bandpass', 4300 - 2000 * slow, null, 0, { q: 5, pan, wet: 0.04 });
      this.tone(2000 - 900 * slow, 0.03 + 0.06 * slow, 0.045 + 0.05 * slow, 'sine', null, 0, { attack: 0.002, pan, wet: 0.06 });
      if (slow > 0.5) this.kick(180, 90, 0.12, 0.09 * slow, 0, { wet: 0 });
    },

    whoosh() {
      this.noise(0.95, 0.26, 'bandpass', 260, 2600, 0, { q: 1.3, attack: 0.38, pan: [-0.6, 0.6], wet: 0.3 });
      this.noise(0.8, 0.13, 'lowpass', 300, 900, 0, { attack: 0.3, wet: 0.1 });
    },

    chargeUp(sec) { this.riser(sec, 0.12); },

    /** The shrine's flight in: wind that swells, the pillars passing by, a deep boom on arrival. */
    flyIn(sec) {
      this.noise(sec, 0.14, 'lowpass', 220, 1400, 0, { attack: sec * 0.7, pan: [-0.5, 0.5], wet: 0.4 });
      for (let i = 0; i < 3; i++) {
        this.noise(0.6, 0.07, 'bandpass', 500, 1800, sec * (0.25 + i * 0.22), { q: 1.4, attack: 0.25, pan: i % 2 ? [0.7, -0.2] : [-0.7, 0.2], wet: 0.35 });
      }
      this.kick(80, 33, 1.6, 0.32, sec * 0.9, { wet: 0.4 });
      this.pad([NOTE(-24), NOTE(-17), NOTE(-12)], 3.4, 0.03, sec * 0.85, { attack: 0.6, cutoff: 900, wet: 0.5 });
    },

    /** The rumble under the run; the reel's speed drives its volume. */
    rumble() {
      const ctx = this.wake();
      if (!ctx) return null;
      const low = ctx.createBiquadFilter();
      const vol = ctx.createGain();
      low.type = 'lowpass';
      low.frequency.value = 150;
      vol.gain.value = 0.0001;
      low.connect(vol).connect(this.master);
      const a = ctx.createOscillator();
      a.frequency.value = 41;
      const b = ctx.createOscillator();
      b.type = 'triangle';
      b.frequency.value = 61.5;
      const n = ctx.createBufferSource();
      n.buffer = this.noiseBuffer(ctx);
      n.loop = true;
      [a, b, n].forEach((s) => { s.connect(low); s.start(); });
      return {
        set(v) { try { vol.gain.setTargetAtTime(Math.max(0.0001, v * 1.3), ctx.currentTime, 0.06); } catch (_) {} },
        stop() {
          try {
            vol.gain.setTargetAtTime(0.0001, ctx.currentTime, 0.12);
            [a, b, n].forEach((s) => s.stop(ctx.currentTime + 0.8));
          } catch (_) {}
        },
      };
    },

    /**
     * The shrine's bed: a low drone, wind sweeping through the hall and the air
     * the spinning chest stirs up (`set(speed)`). Fades in, `stop()` fades out.
     */
    ambience() {
      const ctx = this.wake();
      if (!ctx) return null;
      const t = ctx.currentTime;
      const bus = ctx.createGain();
      bus.gain.setValueAtTime(0.0001, t);
      bus.gain.exponentialRampToValueAtTime(1, t + 2.5);
      this.out(bus, t, 1, { wet: 0.35 });
      const srcs = [];
      // dron: D a A hluboko, pomalu dycha
      const dl = ctx.createBiquadFilter();
      dl.type = 'lowpass';
      dl.frequency.value = 520;
      const dv = ctx.createGain();
      dv.gain.value = 0.03;
      dl.connect(dv).connect(bus);
      [NOTE(-36), NOTE(-29), NOTE(-24) * 1.004].forEach((f, i) => {
        const o = ctx.createOscillator();
        o.type = i === 2 ? 'sawtooth' : 'sine';
        o.frequency.value = f;
        o.connect(dl);
        srcs.push(o);
      });
      const breath = ctx.createOscillator();
      breath.frequency.value = 0.09;
      const bd = ctx.createGain();
      bd.gain.value = 0.012;
      breath.connect(bd).connect(dv.gain);
      srcs.push(breath);
      // vitr: sum s pomalu bloudicim pasmem
      const wind = ctx.createBufferSource();
      wind.buffer = this.noiseBuffer(ctx);
      wind.loop = true;
      const wf = ctx.createBiquadFilter();
      wf.type = 'bandpass';
      wf.Q.value = 0.9;
      wf.frequency.value = 480;
      const wl = ctx.createOscillator();
      wl.frequency.value = 0.06;
      const wd = ctx.createGain();
      wd.gain.value = 260;
      wl.connect(wd).connect(wf.frequency);
      const wv = ctx.createGain();
      wv.gain.value = 0.045;
      wind.connect(wf).connect(wv).connect(bus);
      srcs.push(wind, wl);
      // vzduch kolem tocici se truhly
      const air = ctx.createBufferSource();
      air.buffer = this.noiseBuffer(ctx);
      air.loop = true;
      const af = ctx.createBiquadFilter();
      af.type = 'bandpass';
      af.Q.value = 1.4;
      af.frequency.value = 700;
      const av = ctx.createGain();
      av.gain.value = 0.0001;
      air.connect(af).connect(av).connect(bus);
      srcs.push(air);
      srcs.forEach((s) => s.start(t));
      let stopped = false;
      return {
        set(speed) {
          if (stopped) return;
          const v = clamp(speed / 10, 0, 1);
          try {
            av.gain.setTargetAtTime(0.0001 + v * v * 0.09, ctx.currentTime, 0.08);
            af.frequency.setTargetAtTime(600 + v * 2400, ctx.currentTime, 0.08);
          } catch (_) {}
        },
        stop(fade) {
          if (stopped) return;
          stopped = true;
          const f = fade || 1.5;
          try {
            bus.gain.setTargetAtTime(0.0001, ctx.currentTime, f / 4);
            srcs.forEach((s) => s.stop(ctx.currentTime + f + 0.2));
          } catch (_) {}
        },
      };
    },

    /** The landing on the winner. `weight` quiets the rows that are not the main one. */
    land(rarity, weight) {
      const w = weight == null ? 1 : weight;
      const r = rank(rarity);
      const notes = (CHORDS[rarity] || CHORDS.DEFAULT).map(NOTE);
      this.kick(150, 40, 0.9, 0.5 * w);
      this.noise(0.4, 0.14 * w, 'lowpass', 2600, 220, 0, { wet: 0.25 });
      // akord zvonu, rozlozeny jako arpeggio a rozprostreny do sterea
      notes.forEach((f, i) => {
        const pan = notes.length > 1 ? (i / (notes.length - 1) - 0.5) * 0.9 : 0;
        this.bell(f, 1.1 + r * 0.35, (0.05 + r * 0.004) * w, i * (0.035 + r * 0.006), { pan });
      });
      if (w >= 0.5) {
        this.pad(notes.slice(0, 4), 1.6 + r * 0.5, 0.035 * w, 0.02, { cutoff: 1400 + r * 500 });
      }
      if (r >= 2 && w >= 0.5) {
        // trpyt nahore a vzduch, ktery se rozplyne v dozvuku
        notes.slice(-4).forEach((f, i) => this.bell(f * 2, 2.2, 0.018 * w, 0.25 + i * 0.07, { wet: 0.75, pan: i % 2 ? 0.6 : -0.6, index: 1.2 }));
        this.noise(2.2, 0.045 * w, 'highpass', 5000, 11000, 0.12, { attack: 0.3, wet: 0.7 });
      }
    },

    /** Revealing what hides behind the rarity: a sparkle, higher and longer for rare items. */
    unveil(rarityRank) {
      const r = rarityRank || 0;
      const count = 2 + Math.min(r, 5);
      for (let i = 0; i < count; i++) {
        this.bell(NOTE(SPARKLE[i]), 0.45 + r * 0.12, 0.028 + r * 0.006, i * 0.045, { pan: i % 2 ? 0.35 : -0.35, wet: 0.5, index: 1.3 });
      }
      this.noise(0.4 + r * 0.1, 0.03 + r * 0.01, 'highpass', 4000, 9500, 0, { attack: 0.06, wet: 0.5 });
    },

    /** A card turning: a soft swish and a knock - the rarer, the higher. */
    flip(rarityRank) {
      const r = rarityRank || 0;
      this.noise(0.11, 0.14, 'bandpass', 1100, 3800 + r * 500, 0, { q: 1.6, attack: 0.03, wet: 0.12 });
      this.tone(320 + r * 70, 0.09, 0.055, 'sine', 200 + r * 40, 0.04, { wet: 0.1 });
    },

    /** The gate around the whole reveal opening and closing. */
    gateOpen() {
      this.noise(0.7, 0.08, 'highpass', 300, 3200, 0, { attack: 0.22, wet: 0.45, pan: [-0.3, 0.3] });
      this.kick(95, 42, 0.7, 0.2, 0, { wet: 0.3 });
      this.bell(NOTE(7), 1.2, 0.025, 0.1, { wet: 0.7 });
      this.bell(NOTE(14), 1.3, 0.018, 0.17, { wet: 0.7, pan: 0.3 });
    },

    /** Diving from the app into a scene: air rushing in towards the click, a soft bloom of bells. */
    dive() {
      this.noise(0.75, 0.16, 'bandpass', 300, 2400, 0, { q: 1.1, attack: 0.45, pan: [-0.4, 0.4], wet: 0.4 });
      this.noise(0.6, 0.08, 'lowpass', 200, 700, 0, { attack: 0.4, wet: 0.2 });
      this.kick(70, 34, 1.1, 0.16, 0.5, { wet: 0.45 });
      this.bell(NOTE(7), 1.6, 0.02, 0.48, { wet: 0.8 });
      this.bell(NOTE(14), 1.8, 0.014, 0.56, { wet: 0.8, pan: 0.3 });
    },

    gateClose() {
      this.noise(0.45, 0.08, 'lowpass', 3200, 240, 0, { attack: 0.04, wet: 0.3, pan: [0.3, -0.3] });
      this.kick(85, 38, 0.5, 0.18, 0.02, { wet: 0.25 });
    },

    unlockCharge(sec) { this.riser(sec, 0.14); },

    /** A shard clicking into the card: a small crystal knock, each one a step higher. */
    unlockSnap(i) {
      const n = SPARKLE[i % SPARKLE.length];
      this.bell(NOTE(n + 12), 0.35, 0.016, 0, { pan: i % 2 ? 0.3 : -0.3, wet: 0.45, index: 1.4 });
      this.noise(0.05, 0.05, 'bandpass', 3200 + (i % 5) * 400, null, 0, { q: 5, wet: 0.2 });
    },

    // --- reroll ---

    /** Placing a shard on the altar - stone on stone, each one a little higher. */
    rrPlace(i) {
      this.kick(120 - i * 10, 44, 0.5, 0.3, 0, { wet: 0.25 });
      this.noise(0.08, 0.1, 'bandpass', 1300 + i * 300, null, 0, { q: 4, wet: 0.2 });
      this.bell(NOTE([0, 5, 7][i] || 12), 1.0, 0.04, 0.03, { pan: (i - 1) * 0.4 });
    },

    /** The vortex: a riser with a throb that speeds up underneath. */
    rrVortex(sec) {
      const ctx = this.wake();
      if (!ctx) return;
      this.riser(sec, 0.13, { quiet: true });
      const t = ctx.currentTime;
      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.setValueAtTime(240, t);
      lp.frequency.exponentialRampToValueAtTime(1600, t + sec);
      const vca = ctx.createGain();
      vca.gain.value = 0.07;
      const lfo = ctx.createOscillator();
      lfo.frequency.setValueAtTime(2.5, t);
      lfo.frequency.exponentialRampToValueAtTime(16, t + sec);
      const depth = ctx.createGain();
      depth.gain.value = 0.065;
      lfo.connect(depth).connect(vca.gain);
      const end = ctx.createGain();
      this.env(end.gain, t, 1, sec * 0.5, sec + 0.1);
      lp.connect(vca).connect(end);
      this.out(end, t, sec, { wet: 0.25 });
      const srcs = [lfo];
      [NOTE(-31), NOTE(-31) * 1.01].forEach((f) => {
        const o = ctx.createOscillator();
        o.type = 'sawtooth';
        o.frequency.setValueAtTime(f, t);
        o.frequency.exponentialRampToValueAtTime(f * 2, t + sec);
        o.connect(lp);
        srcs.push(o);
      });
      srcs.forEach((s) => { s.start(t); s.stop(t + sec + 0.2); });
    },

    /** The collapse into the core: everything sucked into one deep hit. */
    rrImplode() {
      this.kick(220, 28, 1.8, 0.6, 0, { wet: 0.35 });
      this.noise(1.0, 0.22, 'lowpass', 4500, 100, 0, { wet: 0.35 });
      this.noise(0.25, 0.1, 'highpass', 2200, 9500, 0, { wet: 0.4 });
      this.bell(NOTE(-12), 2.4, 0.04, 0.05, { wet: 0.7, index: 3 });
    },

    /** A skin flashing by in the portal; `p` 0..1 = how far along we are. */
    rrFlick(p) {
      this.noise(0.03 + 0.04 * p, 0.05 + 0.08 * p, 'bandpass', 3300 - 1500 * p, null, 0, { q: 3, wet: 0.15 });
      this.bell(NOTE(SPARKLE[Math.min(SPARKLE.length - 1, Math.round(p * 6))]), 0.14 + 0.25 * p, 0.018 + 0.025 * p, 0, { wet: 0.35, pan: (Math.random() - 0.5) * 0.6 });
    },

    // --- the openings (shrine) ---

    /** Something heavy hits the floor. */
    thud() {
      this.kick(110, 32, 1.1, 0.6, 0, { wet: 0.3 });
      this.noise(0.55, 0.2, 'lowpass', 1300, 90, 0, { wet: 0.3 });
      this.noise(0.12, 0.06, 'bandpass', 2400, 900, 0.01, { q: 2, wet: 0.2 });
    },

    /** One step of the rarity climb - a hit and a bell a step higher, the last one rings out. */
    climb(i, last) {
      const s = CLIMB_STEPS[Math.min(i, CLIMB_STEPS.length - 1)];
      this.kick(100 + i * 10, 44, last ? 0.9 : 0.5, 0.3 + i * 0.03, 0, { wet: 0.3 });
      this.noise(0.22, 0.05 + i * 0.01, 'bandpass', 700, 3200 + i * 700, 0, { q: 1.3, attack: 0.06, wet: 0.3 });
      this.bell(NOTE(s), last ? 2.2 : 0.8, 0.06, 0, { wet: 0.5 });
      this.bell(NOTE(s + 12), last ? 2.4 : 0.9, 0.022, 0.03, { wet: 0.6, pan: i % 2 ? 0.4 : -0.4, index: 1.1 });
      if (last) this.pad([NOTE(s - 24), NOTE(s - 17), NOTE(s - 12)], 2.4, 0.04, 0, { cutoff: 1500 });
    },


    /** The big release: the landing chord on a sub drop, a blast and air that hangs in the hall. */
    burst(rarity) {
      this.land(rarity, 1);
      this.kick(70, 24, 2.0, 0.42, 0.02, { wet: 0.3 });
      this.noise(1.3, 0.24, 'lowpass', 6000, 140, 0, { wet: 0.4 });
      this.noise(1.6, 0.09, 'highpass', 1600, 9500, 0.05, { wet: 0.65, pan: [0.4, -0.4] });
    },

    unlockBurst(rarity) {
      this.burst(rarity === 'DEFAULT' ? 'EPIC' : rarity);
    },

    // --- the foundry (reroll) ---

    /** Molten metal: a low roar with a hiss on top, `sec` long (the pour into the stone). */
    forgePour(sec, delay = 0) {
      this.noise(sec, 0.11, 'lowpass', 520, 260, delay, { attack: 0.4, wet: 0.35 });
      this.noise(sec, 0.035, 'bandpass', 3600, 2400, delay, { q: 0.8, attack: 0.6, wet: 0.3, pan: [-0.3, 0.3] });
      this.kick(60, 30, 1.4, 0.18, delay, { wet: 0.4 });
    },

    /** A card drops into its cauldron: a splash and a sizzle. */
    forgeSplash(i) {
      this.noise(0.5, 0.08, 'bandpass', 1800, 700, 0, { q: 1.2, wet: 0.3, pan: (i - 1) * 0.5 });
      this.noise(0.9, 0.03, 'highpass', 5000, 8000, 0.05, { wet: 0.4, pan: (i - 1) * 0.5 });
      this.kick(90, 40, 0.4, 0.12, 0, { wet: 0.25 });
    },

    /** The ram lands on the card: iron on iron, a ring a step higher every strike. */
    forgeStrike(i, last) {
      const s = CLIMB_STEPS[Math.min(i, CLIMB_STEPS.length - 1)];
      this.kick(150, 30, 1.2, 0.55, 0, { wet: 0.3 });
      this.noise(0.18, 0.2, 'bandpass', 2600, 900, 0, { q: 1.4, wet: 0.25 });
      this.noise(0.9, 0.06, 'highpass', 3000, 9000, 0.02, { wet: 0.5, pan: [0.5, -0.5] });   // jiskry
      // kov zvoni neharmonicky (kovadlina), o krok vys s kazdym uderem
      this.bell(NOTE(s), last ? 2.4 : 1.2, 0.07, 0, { wet: 0.5, index: 2.4 });
      this.bell(NOTE(s) * 2.76, last ? 1.8 : 0.9, 0.025, 0.004, { wet: 0.55, pan: 0.3, index: 1.6 });
      this.noise(0.6, 0.03, 'bandpass', 1200, 400, 0.25, { q: 0.7, attack: 0.08, wet: 0.4 });   // pist syci
    },
  };

  // ======================================================================
  //  SHARED PIECES
  // ======================================================================

  function makeEl(cls, html) {
    const e = document.createElement('div');
    e.className = cls;
    if (html) e.innerHTML = html;
    return e;
  }

  /** Scatters shards out of the element's centre. */
  function shards(host, rarity, count, spread) {
    const wrap = makeEl(`fx-shards rare-${rarity}`);
    for (let i = 0; i < count; i++) {
      const p = document.createElement('i');
      const angle = (Math.PI * 2 * i) / count + Math.random() * 0.5;
      const dist = spread * (0.55 + Math.random() * 0.75);
      const size = 4 + Math.random() * 8;
      p.style.setProperty('--dx', `${Math.cos(angle) * dist}px`);
      p.style.setProperty('--dy', `${Math.sin(angle) * dist}px`);
      p.style.width = `${size}px`;
      p.style.height = `${size}px`;
      p.style.animationDelay = `${Math.random() * 110}ms`;
      wrap.appendChild(p);
    }
    host.appendChild(wrap);
    setTimeout(() => wrap.remove(), 1600);
  }

  const GEM = (r) => `/lcu/lol-game-data/assets/v1/rarity-gem-icons/${String(r).toLowerCase()}.png`;

  /**
   * A tween on requestAnimationFrame; `onFrame(t)` gets 0..1. Skip ends it at 1
   * right away, so the scene is left in its final state.
   */
  function tween(ms, onFrame) {
    return new Promise((resolve) => {
      const t0 = performance.now();
      (function frame(now) {
        const t = skipRequested || ms <= 0 ? 1 : clamp((now - t0) / ms, 0, 1);
        onFrame(t);
        if (t < 1) requestAnimationFrame(frame);
        else resolve();
      })(t0);
    });
  }

  /**
   * The whole scene leans a little towards the mouse - with the perspective of
   * the reels, the floor and the cards it sells the depth. Not with reduced motion.
   */
  function attachTilt(host) {
    if (!host || Motion.fast || typeof host.addEventListener !== 'function') return;
    host.classList.add('is-3d');
    if (host._tilt) return;
    host._tilt = true;
    host.addEventListener('pointermove', (e) => {
      const r = typeof host.getBoundingClientRect === 'function' ? host.getBoundingClientRect() : null;
      if (!r || !r.width || !r.height) return;
      const nx = clamp((e.clientX - r.left) / r.width - 0.5, -0.5, 0.5);
      const ny = clamp((e.clientY - r.top) / r.height - 0.5, -0.5, 0.5);
      host.style.setProperty('--tilt-y', `${(nx * 6).toFixed(2)}deg`);
      host.style.setProperty('--tilt-x', `${(-ny * 5).toFixed(2)}deg`);
    });
    host.addEventListener('pointerleave', () => {
      host.style.setProperty('--tilt-y', '0deg');
      host.style.setProperty('--tilt-x', '0deg');
    });
  }

  /**
   * The side of a card that shows the rarity only - the client's gem and the
   * colour. What the item actually is comes at the reveal. Common things have no
   * gem (just like in the client), they get a grey hextech diamond.
   */
  function rarityFaceHtml(rarity) {
    const r = rarity || 'DEFAULT';
    const gem = r === 'DEFAULT'
      ? '<span class="rface-hex"></span>'
      : `<img class="rface-gem" src="${GEM(r)}" alt="" onerror="this.style.display='none'">`;
    return `<div class="rface rare-${esc(r)}">
      ${gem}
      ${r === 'DEFAULT' ? '' : `<span class="rface-label">${esc(RARITY_LABEL[r] || r)}</span>`}
    </div>`;
  }

  /**
   * A reel tile. Filler shows the rarity only. The winning tile also hides the
   * item itself underneath, uncovered once the reel lands.
   */
  function tileHtml(drop, isWinner) {
    const r = esc(drop.rarity || 'DEFAULT');
    if (!isWinner) return `<div class="reel-tile rare-${r}">${rarityFaceHtml(drop.rarity)}</div>`;
    return `<div class="reel-tile rare-${r} is-winner">
      <div class="tile-item">
        ${drop.img ? `<img src="${esc(drop.img)}" alt="" onerror="this.style.display='none'">` : ''}
        <span class="reel-tile-name">${esc(drop.name)}${drop.count > 1 ? ` &times;${drop.count}` : ''}</span>
      </div>
      ${rarityFaceHtml(drop.rarity)}
    </div>`;
  }

  /**
   * Builds the reel: random filler with the winner at the WIN_AT position.
   * The filler is drawn at random rather than in order - otherwise every reel
   * would look the same, which is obvious when five chests open at once.
   */
  function buildStrip(winner, filler) {
    const tiles = [];
    let last = -1;

    for (let i = 0; i < TILES; i++) {
      if (i === WIN_AT) { tiles.push(tileHtml(winner, true)); continue; }

      let idx = Math.floor(Math.random() * filler.length);
      // two identical images side by side look like a rendering glitch
      if (filler.length > 1 && idx === last) idx = (idx + 1) % filler.length;
      last = idx;

      tiles.push(tileHtml(filler[idx] || winner, false));
    }
    return tiles.join('');
  }

  /**
   * Tile sizes from the number of rows and the window. JS is the single source
   * of truth - CSS takes them from --tw/--th, so they cannot drift apart.
   */
  function geometry(rows) {
    const vp = viewport();

    // Room has to be left around the reels for the title, the banner and the buttons.
    // Without this reserve five reels overflowed and the reveal started to scroll.
    const strop = Math.min(vp.h * 0.9, 900);        // .reveal-inner has max-height: 90vh
    const chrome = Math.min(260, strop * 0.34);     // on a small window the reserve shrinks with it
    const avail = Math.max(180, strop - chrome);

    const rowH = clamp(Math.floor(avail / rows) - 14, 64, rows === 1 ? 200 : 150);
    const tileH = Math.round(rowH * 0.78);
    const tileW = Math.round(tileH * 16 / 9);
    return { rowH, tileH, tileW, gap: 12, stride: tileW + 12 };
  }

  // ======================================================================
  //  ROULETTE (1 to 5 reels at once)
  // ======================================================================

  function spin(rowDefs, host) {
    skipRequested = false;

    const rows = rowDefs.slice(0, MAX_ROWS);
    const geo = geometry(rows.length);
    const vp = viewport();
    const best = rows.reduce((b, r) => (rank(r.winner.rarity) > rank(b.winner.rarity) ? r : b), rows[0]);

    const stage = makeEl('reel-stage');
    // gold until something lands - otherwise the glow would give away the best drop at the start
    stage.style.setProperty('--win', 'var(--gold)');
    stage.appendChild(makeEl('cine-glow'));
    stage.appendChild(makeEl('cine-floor'));

    const built = rows.map((def) => {
      const row = makeEl('reel-row', `
        <div class="reel-window">
          <div class="reel-strip"></div>
          <div class="reel-gloss"></div>
          <div class="reel-scan"></div>
          <div class="reel-marker"></div>
          <div class="reel-fade left"></div>
          <div class="reel-fade right"></div>
          <div class="reel-shock"></div>
          <div class="reel-flash"></div>
        </div>`);
      row.style.setProperty('--tw', `${geo.tileW}px`);
      row.style.setProperty('--th', `${geo.tileH}px`);
      row.style.setProperty('--rh', `${geo.rowH}px`);
      row.style.setProperty('--win', rarityVar(def.winner.rarity));

      const windowEl = row.querySelector('.reel-window');
      const strip = row.querySelector('.reel-strip');
      strip.innerHTML = buildStrip(def.winner, (def.filler && def.filler.length) ? def.filler : [def.winner]);

      stage.appendChild(row);
      return { def, row, windowEl, strip };
    });

    host.innerHTML = '';
    host.appendChild(stage);
    attachTilt(host);

    // where each reel should land
    const jitterMax = geo.stride * 0.5;
    built.forEach((b, i) => {
      // the width comes from the real element, not window.innerWidth - that counts
      // the scrollbar too and the winner would land next to the marker
      const w = b.windowEl.clientWidth || vp.w;
      b.w = w;
      b.end = -(WIN_AT * geo.stride + geo.stride / 2 - w / 2 + (Math.random() - 0.5) * jitterMax);
      b.duration = Motion.t(SPIN_BASE) + i * Motion.t(SPIN_STEP);
      b.landed = false;
      // the drum: the tiles sit on a cylinder whose front fills the window
      b.R = Math.max(220, w * 0.53);
      b.tiles = Array.from(b.strip.children || []);
      b.strip.style.setProperty('--persp', `${Math.round(b.R * 2.4)}px`);
      layoutDrum(b, 0);
    });

    /**
     * Puts every tile on the drum for the scroll position x (the same x the
     * flat strip used to have, so the landing maths did not change). A tile
     * x pixels from the centre sits at the angle x / R on the cylinder; past
     * 90 degrees it would show its back, so it is hidden.
     */
    function layoutDrum(b, x) {
      b.x = x;
      const half = b.w / 2;
      for (let k = 0; k < b.tiles.length; k++) {
        const tile = b.tiles[k];
        const phi = (x + k * geo.stride + geo.tileW / 2 - half) / b.R;
        if (Math.abs(phi) > 1.62) {
          if (tile._vis !== false) { tile.style.visibility = 'hidden'; tile._vis = false; }
          continue;
        }
        if (tile._vis !== true) { tile.style.visibility = ''; tile._vis = true; }
        tile.style.transform = `translateZ(${-b.R}px) rotateY(${phi.toFixed(4)}rad) translateZ(${b.R}px)`;
        tile.style.setProperty('--sh', (1 - Math.cos(phi)).toFixed(3));
      }
    }

    const lastIndex = built.length - 1;
    const WINDUP = geo.stride * 0.42;   // the drum is pulled back before it is let go

    return (async () => {
      // --- 1) the breath in: the drums wind back ---
      built.forEach((b) => b.windowEl.classList.add('is-charging'));
      Sfx.chargeUp(Motion.t(CHARGE) / 1000);
      await tween(Motion.t(CHARGE), (t) => {
        const back = WINDUP * Math.sin(t * Math.PI / 2) * (1 - 0.25 * t * t);
        built.forEach((b) => layoutDrum(b, back));
      });
      built.forEach((b) => b.windowEl.classList.remove('is-charging'));

      // --- 2) the run ---
      if (!skipRequested) Sfx.whoosh();
      const rum = Sfx.rumble();
      built.forEach((b) => { b.windowEl.classList.add('is-spinning'); b.start = b.x || 0; });
      stage.classList.add('is-moving');

      await new Promise((resolve) => {
        const t0 = performance.now();
        let lastIdx = -1;
        let lastX = 0;

        function landRow(b, i) {
          if (b.landed) return;
          b.landed = true;
          layoutDrum(b, b.end);
          b.strip.style.filter = 'none';
          b.windowEl.classList.remove('is-spinning');
          const win = b.strip.querySelector('.is-winner');
          if (win) win.classList.add('landed');
          b.windowEl.classList.add('is-done');
          shards(b.windowEl, b.def.winner.rarity || 'DEFAULT', built.length > 1 ? 16 : 28, built.length > 1 ? 110 : 190);
          // the main hit belongs to the last row, the others only click
          Sfx.land(b.def.winner.rarity || 'DEFAULT', i === lastIndex ? 1 : 0.45);
          if (i === lastIndex || rank(b.def.winner.rarity) >= 3) {
            stage.classList.add('is-hit');
            setTimeout(() => stage.classList.remove('is-hit'), 460);
          }
          if (built.every((x) => x.landed)) stage.classList.remove('is-moving');
        }

        function frame(now) {
          if (skipRequested) {
            built.forEach(landRow);
            if (rum) rum.stop();
            return resolve();
          }

          const elapsed = now - t0;
          let allDone = true;

          built.forEach((b, i) => {
            if (b.landed) return;
            const t = clamp(elapsed / b.duration, 0, 1);
            const eased = 1 - Math.pow(1 - t, 4.2);   // a quick start and a long landing
            const x = b.start + (b.end - b.start) * eased;

            layoutDrum(b, x);

            if (i === lastIndex) {
              // the last reel drives the blur and the sound - it ticks right to the end
              const pxPerMs = Math.abs(x - lastX) / 16.7;
              lastX = x;
              if (rum) rum.set(clamp(pxPerMs / 90, 0, 1) * 0.16);
              const idx = Math.floor(-x / geo.stride);
              if (idx !== lastIdx) { lastIdx = idx; Sfx.clack(t); }
            }
            b.strip.style.filter = `blur(${clamp(Math.abs(b.end) * (1 - t) ** 3.2 / 260, 0, 8).toFixed(2)}px)`;

            if (!b.closing && t > CLOSING_FROM) {
              b.closing = true;
              b.windowEl.classList.add('is-closing');
            }

            if (t >= 1) landRow(b, i);
            else allDone = false;
          });

          if (allDone) {
            if (rum) rum.stop();
            return resolve();
          }
          requestAnimationFrame(frame);
        }

        requestAnimationFrame(frame);
      });

      // --- 4) the reveal: the rarity is known, now comes what it actually is ---
      await wait(skipRequested ? 0 : Motion.t(built.length > 1 ? 380 : 650));
      stage.style.setProperty('--win', rarityVar(best.winner.rarity));
      for (let i = 0; i < built.length; i++) {
        const b = built[i];
        const win = b.strip.querySelector('.is-winner');
        if (win) win.classList.add('is-unveiled');
        Sfx.unveil(rank(b.def.winner.rarity));
        if (i < built.length - 1) await wait(skipRequested ? 0 : Motion.t(380));
      }
      await wait(skipRequested ? 60 : Motion.t(750));
    })();
  }

  const play = (winner, filler, host) => spin([{ winner, filler }], host);
  const playMulti = (winners, filler, host) => spin(winners.map((w) => ({ winner: w, filler })), host);

  // ======================================================================
  //  CASCADE (many things at once)
  // ======================================================================

  /**
   * Too much for a roulette, so everything is laid out face down and the cards
   * turn one by one. Rare ones turn slower and with a hit, so they stand out.
   */
  function cascade(drops, host) {
    skipRequested = false;

    const best = drops.reduce((b, d) => (rank(d.rarity) > rank(b.rarity) ? d : b), drops[0]);
    const stage = makeEl('cascade-stage');
    stage.style.setProperty('--win', rarityVar(best.rarity));
    stage.appendChild(makeEl('cine-glow'));
    stage.appendChild(makeEl('cine-floor'));

    const grid = makeEl('cascade-grid');
    const cards = drops.map((d, i) => {
      const card = makeEl(`flip rare-${d.rarity || 'DEFAULT'}`, `
        <div class="flip-in">
          <div class="flip-back"><span class="flip-hex"></span></div>
          <div class="flip-front">
            <div class="flip-item">
              ${d.img ? `<img src="${esc(d.img)}" alt="" onerror="this.style.display='none'">` : ''}
              <span class="flip-name">${esc(d.name)}${d.count > 1 ? ` &times;${d.count}` : ''}</span>
            </div>
            ${rarityFaceHtml(d.rarity)}
          </div>
        </div>`);
      card.style.setProperty('--win', rarityVar(d.rarity));
      // the cards are dealt out of the depth one after another (CSS, capped so a big pile does not drag)
      card.style.setProperty('--deal', `${Math.min(i * 32, 520)}ms`);
      grid.appendChild(card);
      return { card, drop: d };
    });

    stage.appendChild(grid);
    host.innerHTML = '';
    host.appendChild(stage);
    attachTilt(host);

    return (async () => {
      // many cards = brisker, so it does not drag on
      const step = Motion.t(drops.length > 20 ? 55 : drops.length > 12 ? 85 : 120);

      Sfx.chargeUp(Motion.t(450) / 1000);
      await wait(skipRequested ? 0 : Motion.t(450));

      // --- 1) turning: only the rarity is visible so far ---
      for (const { card, drop } of cards) {
        card.classList.add('is-open');
        const r = rank(drop.rarity);
        Sfx.flip(r);
        if (r >= 1) {
          card.classList.add('is-rare');
          Sfx.land(drop.rarity, 0.35);
          await wait(skipRequested ? 0 : step + Motion.t(150));
        } else {
          await wait(skipRequested ? 0 : step);
        }
      }
      await wait(skipRequested ? 0 : Motion.t(550));

      // --- 2) the reveal: common ones in one wave, rare ones one at a time ---
      // The spacing of the wave is CSS (--ud), not a wait in JS - otherwise every card
      // hits the minimum in Motion.t() and with twenty common things it drags.
      const commons = cards.filter((c) => rank(c.drop.rarity) === 0);
      const rares = cards.filter((c) => rank(c.drop.rarity) >= 1)
        .sort((a, b) => rank(a.drop.rarity) - rank(b.drop.rarity));   // the best one last

      if (commons.length) {
        commons.forEach((c, i) => {
          c.card.style.setProperty('--ud', `${Math.min(i * 45, 700)}ms`);
          c.card.classList.add('is-unveiled');
        });
        Sfx.unveil(0);
        await wait(skipRequested ? 0 : Motion.t(420 + Math.min(commons.length * 45, 700)));
      }
      for (const c of rares) {
        c.card.classList.add('is-unveiled');
        const r = rank(c.drop.rarity);
        Sfx.unveil(r);
        shards(c.card, c.drop.rarity, 10 + r * 3, 90);
        await wait(skipRequested ? 0 : Motion.t(420 + r * 60));
      }

      // the best piece asks for attention at the end
      const top = cards.find((c) => c.drop === best);
      if (top) {
        top.card.classList.add('is-top');
        stage.classList.add('is-hit');
        shards(top.card, best.rarity, 22, 150);
        Sfx.land(best.rarity, 1);
        setTimeout(() => stage.classList.remove('is-hit'), 460);
      }
      await wait(skipRequested ? 60 : Motion.t(620));
    })();
  }

  // ======================================================================
  //  THE UNLOCK CEREMONY
  // ======================================================================

  /**
   * No roulette - you already know what you get. The shard folds into a hextech
   * core, the core cracks and a framed permanent is left behind.
   */
  /*
   * The big images (the card when unlocking, the portal in a reroll) are 900 px
   * wide. The `img` in a drop is a square 380x380 crop, which only blurs and
   * gets cropped there. The whole artwork is the "uncentered" splash (1215x717,
   * almost exactly 16:9); loot only carries the "centered" one, and the
   * derivation holds for every skin and base champion.
   */
  function fullArtUrl(drop) {
    const s = String((drop && drop.splash) || '');
    return s ? s.replace(/_splash_centered_/i, '_splash_uncentered_') : '';
  }

  /** Starts loading the full artwork right away, so it is ready when the card grows. */
  function preloadArt(drop) {
    const art = { url: fullArtUrl(drop), ready: false, failed: false, target: null };
    if (!art.url || typeof Image !== 'function') return art;
    const pre = new Image();
    pre.onload = () => {
      art.ready = true;
      if (art.target) art.target.src = art.url;   // it arrived after the card grew - swap it in at once
    };
    pre.onerror = () => { art.failed = true; };   // the crop stays, better than nothing
    pre.src = art.url;
    return art;
  }

  /** Puts the full artwork in as soon as it is (or once it gets) loaded. */
  function showArt(img, art) {
    if (!img || !art.url || art.failed) return;
    if (art.ready) img.src = art.url;
    else art.target = img;
  }

  // ======================================================================
  //  UNLOCK - strepy karty se nad kruhem svatyne magicky slepi v jednu kartu
  // ======================================================================

  /**
   * Bez klikani (rozhodnuti uzivatele): rozbita karta se skutecnou kresbou se sleti
   * do jedne, spary se rozzari a zaceli a na jeji misto si lehne skutecna karta.
   * Pozadi je smycka svatyne (bez truhly); strepy kresli vlastni WebGL2 v realnem case.
   * Bez WebGL2 / souboru svatyne = puvodni obrad z CSS (`unlockCss`).
   */
  function unlock(drop, host) {
    skipRequested = false;
    return (async () => {
      const ok = await unlockGL(drop, host).catch(() => false);
      if (!ok) await unlockCss(drop, host);
    })();
  }

  const UL_VS = `#version 300 es
    in vec3 a_pos; in vec3 a_nrm; in vec2 a_uv; in float a_kind;
    uniform mat4 u_model; uniform vec2 u_view; uniform vec2 u_ctr; uniform float u_f;
    out vec3 v_n; out vec2 v_uv; out float v_kind; out vec3 v_w;
    void main() {
      vec4 w = u_model * vec4(a_pos, 1.0);
      v_n = mat3(u_model) * a_nrm; v_uv = a_uv; v_kind = a_kind; v_w = w.xyz;
      // stejna perspektiva jako CSS (perspective f, puvod ve stredu karty)
      float k = (u_f - w.z) / u_f;
      gl_Position = vec4((u_ctr * k + w.xy) * 2.0 / u_view, -w.z / 4000.0 * k, k);
    }`;
  const UL_FS = `#version 300 es
    precision highp float;
    in vec3 v_n; in vec2 v_uv; in float v_kind; in vec3 v_w;
    uniform sampler2D u_front; uniform sampler2D u_back; uniform sampler2D u_seam;
    uniform vec3 u_tint; uniform float u_seamA; uniform float u_heal; uniform float u_gray;
    uniform float u_pulse; uniform float u_alpha; uniform vec2 u_card; uniform float u_time;
    out vec4 o;
    void main() {
      // zaoblene rohy jako .sx-card (14 px na 220)
      vec2 p = (v_uv - 0.5) * u_card;
      vec2 q = abs(p) - (u_card * 0.5 - 14.0);
      if (v_kind < 1.5 && length(max(q, 0.0)) > 14.0) discard;
      vec3 n = normalize(v_n);
      vec3 L = normalize(vec3(-0.45, 0.6, 1.0));
      float dif = 0.62 + 0.38 * max(dot(n, L), 0.0);
      float spec = pow(max(dot(reflect(-L, n), vec3(0.0, 0.0, 1.0)), 0.0), 24.0);
      vec3 c;
      if (v_kind < 0.5) {
        c = texture(u_front, v_uv).rgb;
        c = mix(c, vec3(dot(c, vec3(0.3, 0.55, 0.15))) * vec3(0.8, 0.86, 1.0), u_gray);
      } else if (v_kind < 1.5) {
        c = texture(u_back, vec2(1.0 - v_uv.x, v_uv.y)).rgb;
      } else {
        // tloustka strepu: zhava hrana
        o = vec4(u_tint * (1.6 + 2.0 * u_pulse) + 0.3, 1.0) * u_alpha;
        return;
      }
      c = c * dif + spec * 0.35 + u_pulse * 0.45 * u_tint;
      // spary: obrys kazdeho strepu, pri zaceleni vlna od stredu ven
      float s = texture(u_seam, v_uv).r;
      float heal = smoothstep(u_heal - 0.08, u_heal + 0.08, length(p / u_card.y));
      float flick = 0.85 + 0.15 * sin(u_time * 23.0 + v_uv.y * 40.0);
      c += (u_tint * 2.2 + 0.25) * s * u_seamA * heal * flick;
      o = vec4(c, 1.0) * u_alpha;
    }`;
  const UL_PVS = `#version 300 es
    in vec4 a_a; in vec4 a_b; in vec2 a_t;
    uniform float u_t; uniform vec2 u_view; uniform vec2 u_ctr; uniform float u_f; uniform float u_dpr;
    out float v_a;
    void main() {
      float u = clamp((u_t - a_t.x) / a_t.y, 0.0, 1.0);
      float e = u * u * (3.0 - 2.0 * u);
      // spirala dovnitr: odstup od cile se otaci a zkracuje
      vec3 d = a_a.xyz - a_b.xyz;
      float ang = a_a.w * e;
      d.xy = mat2(cos(ang), sin(ang), -sin(ang), cos(ang)) * d.xy;
      vec3 w = a_b.xyz + d * (1.0 - e);
      float k = (u_f - w.z) / u_f;
      gl_Position = vec4((u_ctr * k + w.xy) * 2.0 / u_view, 0.0, k);
      v_a = sin(3.14159 * u) * step(0.001, u) * step(u, 0.999);
      gl_PointSize = a_b.w * u_dpr / k;
    }`;
  const UL_PFS = `#version 300 es
    precision highp float;
    in float v_a; uniform vec3 u_tint; out vec4 o;
    void main() {
      float r = length(gl_PointCoord - 0.5) * 2.0;
      float g = exp(-r * r * 4.0) * v_a;
      o = vec4((u_tint + 0.35) * g, 0.0);
    }`;

  /** Bunky Voronoie orezane na obdelnik karty (x doprava, y nahoru, stred karty = 0). */
  function cardCells(w, h, cols, rows, rnd) {
    const seeds = [];
    for (let j = 0; j < rows; j++) {
      for (let i = 0; i < cols; i++) {
        seeds.push([(-0.5 + (i + 0.5 + (rnd() - 0.5) * 0.7) / cols) * w, (-0.5 + (j + 0.5 + (rnd() - 0.5) * 0.7) / rows) * h]);
      }
    }
    return seeds.map((s, a) => {
      let poly = [[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]];
      seeds.forEach((t, b) => {
        if (a === b || !poly.length) return;
        // polorovina bliz k s nez k t
        const nx = t[0] - s[0], ny = t[1] - s[1];
        const c = (nx * (s[0] + t[0]) + ny * (s[1] + t[1])) / 2;
        const inside = (p) => nx * p[0] + ny * p[1] <= c;
        const out = [];
        poly.forEach((p, k) => {
          const q = poly[(k + 1) % poly.length];
          const pi = inside(p), qi = inside(q);
          if (pi) out.push(p);
          if (pi !== qi) {
            const dp = nx * p[0] + ny * p[1] - c, dq = nx * q[0] + ny * q[1] - c;
            const f = dp / (dp - dq);
            out.push([p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]);
          }
        });
        poly = out;
      });
      return poly;
    }).filter((p) => p.length >= 3);
  }

  function loadImage(url, ms) {
    return new Promise((resolve) => {
      if (!url || typeof Image !== 'function') return resolve(null);
      const img = new Image();
      const t = setTimeout(() => resolve(null), ms);
      img.onload = () => { clearTimeout(t); resolve(img); };
      img.onerror = () => { clearTimeout(t); resolve(null); };
      img.src = url;
    });
  }

  /** Lic a rub karty jako obrazky (jako .sx-card: kresba pres celou kartu, stin dole, matny rub). */
  async function unlockFaces(d, W, H) {
    const front = document.createElement('canvas');
    const back = document.createElement('canvas');
    front.width = back.width = W;
    front.height = back.height = H;
    const f = front.getContext('2d');
    f.fillStyle = '#07090d';
    f.fillRect(0, 0, W, H);
    const big = d.splash && !d.icon ? await loadImage(d.splash, 2500) : null;
    const img = big || await loadImage(d.img, 2500);
    const cover = (im, posY) => {
      const s = Math.max(W / im.width, H / im.height);
      const iw = im.width * s, ih = im.height * s;
      f.drawImage(im, (W - iw) / 2, (H - ih) * posY, iw, ih);
    };
    if (img && d.icon) {
      f.save();
      f.filter = 'blur(26px) saturate(1.5) brightness(.55)';
      cover(img, 0.5);
      f.restore();
      const bx = W * 0.16, by = H * 0.14, bw = W * 0.68, bh = H * 0.56;
      const s = Math.min(bw / img.width, bh / img.height);
      f.drawImage(img, bx + (bw - img.width * s) / 2, by + (bh - img.height * s) / 2, img.width * s, img.height * s);
    } else if (img) {
      cover(img, 0.3);
    }
    const g = f.createLinearGradient(0, 0, 0, H);
    g.addColorStop(0, 'rgba(0,0,0,.18)'); g.addColorStop(0.22, 'rgba(0,0,0,0)');
    g.addColorStop(0.52, 'rgba(0,0,0,0)'); g.addColorStop(0.82, 'rgba(4,6,10,.92)'); g.addColorStop(1, '#04060a');
    f.fillStyle = g;
    f.fillRect(0, 0, W, H);
    const b = back.getContext('2d');
    const bg = b.createLinearGradient(0, 0, W * 0.4, H);
    bg.addColorStop(0, '#141a24'); bg.addColorStop(0.7, '#090c12');
    b.fillStyle = bg;
    b.fillRect(0, 0, W, H);
    // sestiuhelnik uprostred rubu
    const hx = W / 2, hy = H / 2, hr = W * 0.14;
    b.beginPath();
    for (let i = 0; i < 6; i++) {
      const a = Math.PI / 2 + (i * Math.PI) / 3;
      b[i ? 'lineTo' : 'moveTo'](hx + hr * Math.cos(a), hy + hr * Math.sin(a) * 1.15);
    }
    b.closePath();
    b.strokeStyle = 'rgba(255,255,255,.2)';
    b.lineWidth = W / 110;
    b.stroke();
    return { front, back };
  }

  /** Obrys strepu (spary) - ostra cara a zare kolem, v souradnicich textury karty. */
  function seamTexture(cells, cw, ch, W, H) {
    const c = document.createElement('canvas');
    c.width = W;
    c.height = H;
    const x = c.getContext('2d');
    x.fillStyle = '#000';
    x.fillRect(0, 0, W, H);
    const path = () => {
      x.beginPath();
      for (const poly of cells) {
        poly.forEach((p, i) => x[i ? 'lineTo' : 'moveTo']((p[0] / cw + 0.5) * W, (0.5 - p[1] / ch) * H));
        x.closePath();
      }
    };
    x.strokeStyle = '#fff';
    x.filter = `blur(${(W / 60).toFixed(1)}px)`;
    x.globalAlpha = 0.55;
    x.lineWidth = W / 40;
    path(); x.stroke();
    x.filter = 'none';
    x.globalAlpha = 1;
    x.lineWidth = W / 220;
    path(); x.stroke();
    return c;
  }

  async function unlockGL(drop, host) {
    if (Motion.fast || typeof document.createElement('canvas').getContext !== 'function') return false;
    const rarity = drop.rarity || 'DEFAULT';
    const r = rank(rarity);
    const stage = makeEl('ox-stage sx-stage ul-stage', `
      <canvas class="sx-canvas"></canvas>
      <div class="sx-sun"></div>
      <canvas class="ul-shards"></canvas>
      <div class="sx-world"></div>`);
    const canvas = stage.querySelector('.sx-canvas');
    const sc = stage.querySelector('.ul-shards');
    const gl = canvas.getContext('webgl2', { alpha: false, antialias: false, premultipliedAlpha: true });
    const g2 = sc.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true });
    if (!gl || !g2) return false;
    let assets;
    try {
      assets = await Promise.race([loadShrine(), new Promise((_, reject) => setTimeout(() => reject(new Error('shrine timeout')), 12000))]);
    } catch (_) { return false; }
    const none = document.createElement('canvas');
    none.width = none.height = 1;
    const gfx = shrineGL(gl, canvas, { chest: none, magic: none });
    const meta = assets.meta;
    const loop = makeVideo(assets.urls.loop);
    loop.loop = true;
    try { await videoReady(loop, 5000); } catch (_) { return false; }

    // --- strepy: geometrie v px karty (220 x 317), meritko k az pri kresleni ---
    let seed = 1 + Math.floor(Math.random() * 1e6);
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    const cells = cardCells(CARD_W, CARD_H, 4, 6, rnd);
    const faces = await unlockFaces(drop, 440, 634);
    const seams = seamTexture(cells, CARD_W, CARD_H, 440, 634);
    const TH = 8;
    const verts = [];
    const pieces = cells.map((poly) => {
      const cx = poly.reduce((a, p) => a + p[0], 0) / poly.length;
      const cy = poly.reduce((a, p) => a + p[1], 0) / poly.length;
      const first = verts.length / 9;
      const v = (x, y, z, nx, ny, nz, kind) => verts.push(x - cx, y - cy, z, nx, ny, nz, x / CARD_W + 0.5, 0.5 - y / CARD_H, kind);
      for (let i = 1; i < poly.length - 1; i++) {
        for (const p of [poly[0], poly[i], poly[i + 1]]) v(p[0], p[1], TH / 2, 0, 0, 1, 0);
        for (const p of [poly[0], poly[i + 1], poly[i]]) v(p[0], p[1], -TH / 2, 0, 0, -1, 1);
      }
      poly.forEach((p, i) => {
        const q = poly[(i + 1) % poly.length];
        const len = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1;
        const nx = (q[1] - p[1]) / len, ny = -(q[0] - p[0]) / len;
        for (const [a, z] of [[p, 1], [q, 1], [q, -1], [p, 1], [q, -1], [p, -1]]) v(a[0], a[1], (z * TH) / 2, nx, ny, 0, 2);
      });
      return { cx, cy, first, count: verts.length / 9 - first, dist: Math.hypot(cx, cy) };
    });
    // od srdce ven: stred se slepi prvni
    const order = pieces.slice().sort((a, b) => a.dist - b.dist);
    const T_MOVE = 1.05;
    order.forEach((p, i) => {
      p.arrive = 1.25 + 0.8 * (i / Math.max(1, order.length - 1)) + rnd() * 0.06;
      p.appear = rnd() * 0.25;
      const th = rnd() * Math.PI * 2;
      const rad = CARD_H * (0.95 + rnd() * 1.05);
      p.start = [p.cx * 1.6 + Math.cos(th) * rad * 1.35, p.cy * 1.3 + Math.sin(th) * rad * 0.8, (rnd() - 0.62) * CARD_H * 2.6];
      p.drift = [(rnd() - 0.5) * 30, 14 + rnd() * 22, (rnd() - 0.5) * 30];
      const ax = [rnd() - 0.5, rnd() - 0.5, rnd() - 0.5];
      const al = Math.hypot(...ax) || 1;
      p.axis = ax.map((a) => a / al);
      p.angle = (1.2 + rnd() * 2.2) * Math.PI * (rnd() < 0.5 ? -1 : 1);
      p.spin = (rnd() - 0.5) * 1.4;
      p.swirl = (0.9 + rnd() * 0.8) * (th > Math.PI ? 1 : -1);
    });

    const prog = (g, vs, fs) => {
      const pr = g.createProgram();
      for (const [type, src] of [[g.VERTEX_SHADER, vs], [g.FRAGMENT_SHADER, fs]]) {
        const s = g.createShader(type);
        g.shaderSource(s, src);
        g.compileShader(s);
        if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(s));
        g.attachShader(pr, s);
      }
      g.linkProgram(pr);
      if (!g.getProgramParameter(pr, g.LINK_STATUS)) throw new Error(g.getProgramInfoLog(pr));
      const loc = {};
      return { p: pr, u: (n) => (n in loc ? loc[n] : (loc[n] = g.getUniformLocation(pr, n))) };
    };
    const tex = (src, unit) => {
      const t = g2.createTexture();
      g2.activeTexture(g2.TEXTURE0 + unit);
      g2.bindTexture(g2.TEXTURE_2D, t);
      g2.texImage2D(g2.TEXTURE_2D, 0, g2.RGBA, g2.RGBA, g2.UNSIGNED_BYTE, src);
      g2.generateMipmap(g2.TEXTURE_2D);
      g2.texParameteri(g2.TEXTURE_2D, g2.TEXTURE_MIN_FILTER, g2.LINEAR_MIPMAP_LINEAR);
      g2.texParameteri(g2.TEXTURE_2D, g2.TEXTURE_WRAP_S, g2.CLAMP_TO_EDGE);
      g2.texParameteri(g2.TEXTURE_2D, g2.TEXTURE_WRAP_T, g2.CLAMP_TO_EDGE);
      return t;
    };
    const P = prog(g2, UL_VS, UL_FS);
    const PP = prog(g2, UL_PVS, UL_PFS);
    tex(faces.front, 0);
    tex(faces.back, 1);
    tex(seams, 2);
    const meshVao = g2.createVertexArray();
    g2.bindVertexArray(meshVao);
    g2.bindBuffer(g2.ARRAY_BUFFER, g2.createBuffer());
    g2.bufferData(g2.ARRAY_BUFFER, new Float32Array(verts), g2.STATIC_DRAW);
    [['a_pos', 3, 0], ['a_nrm', 3, 3], ['a_uv', 2, 6], ['a_kind', 1, 8]].forEach(([n, size, off]) => {
      const l = g2.getAttribLocation(P.p, n);
      g2.enableVertexAttribArray(l);
      g2.vertexAttribPointer(l, size, g2.FLOAT, false, 36, off * 4);
    });
    // jiskry: odkud (xyz, otoceni spiraly), kam (xyz, velikost), kdy (start, delka)
    const MOTES = 170;
    const md = [];
    for (let i = 0; i < MOTES; i++) {
      const th = rnd() * Math.PI * 2, rad = CARD_H * (1.2 + rnd() * 1.6);
      md.push(Math.cos(th) * rad * 1.4, Math.sin(th) * rad * 0.8, (rnd() - 0.5) * CARD_H * 2, (rnd() < 0.5 ? -1 : 1) * (1 + rnd() * 1.5),
        (rnd() - 0.5) * CARD_W, (rnd() - 0.5) * CARD_H, 0, 3 + rnd() * 6,
        0.1 + rnd() * 1.9, 0.5 + rnd() * 0.5);
    }
    const moteVao = g2.createVertexArray();
    g2.bindVertexArray(moteVao);
    g2.bindBuffer(g2.ARRAY_BUFFER, g2.createBuffer());
    g2.bufferData(g2.ARRAY_BUFFER, new Float32Array(md), g2.STATIC_DRAW);
    [['a_a', 4, 0], ['a_b', 4, 4], ['a_t', 2, 8]].forEach(([n, size, off]) => {
      const l = g2.getAttribLocation(PP.p, n);
      g2.enableVertexAttribArray(l);
      g2.vertexAttribPointer(l, size, g2.FLOAT, false, 40, off * 4);
    });

    // --- scena: karta stoji nad kruhem svatyne, tam kde jinak visi truhla ---
    host.innerHTML = '';
    host.appendChild(stage);
    const world = stage.querySelector('.sx-world');
    const sunEl = stage.querySelector('.sx-sun');
    const cam = shrineCamera(meta.loop.camera, meta.loop.lens, meta.loop.sensor);
    const centre = cam.project([0, 0, meta.loop.chest_z + 0.55]);
    const tint = rgbOf(rarity === 'DEFAULT' ? 'GOLD' : rarity).map((c) => c / 255);
    const gold = rgbOf('GOLD').map((c) => c / 255);
    stage.style.setProperty('--win', rarityVar(rarity));
    sc.style.setProperty('--glow', rarityVar(rarity));
    const visH = host.clientHeight || stage.clientHeight || 720;
    const k = clamp((0.5 * visH) / CARD_H, 0.7, 2.4);
    world.style.left = `${(centre[0] * 100).toFixed(2)}%`;
    world.style.top = `${(centre[1] * 100).toFixed(2)}%`;
    world.style.transform = `scale3d(${k.toFixed(3)}, ${k.toFixed(3)}, ${k.toFixed(3)})`;
    stage.style.setProperty('--persp', `${Math.round(1400 * k)}px`);
    sunEl.style.left = world.style.left;
    sunEl.style.top = world.style.top;
    sunEl.style.setProperty('--sun', rarityVar(rarity));

    loop.play().catch(() => {});
    const TS = Motion.t(1000) / 1000;
    const BURST = 2.35;
    let t0 = performance.now();
    let flash = 0;
    let burst = false;
    let snaps = 0;
    let lastSnap = 0;
    let running = true;
    Sfx.unlockCharge(BURST * TS);
    const mix3 = (a, b, f) => a.map((x, i) => x + (b[i] - x) * f);
    const model = (p, t) => {
      // pozice: drift, pak spirala dovnitr; otoceni kolem vlastni osy az do nuly
      const m0 = p.arrive - T_MOVE;
      const td = Math.min(t, m0);
      const s = [p.start[0] + p.drift[0] * td, p.start[1] + p.drift[1] * td, p.start[2] + p.drift[2] * td];
      const u = clamp((t - m0) / T_MOVE, 0, 1);
      const e = u * u * u * (u * (u * 6 - 15) + 10);
      const sw = p.swirl * e;
      const dx = (s[0] - p.cx) * (1 - e), dy = (s[1] - p.cy) * (1 - e);
      let x = p.cx + dx * Math.cos(sw) - dy * Math.sin(sw);
      let y = p.cy + dx * Math.sin(sw) + dy * Math.cos(sw);
      let z = s[2] * (1 - e);
      const ang = (p.angle + p.spin * td) * (1 - e);
      // spojena karta se pred vybuchem chveje
      const tr = t > 2.05 && t < BURST ? smooth((t - 2.05) / 0.3) * 1.6 : 0;
      x += Math.sin(t * 71 + p.cx) * tr;
      y += Math.cos(t * 63 + p.cy) * tr;
      const [ax, ay, az] = p.axis;
      const c = Math.cos(ang), sn = Math.sin(ang), C = 1 - c;
      x *= k; y *= k; z *= k;
      return new Float32Array([
        (c + ax * ax * C) * k, (ay * ax * C + az * sn) * k, (az * ax * C - ay * sn) * k, 0,
        (ax * ay * C - az * sn) * k, (c + ay * ay * C) * k, (az * ay * C + ax * sn) * k, 0,
        (ax * az * C + ay * sn) * k, (ay * az * C - ax * sn) * k, (c + az * az * C) * k, 0,
        x, y, z, 1,
      ]);
    };
    const draw = (t) => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const W = sc.clientWidth, H = sc.clientHeight;
      const cw = Math.max(2, Math.round(W * dpr)), ch = Math.max(2, Math.round(H * dpr));
      if (sc.width !== cw || sc.height !== ch) { sc.width = cw; sc.height = ch; }
      g2.viewport(0, 0, cw, ch);
      g2.clearColor(0, 0, 0, 0);
      g2.clear(g2.COLOR_BUFFER_BIT | g2.DEPTH_BUFFER_BIT);
      const ctr = [centre[0] * W - W / 2, H / 2 - centre[1] * H];
      const f = 1400 * k;
      const heal = burst ? clamp((t - BURST) / 0.45, 0, 1) * 1.3 : 0;
      const fade = burst ? 1 - smooth((t - BURST - 0.25) / 0.3) : 1;
      if (fade <= 0) return;
      g2.enable(g2.DEPTH_TEST);
      g2.enable(g2.BLEND);
      g2.blendFunc(g2.ONE, g2.ONE_MINUS_SRC_ALPHA);
      g2.useProgram(P.p);
      g2.bindVertexArray(meshVao);
      const u = P.u;
      g2.uniform1i(u('u_front'), 0);
      g2.uniform1i(u('u_back'), 1);
      g2.uniform1i(u('u_seam'), 2);
      g2.uniform2f(u('u_view'), W, H);
      g2.uniform2fv(u('u_ctr'), ctr);
      g2.uniform1f(u('u_f'), f);
      g2.uniform2f(u('u_card'), CARD_W, CARD_H);
      g2.uniform1f(u('u_time'), t);
      // barva rarity se rozlije az pri spojovani (do te doby zlata)
      const tc = mix3(gold, tint, smooth((t - 1.4) / 0.8));
      g2.uniform3fv(u('u_tint'), tc);
      const charge = smooth((t - 1.9) / 0.45);
      g2.uniform1f(u('u_seamA'), burst ? 2.2 : 0.75 + 1.6 * charge);
      g2.uniform1f(u('u_heal'), heal);
      g2.uniform1f(u('u_gray'), burst ? 0 : 0.72 - 0.3 * charge);
      for (const p of pieces) {
        const a = smooth((t - p.appear) / 0.35) * fade;
        if (a <= 0) continue;
        const since = t - p.arrive;
        g2.uniform1f(u('u_pulse'), since > 0 ? Math.exp(-since * 7) : 0);
        g2.uniform1f(u('u_alpha'), a);
        g2.uniformMatrix4fv(u('u_model'), false, model(p, t));
        g2.drawArrays(g2.TRIANGLES, p.first, p.count);
      }
      // jiskry, ktere se stahuji do karty
      g2.disable(g2.DEPTH_TEST);
      g2.blendFunc(g2.ONE, g2.ONE);
      g2.useProgram(PP.p);
      g2.bindVertexArray(moteVao);
      g2.uniform1f(PP.u('u_t'), t);
      g2.uniform2f(PP.u('u_view'), W, H);
      g2.uniform2fv(PP.u('u_ctr'), ctr);
      g2.uniform1f(PP.u('u_f'), f);
      g2.uniform1f(PP.u('u_dpr'), dpr * k);
      g2.uniform3fv(PP.u('u_tint'), tc);
      g2.drawArrays(g2.POINTS, 0, MOTES);
    };
    const look = (t) => ({
      tint: mix3(gold, tint, smooth((t - 1.4) / 0.8)), time: t, flash: flash * 0.6, fog: 1,
      level: (0.7 + 0.25 * r) * (0.8 + 0.8 * smooth(t / 2.2)) * (1 + 1.6 * flash),
      v1: 0, v2: 0,
      sun: centre, sunA: burst ? 1.1 * Math.exp(-(t - BURST) * 2.4) * (1 + 0.3 * r) : 0, sunRot: t * 0.25,
      cam, floorZ: meta.loop.floor_z, waveR: burst ? (t - BURST) * 7 : 0, waveA: burst ? 2.2 * Math.exp(-(t - BURST) * 1.1) : 0,
      chest: null,
    });
    let lastNow = t0;
    const frame = (now) => {
      // scena zije, dokud je odhaleni otevrene (po zavreni zmizi z DOMu nebo se skryje)
      if (!running || stage.isConnected === false || (stage.getClientRects && !stage.getClientRects().length)) { loop.pause(); return; }
      const dt = Math.min(0.05, (now - lastNow) / 1000);
      lastNow = now;
      flash *= Math.exp(-dt * 3.5);
      let t = (now - t0) / 1000 / TS;
      if (skipRequested && t < BURST) { t0 -= (BURST - t) * TS * 1000; t = BURST; }
      for (const p of pieces) {
        if (!p.snapped && t >= p.arrive) {
          p.snapped = true;
          if (now - lastSnap > 55) { lastSnap = now; Sfx.unlockSnap(snaps++); }
        }
      }
      gfx.draw(loop, look(t));
      draw(t);
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);

    try {
      await waitUntil(() => (performance.now() - t0) / 1000 / TS >= BURST, BURST * TS * 1000 + 500);
      // --- zaceleni: zablesk, spary zmizi vlnou od stredu, nahoru si lehne skutecna karta ---
      burst = true;
      flash = 1.6;
      Sfx.unlockBurst(rarity);
      hit(stage, rarity);
      await unlockCard(drop, world, sunEl);
    } catch (err) {
      running = false;
      throw err;
    }
    return true;
  }

  /** Skutecna karta (licem k divakovi) se rozsviti na miste slepenych strepu. */
  function unlockCard(d, world, sunEl) {
    const el = makeEl(`sx-card fx-card ul-card rare-${d.rarity || 'DEFAULT'}`, shrineCardHtml(d, true));
    el.style.setProperty('--rc', rarityVar(d.rarity));
    el.style.transform = 'rotateY(180deg)';
    world.appendChild(el);
    cardEdges(el);
    el.classList.add('is-lit');
    if (/SKIN/.test(d.type || '')) el.classList.add('is-open');
    el.addEventListener('click', () => {
      if (el.classList.contains('is-open') && typeof document.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        document.dispatchEvent(new CustomEvent('reel:drop', { detail: d }));
      }
    });
    const t0 = performance.now();
    const T = Motion.t(1000) / 1000;
    return new Promise((resolve) => {
      const frame = (now) => {
        if (el.isConnected === false) return resolve();
        const t = (now - t0) / 1000 / T + (skipRequested ? 2 : 0);
        el.style.opacity = String(smooth((t - 0.12) / 0.3));
        el.style.setProperty('--rim-on', (1 - 0.5 * smooth((t - 0.4) / 1)).toFixed(2));
        const pop = 1 + 0.06 * Math.sin(Math.PI * clamp(t / 0.5, 0, 1));
        el.style.transform = `rotateY(180deg) scale(${pop.toFixed(4)})`;
        el.style.setProperty('--fs', (0.4 + 0.8 * (1 - Math.exp(-t * 6))).toFixed(3));
        el.style.setProperty('--fo', t < 1.6 ? Math.exp(-t * 2.6).toFixed(3) : '0');
        el.style.setProperty('--fr', `${(t * 25).toFixed(1)}deg`);
        sunEl.style.opacity = (0.45 * smooth(t / 0.8)).toFixed(3);
        sunEl.style.transform = `rotate(${(t * 3).toFixed(2)}deg)`;
        if (t < 1.6) requestAnimationFrame(frame);
        else resolve();
      };
      requestAnimationFrame(frame);
    });
  }

  function unlockCss(drop, host) {
    skipRequested = false;
    const rarity = drop.rarity || 'DEFAULT';
    const art = preloadArt(drop);
    // icons, emotes and chromas are not 16:9 artwork - stretched they would be blurry
    const iconLike = drop.icon && !art.url;

    const stage = makeEl('unlock-stage', `
      <div class="cine-glow"></div>
      <div class="cine-floor"></div>
      <div class="unlock-rings"><i></i><i></i><i></i></div>
      <div class="unlock-motes"></div>
      <div class="unlock-spin">
        <div class="unlock-card${iconLike ? ' is-icon' : ''}">
          ${drop.img ? `<img src="${esc(drop.img)}" alt="" onerror="this.style.display='none'">` : ''}
          <div class="unlock-sheen"></div>
          <div class="unlock-frame"><i></i><i></i><i></i><i></i></div>
        </div>
        <div class="unlock-back"><span class="flip-hex"></span></div>
      </div>
      <div class="unlock-shock"></div>
      <div class="unlock-flash"></div>
      <div class="unlock-label">UNLOCKING</div>`);
    stage.style.setProperty('--win', rarityVar(rarity));

    host.innerHTML = '';
    host.appendChild(stage);
    attachTilt(host);

    const motes = stage.querySelector('.unlock-motes');
    const label = stage.querySelector('.unlock-label');

    for (let i = 0; i < 28; i++) {
      const m = document.createElement('i');
      const angle = (Math.PI * 2 * i) / 28 + Math.random() * 0.6;
      const dist = 240 + Math.random() * 260;
      m.style.setProperty('--dx', `${Math.cos(angle) * dist}px`);
      m.style.setProperty('--dy', `${Math.sin(angle) * dist * 0.6}px`);
      m.style.animationDelay = `${Math.random() * 700}ms`;
      motes.appendChild(m);
    }

    return (async () => {
      stage.classList.add('phase-charge');
      Sfx.unlockCharge(Motion.t(1600) / 1000);
      await wait(skipRequested ? 0 : Motion.t(1600));

      stage.classList.remove('phase-charge');
      stage.classList.add('phase-burst');
      // the card grows to full width now - the swap hides inside the flash
      showArt(stage.querySelector('.unlock-card img'), art);
      Sfx.unlockBurst(rarity);
      shards(stage, rarity, 36, 300);
      await wait(skipRequested ? 0 : Motion.t(260));

      stage.classList.remove('phase-burst');
      stage.classList.add('phase-open');
      label.textContent = 'UNLOCKED';
      label.classList.add('is-final');
      await wait(skipRequested ? 60 : Motion.t(1100));
    })();
  }

  // ======================================================================
  //  REROLL
  // ======================================================================

  /**
   * Three shards are placed on an altar, spun up in a vortex, collapsed into a
   * core, and a new skin falls out of the portal the skins flash through.
   *
   * Unlike unlocking, something really is rolled here, so the tension in the
   * portal is earned. The result's rarity colour (--win) is therefore set only
   * at the bloom - earlier the glow behind the scene would give it away.
   */
  // ======================================================================
  //  REROLL = THE FOUNDRY (rendered in Blender, scripts/foundry/, composited like the shrine)
  // ======================================================================

  /*
   * Tri karty spadnou do tri kotlu, zlato steka drazkami v kameni do formy na kovadline,
   * pak hrac klika: kazdy klik = uder bucharu shora, rarita o stupen vys (jako nabijeni
   * truhly ve svatyni). Posledni klik = finale: forma praskne, karta vystoupa a otoci se.
   * Ctyri videa (intro, loop, strike, finale) - nahore zaklad, dole magie: R = runy bucharu
   * a praskliny formy, G = uder (jiskry, razova vlna, zablesk). Barvi je prohlizec.
   * Bez WebGL2 / souboru / kodeku zustava puvodni CSS obrad (rerollCss).
   */
  const FOUNDRY_DIR = 'foundry/';
  let foundryAssets = null;
  let foundryWarmUntil = 0;

  function loadFoundry() {
    if (foundryAssets) return foundryAssets;
    const get = async (f) => {
      const res = await fetch(FOUNDRY_DIR + f);
      if (!res.ok) throw new Error(`${f}: ${res.status}`);
      return res;
    };
    const blobUrl = async (f) => URL.createObjectURL(await (await get(f)).blob());
    foundryAssets = (async () => {
      const meta = await (await get('foundry.json')).json();
      const [intro, loop, strike, finale] = await Promise.all(['intro.webm', 'loop.webm', 'strike.webm', 'finale.webm'].map(blobUrl));
      return { meta, urls: { intro, loop, strike, finale } };
    })();
    foundryAssets.catch(() => { foundryAssets = null; });
    return foundryAssets;
  }

  function reroll(offered, result, pool, host) {
    return foundry(offered, result, pool, host);
  }

  function foundry(offered, result, pool, host) {
    skipRequested = false;
    const top = rank(result.rarity);
    return (async () => {
      let assets;
      let gfx;
      const stage = makeEl('ox-stage sx-stage fx-stage', `
        <canvas class="sx-canvas"></canvas>
        <div class="sx-sun"></div>
        <div class="sx-world"></div>
        <div class="sx-hint"></div>`);
      const canvas = stage.querySelector('.sx-canvas');
      try {
        const gl = typeof canvas.getContext === 'function'
          && canvas.getContext('webgl2', { alpha: false, antialias: false, premultipliedAlpha: true });
        if (!gl) throw new Error('no WebGL2');
        assets = await Promise.race([loadFoundry(), new Promise((_, reject) => setTimeout(() => reject(new Error('foundry timeout')), 12000))]);
        // shrineGL kresli i truhlu z atlasu - tady zadna, staci prazdny obrazek
        const none = document.createElement('canvas');
        none.width = none.height = 1;
        gfx = shrineGL(gl, canvas, { chest: none, magic: none });
      } catch (err) {
        return rerollCss(offered, result, pool, host);
      }
      const meta = assets.meta;
      const videos = {};
      for (const k of ['intro', 'loop', 'strike', 'finale']) videos[k] = makeVideo(assets.urls[k]);
      videos.loop.loop = true;
      try {
        await Promise.all(Object.values(videos).map((v) => videoReady(v, 5000)));
      } catch (err) {
        return rerollCss(offered, result, pool, host);
      }

      host.innerHTML = '';
      host.appendChild(stage);
      const hint = stage.querySelector('.sx-hint');
      const world = stage.querySelector('.sx-world');
      const sunEl = stage.querySelector('.sx-sun');
      const rate = Motion.fast ? 1.8 : 1;
      Object.values(videos).forEach((v) => { v.playbackRate = rate; });
      const cam = shrineCamera({ pos: [0, -1, 0], target: [0, 0, 0] }, 28, 36);   // vlna po podlaze tu neni
      const HOT = meta.loop.hot || [0.49, 0.86];   // forma na obrazovce ve smycce (odtud stoupaji jiskry)
      const tintOf = (r) => rgbOf(r === 0 ? 'GOLD' : RARITY_RANK[r]).map((c) => c / 255);
      const S = { phase: 'intro', video: videos.intro, rarity: 0, flash: 0, heat: 0, t: 0, busy: false, running: true, lastInput: performance.now() };

      const look = () => ({
        tint: tintOf(S.rarity), time: S.t, flash: S.flash * 0.5, fog: 0.8 * S.heat, heat: S.heat, hot: HOT,
        // runy a praskliny, v cekani pomalu dychaji
        level: (1.0 + 0.12 * S.rarity) * (1 + 1.4 * S.flash) * (1 + 0.1 * S.heat * Math.sin(S.t * 1.8)),
        v1: 1.5 * (1 + S.flash), v2: 0,                          // uder: jiskry, vlna, zablesk
        sun: [0.5, 0.5], sunA: 0, sunRot: 0, cam, floorZ: 0, waveR: 0, waveA: 0, chest: null,
      });
      let last = performance.now();
      const frame = (now) => {
        if (!S.running || stage.isConnected === false) return;
        const dt = Math.min(0.05, (now - last) / 1000);
        last = now;
        S.t += dt;
        S.flash *= Math.exp(-dt * 3.5);
        // zivot ve stojici scene (jiskry, teteleni, mlha) jen pri stojici kamere: smycka a uder
        const still = S.phase === 'loop' && S.video !== videos.intro;
        S.heat += ((still ? 1 : 0) - S.heat) * Math.min(1, dt * (still ? 1.5 : 6));
        if (S.phase === 'loop' && Motion.fast && !S.busy && now - S.lastInput > 300) { S.lastInput = now; click(); }
        gfx.draw(S.video, look());
        requestAnimationFrame(frame);
      };
      const setHint = (text) => { hint.textContent = text; hint.classList.toggle('is-on', !!text); };
      /** Prepne na jine video az ve chvili, kdy ma prvni snimek - jinak by obraz problikl. */
      const switchTo = async (v, from = 0) => {
        v.currentTime = from;
        v.play().catch(() => {});
        await waitUntil(() => v.currentTime > from + 0.01 || v.ended, 1500);
        const prev = S.video;
        S.video = v;
        if (prev !== v) prev.pause();
      };

      let finaleGo;
      const finaleP = new Promise((resolve) => { finaleGo = resolve; });
      const strike = async () => {
        S.busy = true;
        await switchTo(videos.strike);
        await waitUntil(() => videos.strike.currentTime >= meta.strike.impact - 0.01 || videos.strike.ended, 2000);
        S.rarity = Math.min(top, S.rarity + 1);
        S.flash = 1;
        const lastOne = S.rarity === top;
        Sfx.forgeStrike(S.rarity, lastOne);
        hit(stage, RARITY_RANK[S.rarity]);
        setHint(lastOne ? 'Click to finish' : 'Click to strike');
        await waitUntil(() => videos.strike.ended || videos.strike.currentTime >= videos.strike.duration - 0.04, 2000);
        await switchTo(videos.loop);
        S.busy = false;
      };
      const click = () => {
        if (S.phase === 'intro') { skipIntro(); return; }
        if (S.phase !== 'loop' || S.busy) return;
        if (S.rarity < top) strike();
        else { S.phase = 'finale'; setHint(''); finaleGo(); }
      };
      let introDone = false;
      const skipIntro = () => {
        if (introDone) return;
        const v = videos.intro;
        if (v.duration && v.currentTime < v.duration - 0.6) v.currentTime = v.duration - 0.5;
      };
      const onDown = () => { S.lastInput = performance.now(); click(); };
      canvas.addEventListener('pointerdown', onDown);
      keyHandler = (e) => {
        if (!(e.key === ' ' || e.code === 'Space' || e.key === 'Enter')) return false;
        S.lastInput = performance.now();
        click();
        return true;
      };

      try {
        requestAnimationFrame(frame);
        // --- 1) liti: karty do kotlu, zlato kamenem do formy (pri dalsim rerollu hned po sobe se zkrati)
        if (performance.now() < foundryWarmUntil || skipRequested || Motion.fast) {
          if (!skipRequested) await switchTo(videos.intro, Math.max(0, meta.intro.frames / 30 - 2.2));
        } else {
          await videos.intro.play().catch(() => {});
          [0.66, 1.5, 2.33].forEach((sec, i) => setTimeout(() => Sfx.forgeSplash(i), sec * 1000 / rate));
          setTimeout(() => Sfx.forgePour(3.4), 2.7 * 1000 / rate);
          setTimeout(() => Sfx.forgePour(1.4), 5.1 * 1000 / rate);
          setHint('');
        }
        if (!skipRequested) {
          await waitUntil(() => videos.intro.ended || videos.intro.currentTime >= videos.intro.duration - 0.04, 12000);
        }
        introDone = true;
        // --- 2) kovani: kazdy klik jeden uder
        if (!skipRequested) {
          await switchTo(videos.loop);
          S.phase = 'loop';
          S.lastInput = performance.now();
          setHint(top === 0 ? 'Click to finish' : 'Click to strike');
          await Promise.race([finaleP, waitUntil(() => skipRequested, 600000)]);
          await waitUntil(() => !S.busy || skipRequested, 3000);
        }
        // --- 3) finale: posledni rana, forma praskne, karta vystoupa
        S.phase = 'finale';
        setHint('');
        const fv = videos.finale;
        if (skipRequested) {
          S.rarity = top;
          await switchTo(fv, Math.max(0, fv.duration - 0.1));
        } else {
          await switchTo(fv);
          await waitUntil(() => fv.currentTime >= meta.finale.impact - 0.01 || fv.ended, 3000);
          S.rarity = top;
          S.flash = 1.6;
          Sfx.forgeStrike(top, true);
          Sfx.burst(result.rarity || 'DEFAULT');
          hit(stage, result.rarity);
          await waitUntil(() => fv.ended || fv.currentTime >= fv.duration - 0.08 || skipRequested, 6000);
        }
        await foundryCard(result, stage, world, sunEl, meta.finale.card);
      } finally {
        canvas.removeEventListener('pointerdown', onDown);
        keyHandler = null;
        foundryWarmUntil = performance.now() + 25000;
        // posledni snimek zustava pod kartou, pak se kresleni zastavi
        setTimeout(() => { S.running = false; Object.values(videos).forEach((v) => v.pause()); }, 1500);
      }
    })();
  }

  /** The real card goes over the rendered one (same place and size, its back first), then turns. */
  function foundryCard(d, stage, world, sunEl, rect) {
    const r = rect || { x0: 0.42, x1: 0.58, y0: 0.3, y1: 0.7 };
    const H = stage.clientHeight || 720;
    const k = ((r.y1 - r.y0) * H) / CARD_H;
    world.style.left = `${(((r.x0 + r.x1) / 2) * 100).toFixed(2)}%`;
    world.style.top = `${(((r.y0 + r.y1) / 2) * 100).toFixed(2)}%`;
    world.style.transform = `scale3d(${k.toFixed(3)}, ${k.toFixed(3)}, ${k.toFixed(3)})`;
    stage.style.setProperty('--persp', `${Math.round(1400 * k)}px`);
    const el = makeEl(`sx-card fx-card rare-${d.rarity || 'DEFAULT'}`, shrineCardHtml(d, true));
    el.style.setProperty('--rc', rarityVar(d.rarity));
    world.appendChild(el);
    cardEdges(el);
    sunEl.style.setProperty('--sun', rarityVar(d.rarity));
    sunEl.style.left = world.style.left;
    sunEl.style.top = world.style.top;
    const t0 = performance.now();
    const T = Motion.t(1000) / 1000;
    let played = false;
    return new Promise((resolve) => {
      const frame = (now) => {
        if (stage.isConnected === false) return resolve();
        const t = (now - t0) / 1000 / T + (skipRequested ? 1 : 0);
        el.style.opacity = String(smooth(t / 0.15));
        const flip = 180 * smooth((t - 0.35) / 0.55);
        const pop = 1 + 0.08 * Math.sin(Math.PI * clamp((t - 0.35) / 0.55, 0, 1));
        el.style.transform = `rotateY(${flip.toFixed(2)}deg) scale(${pop.toFixed(4)})`;
        if (t > 0.3) {
          el.classList.add('is-lit');
          el.style.setProperty('--rim-on', (0.4 + 0.6 * smooth((t - 0.3) / 0.4)).toFixed(2));
        }
        if (!played && t > 0.5) {
          played = true;
          Sfx.flip(rank(d.rarity));
          Sfx.land(d.rarity || 'DEFAULT', 1);
          if (/SKIN/.test(d.type || '')) el.classList.add('is-open');
        }
        const fsT = t - 0.6;
        if (fsT > 0 && fsT < 1.6) {
          el.style.setProperty('--fs', (0.4 + 0.8 * (1 - Math.exp(-fsT * 6))).toFixed(3));
          el.style.setProperty('--fo', Math.exp(-fsT * 2.6).toFixed(3));
          el.style.setProperty('--fr', `${(fsT * 25).toFixed(1)}deg`);
        } else {
          el.style.setProperty('--fo', '0');
        }
        sunEl.style.opacity = (0.45 * smooth((t - 0.6) / 0.8)).toFixed(3);
        sunEl.style.transform = `rotate(${(t * 3).toFixed(2)}deg)`;
        if (t < 2.2) requestAnimationFrame(frame);
        else resolve();
      };
      requestAnimationFrame(frame);
      // klik na odhalenou kartu skinu = detail (jako ve svatyni)
      el.addEventListener('click', () => {
        if (el.classList.contains('is-open') && typeof document.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
          document.dispatchEvent(new CustomEvent('reel:drop', { detail: d }));
        }
      });
    });
  }

  function rerollCss(offered, result, pool, host) {
    skipRequested = false;
    const rarity = result.rarity || 'DEFAULT';
    const vp = viewport();

    const stage = makeEl('rr-stage', `
      <div class="cine-glow"></div>
      <div class="cine-floor"></div>
      <div class="rr-rays"></div>
      <div class="rr-rune"></div>
      <div class="rr-rune rr-rune-2"></div>
      <div class="rr-core"></div>
      <div class="rr-portal"><img alt=""><div class="rr-portal-sheen"></div></div>
      <div class="rr-shock"></div>
      <div class="rr-flash"></div>
      <div class="rr-label">REROLL</div>`);
    stage.style.setProperty('--win', 'var(--gold)');

    const cards = offered.slice(0, 3).map((d) => {
      const c = makeEl(`rr-card rare-${d.rarity || 'DEFAULT'}`, `
        ${d.img ? `<img src="${esc(d.img)}" alt="" onerror="this.style.display='none'">` : ''}
        <span class="rr-card-name">${esc(d.name)}</span>`);
      stage.appendChild(c);
      return c;
    });

    host.innerHTML = '';
    host.appendChild(stage);
    attachTilt(host);

    const portal = stage.querySelector('.rr-portal');
    const portalImg = portal.querySelector('img');
    const label = stage.querySelector('.rr-label');

    // what flashes through the portal: random pieces of the filler, the result last
    const frames = [];
    const src = (pool || []).filter((x) => x && x.img);
    let last = -1;
    const FLICKS = Motion.fast ? 8 : 21;   // fewer frames in fast mode, not just shorter ones
    for (let k = 0; k < FLICKS && src.length; k++) {
      let idx = Math.floor(Math.random() * src.length);
      if (src.length > 1 && idx === last) idx = (idx + 1) % src.length;
      last = idx;
      frames.push(src[idx]);
    }
    frames.push(result);
    const art = preloadArt(result);   // there is plenty of time before the bloom
    // preload, otherwise the quick flashing would show empty frames
    if (typeof Image === 'function') {
      frames.forEach((f) => { if (f.img) { const im = new Image(); im.src = f.img; } });
    }

    const R = clamp(Math.min(vp.w, vp.h) * 0.26, 140, 280);
    const base = [-90, 30, 150].map((a) => (a * Math.PI) / 180);

    // the stage has perspective: z towards the viewer, rotY turns the card in space.
    // The stage is not preserve-3d (overflow: hidden flattens it), so in front of
    // or behind the core is decided by z-index.
    const place = (c, x, y, z, scale, rotY, rot, blur, opacity) => {
      c.style.transform = `translate(-50%, -50%) translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, ${z.toFixed(1)}px) rotateY(${rotY.toFixed(1)}deg) rotate(${rot.toFixed(1)}deg) scale(${scale})`;
      c.style.zIndex = z < -2 ? '2' : '4';
      c.style.filter = blur > 0.05 ? `blur(${blur.toFixed(2)}px)` : 'none';
      c.style.opacity = String(opacity);
    };

    return (async () => {
      // --- 1) the altar: shards fly in from below into a triangle ---
      stage.classList.add('phase-offer');
      cards.forEach((c, i) => place(c, Math.cos(base[i]) * R, Math.sin(base[i]) * R + 260, -520, 0.7, -40, 0, 0, 0));
      for (let i = 0; i < cards.length; i++) {
        await wait(Motion.t(i ? 260 : 140));
        cards[i].classList.add('is-placed');
        place(cards[i], Math.cos(base[i]) * R, Math.sin(base[i]) * R, 0, 1, 0, 0, 0, 1);
        Sfx.rrPlace(i);
      }
      await wait(Motion.t(700));

      // --- 2) the vortex: they circle, speed up and are pulled to the centre ---
      stage.classList.remove('phase-offer');
      stage.classList.add('phase-vortex');
      cards.forEach((c) => c.classList.add('is-orbiting'));
      const VORTEX = Motion.t(1900);
      Sfx.rrVortex(VORTEX / 1000);

      await new Promise((resolve) => {
        const t0 = performance.now();
        function frame(now) {
          const t = skipRequested ? 1 : clamp((now - t0) / VORTEX, 0, 1);
          const turn = 5.5 * Math.PI * 2 * Math.pow(t, 2.3);
          const r = R * (1 - Math.pow(t, 1.7));
          // the orbit tips over into the depth: the lower half comes towards the viewer
          const tilt = (68 * Math.min(1, t * 2.2)) * Math.PI / 180;
          cards.forEach((c, i) => {
            const a = base[i] + turn;
            const flatY = Math.sin(a) * r;
            place(c, Math.cos(a) * r, flatY * Math.cos(tilt), flatY * Math.sin(tilt),
              1 - 0.8 * Math.pow(t, 1.4),
              -Math.cos(a) * 38 * Math.min(1, t * 3),
              turn * 57.3 * 0.12,
              7 * t * t,
              1 - 0.75 * Math.pow(t, 3));
          });
          stage.style.setProperty('--charge', t.toFixed(3));
          stage.style.setProperty('--tilt', `${(tilt * 180 / Math.PI).toFixed(1)}deg`);
          if (t < 1) requestAnimationFrame(frame);
          else resolve();
        }
        frame(performance.now());
      });

      // --- 3) the collapse ---
      cards.forEach((c) => c.remove());
      stage.classList.remove('phase-vortex');
      stage.classList.add('phase-implode');
      Sfx.rrImplode();
      shards(stage, 'GOLD', 30, 260);
      await wait(Motion.t(420));

      // --- 4) the portal: skins flash by and slow down ---
      stage.classList.remove('phase-implode');
      stage.classList.add('phase-portal');
      for (let k = 0; k < frames.length; k++) {
        if (skipRequested) break;
        const f = frames[k];
        const p = frames.length > 1 ? k / (frames.length - 1) : 1;
        portalImg.src = f.img || '';
        portal.style.setProperty('--flick', rarityVar(f.rarity));
        // every flash turns the portal a little in space, calmer towards the end
        portal.style.setProperty('--pry', `${((k % 2 ? 1 : -1) * 16 * (1 - p)).toFixed(1)}deg`);
        if (p > 0.8) portal.classList.add('is-closing');
        Sfx.rrFlick(p);
        if (k === frames.length - 1) break;
        await wait(Motion.t(Math.round(40 + 300 * Math.pow(p, 2.6))));
      }
      portalImg.src = result.img || '';

      // --- 5) the bloom: only now is the rarity given away ---
      stage.style.setProperty('--win', rarityVar(rarity));
      stage.classList.remove('phase-portal');
      stage.classList.add('phase-bloom');
      showArt(portalImg, art);   // the portal grows - the full artwork instead of a square crop
      if (rank(rarity) >= 2) stage.classList.add('is-big');
      label.textContent = 'NEW SKIN';
      label.classList.add('is-final');
      Sfx.land(rarity, 1);
      shards(stage, rarity, rank(rarity) >= 2 ? 46 : 30, 340);
      await wait(skipRequested ? 60 : Motion.t(1300));
    })();
  }

  // ======================================================================
  //  OPENING STYLES (chests only - unlocking and rerolling keep their ceremonies)
  // ======================================================================

  /*
   * The player picks how chests open (Settings, lootforge.revealStyle): the Shrine
   * (the default) or the Reels. Both keep the same rules: the rarity shows first,
   * the item only after it, Skip ends it at any moment and fast mode shortens it.
   * Without WebGL2 or the shrine's files the Shrine falls back to the Reels.
   * Rozhodnuti uzivatele: jen tyhle dva - Vault, Warp a Pack byly prumerne vedle svatyne.
   */
  const STYLES = [
    { id: 'shrine', name: 'Shrine', desc: 'The big one. Fly into a rendered 3D shrine, spin the chest, click to charge it up through the rarities and blow its lid off.' },
    { id: 'reels', name: 'Reels', desc: 'Spinning 3D drums. The classic.' },
  ];

  const Style = {
    get id() {
      let v = null;
      try { v = localStorage.getItem('lootforge.revealStyle'); } catch (_) { /* default */ }
      // nezname (i stare vault / warp / pack / random) = vychozi svatyne
      return STYLES.some((s) => s.id === v) ? v : 'shrine';
    },
    set id(v) {
      if (STYLES.some((s) => s.id === v)) localStorage.setItem('lootforge.revealStyle', v);
    },
    /** The style for this opening. */
    pick() { return this.id; },
  };

  /**
   * Opens chests in the chosen style. The reels pick their own mode by the count.
   * `container` = what was opened ('chest' / 'capsule' / 'orb') - the shrine shows that one.
   */
  function open(drops, filler, host, style, container) {
    // through the public object, so the tests can see which one ran
    const s = style || Style.pick();
    if (s === 'shrine') return api.shrine(drops, filler, host, container);
    if (drops.length === 1) return api.play(drops[0], filler, host);
    if (drops.length <= MAX_ROWS) return api.playMulti(drops, filler, host);
    return api.cascade(drops, host);
  }

  const bestOf = (drops) => drops.reduce((b, d) => (rank(d.rarity) > rank(b.rarity) ? d : b), drops[0]);

  /** Polled like wait(): until `cond()` holds, Skip comes, or `ms` runs out. */
  function waitUntil(cond, ms) {
    return new Promise((resolve) => {
      const t0 = performance.now();
      (function step() {
        if (skipRequested || cond() || performance.now() - t0 >= ms) return resolve();
        setTimeout(step, 40);
      })();
    });
  }

  /** Re-triggers a one-off CSS animation class (the reflow restarts it). */
  function retrigger(el, cls) {
    if (!el || !el.classList) return;
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
  }

  function hit(stage, rarity) {
    retrigger(stage, 'is-hit');
    setTimeout(() => stage.classList.remove('is-hit'), 480);
    if (rank(rarity) >= 3) {
      retrigger(stage, 'is-quake');
      setTimeout(() => stage.classList.remove('is-quake'), 950);
    }
  }

  // the colours for the canvases (the shrine, the forge)
  const RARITY_RGB = {
    GOLD: [200, 170, 110], DEFAULT: [122, 139, 156], EPIC: [25, 201, 220], LEGENDARY: [232, 50, 58],
    MYTHIC: [214, 42, 208], ULTIMATE: [240, 138, 20], TRANSCENDENT: [183, 155, 224], EXALTED: [212, 198, 90],
  };

  /** The colour for the canvas: the app's CSS variable when there is one, else the table. */
  function rgbOf(rarity) {
    try {
      const v = getComputedStyle(document.documentElement).getPropertyValue(`--r-${String(rarity).toLowerCase()}`).trim();
      const m = /^#([0-9a-f]{6})$/i.exec(v);
      if (m) return [0, 2, 4].map((k) => parseInt(m[1].slice(k, k + 2), 16));
    } catch (_) { /* the table below */ }
    return (RARITY_RGB[rarity] || RARITY_RGB.GOLD).slice();
  }

  // --- SHRINE: a pre-rendered Blender scene you play with ----------------------

  /*
   * Rendered in Blender (scripts/shrine/), in four pieces the browser puts together:
   *   intro.webm    the camera flies in between the pillars (an empty shrine - the container
   *                 materializes at its end)
   *   loop.webm     the shrine WITHOUT the chest, seamlessly looping while the player plays
   *   chest.webp    the chest alone in 72 turns - drawn over the loop, turned by the mouse
   *   finale.webm   the lid blows off, the camera climbs and the shrine sinks into the dark
   * The container follows what was opened (SHRINE_MODELS): a capsule and an orb have their own
   * folder (shrine/capsule/, shrine/orb/) with their turns and their finale, opened over the
   * shrine without the chest and baked into one video (scripts/shrine/encode.py --bake).
   * Every video holds two layers stacked: the base and the magic light, white, split into
   * channels (R the shrine, G veins tier 1, B veins tier 2+3; the chest's R/G/B = tiers 1/2/3).
   * A WebGL shader tints the magic with the colour of the rarity, switches the vein tiers on
   * as the player charges the chest up, blooms it, and adds the drifting fog, the sun of rays
   * and the wave over the floor. Without WebGL2 or the files the reels open the chests.
   *
   * The player drags the chest to spin it (inertia, it leans when it stops hard), every click
   * charges it one rarity up until the real one, the next click opens it. It waits for the
   * player as long as it takes - only the fast mode charges and opens it by itself.
   */
  const SHRINE_DIR = 'shrine/';
  // nadoby: kapsle a orb maji vlastni atlas otoceni a finale; shadow = polomer stinu pod nimi (m)
  const SHRINE_MODELS = {
    chest: { shadow: 0.85 },
    capsule: { shadow: 0.7 },
    orb: { shadow: 0.8 },
  };
  // the physics of the chest - the same numbers as the Blender simulation
  const SPIN = {
    drag: 0.010, friction: 1.6, leanK: 90, leanC: 7, leanGain: 0.08, leanMax: 9 * Math.PI / 180,
    lift: 0.018, glow: 0.22, bob: 0.035,
  };
  let shrineAssets = null;
  const shrineModels = new Map();
  let shrineWarmUntil = 0;

  const shrineGet = async (f) => {
    const res = await fetch(SHRINE_DIR + f);
    if (!res.ok) throw new Error(`${f}: ${res.status}`);
    return res;
  };
  const shrineBlob = async (f) => URL.createObjectURL(await (await shrineGet(f)).blob());
  const shrineImage = (url) => new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('shrine image'));
    img.src = url;
  });

  /**
   * Everything at once, as blob URLs - the loop's jump back must never wait on the network.
   * A capsule or an orb brings its own turns and finale; the intro and the loop are shared.
   */
  function loadShrine(model) {
    if (model && model !== 'chest' && SHRINE_MODELS[model]) {
      if (!shrineModels.has(model)) {
        const p = (async () => {
          const base = await loadShrine();
          const dir = `${model}/`;
          const m = await (await shrineGet(dir + 'model.json')).json();
          const [finale, chest, magic] = await Promise.all(['finale.webm', 'chest.webp', 'chest-magic.webp'].map((f) => shrineBlob(dir + f)));
          return {
            model,
            meta: { ...base.meta, chest: m.chest, finale: { ...base.meta.finale, ...m.finale } },
            urls: { ...base.urls, finale },
            chest: await shrineImage(chest),
            magic: await shrineImage(magic),
          };
        })();
        p.catch(() => shrineModels.delete(model));
        shrineModels.set(model, p);
      }
      return shrineModels.get(model);
    }
    if (shrineAssets) return shrineAssets;
    shrineAssets = (async () => {
      const meta = await (await shrineGet('shrine.json')).json();
      const [intro, loop, finale, chest, magic] = await Promise.all(
        ['intro.webm', 'loop.webm', 'finale.webm', 'chest.webp', 'chest-magic.webp'].map(shrineBlob));
      return { model: 'chest', meta, urls: { intro, loop, finale }, chest: await shrineImage(chest), magic: await shrineImage(magic) };
    })();
    shrineAssets.catch(() => { shrineAssets = null; });
    return shrineAssets;
  }

  function videoReady(video, ms) {
    return new Promise((resolve, reject) => {
      if (typeof video.play !== 'function' || typeof video.addEventListener !== 'function') return reject(new Error('no video'));
      if (video.readyState >= 3) return resolve();
      const timer = setTimeout(() => reject(new Error('video timeout')), ms);
      video.addEventListener('canplay', () => { clearTimeout(timer); resolve(); }, { once: true });
      video.addEventListener('error', () => { clearTimeout(timer); reject(new Error('video error')); }, { once: true });
    });
  }

  function makeVideo(url) {
    const v = document.createElement('video');
    v.muted = true;
    v.playsInline = true;
    v.preload = 'auto';
    v.src = url;
    return v;
  }

  /** The pinhole camera of the render, to put 2D effects onto the 3D scene. */
  function shrineCamera(cam, lens, sensor) {
    const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const norm = (a) => { const l = Math.hypot(a[0], a[1], a[2]); return [a[0] / l, a[1] / l, a[2] / l]; };
    const F = norm(sub(cam.target, cam.pos));
    const R = norm(cross(F, [0, 0, 1]));
    const U = cross(R, F);
    const tanX = sensor / 2 / lens;
    const aspect = 16 / 9;
    return {
      pos: cam.pos, F, R, U, tanX,
      /** world -> [x, y] on the frame, 0..1, y down */
      project(p) {
        const d = sub(p, cam.pos);
        const z = dot(d, F);
        return [0.5 + 0.5 * dot(d, R) / (z * tanX), 0.5 - 0.5 * dot(d, U) / (z * tanX / aspect)];
      },
    };
  }

  const SHRINE_VS = `#version 300 es
    uniform vec2 u_quad[4];
    out vec2 v_uv;
    void main() {
      vec2 c = vec2[4](vec2(0.0, 0.0), vec2(1.0, 0.0), vec2(0.0, 1.0), vec2(1.0, 1.0))[gl_VertexID];
      v_uv = c;
      vec2 p = u_quad[gl_VertexID];                    // 0..1 on the frame, y down
      gl_Position = vec4(p.x * 2.0 - 1.0, 1.0 - p.y * 2.0, 0.0, 1.0);
    }`;

  // the scene: base + tinted magic + bloom, fog, the sun of rays, the wave over the floor
  const SHRINE_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    out vec4 o;
    uniform sampler2D u_vid;
    uniform vec3 u_tint;
    uniform float u_level, u_v1, u_v2, u_flash, u_time, u_fog;
    uniform vec2 u_sun;
    uniform float u_sunA, u_sunRot;
    uniform vec3 u_camPos, u_camR, u_camU, u_camF;
    uniform float u_tanX, u_floorZ, u_waveR, u_waveA;
    uniform float u_heat;
    uniform vec2 u_hot;
    uniform vec3 u_shadow;          // vyska podstavce, polomer stinu, sila
    float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
    float noise(vec2 p) {
      vec2 i = floor(p), f = fract(p);
      f = f * f * (3.0 - 2.0 * f);
      return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
    }
    float fbm(vec2 p) { return 0.55 * noise(p) + 0.3 * noise(p * 2.1 + 3.7) + 0.15 * noise(p * 4.3 + 9.1); }
    void main() {
      vec2 uv = v_uv;
      vec2 bUV = vec2(uv.x, uv.y * 0.5);
      vec2 mUV = vec2(uv.x, 0.5 + uv.y * 0.5);
      // slevarna: vzduch nad zhavym kovem se tetelí (posun jen tam, kam stoupa teplo zespodu)
      if (u_heat > 0.0) {
        vec3 hb = textureLod(u_vid, vec2(uv.x, min(uv.y + 0.07, 1.0) * 0.5), 4.5).rgb;
        float hot = smoothstep(0.35, 0.9, hb.r - hb.b * 0.8) * u_heat;
        vec2 w = vec2(noise(uv * vec2(9.0, 5.0) + vec2(0.0, u_time * 2.2)), noise(uv * vec2(7.0, 4.0) - vec2(u_time * 1.3, u_time * 1.9))) - 0.5;
        bUV += w * vec2(0.0035, 0.0025) * hot;
      }
      vec3 base = texture(u_vid, bUV).rgb;
      vec3 m = texture(u_vid, mUV).rgb;
      vec3 b = textureLod(u_vid, mUV, 3.5).rgb * 0.55 + textureLod(u_vid, mUV, 5.5).rgb * 0.6;
      float env = (m.r + b.r * 1.2) * u_level;
      float veins = (m.g + b.g) * u_v1 + (m.b + b.b) * u_v2;
      vec2 ndc = vec2(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0);
      vec3 dir = u_camF + u_camR * ndc.x * u_tanX + u_camU * ndc.y * u_tanX / (16.0 / 9.0);
      // mekky stin pod nadobou na podstavci (svatyne je vyrenderovana bez ni)
      if (u_shadow.z > 0.0 && dir.z < -0.001) {
        vec3 p = u_camPos + dir * ((u_shadow.x - u_camPos.z) / dir.z);
        float r = length(p.xy) / u_shadow.y;
        base *= 1.0 - u_shadow.z * exp(-r * r * 2.2);
      }
      vec3 col = base + u_tint * (env + veins);
      // the wave runs out over the floor and lights the lines it crosses
      if (dir.z < -0.001 && u_waveA > 0.0) {
        vec3 p = u_camPos + dir * ((u_floorZ - u_camPos.z) / dir.z);
        float d = (length(p.xy) - u_waveR) / 0.45;
        col += u_tint * exp(-d * d) * u_waveA * (0.18 + 3.0 * (m.r + b.r));
      }
      // the sun of rays behind the chest
      if (u_sunA > 0.0) {
        vec2 d = (uv - u_sun) * vec2(16.0 / 9.0, 1.0);
        float r = length(d);
        float a = atan(d.y, d.x);
        float rays = pow(max(0.0, cos(a * 18.0 + u_sunRot)), 6.0) + 0.6 * pow(max(0.0, cos(a * 29.0 - u_sunRot * 1.7)), 10.0);
        col += u_sunA * (u_tint * rays * exp(-r * 2.6) * 1.4 + mix(u_tint, vec3(1.0), 0.5) * exp(-r * r * 40.0));
      }
      // the fog never stands still: two layers drifting against each other, thicker low down
      vec2 q = uv * vec2(2.6, 1.6);
      float f = fbm(q + vec2(u_time * 0.035, u_time * 0.006)) * fbm(q * 1.4 + vec2(-u_time * 0.05, 0.3));
      float low = smoothstep(0.25, 0.95, uv.y) * 0.7 + 0.3;
      col += mix(vec3(0.42, 0.52, 0.68), vec3(0.5, 0.3, 0.16), min(u_heat, 1.0)) * f * low * 0.16 * u_fog + u_tint * f * low * 0.05 * u_fog * u_level;
      if (u_heat > 0.0) {
        // zhavy kov dycha (pomale kolisani jasu jen na horkych mistech)
        float glow = smoothstep(0.45, 1.0, base.r - base.b * 0.7);
        col += base * glow * (0.07 * sin(u_time * 2.3 + uv.x * 9.0) + 0.05 * noise(uv * 14.0 + u_time * 0.8)) * u_heat;
        // jiskry stoupaji z formy: mrizka bunek ujizdi nahoru, v kazde jedna jiskra, ktera dohasina
        vec2 a = (uv - u_hot) * vec2(16.0 / 9.0, 1.0);
        float sp = 0.0;
        for (int i = 0; i < 3; i++) {
          float fi = float(i);
          vec2 n = vec2(16.0 + fi * 5.0, 11.0 + fi * 3.0);           // bunek na jednotku (sirka, vyska)
          vec2 g = a * n + vec2(0.0, u_time * (0.22 + 0.06 * fi) * n.y + fi * 5.3);
          vec2 id = floor(g);
          float h = hash(id + fi * 17.0);
          if (h > 0.8) {
            vec2 c = vec2(hash(id + 3.1), hash(id + 7.7)) * 0.6 + 0.2;
            c.x += 0.2 * sin(u_time * (1.3 + h) + h * 40.0);
            float d = length((fract(g) - c) / n) * 300.0;             // ~ pixely pri 720p
            float life = fract(h * 13.0 + u_time * 0.35);
            float flick = 0.65 + 0.35 * sin(u_time * (17.0 + 9.0 * h) + h * 90.0);
            sp += (smoothstep(1.6, 0.3, d) + 0.35 * exp(-d * d * 0.08)) * flick * (1.0 - life * life) * (1.0 - 0.3 * fi);
          }
        }
        // jen v uzkem sloupci nad formou, ridnou do vysky
        float zone = exp(-a.x * a.x * 34.0) * smoothstep(0.04, -0.04, a.y) * exp(a.y * 2.2);
        col += vec3(1.0, 0.5, 0.16) * sp * zone * 2.0 * u_heat;
      }
      col += mix(u_tint, vec3(1.0), 0.45) * u_flash * 0.35;
      o = vec4(col, 1.0);
    }`;

  // the chest: one turn of the atlas blended into the next, its veins by tier
  const CHEST_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    out vec4 o;
    uniform sampler2D u_base, u_mag;
    uniform vec4 u_a, u_b;          // the two cells of the atlas: x, y, w, h
    uniform float u_mix, u_glow, u_light, u_alpha, u_form;
    uniform vec3 u_tint, u_tiers;
    void main() {
      vec2 ua = u_a.xy + v_uv * u_a.zw, ub = u_b.xy + v_uv * u_b.zw;
      vec4 c = mix(texture(u_base, ua), texture(u_base, ub), u_mix);
      vec3 m = mix(texture(u_mag, ua).rgb + textureLod(u_mag, ua, 2.5).rgb * 0.8,
                   texture(u_mag, ub).rgb + textureLod(u_mag, ub, 2.5).rgb * 0.8, u_mix);
      vec3 glow = u_tint * dot(m, u_tiers) * u_glow;
      // zhmotneni: obrys vzplane v barve, telo se z nej vynori
      float a = c.a * u_alpha;
      vec3 form = mix(u_tint, vec3(1.0), 0.35) * u_form * (c.a + textureLod(u_base, ua, 3.0).a * 0.6);
      o = vec4(c.rgb * a * u_light + glow * u_alpha + form, a);
    }`;

  function shrineGL(gl, canvas, assets) {
    const program = (fs) => {
      const p = gl.createProgram();
      for (const [type, src] of [[gl.VERTEX_SHADER, SHRINE_VS], [gl.FRAGMENT_SHADER, fs]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, src);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
      }
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      const loc = {};
      return { p, u: (n) => (n in loc ? loc[n] : (loc[n] = gl.getUniformLocation(p, n))) };
    };
    const texture = (src) => {
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (src) {
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src);
        gl.generateMipmap(gl.TEXTURE_2D);
      }
      return t;
    };
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    const scene = program(SHRINE_FS);
    const chest = program(CHEST_FS);
    const vid = texture(null);
    const atlasBase = texture(assets.chest);
    const atlasMag = texture(assets.magic);
    gl.bindVertexArray(gl.createVertexArray());
    const full = new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]);
    let lastVideo = null;
    let lastTime = -1;

    return {
      /** Draws one frame. `s` is the whole look of the moment (see shrine()). */
      draw(video, s) {
        const dpr = Math.min(this.dpr || 1.5, window.devicePixelRatio || 1);
        const cw = Math.max(2, Math.round(canvas.clientWidth * dpr));
        const ch = Math.max(2, Math.round(canvas.clientHeight * dpr));
        if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
        gl.viewport(0, 0, cw, ch);
        // a new video frame goes up (with its mipmaps - they are the bloom)
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, vid);
        if (video.readyState >= 2 && (video !== lastVideo || video.currentTime !== lastTime)) {
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, video);
          gl.generateMipmap(gl.TEXTURE_2D);
          lastVideo = video;
          lastTime = video.currentTime;
        }
        gl.disable(gl.BLEND);
        gl.useProgram(scene.p);
        const u = scene.u;
        gl.uniform2fv(u('u_quad'), full);
        gl.uniform1i(u('u_vid'), 0);
        gl.uniform3fv(u('u_tint'), s.tint);
        gl.uniform1f(u('u_level'), s.level);
        gl.uniform1f(u('u_v1'), s.v1);
        gl.uniform1f(u('u_v2'), s.v2);
        gl.uniform1f(u('u_flash'), s.flash);
        gl.uniform1f(u('u_time'), s.time);
        gl.uniform1f(u('u_fog'), s.fog);
        gl.uniform2fv(u('u_sun'), s.sun);
        gl.uniform1f(u('u_sunA'), s.sunA);
        gl.uniform1f(u('u_sunRot'), s.sunRot);
        const c = s.cam;
        gl.uniform3fv(u('u_camPos'), c.pos);
        gl.uniform3fv(u('u_camR'), c.R);
        gl.uniform3fv(u('u_camU'), c.U);
        gl.uniform3fv(u('u_camF'), c.F);
        gl.uniform1f(u('u_tanX'), c.tanX);
        gl.uniform1f(u('u_floorZ'), s.floorZ);
        gl.uniform1f(u('u_waveR'), s.waveR);
        gl.uniform1f(u('u_waveA'), s.waveA);
        gl.uniform1f(u('u_heat'), s.heat || 0);
        gl.uniform2fv(u('u_hot'), s.hot || [0.5, 0.85]);
        gl.uniform3fv(u('u_shadow'), s.shadow || [0, 1, 0]);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

        if (!s.chest) return;
        const k = s.chest;
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.useProgram(chest.p);
        const v = chest.u;
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, atlasBase);
        gl.activeTexture(gl.TEXTURE2);
        gl.bindTexture(gl.TEXTURE_2D, atlasMag);
        gl.uniform1i(v('u_base'), 1);
        gl.uniform1i(v('u_mag'), 2);
        gl.uniform2fv(v('u_quad'), k.quad);
        gl.uniform4fv(v('u_a'), k.a);
        gl.uniform4fv(v('u_b'), k.b);
        gl.uniform1f(v('u_mix'), k.mix);
        gl.uniform1f(v('u_glow'), k.glow);
        gl.uniform1f(v('u_light'), k.light);
        gl.uniform1f(v('u_alpha'), k.alpha == null ? 1 : k.alpha);
        gl.uniform1f(v('u_form'), k.form || 0);
        gl.uniform3fv(v('u_tint'), s.tint);
        gl.uniform3fv(v('u_tiers'), k.tiers);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      },
    };
  }

  // --- the cards (the approved clean design) ---

  const CARD_W = 220;
  const CARD_H = 317;
  const CARD_PX = 440;          // pixels per metre at 3 m, where a card is drawn 1:1
  const KIND_LABEL = {
    SKIN_RENTAL: 'Skin shard', SKIN: 'Skin', CHAMPION_RENTAL: 'Champion shard', CHAMPION: 'Champion',
    WARDSKIN_RENTAL: 'Ward skin shard', WARDSKIN: 'Ward skin', EMOTE: 'Emote', SUMMONERICON: 'Icon',
    CURRENCY: 'Currency', CHEST: 'Chest', MATERIAL: 'Material', COMPANION: 'Little Legend',
    TFT_MAP_SKIN: 'Arena skin', TFT_DAMAGE_SKIN: 'Boom', STATSTONE: 'Eternal', STATSTONE_SHARD: 'Eternal shard',
  };
  const smooth = (t) => { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); };
  const backOut = (t, k = 1.25) => { t = clamp(t, 0, 1); return 1 + (k + 1) * (t - 1) ** 3 + k * (t - 1) ** 2; };
  const bez = (a, b, c, d, t) => { const u = 1 - t; return a * u * u * u + b * 3 * u * u * t + c * 3 * u * t * t + d * t * t * t; };

  /** The same thing several times becomes one card with a count (by name, like the summary). */
  function mergeDrops(drops) {
    const merged = new Map();
    for (const d of drops) {
      const key = `${d.type}|${d.name}|${d.rarity}`;
      const prev = merged.get(key);
      if (prev) prev.count += d.count || 1;
      else merged.set(key, { ...d, count: d.count || 1 });
    }
    return [...merged.values()];
  }

  /**
   * Where the cards land: one big card; up to seven in a fan curving round the viewer;
   * more in two fans one above the other. x, y in metres from the middle, d the depth.
   */
  function shrineFormation(n) {
    if (n === 1) return [{ x: 0, y: 0, d: 2.45, yaw: 0, roll: 0, size: 1.25 }];
    const fan = (count, y, step, d0, size) => Array.from({ length: count }, (_, j) => {
      const k = j - (count - 1) / 2;
      const phi = k * step;
      return { x: 3.2 * Math.sin(phi), y: y - 0.04 * k * k * size, d: d0 + 3.2 * (1 - Math.cos(phi)), yaw: -phi, roll: -k * 3 * size, size };
    });
    if (n <= 7) return fan(n, -0.04, n <= 5 ? 0.18 : 0.155, n <= 5 ? 3.0 : 3.4, 1);
    const top = Math.ceil(n / 2);
    const step = top <= 5 ? 0.16 : 0.125;
    return fan(top, 0.4, step, 3.6, 0.78).concat(fan(n - top, -0.42, step, 3.6, 0.78));
  }

  function shrineCardHtml(d, big) {
    const r = d.rarity || 'DEFAULT';
    const label = r === 'DEFAULT' ? '' : (RARITY_LABEL[r] || r);
    const img = d.img ? esc(d.img) : '';
    // a few big cards get the sharper centred splash; the tile stays under it in case it fails
    const layers = big && d.splash && !d.icon ? `url('${esc(d.splash)}'), url('${img}')` : `url('${img}')`;
    const art = !img ? '<div class="sc-art sc-glyph"></div>'
      : d.icon ? `<div class="sc-bg" style="background-image:${layers}"></div><div class="sc-art is-icon" style="background-image:${layers}"></div>`
        : `<div class="sc-art" style="background-image:${layers}"></div>`;
    return `
      <div class="sc-face sc-back"><div class="sc-mark"><i></i></div><div class="sc-line"></div><div class="sc-sheen"></div></div>
      <div class="sc-face sc-front">${art}<div class="sc-shade"></div>
        <div class="sc-meta">${label ? `<b>${label}</b>` : ''}<span>${esc(d.name)}${d.count > 1 ? ` &times;${d.count.toLocaleString('en-US')}` : ''}</span><em>${esc(KIND_LABEL[d.type] || '')}</em></div>
        <div class="sc-line"></div><div class="sc-sheen"></div></div>
      <div class="sc-flash"></div>`;
  }

  /** The card's thickness: strips along its rounded outline (each corner in three steps). */
  function cardEdges(el) {
    const R = 14;
    const pts = [];
    const corner = (cx, cy, a0) => {
      for (let k = 0; k <= 3; k++) {
        const a = a0 + (k / 3) * Math.PI / 2;
        pts.push([cx + R * Math.cos(a), cy + R * Math.sin(a)]);
      }
    };
    corner(CARD_W - R, R, -Math.PI / 2);
    corner(CARD_W - R, CARD_H - R, 0);
    corner(R, CARD_H - R, Math.PI / 2);
    corner(R, R, Math.PI);
    return pts.map((p, i) => {
      const q = pts[(i + 1) % pts.length];
      const len = Math.hypot(q[0] - p[0], q[1] - p[1]) + 0.5;
      const ang = Math.atan2(q[1] - p[1], q[0] - p[0]);
      const e = makeEl('sc-edge');
      e.style.width = `${len.toFixed(1)}px`;
      e.style.transform = `translate(${p[0].toFixed(1)}px, ${p[1].toFixed(1)}px) rotate(${ang.toFixed(4)}rad) translateY(-50%) rotateX(90deg)`;
      e.normal = ang - Math.PI / 2;
      el.appendChild(e);
      return e;
    });
  }

  function shrine(drops, filler, host, container) {
    skipRequested = false;
    const best = bestOf(drops);
    const top = rank(best.rarity);

    return (async () => {
      let assets;
      let gfx;
      const stage = makeEl('ox-stage sx-stage', `
        <canvas class="sx-canvas"></canvas>
        <div class="sx-sun"></div>
        <canvas class="sx-trails"></canvas>
        <div class="sx-world"></div>
        <div class="sx-hint"></div>`);
      const canvas = stage.querySelector('.sx-canvas');
      try {
        const gl = typeof canvas.getContext === 'function'
          && canvas.getContext('webgl2', { alpha: false, antialias: false, premultipliedAlpha: true });
        if (!gl) throw new Error('no WebGL2');
        const timeout = (p) => Promise.race([p, new Promise((_, reject) => setTimeout(() => reject(new Error('shrine timeout')), 12000))]);
        // nadoba podle otevrene veci; kdyz jeji soubory chybi, otevre se truhla
        assets = await timeout(loadShrine(container)).catch(() => timeout(loadShrine()));
        gfx = shrineGL(gl, canvas, assets);
      } catch (err) {
        // no files (an old build), no WebGL2, no codec: the reels still work
        return open(drops, filler, host, 'reels');
      }
      const meta = assets.meta;
      const model = SHRINE_MODELS[assets.model] || SHRINE_MODELS.chest;
      const videos = { intro: makeVideo(assets.urls.intro), loop: makeVideo(assets.urls.loop), finale: makeVideo(assets.urls.finale) };
      videos.loop.loop = true;
      try {
        await Promise.all([videoReady(videos.intro, 5000), videoReady(videos.loop, 5000), videoReady(videos.finale, 5000)]);
      } catch (err) {
        return open(drops, filler, host, 'reels');
      }

      stage.style.setProperty('--win', 'var(--gold)');
      // bez napisu rarity (COMMON, EPIC...) - raritu ukazuje barva zilek, paprsku a podlahy
      host.innerHTML = '';
      host.appendChild(stage);
      const hint = stage.querySelector('.sx-hint');
      const world = stage.querySelector('.sx-world');
      const sunEl = stage.querySelector('.sx-sun');
      const trails = stage.querySelector('.sx-trails');
      const tctx = trails.getContext ? trails.getContext('2d') : null;

      const cam = shrineCamera(meta.loop.camera, meta.loop.lens, meta.loop.sensor);
      const atlas = meta.chest.atlas;
      const crop = meta.chest.crop;
      const pivot = cam.project([0, 0, meta.loop.chest_z]);        // the chest's bottom: it leans around it
      const mPerY = pivot[1] - cam.project([0, 0, meta.loop.chest_z + 1])[1];   // one metre up, on the frame
      const centre = meta.chest.chest_centre ? meta.chest.chest_centre.slice(0, 2) : cam.project([0, 0, meta.loop.chest_z + 0.5]);
      const rate = Motion.fast ? 1.8 : 1;
      Object.values(videos).forEach((v) => { v.playbackRate = rate; });

      // the whole state of the scene
      const S = {
        phase: 'intro', video: videos.intro, rarity: 0, t0: performance.now(), t: 0,
        yaw: 0, omega: 0, prevOmega: 0, lean: 0, leanV: 0, lift: 0, flash: 0,
        burstT: 99, waveT: 99, sunRot: 0, dragging: false, moved: 0, lastX: 0, lastMove: 0,
        lastInput: performance.now(), snapFrom: 0, snapT: 0, dark: 0, running: true, done: false,
        appear: 0,
      };
      // podkres svatyne (dron, vitr, vzduch kolem tocici se truhly)
      const amb = Sfx.ambience();
      const mouthOf = (time) => {
        const m = meta.finale.mouth[clamp(Math.round(time * 30), 0, meta.finale.mouth.length - 1)];
        return [m[0], m[1]];
      };
      const tintOf = (r) => rgbOf(r === 0 ? 'GOLD' : RARITY_RANK[r]).map((c) => c / 255);

      const look = () => {
        const speed = Math.abs(S.omega);
        const r = S.rarity;
        const bt = S.burstT;
        const wt = S.waveT;
        const finale = S.phase === 'finale' || S.phase === 'cards';
        const out = {
          tint: tintOf(r), time: S.t, flash: S.flash, fog: 1 - S.dark,
          level: (0.9 + 0.35 * r) * (1 + 1.5 * S.flash + 0.08 * speed),
          v1: finale && r >= 1 ? 1.6 * (1 + S.flash) : 0,
          v2: finale && r >= 2 ? 1.6 * (1 + S.flash) : 0,
          sun: finale ? mouthOf(S.video.currentTime) : centre, sunA: bt < 4 ? 1.1 * Math.exp(-bt * 2.4) * (1 + 0.3 * r) : 0, sunRot: S.sunRot,
          // the wave needs the still camera - in the finale the rendered shock ring does its job
          cam, floorZ: meta.loop.floor_z, waveR: wt * 7, waveA: !finale && wt < 4 ? 2.2 * Math.exp(-wt * 1.1) : 0,
          chest: null, shadow: null,
        };
        // stin pod nadobou: roste s ni, ve finale zmizi s vybuchem (kamera se pak hne a truhla
        // ma stin vyrenderovany ve svem finale)
        const ft = finale ? S.video.currentTime : 0;
        const sh = finale ? (assets.model === 'chest' ? 0 : 1 - smooth((ft - meta.finale.lid) / 0.4)) : smooth(S.appear);
        if (sh > 0) out.shadow = [meta.loop.chest_z, model.shadow, 0.55 * sh];
        if (S.phase === 'loop' || S.phase === 'snap' || (S.phase === 'intro' && S.appear > 0)) {
          // the turn: the nearest two of the 72 frames, blended
          const turns = ((S.yaw / (2 * Math.PI)) % 1 + 1) % 1 * atlas.count;
          const i = Math.floor(turns) % atlas.count;
          const j = (i + 1) % atlas.count;
          const cell = (n) => {
            const c = n % atlas.cols;
            const row = Math.floor(n / atlas.cols);
            return [c / atlas.cols, row / atlas.rows, 1 / atlas.cols, 1 / atlas.rows];
          };
          // the lean around the chest's foot, the lift and the bob - on the frame, in pixels of 1280 x 720
          const ap = smooth(S.appear);
          const up = (SPIN.bob * Math.sin(S.t * Math.PI) + S.lift + 0.06 * S.flash + 0.12 * (1 - ap)) * mPerY;
          const sc = 0.88 + 0.12 * backOut(S.appear, 1.6);
          const px = (p) => [p[0] * 1280, p[1] * 720];
          const pv = px(pivot);
          const cs = Math.cos(S.lean);
          const sn = Math.sin(S.lean);
          const corner = (x, y) => {
            const [qx, qy] = px([x, y - up]);
            const dx = (qx - pv[0]) * sc;
            const dy = (qy - pv[1]) * sc;
            return [(pv[0] + dx * cs - dy * sn) / 1280, (pv[1] + dx * sn + dy * cs) / 720];
          };
          out.chest = {
            quad: new Float32Array([...corner(crop[0], crop[1]), ...corner(crop[2], crop[1]), ...corner(crop[0], crop[3]), ...corner(crop[2], crop[3])]),
            a: cell(i), b: cell(j), mix: turns - Math.floor(turns),
            glow: 1.4 * (1 + speed * SPIN.glow + 2.5 * S.flash),
            light: 1 + 0.25 * S.flash,
            tiers: [r >= 1 ? 1 : 0, r >= 2 ? 1 : 0, r >= 3 ? 1 : 0],
            alpha: ap, form: 2.4 * (1 - ap) * Math.min(1, S.appear * 5),
          };
        }
        return out;
      };

      // --- the loop of the scene ---
      let last = performance.now();
      const step = (now) => {
        const dt = Math.min(0.05, (now - last) / 1000);
        last = now;
        S.t += dt;
        if (S.phase === 'loop' && !S.dragging) {
          S.omega *= Math.exp(-SPIN.friction * dt);
          S.yaw += S.omega * dt;
          if (Math.abs(S.omega) < 0.02) S.omega = 0;
        } else if (S.phase === 'snap') {
          S.snapT += dt;
          const k = Math.min(1, S.snapT / Motion.t(900) * 1000);
          const yaw = S.snapFrom + (S.snapTo - S.snapFrom) * (1 - (1 - k) ** 3);
          S.omega = (yaw - S.yaw) / Math.max(dt, 1e-3);
          S.yaw = yaw;
        }
        // the lean: a damped spring kicked by the angular deceleration
        const alpha = (S.omega - S.prevOmega) / Math.max(dt, 1e-3);
        S.prevOmega = S.omega;
        const acc = -SPIN.leanK * S.lean - SPIN.leanC * S.leanV - SPIN.leanGain * alpha;
        S.leanV += acc * dt;
        S.lean = clamp(S.lean + S.leanV * dt, -SPIN.leanMax, SPIN.leanMax);
        S.lift += (Math.min(0.25, Math.abs(S.omega) * SPIN.lift) - S.lift) * Math.min(1, dt * 4);
        if (amb) amb.set(Math.abs(S.omega));
        S.flash *= Math.exp(-dt * 4);
        S.burstT += dt;
        S.waveT += dt;
        S.sunRot += dt * 0.25;
        // nadoba se zhmotni na konci uvodu (kamera uz skoro stoji), dokonci se ve smycce
        if (S.appear < 1 && (S.phase !== 'intro' || S.video.currentTime >= S.video.duration - 0.35 * rate)) {
          if (S.appear === 0) {
            Sfx.bell(NOTE(19), 1.4, 0.03, 0, { wet: 0.75 });
            Sfx.bell(NOTE(26), 1.8, 0.018, 0.08, { wet: 0.8, pan: 0.3 });
          }
          S.appear = Math.min(1, S.appear + dt / 0.8);
        }
        // the shrine sinks into the dark (as in render.py) - the drawn fog with it
        if (S.phase === 'finale') S.dark = smooth((S.video.currentTime - 3.2) / 3.0);
        // sama se nabiji a otevira jen v rychlem rezimu - jinak ceka na hrace, i dlouho
        if (S.phase === 'loop' && Motion.fast && now - S.lastInput > 250) autoStep(now);
      };

      const frame = (now) => {
        if (!S.running || stage.isConnected === false) return;
        step(now);
        gfx.draw(S.video, look());
        requestAnimationFrame(frame);
      };

      // --- charging up and opening ---
      const pulse = () => {
        S.flash = 1;
        S.leanV += 2.2;
        S.burstT = 0;
        S.waveT = 0;
      };
      const setHint = (text) => { hint.textContent = text; hint.classList.toggle('is-on', !!text); };
      const upgrade = () => {
        if (S.phase !== 'loop') return;
        if (S.rarity < top) {
          S.rarity += 1;
          pulse();
          const last = S.rarity === top;
          stage.style.setProperty('--glow', rarityVar(RARITY_RANK[S.rarity]));
          Sfx.climb(S.rarity, last);
          if (rank(RARITY_RANK[S.rarity]) >= 3) hit(stage, RARITY_RANK[S.rarity]);
          setHint(last ? 'Click to open' : 'Click to charge');
        } else {
          startOpen();
        }
      };
      let lastAuto = 0;
      const autoStep = (now) => {
        if (now - lastAuto < Motion.t(Motion.fast ? 260 : 700)) return;
        lastAuto = now;
        upgrade();
      };
      let opened;
      const openedP = new Promise((resolve) => { opened = resolve; });
      const startOpen = () => {
        if (S.phase !== 'loop') return;
        setHint('');
        S.phase = 'snap';
        S.snapT = 0;
        S.snapFrom = S.yaw;
        S.snapTo = Math.round(S.yaw / (2 * Math.PI)) * 2 * Math.PI;
        S.omega = 0;
        const go = () => {
          if (S.phase !== 'snap') return;
          if (S.snapT < Motion.t(900) / 1000) return setTimeout(go, 30);
          videos.finale.currentTime = 0;
          videos.finale.play().catch(() => {});
          // the finale starts from where the loop is: hand over once its first frame is there
          waitUntil(() => videos.finale.currentTime > 0.01, 1500).then(() => {
            S.video = videos.finale;
            S.phase = 'finale';
            S.flash = Math.max(S.flash, 0.5);
            videos.loop.pause();
            opened();
          });
        };
        go();
      };

      // --- the mouse: drag to spin, click to charge ---
      const onDown = (e) => {
        if (S.phase !== 'loop') return;
        S.dragging = true;
        S.moved = 0;
        S.omega = 0;
        S.lastX = e.clientX;
        S.lastMove = performance.now();
        S.lastInput = S.lastMove;
        if (canvas.setPointerCapture) try { canvas.setPointerCapture(e.pointerId); } catch (_) { /* fine */ }
      };
      const onMove = (e) => {
        if (!S.dragging || S.phase !== 'loop') return;
        const now = performance.now();
        const dx = e.clientX - S.lastX;
        const dt = Math.max(1, now - S.lastMove) / 1000;
        S.lastX = e.clientX;
        S.lastMove = now;
        S.lastInput = now;
        S.moved += Math.abs(dx);
        S.yaw += dx * SPIN.drag;
        S.omega = S.omega * 0.6 + (dx * SPIN.drag / dt) * 0.4;
      };
      const onUp = () => {
        if (!S.dragging) return;
        S.dragging = false;
        S.lastInput = performance.now();
        if (S.moved < 4) upgrade();
      };
      canvas.addEventListener('pointerdown', onDown);
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      keyHandler = (e) => {
        if (!(e.key === ' ' || e.code === 'Space' || e.key === 'Enter')) return false;
        // the whole scene keeps the key: whoever mashes space to charge must not skip the finale by it
        if (S.phase === 'loop') {
          S.lastInput = performance.now();
          upgrade();
        }
        return true;
      };
      const cleanup = () => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        keyHandler = null;
      };

      try {
        // --- 1) the intro (skipped when the shrine played a moment ago - Open all) ---
        requestAnimationFrame(frame);
        if (performance.now() < shrineWarmUntil || skipRequested) {
          S.t = 3;
        } else {
          Sfx.flyIn(2.6 / rate);
          await videos.intro.play().catch(() => {});
          await waitUntil(() => videos.intro.ended || videos.intro.currentTime >= videos.intro.duration - 0.04, 9000);
        }
        // --- 2) the chest is the player's ---
        await videos.loop.play().catch(() => {});
        S.video = videos.loop;
        S.phase = 'loop';
        S.lastInput = performance.now();
        videos.intro.pause();
        stage.classList.add('phase-charge');
        setHint(top === 0 ? 'Click to open' : 'Drag to spin · click to charge');
        stage.style.setProperty('--glow', 'var(--gold)');
        await waitUntil(() => S.phase !== 'loop' && S.phase !== 'snap', 600000);
        if (S.phase === 'snap' && !skipRequested) await openedP;
        if (skipRequested) {
          // Skip: the full rarity, the lid already open, the cards on their way
          S.rarity = top;
          S.phase = 'finale';
          videos.finale.currentTime = meta.finale.launch;
          videos.finale.play().catch(() => {});
          S.video = videos.finale;
          videos.loop.pause();
          setHint('');
        }

        // --- 3) the finale: the lid, then the cards rise with the camera ---
        stage.classList.remove('phase-charge');
        stage.classList.add('phase-climax');
        Sfx.rrVortex(meta.finale.lid / rate);
        const fv = videos.finale;
        await waitUntil(() => fv.currentTime >= meta.finale.lid - 0.02 || fv.ended, 6000);
        if (!skipRequested) {
          pulse();
          S.flash = 1.4;
          Sfx.burst(best.rarity || 'DEFAULT');
          Sfx.thud();
          if (amb) amb.stop(3);
          hit(stage, best.rarity);
        }
        await waitUntil(() => fv.currentTime >= meta.finale.launch - 0.02 || fv.ended, 3000);
        await shrineCards(drops, best, stage, world, sunEl, trails, tctx, meta, fv);
      } finally {
        cleanup();
        if (amb) amb.stop(1.5);
        shrineWarmUntil = performance.now() + 25000;
        // the dark lasts a little under the cards, then the drawing stops
        waitUntil(() => videos.finale.ended || videos.finale.paused, 9000).then(() => {
          S.running = false;
          Object.values(videos).forEach((v) => v.pause());
        });
      }
    })();
  }

  /** The cards fly out of the chest, fan out round the viewer and turn one by one, rarest last. */
  function shrineCards(all, best, stage, world, sunEl, trails, tctx, meta, fv) {
    let drops = all.length > 16 ? mergeDrops(all) : all.slice();
    drops.sort((a, b) => rank(b.rarity) - rank(a.rarity));
    drops = drops.slice(0, 16);
    const n = drops.length;
    const heroDrop = drops[0];
    // the rarest takes the middle (of the top row)
    const slots = shrineFormation(n);
    const mid = n <= 7 ? Math.floor(n / 2) : Math.floor(Math.ceil(n / 2) / 2);
    const order = [mid, ...slots.map((_, i) => i).filter((i) => i !== mid)];

    // the scale: the prototype is drawn for a 900 px high window
    const H = stage.clientHeight || 600;
    const W = stage.clientWidth || 1066;
    const k = Math.min(H / 900, W / 1500);
    world.style.transform = `scale3d(${k.toFixed(3)}, ${k.toFixed(3)}, ${k.toFixed(3)})`;
    stage.style.setProperty('--persp', `${Math.round(1400 * k)}px`);

    const cards = drops.map((d, i) => {
      const el = makeEl(`sx-card rare-${d.rarity || 'DEFAULT'}`, shrineCardHtml(d, n <= 7));
      el.style.setProperty('--rc', rarityVar(d.rarity));
      el.style.opacity = '0';
      world.appendChild(el);
      return { el, d, i, slot: slots[order[i]], edges: cardEdges(el), spin: 0, spinV: 0, prev: null, hero: i === 0 && n > 1 };
    });
    const hero = cards[0];
    sunEl.style.setProperty('--sun', rarityVar(heroDrop.rarity));

    // the order of the turns: commons first, the rarest last (a breath before it)
    const RISE = 1.6;
    const STAG = Math.min(0.09, 1 / n);
    const fastK = Motion.t(1000) / 1000;
    let tt = RISE + STAG * n + 0.35 + 0.4;
    const reveal = cards.slice().sort((a, b) => rank(a.d.rarity) - rank(b.d.rarity) || (a.hero - b.hero));
    for (const c of reveal) {
      if (c.hero) tt += 0.9;
      c.tRev = tt;
      tt += n > 8 ? 0.28 : 0.5;
    }
    const tBest = hero.tRev;
    const tEnd = tt + 1.4;

    // where the chest's mouth is when the cards leave, in the world's pixels
    const mouthAt = () => {
      const f = Math.min(meta.finale.mouth.length - 1, Math.max(0, Math.round(fv.currentTime * 30)));
      const m = meta.finale.mouth[f];
      return [(m[0] - 0.5) * W / k, (m[1] - 0.46) * H / k];
    };
    const from = mouthAt();
    const Z0 = -620;
    const P = 1400;
    const fromX = from[0] * (P - Z0) / P;
    const fromY = from[1] * (P - Z0) / P;

    // drag a card to spin it
    let drag = null;
    const onDown = (e) => {
      const el = e.target.closest && e.target.closest('.sx-card');
      const c = el && cards.find((x) => x.el === el);
      if (!c) return;
      drag = { c, x: e.clientX, t: performance.now(), x0: e.clientX, y0: e.clientY, at: performance.now() };
      c.dragging = true;
      c.spinV = 0;
    };
    const onMove = (e) => {
      if (!drag) return;
      const now = performance.now();
      const dx = e.clientX - drag.x;
      const dt = Math.max(1, now - drag.t);
      drag.c.spin += dx * 0.6;
      drag.c.spinV = drag.c.spinV * 0.5 + (dx * 0.6 / dt * 1000) * 0.5;
      drag.x = e.clientX;
      drag.t = now;
    };
    // kliknuti (bez tazeni) na odhalenou kartu skinu = detail (cely splash, video); otevre ho app.js
    const onUp = (e) => {
      if (!drag) return;
      const c = drag.c;
      const click = e && Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) < 6 && performance.now() - drag.at < 400;
      c.dragging = false;
      drag = null;
      if (click && c.el.classList.contains('is-open') && typeof document.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        document.dispatchEvent(new CustomEvent('reel:drop', { detail: c.d }));
      }
    };
    world.addEventListener('pointerdown', onDown);
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);

    if (tctx) {
      trails.width = Math.round(W);
      trails.height = Math.round(H);
    }
    const sr = stage.getBoundingClientRect ? stage.getBoundingClientRect() : { left: 0, top: 0 };
    const played = new Set();
    let t0 = performance.now();
    let done;
    const finished = new Promise((resolve) => { done = resolve; });
    let resolved = false;
    Sfx.whoosh();

    const frame = (now) => {
      if (stage.isConnected === false) { onUp(); return done(); }
      if (skipRequested && (now - t0) / 1000 / fastK < tEnd) t0 = now - tEnd * 1000 * fastK;
      const t = (now - t0) / 1000 / fastK;
      if (tctx) {
        tctx.globalCompositeOperation = 'destination-out';
        tctx.fillStyle = 'rgba(0,0,0,.18)';
        tctx.fillRect(0, 0, trails.width, trails.height);
        tctx.globalCompositeOperation = 'lighter';
      }
      for (const c of cards) {
        const s = c.slot;
        const u = (t - c.i * STAG) / RISE;
        if (u <= 0) { c.el.style.opacity = '0'; continue; }
        c.el.style.opacity = '1';
        const e = backOut(Math.min(1, u));
        const heroK = c.hero ? smooth((t - (tBest - 0.8)) / 0.6) : 0;
        const sRev = t - c.tRev;
        const lift = sRev > 0 && sRev < 0.5 ? Math.sin(Math.PI * sRev / 0.5) * 0.3 : 0;
        const tx = s.x * CARD_PX;
        const ty = -s.y * CARD_PX;
        const tz = -(s.d - 3.0 - lift - 0.35 * heroK) * CARD_PX;
        const x = bez(fromX, fromX + (tx - fromX) * 0.3, tx, tx, e);
        const y = bez(fromY, fromY - 320, ty - 160, ty, e);
        const z = bez(Z0, Z0 + 200, tz - 300, tz, e);
        const kk = smooth((u - 0.5) / 0.5);
        const tip = (1 - kk) * 78 + (1 - e) * 360;
        const flip = sRev > 0 ? 180 * smooth(sRev / 0.5) : 0;
        if (sRev > 0 && !played.has(c)) {
          played.add(c);
          const r = rank(c.d.rarity);
          Sfx.flip(r);
          if (r >= 1) Sfx.unveil(r);
          if (c.hero || n === 1) {
            Sfx.land(c.d.rarity || 'DEFAULT', 1);
            hit(stage, c.d.rarity);
          }
        }
        if (!c.dragging) {
          c.spinV *= Math.exp(-2.2 / 60);
          c.spin += c.spinV / 60;
          if (Math.abs(c.spinV) < 4) c.spin += (Math.round(c.spin / 360) * 360 - c.spin) * 0.06;
        }
        const yawDeg = s.yaw * 57.3 + flip + c.spin;
        const sc = (0.3 + 0.7 * Math.min(1, u * 1.6)) * s.size * (1 + 0.12 * heroK)
          * (1 + 0.06 * Math.sin(Math.PI * clamp(sRev / 0.5, 0, 1)));
        c.el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, ${z.toFixed(1)}px) rotateX(${tip.toFixed(2)}deg) rotateY(${yawDeg.toFixed(2)}deg) rotateZ(${s.roll.toFixed(2)}deg) scale(${sc.toFixed(4)})`;
        // the light follows the turn: the sheen and the edges
        const ang = ((yawDeg % 360) + 360) % 360;
        c.el.style.setProperty('--sheen', (120 - (ang % 180) / 180 * 140).toFixed(1));
        for (const ed of c.edges) {
          const lit = 0.55 + 0.45 * Math.cos(ed.normal + 0.6) * Math.sin(ang * Math.PI / 180) + 0.2 * Math.cos(ed.normal + 1.2);
          ed.style.filter = `brightness(${Math.max(0.35, lit).toFixed(2)})`;
        }
        // the rim catches fire before the turn and stays lit after
        let rim = 0.2;
        if (sRev > -0.35) {
          c.el.classList.add('is-lit');
          rim = sRev < 0 ? 0.35 + 0.65 * smooth((sRev + 0.35) / 0.35) : 0.75 + 0.25 * Math.exp(-sRev * 3);
        }
        // odhalena karta skinu jde rozkliknout
        if (sRev > 0.5 && /SKIN/.test(c.d.type || '') && !c.el.classList.contains('is-open')) c.el.classList.add('is-open');
        c.el.style.setProperty('--rim-on', rim.toFixed(2));
        c.el.style.setProperty('--dim', (n > 1 && !c.hero && t > tBest - 0.8 && t < tBest + 0.9) ? '0.45' : '1');
        // the burst behind a card as it shows itself (the rarest one's is the biggest, but not blinding)
        const fsT = sRev - 0.2;
        const big = c.hero || n === 1 ? 1.1 : (rank(c.d.rarity) === 0 ? 0.55 : 0.9);
        if (fsT > 0 && fsT < 1.6) {
          c.el.style.setProperty('--fs', ((0.35 + 0.8 * (1 - Math.exp(-fsT * 6))) * big).toFixed(3));
          c.el.style.setProperty('--fo', Math.exp(-fsT * 2.6).toFixed(3));
          c.el.style.setProperty('--fr', `${(fsT * 25).toFixed(1)}deg`);
        } else {
          c.el.style.setProperty('--fo', '0');
        }
        // the comet tail, where the card really is on screen
        if (tctx && u < 1.02 && c.el.getBoundingClientRect) {
          const r = c.el.getBoundingClientRect();
          const cx = r.left + r.width / 2 - sr.left;
          const cy = r.top + r.height / 2 - sr.top;
          if (c.prev && Math.hypot(cx - c.prev[0], cy - c.prev[1]) > 2) {
            const g = tctx.createLinearGradient(c.prev[0], c.prev[1], cx, cy);
            g.addColorStop(0, 'rgba(200,220,255,0)');
            g.addColorStop(1, 'rgba(230,240,255,.85)');
            tctx.strokeStyle = g;
            tctx.lineWidth = Math.max(2, r.width * 0.12);
            tctx.lineCap = 'round';
            tctx.shadowColor = 'rgba(160,200,255,.8)';
            tctx.shadowBlur = 18;
            tctx.beginPath();
            tctx.moveTo(c.prev[0], c.prev[1]);
            tctx.lineTo(cx, cy);
            tctx.stroke();
          }
          c.prev = [cx, cy];
        }
      }
      const sb = smooth((t - tBest - 0.2) / 1.2);
      sunEl.style.opacity = (0.5 * sb).toFixed(3);
      sunEl.style.transform = `rotate(${(t * 3).toFixed(2)}deg)`;
      if (!resolved && t >= tEnd) { resolved = true; done(); }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
    return finished.then(() => {
      // the cards stay to be spun; the listeners go with the scene
      const off = () => {
        if (stage.isConnected !== false) return setTimeout(off, 1000);
        world.removeEventListener('pointerdown', onDown);
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
      };
      off();
    });
  }

  /** Space charges the shrine's chest instead of skipping (app.js asks first). */
  let keyHandler = null;
  function keyDown(e) { return keyHandler ? keyHandler(e) : false; }

  function skip() { skipRequested = true; }

  /** The banner with the main prize. */
  function bannerHtml(drop, extra) {
    const rarity = drop.rarity || 'DEFAULT';
    return `<div class="reel-banner rare-${rarity}" style="--win:${rarityVar(rarity)}">
      <span class="reel-rarity">${RARITY_LABEL[rarity] || 'REWARD'}</span>
      <span class="reel-win-name">${esc(drop.name)}${drop.count > 1 ? ` &times;${drop.count}` : ''}</span>
      ${extra ? `<span class="reel-sub">${esc(extra)}</span>` : ''}
      <span class="reel-flourish"></span>
    </div>`;
  }

  // ======================================================================
  //  BACKDROP - the Forge behind the connection screen and the whole app
  // ======================================================================

  /*
   * Kovarna (scripts/forge/forge.py): nad podstavcem se vznasi hextechovy krystal
   * a kolem nej tri prstence astrolabu. Tri videa (nahore zaklad, dole magie
   * v kanalech R runy / G krystal / B jiskry a razova vlna), sklada je stejny
   * shader jako svatyne (`shrineGL`, level / v1 / v2 = tri kanaly):
   *   seek  - hledani klienta, prstence se toci kazdy po sve ose (smycka 2 s)
   *   lock  - pripojeni: prstence zapadnou do jednoho znaku, krystal vzplane,
   *           vlna po podlaze; zacina presne jako seek, konci presne jako idle
   *   idle  - za appkou: znak se pomalu otaci (smycka 4 s)
   * Lock se pousti az na prechodu smycky seek (ta je kratka), at navazuje bez skoku.
   * Bez WebGL2 nebo souboru se nic nedeje - zustane CSS obrazovka.
   * Stoji behem odhaleni (to ma vlastni scenu), ve skryte zalozce a kdyz je
   * vypnuta v Nastaveni; v rychlem rezimu je za appkou jen staticky snimek.
   */
  const FORGE_DIR = 'forge/';
  let forgeAssets = null;

  function loadForge() {
    if (forgeAssets) return forgeAssets;
    const get = async (f) => {
      const res = await fetch(FORGE_DIR + f);
      if (!res.ok) throw new Error(`${f}: ${res.status}`);
      return res;
    };
    forgeAssets = (async () => {
      const meta = await (await get('forge.json')).json();
      const urls = {};
      await Promise.all(['seek', 'lock', 'idle'].map(async (s) => {
        urls[s] = URL.createObjectURL(await (await get(`${s}.webm`)).blob());
      }));
      return { meta, urls };
    })();
    forgeAssets.catch(() => { forgeAssets = null; });
    return forgeAssets;
  }

  const Backdrop = (() => {
    const TEAL = [0.04, 0.78, 0.73];
    const RED = [0.84, 0.3, 0.3];
    // jak scena vypada v ktere fazi: barva, runy / krystal / jiskry, dychani, rychlost videa
    const LOOKS = {
      searching: { tint: TEAL, runes: 0.85, core: 0.85, sparks: 0.8, pulse: 0.18, rate: 1 },
      waiting:   { tint: TEAL, runes: 0.45, core: 0.55, sparks: 0.4, pulse: 0.1, rate: 0.45 },
      stopped:   { tint: RED, runes: 0.3, core: 0.3, sparks: 0.15, pulse: 0, rate: 0 },
      connected: { tint: null, runes: 1.05, core: 1.05, sparks: 1.1, pulse: 0, rate: 1 },
      app:       { tint: null, runes: 0.75, core: 0.75, sparks: 0.7, pulse: 0.08, rate: 1 },
    };
    const B = {
      wrap: null, gfx: null, meta: null, cam: null, v: null, video: null,
      phase: 'searching', running: false, t: 0, last: 0,
      runes: 0.3, core: 0.3, sparks: 0.3, tint: TEAL.slice(), flash: 0,
      locking: false, flared: false, onFlare: null, lastSeek: 0, drawnStill: false,
    };
    const enabled = () => {
      try { return localStorage.getItem('lootforge.backdrop') !== '0'; } catch (_) { return true; }
    };
    const gold = () => rgbOf('GOLD').map((c) => c / 255);
    const lerp = (a, b, k) => a + (b - a) * k;

    function show(video, from) {
      if (B.video === video) return;
      const prev = B.video;
      B.video = video;
      if (from != null) { try { video.currentTime = from; } catch (_) { /* jeste nenacteno */ } }
      video.play().catch(() => {});
      if (prev && prev !== video) prev.pause();
    }

    function flare() {
      if (B.flared) return;
      B.flared = true;
      B.flash = 1;
      if (B.onFlare) { B.onFlare(); B.onFlare = null; }
    }

    function frame(now) {
      if (!B.running) return;
      requestAnimationFrame(frame);
      const hidden = (typeof document.hidden === 'boolean' && document.hidden)
        || document.body.classList.contains('reveal-open');
      if (hidden) {
        if (B.video && !B.video.paused) B.video.pause();
        B.last = now;
        return;
      }
      // za appkou staci 30 snimku (video jich vic nema), uvodni obrazovka jede plne
      const app = B.phase === 'app';
      if (app && now - B.last < 31) return;
      const still = app && Motion.fast;
      if (still && B.drawnStill) return;
      const dt = Math.min(0.1, (now - B.last) / 1000);
      B.last = now;

      const L = LOOKS[B.phase] || LOOKS.app;
      const v = B.v;
      // lock az na prechodu smycky seek: jeho prvni snimek je prvni snimek seek
      if (B.locking && B.video === v.seek) {
        const ct = v.seek.currentTime;
        if (ct < B.lastSeek || v.seek.ended) show(v.lock, 0);
        B.lastSeek = ct;
      }
      if (B.video === v.lock && v.lock.currentTime >= B.meta.lock.flare) flare();
      if (B.video === v.lock && (v.lock.ended || v.lock.currentTime >= v.lock.duration - 0.02)) show(v.idle, 0);

      const rate = L.rate * (Motion.fast ? 1.8 : 1);
      if (still || rate === 0) { if (!B.video.paused) B.video.pause(); }
      else {
        if (B.video === v.seek && v.seek.playbackRate !== rate) v.seek.playbackRate = rate;
        if (B.video.paused) B.video.play().catch(() => {});
      }

      // barva: tyrkys az do vzplanuti krystalu, pak zlata
      const k = Math.min(1, dt * 2.5);
      const tint = L.tint || (B.phase === 'connected' && !B.flared ? TEAL : gold());
      B.tint = B.tint.map((c, j) => lerp(c, tint[j], B.flash > 0.5 ? 1 : k));
      B.runes = lerp(B.runes, L.runes, k);
      B.core = lerp(B.core, L.core, k);
      B.sparks = lerp(B.sparks, L.sparks, k);
      B.flash *= Math.exp(-dt * 2.4);
      B.t += dt;
      const breath = 1 + L.pulse * Math.sin(B.t * 2.1);
      const f = 1 + 0.6 * B.flash;
      B.gfx.dpr = app ? 0.75 : 1.5;
      B.gfx.draw(B.video, {
        tint: B.tint, time: B.t, flash: B.flash * 0.3, fog: 1,
        level: B.runes * breath * f, v1: B.core * breath * f, v2: B.sparks * f,
        sun: B.meta.idle.core, sunA: B.flash > 0.04 ? 0.4 * B.flash : 0, sunRot: B.t * 0.3,
        cam: B.cam, floorZ: 0, waveR: 0, waveA: 0, chest: null,
      });
      B.drawnStill = still;
    }

    return {
      /** Starts the scene in `wrap` (the fixed layer behind the page). Quietly nothing without WebGL2. */
      async start(wrap) {
        if (B.wrap || !wrap || !enabled()) return false;
        const canvas = wrap.querySelector('canvas');
        const gl = canvas && typeof canvas.getContext === 'function'
          && canvas.getContext('webgl2', { alpha: false, antialias: false, premultipliedAlpha: true });
        if (!gl) return false;
        B.wrap = wrap;
        try {
          const assets = await Promise.race([loadForge(), new Promise((_, reject) => setTimeout(() => reject(new Error('timeout')), 15000))]);
          B.meta = assets.meta;
          B.gfx = shrineGL(gl, canvas, {});
          B.v = { seek: makeVideo(assets.urls.seek), lock: makeVideo(assets.urls.lock), idle: makeVideo(assets.urls.idle) };
          B.v.seek.loop = true;
          B.v.idle.loop = true;
          // ceka se jen na video, ktere jde prvni - ostatni se dotahnou, nez budou potreba
          const first = B.phase === 'app' || B.phase === 'connected' ? B.v.idle : B.v.seek;
          await videoReady(first, 10000);
        } catch (err) {
          if (typeof console !== 'undefined') console.warn('LootForge backdrop:', err && err.message);
          B.wrap = null;
          return false;
        }
        const m = B.meta.idle;
        B.cam = shrineCamera(m.camera, m.lens, m.sensor);
        // pripojeno uz behem nacitani (nebo rychly rezim): rovnou znak
        show(B.phase === 'app' || B.phase === 'connected' ? B.v.idle : B.v.seek, 0);
        if (B.phase === 'connected') flare();
        B.running = true;
        B.last = performance.now();
        requestAnimationFrame(frame);
        document.body.classList.add('has-backdrop');
        wrap.classList.add('is-on');
        wrap.classList.toggle('is-app', B.phase === 'app');
        return true;
      },

      /** The phase of the connection screen ('searching' / 'waiting' / 'stopped' / 'connected'), then 'app'. */
      phase(p) {
        if (!LOOKS[p] || B.phase === p) return;
        const was = B.phase;
        B.phase = p;
        B.drawnStill = false;
        if (B.wrap) B.wrap.classList.toggle('is-app', p === 'app');
        if (!B.running) return;
        if (p === 'searching' || p === 'waiting' || p === 'stopped') {
          // klient odpadl: zpatky k hledani
          B.locking = false;
          B.flared = false;
          if (B.video !== B.v.seek) show(B.v.seek, 0);
        } else if (p === 'app' && was !== 'connected' && B.video === B.v.seek) {
          show(B.v.idle, 0);
        }
      },

      /**
       * The client is here: the rings lock into the emblem. Resolves when the crystal flares
       * (the connection screen shows "Connected" with it) - at once without the scene.
       */
      settled() {
        if (!B.running) return Promise.resolve();
        if (B.flared || B.video !== B.v.seek || Motion.fast) {
          if (B.video === B.v.seek) show(B.v.idle, 0);
          flare();
          return Promise.resolve();
        }
        B.locking = true;
        B.lastSeek = B.v.seek.currentTime;
        return new Promise((resolve) => { B.onFlare = resolve; });
      },

      /** Settings switched it on or off. */
      refresh() {
        if (enabled()) {
          if (!B.wrap) return this.start(document.getElementById('backdrop'));
          B.running = true;
          B.drawnStill = false;
          B.last = performance.now();
          requestAnimationFrame(frame);
          B.wrap.classList.add('is-on');
          document.body.classList.add('has-backdrop');
        } else if (B.wrap) {
          B.running = false;
          if (B.video) B.video.pause();
          B.wrap.classList.remove('is-on');
          document.body.classList.remove('has-backdrop');
        }
        return Promise.resolve(enabled());
      },

      get enabled() { return enabled(); },
      set enabled(v) { try { localStorage.setItem('lootforge.backdrop', v ? '1' : '0'); } catch (_) {} },
    };
  })();
  const api = { play, playMulti, cascade, unlock, reroll, open, shrine, STYLES, Style, skip, key: keyDown, bannerHtml, rarityFaceHtml, GEM, rank, Sfx, Motion, Backdrop, MAX_ROWS, fullArtUrl };
  return api;
})();
