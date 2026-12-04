// Distinguished-point walker for CURVE rho tasks (secp256k1, P-256, P-384), run in a Web Worker.
//
// Mirrors dlog_rho/distributed.py run_walks_ec bit-for-bit so points collide with Python
// walkers: elements are encoded points (2x + parity, infinity = 0), one r-adding step is one
// affine point addition with the shared table from /api/rho/tasks/{id}/walk, partition is
// encoded % r, distinguished means encoded & mask == 0.
//
// Performance: W walks run in lockstep and their per-step field inversions are batched with
// Montgomery's trick (1 inversion + 3W muls per round instead of W inversions).  Walk starts
// form a chain start_i = start_{i-1} + D with D = G + H, i.e. a_i = a_{i-1} + 1 and
// b_i = b_{i-1} + 1, so a start costs one addition instead of two scalar multiplications and
// collisions between this tab's own walks still have b1 != b2 (useful).
//
// Also loadable from Node for tests (module.exports).
"use strict";

function makeCurve(params) {
  const P = BigInt(params.p), A = ((BigInt(params.a) % P) + P) % P, B = BigInt(params.b);
  const N = BigInt(params.n);
  const G = { x: BigInt(params.gx), y: BigInt(params.gy) };
  const mod = (v) => ((v % P) + P) % P;
  const inv = (v) => { // v^(p-2) mod p
    let base = mod(v), e = P - 2n, r = 1n;
    while (e > 0n) { if (e & 1n) r = r * base % P; base = base * base % P; e >>= 1n; }
    return r;
  };
  const sqrtP = (v) => { // p ≡ 3 (mod 4) for every registered curve
    const y = (e => { let b = mod(v), r = 1n; while (e > 0n) { if (e & 1n) r = r * b % P; b = b * b % P; e >>= 1n; } return r; })((P + 1n) / 4n);
    return y * y % P === mod(v) ? y : null;
  };
  const onCurve = (pt) => pt === null || mod(pt.y * pt.y) === mod(pt.x * pt.x * pt.x + A * pt.x + B);
  const add = (p1, p2) => { // affine; null is the point at infinity
    if (p1 === null) return p2;
    if (p2 === null) return p1;
    if (p1.x === p2.x) {
      if (mod(p1.y + p2.y) === 0n) return null;
      const lam = mod((3n * p1.x * p1.x + A) * inv(2n * p1.y));
      const x3 = mod(lam * lam - p1.x - p2.x);
      return { x: x3, y: mod(lam * (p1.x - x3) - p1.y) };
    }
    const lam = mod((p2.y - p1.y) * inv(p2.x - p1.x));
    const x3 = mod(lam * lam - p1.x - p2.x);
    return { x: x3, y: mod(lam * (p1.x - x3) - p1.y) };
  };
  const mulScalar = (k, pt) => {
    let e = ((k % N) + N) % N, r = null, b = pt;
    while (e > 0n) { if (e & 1n) r = add(r, b); b = add(b, b); e >>= 1n; }
    return r;
  };
  const encode = (pt) => pt === null ? 0n : 2n * pt.x + (pt.y & 1n);
  const decode = (v) => {
    v = BigInt(v);
    if (v === 0n) return null;
    const x = v >> 1n, parity = v & 1n;
    if (x <= 0n || x >= P) throw new Error("invalid point encoding");
    let y = sqrtP(mod(x * x * x + A * x + B));
    if (y === null) throw new Error("encoding is not a curve point");
    if ((y & 1n) !== parity) y = P - y;
    return { x, y };
  };
  return { P, A, B, N, G, mod, inv, add, mulScalar, encode, decode, onCurve };
}

function randomBelow(n) {
  const bytes = new Uint8Array(Math.ceil(n.toString(2).length / 8) + 8);
  crypto.getRandomValues(bytes);
  let v = 0n;
  for (const w of bytes) v = (v << 8n) | BigInt(w);
  return v % n;
}

