// Independent re-check of a refuted conjecture, in the visitor's browser (a Web Worker).
//
// Written separately from the coordinator's Python (dlog_discovery): GF(2^n) is multiplied bit by
// bit with no tables, and the expression language has its own parser. Only the problem's
// definitions are shared: the field moduli, the S3 summation polynomial, the factor-base kinds,
// and, for "random" factor bases, Python's Mersenne Twister, since those bases are defined by
// Python's random.Random(seed * 1000 + n).
//
// Input {spec, counterexample}; output {ok, lhs, rhs, refuted, agrees}, where refuted means the
// relation fails at that instance (the conjecture is false) and agrees means our lhs/rhs equal the
// coordinator's. Also loadable from Node for tests (module.exports).
"use strict";

const MODULI = { 8: 0x11b, 9: 0x211, 10: 0x409, 11: 0x805, 12: 0x1009, 13: 0x201b, 14: 0x4021, 15: 0x8003, 16: 0x1002b };
const RELATIONS = { "==": (a, b) => a === b, "<=": (a, b) => a <= b, ">=": (a, b) => a >= b, "<": (a, b) => a < b, ">": (a, b) => a > b };

// ---- GF(2^n), bit by bit -------------------------------------------------------------------
function makeField(n) {
  const modulus = MODULI[n];
  if (!modulus) throw new Error(`n must be between 8 and 16, got ${n}`);
  const size = 1 << n, top = 1 << n;
  const mul = (a, b) => {
    let r = 0;
    while (b) {
      if (b & 1) r ^= a;
      b >>= 1;
      a <<= 1;
      if (a & top) a ^= modulus;
    }
    return r;
  };
  const pow = (a, e) => { let r = 1; while (e > 0) { if (e & 1) r = mul(r, a); a = mul(a, a); e = Math.floor(e / 2); } return r; };
  const inv = (a) => pow(a, size - 2); // a^(2^n - 2) = a^-1 for a != 0
  const sqrt = (a) => pow(a, size / 2); // squaring is a bijection; its inverse is a^(2^(n-1))
  // half of the solutions of W^2 + W = d (the other is W + 1); d with no solution is absent
  const halfRoot = new Int32Array(size).fill(-1);
  for (let w = 0; w < size; w++) { const d = mul(w, w) ^ w; if (halfRoot[d] < 0) halfRoot[d] = w; }
  // roots of a Z^2 + b Z + c = 0
  const quadratic = (a, b, c) => {
    if (a === 0) {
      if (b === 0) return c === 0 ? null : []; // null: every element is a root
      return [mul(c, inv(b))];
    }
    if (b === 0) return [sqrt(mul(c, inv(a)))];
    // substitute Z = (b/a) W: W^2 + W = a c / b^2
    const ratio = mul(b, inv(a)), d = mul(mul(a, c), inv(mul(b, b)));
    const w = halfRoot[d];
    return w < 0 ? [] : [mul(ratio, w), mul(ratio, w ^ 1)];
  };
  // all Z with S3(x1, x2, Z) = 0, where S3 = (x1x2 + x1x3 + x2x3)^2 + x1x2x3 + B (characteristic 2)
  const s3Roots = (B, x1, x2) => {
    const s = x1 ^ x2, p = mul(x1, x2);
    return quadratic(mul(s, s), p, mul(p, p) ^ B);
  };
  return { n, size, mul, pow, s3Roots };
}

