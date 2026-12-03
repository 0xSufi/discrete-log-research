"use strict";
// Distinguished-point walker for one rho task, run in a Web Worker (BigInt arithmetic).
// Uses the task's shared r-adding table (from /api/rho/tasks/{id}/walk) so points from every
// contributor can collide on the coordinator, which verifies each point before storing it.
function modpow(base, exp, mod) {
  let result = 1n;
  base %= mod;
  while (exp > 0n) {
    if (exp & 1n) result = (result * base) % mod;
    base = (base * base) % mod;
    exp >>= 1n;
  }
  return result;
}
function randomBelow(q) {
  const words = new Uint32Array(4);
  crypto.getRandomValues(words);
  let v = 0n;
  for (const w of words) v = (v << 32n) | BigInt(w);
  return v % q;
}
self.onmessage = (event) => {
  const { task, walk, seconds, maxPoints } = event.data;
  const p = BigInt(task.p), q = BigInt(task.q), g = BigInt(task.g), h = BigInt(task.h);
  const r = BigInt(walk.r);
  const mask = (1n << BigInt(walk.theta_bits)) - 1n;
  const maxLen = 20 * 2 ** walk.theta_bits;
  const sa = walk.steps_a.map(BigInt), sb = walk.steps_b.map(BigInt), table = walk.table.map(BigInt);
  const points = [];
  let steps = 0;
  const started = performance.now();
  const deadline = started + seconds * 1000;
  while (performance.now() < deadline && points.length < maxPoints) {
    let a = randomBelow(q), b = randomBelow(q);
    let x = (modpow(g, a, p) * modpow(h, b, p)) % p;
    for (let i = 0; i < maxLen; i++) {
      if ((x & mask) === 0n) {
        points.push([x.toString(), (a % q).toString(), (b % q).toString()]);
        break;
      }
      const j = Number(x % r);
      x = (x * table[j]) % p;
      a += sa[j];
      b += sb[j];
      steps++;
    }
  }
  self.postMessage({ points, steps, ms: performance.now() - started });
};