// Batch: one inversion for all nonzero denominators (Montgomery's trick).
function batchInv(curve, dens) {
  const P = curve.P;
  const prefix = [];
  let acc = 1n;
  for (const d of dens) { prefix.push(acc); acc = acc * d % P; }
  let invAcc = curve.inv(acc);
  const out = new Array(dens.length);
  for (let i = dens.length - 1; i >= 0; i--) {
    out[i] = prefix[i] * invAcc % P;
    invAcc = invAcc * dens[i] % P;
  }
  return out;
}

// One batch of walks for `seconds`; returns {points, steps, ms}.  a/b advance by the
// partition index of the point being stepped FROM, exactly like the Python walker.
function runEcWalks(curveParams, task, walk, seconds, maxPoints, W = 48) {
  const curve = makeCurve(curveParams);
  const { add, encode, decode, mulScalar, mod, N } = curve;
  const r = BigInt(walk.r), thetaBits = Number(walk.theta_bits);
  const mask = (1n << BigInt(thetaBits)) - 1n;
  const maxLen = 20 * 2 ** thetaBits;
  const sa = walk.steps_a.map(BigInt), sb = walk.steps_b.map(BigInt);
  const table = walk.table.map(decode);
  const H = decode(task.h);
  const D = add(curve.G, H);
  const points = [];
  let steps = 0;
  const started = performance.now();
  const deadline = started + seconds * 1000;
  let chainA = randomBelow(N), chainB = randomBelow(N);
  let chainP = add(mulScalar(chainA, curve.G), mulScalar(chainB, H));
  const nextStart = () => {
    const s = { p: chainP, a: chainA, b: chainB, len: 0 };
    chainP = add(chainP, D); chainA += 1n; chainB += 1n;
    return s;
  };
  const walks = Array.from({ length: W }, nextStart);
  while (performance.now() < deadline && points.length < maxPoints) {
    const dens = [], meta = [];
    for (const w of walks) {
      const enc = encode(w.p);
      if ((enc & mask) === 0n) {
        points.push([enc.toString(), (w.a % N).toString(), (w.b % N).toString()]);
        Object.assign(w, nextStart());
        continue;
      }
      if (w.len >= maxLen) { Object.assign(w, nextStart()); continue; }
      const j = enc % r;
      const t = table[Number(j)];
      const den = w.p.x === t.x ? mod(2n * w.p.y) : mod(t.x - w.p.x);
      if (den === 0n) { Object.assign(w, nextStart()); continue; }
      w.a += sa[Number(j)];
      w.b += sb[Number(j)];
      w.len += 1;
      steps += 1;
      dens.push(den);
      meta.push([w, t, w.p.x === t.x]);
    }
    if (!dens.length) continue;
    const invs = batchInv(curve, dens);
    for (let i = 0; i < meta.length; i++) {
      const [w, t, dbl] = meta[i];
      const num = dbl ? mod(3n * w.p.x * w.p.x + curve.A) : mod(t.y - w.p.y);
      const lam = num * invs[i] % curve.P;
      const x3 = mod(lam * lam - w.p.x - t.x);
      w.p = { x: x3, y: mod(lam * (w.p.x - x3) - w.p.y) };
    }
  }
  return { points, steps, ms: performance.now() - started };
}

if (typeof self !== "undefined" && typeof self.postMessage === "function" && typeof module === "undefined") {
  self.onmessage = (event) => {
    const { task, walk, curve, seconds, maxPoints } = event.data;
    try {
      const result = runEcWalks(curve, task, walk, seconds, maxPoints);
      self.postMessage(result);
    } catch (error) {
      self.postMessage({ points: [], steps: 0, ms: 0, error: String(error && error.message || error) });
    }
  };
}

if (typeof module !== "undefined") {
  module.exports = { makeCurve, batchInv, runEcWalks };
}