// ---- Python's random.Random(int): MT19937 seeded by init_by_array, randrange via getrandbits ----
function pythonRandom(seed) {
  const N = 624, mt = new Uint32Array(N);
  let index = N + 1;
  const initGenrand = (s) => {
    mt[0] = s >>> 0;
    for (let i = 1; i < N; i++) mt[i] = (Math.imul(1812433253, mt[i - 1] ^ (mt[i - 1] >>> 30)) + i) >>> 0;
    index = N;
  };
  let key = []; // 32-bit words of |seed|, least significant first
  for (let v = BigInt(Math.abs(seed)); v > 0n; v >>= 32n) key.push(Number(v & 0xffffffffn));
  if (!key.length) key = [0];
  initGenrand(19650218);
  let i = 1, j = 0;
  for (let k = Math.max(N, key.length); k; k--) {
    mt[i] = ((mt[i] ^ Math.imul(mt[i - 1] ^ (mt[i - 1] >>> 30), 1664525)) + key[j] + j) >>> 0;
    i++; j++;
    if (i >= N) { mt[0] = mt[N - 1]; i = 1; }
    if (j >= key.length) j = 0;
  }
  for (let k = N - 1; k; k--) {
    mt[i] = ((mt[i] ^ Math.imul(mt[i - 1] ^ (mt[i - 1] >>> 30), 1566083941)) - i) >>> 0;
    i++;
    if (i >= N) { mt[0] = mt[N - 1]; i = 1; }
  }
  mt[0] = 0x80000000;
  const next32 = () => {
    if (index >= N) {
      for (let k = 0; k < N; k++) {
        const y = (mt[k] & 0x80000000) | (mt[(k + 1) % N] & 0x7fffffff);
        mt[k] = mt[(k + 397) % N] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
      }
      index = 0;
    }
    let y = mt[index++];
    y ^= y >>> 11; y ^= (y << 7) & 0x9d2c5680; y ^= (y << 15) & 0xefc60000; y ^= y >>> 18;
    return y >>> 0;
  };
  const getrandbits = (k) => next32() >>> (32 - k); // k <= 32 here
  const bitLength = (v) => 32 - Math.clz32(v);
  return {
    randrange(start, stop) { // start <= r < stop, as CPython's _randbelow_with_getrandbits
      const width = stop - start, k = bitLength(width);
      let r = getrandbits(k);
      while (r >= width) r = getrandbits(k);
      return start + r;
    },
  };
}

// ---- integer expressions: + - * // % **, parentheses, n, k, ceil_div, min, max, pow2 --------
function evalExpr(text, env) {
  const src = String(text).replace(/ceil\(n\/2\)/g, "ceil_div(n, 2)").replace(/ceil\(n\/3\)/g, "ceil_div(n, 3)");
  const tokens = src.match(/\s*(\d+|[A-Za-z_]\w*|\*\*|\/\/|[-+*%(),])/gy);
  if (!tokens || tokens.join("").length !== src.length) throw new Error(`unsupported expression: ${text}`);
  const t = tokens.map((s) => s.trim());
  let pos = 0;
  const peek = () => t[pos], take = (want) => { if (want && t[pos] !== want) throw new Error(`expected ${want} in ${text}`); return t[pos++]; };
  const floorDiv = (a, b) => { if (b === 0n) throw new Error("division by zero"); const q = a / b; return (a % b !== 0n && (a < 0n) !== (b < 0n)) ? q - 1n : q; };
  const mod = (a, b) => { if (b === 0n) throw new Error("division by zero"); const r = a % b; return r !== 0n && (r < 0n) !== (b < 0n) ? r + b : r; };
  const funcs = {
    ceil_div: (a, b) => -floorDiv(-a, b), min: (a, b) => (a < b ? a : b), max: (a, b) => (a > b ? a : b),
    pow2: (a) => { if (a < 0n) throw new Error("pow2 of a negative number"); return 1n << a; },
  };
  function atom() {
    const tok = take();
    if (tok === "(") { const v = sum(); take(")"); return v; }
    if (/^\d+$/.test(tok)) return BigInt(tok);
    if (tok in funcs && peek() === "(") {
      take("(");
      const args = [sum()];
      while (peek() === ",") { take(","); args.push(sum()); }
      take(")");
      if (args.length !== funcs[tok].length) throw new Error(`${tok} takes ${funcs[tok].length} arguments`);
      return funcs[tok](...args);
    }
    if (tok in env) return BigInt(env[tok]);
    throw new Error(`unknown name ${tok} in ${text}`);
  }
  function power() { // right-associative, binds tighter than * // %
    const base = atom();
    if (peek() !== "**") return base;
    take("**");
    const exp = power();
    if (exp < 0n) throw new Error("negative exponent");
    return base ** exp;
  }
  function product() {
    let v = power();
    while (["*", "//", "%"].includes(peek())) {
      const op = take(), r = power();
      v = op === "*" ? v * r : op === "//" ? floorDiv(v, r) : mod(v, r);
    }
    return v;
  }
  function sum() {
    let v = product();
    while (peek() === "+" || peek() === "-") { const op = take(), r = product(); v = op === "+" ? v + r : v - r; }
    return v;
  }
  const value = sum();
  if (pos !== t.length) throw new Error(`unexpected ${t[pos]} in ${text}`);
  if ((value < 0n ? -value : value) > 1n << 64n) throw new Error("expression out of range");
  return value;
}

// ---- factor bases and quantities ------------------------------------------------------------
function dimension(spec, n) {
  const k = spec.k === undefined ? "ceil(n/2)" : spec.k;
  const value = Number(typeof k === "number" ? k : evalExpr(k, { n }));
  if (!(value >= 1 && value <= n)) throw new Error(`factor-base dimension k=${value} out of range for n=${n}`);
  return value;
}

function factorBase(F, spec, n) {
  const k = dimension(spec, n);
  let basis;
  switch (spec.kind) {
    case "lowdeg": basis = Array.from({ length: k }, (_, i) => 1 << i); break;
    case "shifted": { const s = Number(spec.shift ?? 1); basis = Array.from({ length: k }, (_, i) => F.pow(2, s + i)); break; }
    case "random": { const rng = pythonRandom(Number(spec.seed ?? 0) * 1000 + n); basis = Array.from({ length: k }, () => rng.randrange(1, F.size)); break; }
    case "frobenius": { const j = Number(spec.power ?? 1); basis = Array.from({ length: k }, (_, i) => F.pow(1 << i, 2 ** j)); break; }
    case "power_image": {
      const e = Number(spec.exponent ?? 3);
      if (!(e >= 1 && e <= 64)) throw new Error("exponent out of range");
      const set = new Set();
      for (let v = 0; v < 1 << k; v++) set.add(F.pow(v, e));
      return [...set];
    }
    default: throw new Error(`unknown factor-base kind ${spec.kind}`);
  }
  let span = [0];
  for (const b of basis) span = span.concat(span.map((s) => s ^ b));
  return [...new Set(span)];
}

function addRoots(F, set, roots) {
  if (roots === null) { for (let z = 0; z < F.size; z++) set.add(z); } else for (const z of roots) set.add(z);
}

const QUANTITIES = {
  fb_size: (F, els) => els.length,
  decomp2_count(F, els, B) {
    const zs = new Set();
    for (let i = 0; i < els.length; i++) for (let j = i; j < els.length; j++) addRoots(F, zs, F.s3Roots(B, els[i], els[j]));
    return zs.size;
  },
  decomp3_count(F, els, B) {
    const us = new Set();
    for (let i = 0; i < els.length; i++) for (let j = i; j < els.length; j++) addRoots(F, us, F.s3Roots(B, els[i], els[j]));
    const zs = new Set();
    for (const u of us) for (const x3 of els) addRoots(F, zs, F.s3Roots(B, u, x3));
    return zs.size;
  },
};

function quantity(spec, n, fb) {
  const F = makeField(n);
  return QUANTITIES[spec.quantity](F, factorBase(F, fb, n), Number(spec.B ?? 1));
}

// ---- F_p (prime field), curve y^2 = x^3 + x + 1 ----------------------------------------------
// Mirrors dlog_discovery/primefield.py exactly; p < 2^17 and every product is reduced mod p,
// so plain Number arithmetic stays exact (< 2^53).
function powModP(base, e, p) { let r = 1; base %= p; while (e > 0) { if (e & 1) r = r * base % p; base = base * base % p; e = Math.floor(e / 2); } return r; }
function smallestPrimeAtLeast(n) {
  const isPrime = (m) => { if (m % 2 === 0) return m === 2; for (let r = 3; r * r <= m; r += 2) if (m % r === 0) return false; return true; };
  let p = 1 << n;
  while (!isPrime(p)) p += 1;
  return p;
}
function sqrtModP(v, p) {
  v %= p;
  if (v === 0) return 0;
  if (powModP(v, (p - 1) / 2, p) !== 1) return null;
  if (p % 4 === 3) return powModP(v, (p + 1) / 4, p);
  let q = p - 1, s = 0;
  while (q % 2 === 0) { q /= 2; s += 1; }
  let z = 2;
  while (powModP(z, (p - 1) / 2, p) !== p - 1) z += 1;
  let c = powModP(z, q, p), r = powModP(v, (q + 1) / 2, p), t = powModP(v, q, p), m = s;
  while (t !== 1) {
    let i = 1, t2 = t * t % p;
    while (t2 !== 1) { t2 = t2 * t2 % p; i += 1; }
    const b = powModP(c, 1 << (m - i - 1), p);
    r = r * b % p; t = t * b % p * b % p; c = b * b % p; m = i;
  }
  return r;
}
function liftableP(x, p) { const rhs = (x * x * x + x + 1) % p; return rhs === 0 || powModP(rhs, (p - 1) / 2, p) === 1; }
function fpQuantity(spec, n, fb) {
  const k = dimension(fb, n);
  if (spec.quantity === "fb_size") return (1 << k) - 1;
  if (spec.quantity !== "decomp2_count") throw new Error(`${spec.quantity} has no Fp definition`);
  const p = smallestPrimeAtLeast(n);
  const els = [];
  for (let x = 2; x <= (1 << k); x++) if (liftableP(x, p)) els.push(x);
  if (els.length * (els.length + 1) / 2 > (1 << 22)) throw new Error(`interval too large to check exhaustively at n=${n}`);
  const targets = new Set();
  for (let i = 0; i < els.length; i++) {
    for (let j = i; j < els.length; j++) {
      const x1 = els[i], x2 = els[j];
      const A = (x1 - x2) % p * ((x1 - x2) % p) % p;
      const Bc = (p - (2 * (((x1 + x2) * ((x1 * x2 + 1) % p) % p + 2)) % p)) % p;
      const m = ((x1 * x2 - 1) % p + p) % p;
      const C = ((m * m - 4 * ((x1 + x2) % p)) % p + p) % p;
      const add = (x3) => { if (liftableP(x3, p)) targets.add(x3); };
      if (A === 0) {
        if (Bc !== 0) add(((p - C) * powModP(Bc, p - 2, p)) % p);
        continue;
      }
      const disc = ((Bc * Bc - 4 * ((A * C) % p)) % p + p) % p;
      const root = sqrtModP(disc, p);
      if (root === null) continue;
      const inv2a = powModP((2 * A) % p, p - 2, p);
      add(((p - Bc + root) % p) * inv2a % p);
      add(((p - Bc - root + p) % p) * inv2a % p);
    }
  }
  return targets.size;
}

function recheck(spec, cx) {
  if (spec.field === "Fp") {
    if (!RELATIONS[spec.relation]) return { ok: false, reason: `unknown relation ${spec.relation}` };
    const n = Number(cx.n);
    const [lo, hi] = spec.n_range || [8, 16];
    if (!(n >= lo && n <= hi)) return { ok: false, reason: `n=${n} is outside the conjecture's range` };
    const lhs = fpQuantity(spec, n, cx.factor_base);
    const rhs = cx.rhs_factor_base ? fpQuantity(spec, n, cx.rhs_factor_base)
      : Number(evalExpr(spec.rhs.expr, { n, k: dimension(cx.factor_base, n) }));
    const refuted = !RELATIONS[spec.relation](lhs, rhs);
    return { ok: true, lhs, rhs, refuted, agrees: lhs === Number(cx.lhs) && rhs === Number(cx.rhs) };
  }
  if (!(spec.quantity in QUANTITIES)) return { ok: false, unsupported: true, reason: `${spec.quantity} is not re-checked in the browser` };
  if (!RELATIONS[spec.relation]) return { ok: false, reason: `unknown relation ${spec.relation}` };
  const n = Number(cx.n);
  const [lo, hi] = spec.n_range || [8, 16];
  if (!(n >= lo && n <= hi)) return { ok: false, reason: `n=${n} is outside the conjecture's range` };
  const lhs = quantity(spec, n, cx.factor_base);
  const rhs = cx.rhs_factor_base ? quantity(spec, n, cx.rhs_factor_base)
    : Number(evalExpr(spec.rhs.expr, { n, k: dimension(cx.factor_base, n) }));
  const refuted = !RELATIONS[spec.relation](lhs, rhs);
  return { ok: true, lhs, rhs, refuted, agrees: lhs === Number(cx.lhs) && rhs === Number(cx.rhs) };
}

if (typeof self !== "undefined" && typeof self.postMessage === "function" && typeof module === "undefined") {
  self.onmessage = (event) => {
    const { id, spec, counterexample } = event.data;
    const started = performance.now();
    let result;
    try { result = recheck(spec, counterexample); } catch (error) { result = { ok: false, reason: error.message }; }
    self.postMessage({ id, ...result, ms: Math.round(performance.now() - started) });
  };
}
if (typeof module !== "undefined") module.exports = { makeField, pythonRandom, evalExpr, factorBase, quantity, fpQuantity, recheck };
