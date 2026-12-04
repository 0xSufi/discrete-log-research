"use strict";
// Distinguished-point walker for CURVE rho tasks on the GPU (WebGPU compute), in a Web Worker.
// Message protocol as dp-ec-worker.js: {task, walk, curve, seconds, maxPoints} -> {points, steps, ms}.
//
// Bit-exact with the CPU walkers (dlog_rho/distributed.py, dp-ec-worker.js): affine points in
// NORMAL form over F_p, encoded 2x + parity, one shared-table addition per step, partition
// encoded % r, distinguished when encoded & mask == 0 (start points included, like Python).
//
// Arithmetic: 16-bit limbs in u32; a*b mod p uses a schoolbook product plus Barrett
// reduction, and inversions use binary extended GCD. Each GPU thread owns W walks and
// batches their per-step denominators with Montgomery's trick (one inversion per round).
// Initial starts are precomputed on the CPU; restarts use a host-built doubling table, so
// no scalar multiplication ever runs on the GPU. Distinguished points are
// emitted with their full scalars; the host sanity-checks every point and fully verifies a
// sample with BigInt reference arithmetic before submitting, and the coordinator verifies
// again server-side.

const W = 4;             // walks per GPU thread
const THREADS = 4096;     // GPU threads; total walks = THREADS * W
const STEPS_PER_DISPATCH = 16;  // steps each walk takes per dispatch
const RING = 2048;        // distinguished points per dispatch, max
const MAX_R = 64;         // table size cap (params layout)

function modpow(base, exp, mod) {
  let r = 1n;
  base %= mod;
  while (exp > 0n) { if (exp & 1n) r = r * base % mod; base = base * base % mod; exp >>= 1n; }
  return r;
}
function randomBelow(n) {
  const bytes = new Uint8Array(40);
  crypto.getRandomValues(bytes);
  let v = 0n;
  for (const w of bytes) v = (v << 8n) | BigInt(w);
  return v % n;
}

// BigInt reference arithmetic for setup and host-side verification
function refCurve(cv) {
  const P = BigInt(cv.p), A = ((BigInt(cv.a) % P) + P) % P, B = BigInt(cv.b);
  const N = BigInt(cv.n);
  const mod = (v) => ((v % P) + P) % P;
  const inv = (v) => modpow(mod(v), P - 2n, P);
  const add = (p1, p2) => {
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
  const decode = (v) => {
    v = BigInt(v);
    if (v === 0n) return null;
    const x = v >> 1n, parity = v & 1n;
    const rhs = mod(x * x * x + A * x + B);
    let y = modpow(rhs, (P + 1n) / 4n, P);
    if (y * y % P !== rhs) throw new Error("encoding is not a curve point");
    if ((y & 1n) !== parity) y = P - y;
    return { x, y };
  };
  const encode = (pt) => (pt === null ? 0n : 2n * pt.x + (pt.y & 1n));
  const onCurve = (pt) => mod(pt.y * pt.y) === mod(pt.x * pt.x * pt.x + A * pt.x + B);
  return { P, A, B, N, G: { x: BigInt(cv.gx), y: BigInt(cv.gy) }, add, mulScalar, decode, encode, onCurve };
}

function shaderSource(L, r) {
  const BITS = 16 * L;
  const O = {
    PINV: 0, P: 1, THETA: 1 + L, R: 2 + L, MAXLEN: 3 + L, STEPS: 4 + L, NWALKS: 5 + L,
    TOTAL: 6 + L, MASK: 7 + L, P2: 8 + L, N: 8 + 2 * L, A: 8 + 3 * L,
    POW16: 8 + 5 * L, P0: 8 + 6 * L, DPOW: 8 + 8 * L,      // 32 doublings, 2L each
    CA0: 8 + 72 * L, CB0: 8 + 73 * L, SA: 8 + 74 * L, SB: 8 + (74 + MAX_R) * L,
    MU: 8 + (74 + 2 * MAX_R) * L,
  };
  const ENTRY = 4 * L;  // ring entry: x[L] y[L] a[L] b[L]
  const code = /* wgsl */`
@group(0) @binding(0) var<storage, read> params: array<u32>;
@group(0) @binding(1) var<storage, read> table: array<u32>;       // r entries: x[L], y[L]
@group(0) @binding(2) var<storage, read_write> state: array<u32>;  // per walk: x y a b (4L), len, g
@group(0) @binding(3) var<storage, read_write> ring: array<atomic<u32>>; // [0]=count [1]=steps [2..]=entries

const L = ${L}u;
const W = ${W}u;
const STRIDE = 4u * L + 2u;
const RING_MAX = ${RING}u;
alias Pt = array<u32, L>;

fn zeroPt() -> Pt { var v: Pt; for (var k = 0u; k < L; k++) { v[k] = 0u; } return v; }
fn onePt() -> Pt { var v = zeroPt(); v[0] = 1u; return v; }
fn smallPt(v: u32) -> Pt { var t = zeroPt(); t[0] = v; return t; }
fn loadP(off: u32) -> Pt { var v: Pt; for (var k = 0u; k < L; k++) { v[k] = params[off + k]; } return v; }
fn loadT(j: u32, half: u32) -> Pt { var v: Pt; for (var k = 0u; k < L; k++) { v[k] = table[j * 2u * L + half * L + k]; } return v; }
fn loadSa(j: u32) -> Pt { var v: Pt; for (var k = 0u; k < L; k++) { v[k] = params[${O.SA}u + j * L + k]; } return v; }
fn loadSb(j: u32) -> Pt { var v: Pt; for (var k = 0u; k < L; k++) { v[k] = params[${O.SB}u + j * L + k]; } return v; }

fn isZeroP(a: Pt) -> bool { var z = 0u; for (var k = 0u; k < L; k++) { z |= a[k]; } return z == 0u; }
fn geP(a: Pt) -> bool {
  for (var k = L; k > 0u; k--) {
    let pk = params[${O.P}u + k - 1u];
    if (a[k - 1u] != pk) { return a[k - 1u] > pk; }
  }
  return true;
}
fn subRawP(a: Pt) -> Pt {
  var out: Pt; var borrow = 0u;
  for (var k = 0u; k < L; k++) {
    let d = a[k] + 0x10000u - params[${O.P}u + k] - borrow;
    out[k] = d & 0xffffu; borrow = 1u - (d >> 16u);
  }
  return out;
}
fn geN(a: Pt) -> bool {
  for (var k = L; k > 0u; k--) {
    let pk = params[${O.N}u + k - 1u];
    if (a[k - 1u] != pk) { return a[k - 1u] > pk; }
  }
  return true;
}
fn subRawN(a: Pt) -> Pt {
  var out: Pt; var borrow = 0u;
  for (var k = 0u; k < L; k++) {
    let d = a[k] + 0x10000u - params[${O.N}u + k] - borrow;
    out[k] = d & 0xffffu; borrow = 1u - (d >> 16u);
  }
  return out;
}
fn addModP(a: Pt, b: Pt) -> Pt {
  var t: Pt; var c = 0u;
  for (var k = 0u; k < L; k++) { let s = a[k] + b[k] + c; t[k] = s & 0xffffu; c = s >> 16u; }
  if (c != 0u || geP(t)) { t = subRawP(t); }
  return t;
}
fn addRawP(a: Pt, b: Pt) -> Pt {  // a + b where the sum is known < p (fix-up of wrapped negatives)
  var t: Pt; var c = 0u;
  for (var k = 0u; k < L; k++) { let s = a[k] + b[k] + c; t[k] = s & 0xffffu; c = s >> 16u; }
  return t;
}
fn subModP(a: Pt, b: Pt) -> Pt {
  var t: Pt; var borrow = 0u;
  for (var k = 0u; k < L; k++) { let d = a[k] + 0x10000u - b[k] - borrow; t[k] = d & 0xffffu; borrow = 1u - (d >> 16u); }
  if (borrow != 0u) { t = addRawP(t, loadP(${O.P}u)); }
  return t;
}
fn addModN(a: Pt, b: Pt) -> Pt {
  var t: Pt; var c = 0u;
  for (var k = 0u; k < L; k++) { let s = a[k] + b[k] + c; t[k] = s & 0xffffu; c = s >> 16u; }
  if (c != 0u || geN(t)) { t = subRawN(t); }
  return t;
}
fn addU32ModN(a: Pt, v: u32) -> Pt {
  var t: Pt;
  let s0 = a[0] + (v & 0xffffu);
  t[0] = s0 & 0xffffu;
  let s1 = a[1] + (v >> 16u) + (s0 >> 16u);
  t[1] = s1 & 0xffffu;
  var c = s1 >> 16u;
  for (var k = 2u; k < L; k++) { let s = a[k] + c; t[k] = s & 0xffffu; c = s >> 16u; }
  if (c != 0u || geN(t)) { t = subRawN(t); }
  return t;
}

fn mulFull(a: Pt, b: Pt) -> array<u32, ${2 * L + 2}> {
  var t: array<u32, ${2 * L + 2}>;
  for (var i = 0u; i < L; i++) {
    var c = 0u;
    for (var j = 0u; j < L; j++) {
      let s = t[i + j] + a[i] * b[j] + c;
      t[i + j] = s & 0xffffu; c = s >> 16u;
    }
    var idx = i + L;
    while (c != 0u) {
      let s = t[idx] + c; t[idx] = s & 0xffffu; c = s >> 16u; idx += 1u;
    }
  }
  return t;
}

fn mulPartial(a: array<u32, ${2 * L + 2}>, b: array<u32, ${2 * L + 2}>, na: u32, nb: u32) -> array<u32, ${2 * L + 2}> {
  var t: array<u32, ${2 * L + 2}>;
  for (var i = 0u; i < na; i++) {
    var c = 0u;
    for (var j = 0u; j < nb; j++) {
      let s = t[i + j] + a[i] * b[j] + c;
      t[i + j] = s & 0xffffu; c = s >> 16u;
    }
    var idx = i + nb;
    while (c != 0u) {
      let s = t[idx] + c; t[idx] = s & 0xffffu; c = s >> 16u; idx += 1u;
    }
  }
  return t;
}

fn shrBar(a: array<u32, ${2 * L + 2}>, n: u32) -> array<u32, ${2 * L + 2}> {
  var out: array<u32, ${2 * L + 2}>;
  for (var i = 0u; i < ${2 * L + 2}u; i++) {
    if (i >= n) { out[i - n] = a[i]; }
  }
  return out;
}

fn subBar(a: array<u32, ${2 * L + 2}>, b: array<u32, ${2 * L + 2}>, n: u32) -> array<u32, ${2 * L + 2}> {
  var out: array<u32, ${2 * L + 2}>;
  var borrow = 0u;
  for (var k = 0u; k < n; k++) {
    let d = a[k] + 0x10000u - b[k] - borrow;
    out[k] = d & 0xffffu; borrow = 1u - (d >> 16u);
  }
  out[${2 * L + 1}u] = borrow;
  return out;
}

fn geBar(a: array<u32, ${2 * L + 2}>) -> bool {
  for (var k = ${L + 1}u; k > 0u; k--) {
    var pk = 0u;
    if (k - 1u < L) { pk = params[${O.P}u + k - 1u]; }
    if (a[k - 1u] != pk) { return a[k - 1u] > pk; }
  }
  return true;
}

fn modmul(a: Pt, b: Pt) -> Pt {
  // Schoolbook product + Barrett reduction, with mu = floor(2^(32L) / p).
  let t = mulFull(a, b);
  let q1 = shrBar(t, L - 1u);
  let q2full = mulPartial(q1, loadBar(${O.MU}u), L + 1u, L + 1u);
  let q2 = shrBar(q2full, L + 1u);
  let r1 = t;
  let r2 = mulPartial(q2, loadBar(${O.P}u), L + 1u, L);
  var r = subBar(r1, r2, L + 1u);
  if (r[${2 * L + 1}u] != 0u) {
    // r1 - r2 was negative: add b^(L+1) before reducing.
    r[${2 * L + 1}u] = 0u;
    var c = 1u;
    for (var k = 0u; k < L + 1u; k++) {
      let s = r[k] + c; r[k] = s & 0xffffu; c = s >> 16u;
    }
  }
  for (var iter = 0u; iter < 3u; iter++) {
    if (!geBar(r)) { break; }
    r = subBar(r, loadBar(${O.P}u), L + 1u);
  }
  var out: Pt;
  for (var k = 0u; k < L; k++) { out[k] = r[k]; }
  return out;
}

fn loadBar(off: u32) -> array<u32, ${2 * L + 2}> {
  var v: array<u32, ${2 * L + 2}>;
  for (var k = 0u; k < ${2 * L + 2}u; k++) { v[k] = params[off + k]; }
  return v;
}

fn shrP(a: Pt) -> Pt {
  var out: Pt;
  for (var k = 0u; k < L - 1u; k++) {
    out[k] = (a[k] >> 1u) | ((a[k + 1u] & 1u) << 15u);
  }
  out[L - 1u] = a[L - 1u] >> 1u;
  return out;
}

fn isOnePt(a: Pt) -> bool {
  if (a[0] != 1u) { return false; }
  for (var k = 1u; k < L; k++) { if (a[k] != 0u) { return false; } }
  return true;
}
fn gePt(a: Pt, b: Pt) -> bool {
  for (var k = L; k > 0u; k--) {
    if (a[k - 1u] != b[k - 1u]) { return a[k - 1u] > b[k - 1u]; }
  }
  return true;
}
fn subPos(a: Pt, b: Pt) -> Pt {
  var out: Pt; var borrow = 0u;
  for (var k = 0u; k < L; k++) { let d = a[k] + 0x10000u - b[k] - borrow; out[k] = d & 0xffffu; borrow = 1u - (d >> 16u); }
  return out;
}

fn halfPlusP(a: Pt) -> Pt {
  // (a + p) >> 1, retaining the possible carry out of the 256-bit representation.
  var t: Pt; var c = 0u;
  for (var k = 0u; k < L; k++) { let s = a[k] + params[${O.P}u + k] + c; t[k] = s & 0xffffu; c = s >> 16u; }
  var out: Pt;
  for (var k = 0u; k < L - 1u; k++) { out[k] = (t[k] >> 1u) | ((t[k + 1u] & 1u) << 15u); }
  out[L - 1u] = (t[L - 1u] >> 1u) | (c << 15u);
  return out;
}

fn invFermat(a: Pt) -> Pt {
  // Binary extended GCD: shifts and limb additions instead of 384 modular multiplications.
  if (isZeroP(a)) { return zeroPt(); }
  var u = a;
  var v = loadP(${O.P}u);
  var x1 = onePt();
  var x2 = zeroPt();
  for (var i = 0u; i < ${4 * BITS}u; i++) {
    if (isOnePt(u)) { break; }
    if ((u[0] & 1u) == 0u) {
      u = shrP(u);
      if ((x1[0] & 1u) == 0u) { x1 = shrP(x1); } else { x1 = halfPlusP(x1); }
    } else if ((v[0] & 1u) == 0u) {
      v = shrP(v);
      if ((x2[0] & 1u) == 0u) { x2 = shrP(x2); } else { x2 = halfPlusP(x2); }
    } else if (gePt(u, v)) {
      u = subPos(u, v);
      x1 = subModP(x1, x2);
    } else {
      v = subPos(v, u);
      x2 = subModP(x2, x1);
    }
  }
  return x1;
}

fn select2(a: Pt, b: Pt, cond: bool) -> Pt {
  if (cond) { return b; }
  return a;
}

// full affine addition with its own inversion; used only for chain starts (rare).
// Assumes the points are distinct and not opposite (chain indices are spread far apart).
fn addPoints(x1: Pt, y1: Pt, x2: Pt, y2: Pt) -> array<Pt, 2> {
  let lam = modmul(subModP(y2, y1), invFermat(subModP(x2, x1)));
  let x3 = subModP(subModP(modmul(lam, lam), x1), x2);
  let y3 = subModP(modmul(lam, subModP(x1, x3)), y1);
  return array<Pt, 2>(x3, y3);
}

// walk start for global chain index g: P0 + sum over set bits j of g of (2^j * D);
// scalars a = a0 + g, b = b0 + g (mod n).  Additions are applied SEQUENTIALLY: each
// denominator depends on the point produced by the previous addition.
fn chainStart(g: u32, out: ptr<function, array<Pt, 4>>) {
  var x = loadP(${O.P0}u);
  var y = loadP(${O.P0}u + L);
  var gg = g;
  var j = 0u;
  while (gg != 0u && j < 32u) {
    if ((gg & 1u) == 1u) {
      let res = addPoints(x, y, loadP(${O.DPOW}u + j * 2u * L), loadP(${O.DPOW}u + j * 2u * L + L));
      x = res[0]; y = res[1];
    }
    gg = gg >> 1u; j += 1u;
  }
  (*out)[0] = x; (*out)[1] = y;
  (*out)[2] = addU32ModN(loadP(${O.CA0}u), g);
  (*out)[3] = addU32ModN(loadP(${O.CB0}u), g);
}

@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
  let thread = gid.x;
  if (thread * W >= params[${O.NWALKS}u]) { return; }
  let r = params[${O.R}u];
  let maxLen = params[${O.MAXLEN}u];
  let steps = params[${O.STEPS}u];
  let total = params[${O.TOTAL}u];
  let mask = params[${O.MASK}u];
  var x: array<Pt, W>; var y: array<Pt, W>; var a: array<Pt, W>; var b: array<Pt, W>;
  var g: array<u32, W>; var len: array<u32, W>;
  for (var w = 0u; w < W; w++) {
    let base = (thread * W + w) * STRIDE;
    let gv = state[base + 4u * L + 1u];
    if (gv == 0xffffffffu) {
      let gidx = thread * W + w;
      var pts: array<Pt, 4>;
      chainStart(gidx, &pts);
      x[w] = pts[0]; y[w] = pts[1]; a[w] = pts[2]; b[w] = pts[3];
      g[w] = gidx; len[w] = 0u;
    } else {
      for (var k = 0u; k < L; k++) {
        x[w][k] = state[base + k]; y[w][k] = state[base + L + k];
        a[w][k] = state[base + 2u * L + k]; b[w][k] = state[base + 3u * L + k];
      }
      g[w] = gv; len[w] = state[base + 4u * L];
    }
  }
  var dens: array<Pt, W>; var nums: array<Pt, W>; var js: array<u32, W>;
  var act: array<u32, W>;
  for (var s = 0u; s < steps; s++) {
    var nact = 0u;
    for (var w = 0u; w < W; w++) {
      act[w] = 0u;
      let par = y[w][0] & 1u;
      let e = ((x[w][0] << 1u) | par) | ((x[w][1] & 0x7fffu) << 17u);
      if ((e & mask) == 0u) {
        let slot = atomicAdd(&ring[0], 1u);
        if (slot < RING_MAX) {
          let eb = 2u + slot * ${ENTRY}u;
          for (var k = 0u; k < L; k++) {
            atomicStore(&ring[eb + k], x[w][k]); atomicStore(&ring[eb + L + k], y[w][k]);
            atomicStore(&ring[eb + 2u * L + k], a[w][k]); atomicStore(&ring[eb + 3u * L + k], b[w][k]);
          }
        }
        g[w] = g[w] + total;
        var pts: array<Pt, 4>;
        chainStart(g[w], &pts);
        x[w] = pts[0]; y[w] = pts[1]; a[w] = pts[2]; b[w] = pts[3];
        len[w] = 0u;
        continue;
      }
      if (len[w] >= maxLen) {
        g[w] = g[w] + total;
        var pts: array<Pt, 4>;
        chainStart(g[w], &pts);
        x[w] = pts[0]; y[w] = pts[1]; a[w] = pts[2]; b[w] = pts[3];
        len[w] = 0u;
        continue;
      }
      var acc = 0u;
      for (var k = 0u; k < L; k++) { acc = (acc + (x[w][k] % r) * (params[${O.POW16}u + k] % r)) % r; }
      let j = (2u * acc + par) % r;
      let tx = loadT(j, 0u);
      let dbl = isZeroP(subModP(x[w], tx));
      let den = select2(subModP(tx, x[w]), addModP(y[w], y[w]), dbl);
      if (isZeroP(den)) {  // sum would be infinity: abandon the walk
        g[w] = g[w] + total;
        var pts: array<Pt, 4>;
        chainStart(g[w], &pts);
        x[w] = pts[0]; y[w] = pts[1]; a[w] = pts[2]; b[w] = pts[3];
        len[w] = 0u;
        continue;
      }
      js[w] = j;
      dens[w] = den;
      nums[w] = select2(subModP(loadT(j, 1u), y[w]),
                        addModP(modmul(modmul(x[w], x[w]), smallPt(3u)), loadP(${O.A}u)), dbl);
      act[w] = 1u;
      nact += 1u;
    }
    if (nact == 0u) { continue; }
    var prefix: array<Pt, W>;
    var invs: array<Pt, W>;
    var acc2 = onePt();
    for (var w = 0u; w < W; w++) {
      if (act[w] == 1u) { prefix[w] = acc2; acc2 = modmul(acc2, dens[w]); }
    }
    var invAcc = invFermat(acc2);
    for (var w = W; w > 0u; w--) {
      let i = w - 1u;
      if (act[i] == 1u) {
        invs[i] = modmul(prefix[i], invAcc);
        invAcc = modmul(invAcc, dens[i]);
      }
    }
    for (var w = 0u; w < W; w++) {
      if (act[w] != 1u) { continue; }
      act[w] = 0u;
      let lam = modmul(nums[w], invs[w]);
      let tx = loadT(js[w], 0u); let ty = loadT(js[w], 1u);
      let x3 = subModP(subModP(modmul(lam, lam), x[w]), tx);
      let y3 = subModP(modmul(lam, subModP(x[w], x3)), y[w]);
      x[w] = x3; y[w] = y3;
      a[w] = addModN(a[w], loadSa(js[w]));
      b[w] = addModN(b[w], loadSb(js[w]));
      len[w] += 1u;
      atomicAdd(&ring[1], 1u);
    }
  }
  for (var w = 0u; w < W; w++) {
    let base = (thread * W + w) * STRIDE;
    for (var k = 0u; k < L; k++) {
      state[base + k] = x[w][k]; state[base + L + k] = y[w][k];
      state[base + 2u * L + k] = a[w][k]; state[base + 3u * L + k] = b[w][k];
    }
    state[base + 4u * L] = len[w];
    state[base + 4u * L + 1u] = g[w];
  }
}

`;
  return { O, ENTRY, code };
}

let gpu = null; // per-task pipeline state

// Pure input builder: shader source, packed params/table, chain constants. No WebGPU needed,
// so tests can run the same shader through wgpu-py.
function buildInputs(task, walk, curve) {
  const cv = refCurve(curve);
  const L = Math.ceil(BigInt(curve.p).toString(2).length / 16);
  const P = cv.P, N = cv.N;
  const r = Number(walk.r), thetaBits = Number(walk.theta_bits);
  if (thetaBits > 28) throw new Error("theta too large for the GPU walker");
  if (r > MAX_R) throw new Error(`table size ${r} above the GPU walker's ${MAX_R}`);
  const walks = THREADS * W;

  const { O, ENTRY, code } = shaderSource(L, r);
  // loadBar reads a full 2L+2-limb vector from every offset, including MU.
  const params = new Uint32Array(O.MU + 2 * L + 2);
  const put = (off, v) => { for (let k = 0; k < L; k++) { params[off + k] = Number((v >> BigInt(16 * k)) & 0xffffn); } };
  // -p^-1 mod 2^16 by Newton iteration
  const p0 = P & 0xffffn;
  let pinv = 1n;
  for (let i = 0; i < 4; i++) pinv = pinv * (2n - p0 * pinv) % 65536n;
  params[O.PINV] = Number((65536n - pinv) % 65536n);
  put(O.P, P);
  params[O.THETA] = thetaBits;
  params[O.R] = r;
  params[O.MAXLEN] = 20 * 2 ** thetaBits;
  params[O.STEPS] = STEPS_PER_DISPATCH;
  params[O.NWALKS] = walks;
  params[O.TOTAL] = walks;
  params[O.MASK] = 2 ** thetaBits - 1;
  put(O.P2, P - 2n);
  put(O.N, N);
  const mu = (1n << BigInt(32 * L)) / P;
  put(O.MU, mu);
  params[O.MU + L] = Number((mu >> BigInt(16 * L)) & 0xffffn);
  put(O.A, ((cv.A % P) + P) % P);
  for (let k = 0; k < L; k++) params[O.POW16 + k] = Number(modpow(2n, BigInt(16 * k), BigInt(r)));
  // chain constants: D = G + H, doubling table, one random base point P0 = a0*G + b0*H
  const H = cv.decode(task.h);
  const D = cv.add(cv.G, H);
  let dp = D;
  for (let j = 0; j < 32; j++) { put(O.DPOW + j * 2 * L, dp.x); put(O.DPOW + j * 2 * L + L, dp.y); dp = cv.add(dp, dp); }
  const a0 = randomBelow(N), b0 = randomBelow(N);
  const P0 = cv.add(cv.mulScalar(a0, cv.G), cv.mulScalar(b0, H));
  put(O.P0, P0.x); put(O.P0 + L, P0.y);
  put(O.CA0, a0); put(O.CB0, b0);
  const sa = walk.steps_a.map(BigInt), sb = walk.steps_b.map(BigInt);
  for (let j = 0; j < r; j++) { put(O.SA + j * L, sa[j] % N); put(O.SB + j * L, sb[j] % N); }
  // Initial starts are much cheaper on the CPU: one sequential addition per walk, rather
  // than a binary-GCD inversion per set bit per walk on the GPU. Restarts stay on the GPU.
  const initialState = new Uint32Array(walks * (4 * L + 2));
  let startPoint = P0;
  for (let g = 0; g < walks; g++) {
    const base = g * (4 * L + 2);
    for (let k = 0; k < L; k++) {
      initialState[base + k] = Number((startPoint.x >> BigInt(16 * k)) & 0xffffn);
      initialState[base + L + k] = Number((startPoint.y >> BigInt(16 * k)) & 0xffffn);
      initialState[base + 2 * L + k] = Number(((a0 + BigInt(g)) % N >> BigInt(16 * k)) & 0xffffn);
      initialState[base + 3 * L + k] = Number(((b0 + BigInt(g)) % N >> BigInt(16 * k)) & 0xffffn);
    }
    initialState[base + 4 * L] = 0;
    initialState[base + 4 * L + 1] = g;
    if (g + 1 < walks) startPoint = cv.add(startPoint, D);
  }

  const table = new Uint32Array(r * 2 * L);
  walk.table.forEach((entry, j) => {
    const pt = cv.decode(BigInt(entry));
    for (let k = 0; k < L; k++) {
      table[j * 2 * L + k] = Number((pt.x >> BigInt(16 * k)) & 0xffffn);
      table[j * 2 * L + L + k] = Number((pt.y >> BigInt(16 * k)) & 0xffffn);
    }
  });

  return { code, params, table, initialState, walks, L, ENTRY, cv, thetaBits, r };
}

async function setup(task, walk, curve) {
  if (!navigator.gpu) throw new Error("webgpu-unavailable");
  const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
  if (!adapter) throw new Error("webgpu-unavailable");
  const info = adapter.info || {};
  if (info.isFallbackAdapter || /swiftshader|llvmpipe|software/i.test(`${info.vendor} ${info.description}`)) {
    throw new Error("only a software GPU is available");
  }
  const device = await adapter.requestDevice();
  const { code, params, table, initialState, walks, L, ENTRY, cv, thetaBits } = buildInputs(task, walk, curve);
  const module = device.createShaderModule({ code });
  const compiled = await module.getCompilationInfo();
  const errors = compiled.messages.filter((m) => m.type === "error");
  if (errors.length) {
    throw new Error("wgsl: " + errors.map((m) => `${m.lineNum}:${m.linePos} ${m.message}`).join("; ").slice(0, 600));
  }
  const pipeline = device.createComputePipeline({ layout: "auto", compute: { module, entryPoint: "main" } });
  const stateBuf = device.createBuffer({ size: initialState.byteLength, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST });
  device.queue.writeBuffer(stateBuf, 0, initialState);
  const ringBytes = (2 + RING * ENTRY) * 4;
  const ringBuf = device.createBuffer({ size: ringBytes, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST | GPUBufferUsage.COPY_SRC });
  const readBuf = device.createBuffer({ size: ringBytes, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ });
  const paramsBuf = device.createBuffer({ size: params.byteLength, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST });
  device.queue.writeBuffer(paramsBuf, 0, params);
  const tableBuf = device.createBuffer({ size: table.byteLength, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST });
  device.queue.writeBuffer(tableBuf, 0, table);
  const bind = device.createBindGroup({
    layout: pipeline.getBindGroupLayout(0),
    entries: [
      { binding: 0, resource: { buffer: paramsBuf } },
      { binding: 1, resource: { buffer: tableBuf } },
      { binding: 2, resource: { buffer: stateBuf } },
      { binding: 3, resource: { buffer: ringBuf } },
    ],
  });
  return { device, pipeline, bind, ringBuf, readBuf, cv, L, ENTRY, thetaBits, walks };
}

async function runGpuEc(task, walk, curve, seconds, maxPoints) {
  const started = performance.now();
  if (!gpu || gpu.taskId !== task.id) {
    gpu = await setup(task, walk, curve);
    gpu.taskId = task.id;
  }
  const { device, pipeline, bind, ringBuf, readBuf, cv, L, ENTRY, thetaBits } = gpu;
  const mask = (1n << BigInt(thetaBits)) - 1n;
  const points = [];
  let steps = 0;
  const deadline = started + seconds * 1000;
  const zero = new Uint32Array(2);
  while (performance.now() < deadline && points.length < maxPoints) {
    device.queue.writeBuffer(ringBuf, 0, zero);
    const encoder = device.createCommandEncoder();
    const pass = encoder.beginComputePass();
    pass.setPipeline(pipeline);
    pass.setBindGroup(0, bind);
    pass.dispatchWorkgroups(THREADS);
    pass.end();
    encoder.copyBufferToBuffer(ringBuf, 0, readBuf, 0, ringBuf.size);
    device.queue.submit([encoder.finish()]);
    await readBuf.mapAsync(GPUMapMode.READ);
    const data = new Uint32Array(readBuf.getMappedRange().slice(0));
    readBuf.unmap();
    steps += data[1];
    const count = Math.min(data[0], RING);
    for (let s = 0; s < count && points.length < maxPoints; s++) {
      const eb = 2 + s * ENTRY;
      let x = 0n, y = 0n, a = 0n, b = 0n;
      for (let k = L - 1; k >= 0; k--) {
        x = (x << 16n) | BigInt(data[eb + k]);
        y = (y << 16n) | BigInt(data[eb + L + k]);
        a = (a << 16n) | BigInt(data[eb + 2 * L + k]);
        b = (b << 16n) | BigInt(data[eb + 3 * L + k]);
      }
      // cheap checks on every point; full scalar verification on a sample (the coordinator
      // re-verifies a deterministic sample and every collision server-side as well)
      const enc = 2n * x + (y & 1n);
      if ((enc & mask) !== 0n || !cv.onCurve({ x, y })) continue;
      if (s % 8 === 0 && cv.encode(cv.add(cv.mulScalar(a, cv.G), cv.mulScalar(b, cv.decode(task.h)))) !== enc) continue;
      points.push([enc.toString(), (a % cv.N).toString(), (b % cv.N).toString()]);
    }
  }
  return { points, steps, ms: performance.now() - started };
}

if (typeof self !== "undefined" && typeof self.postMessage === "function" && typeof module === "undefined") {
  self.onmessage = async (event) => {
    const { task, walk, curve, seconds, maxPoints } = event.data;
    try {
      const result = await runGpuEc(task, walk, curve, seconds, maxPoints);
      self.postMessage(result);
    } catch (error) {
      self.postMessage({ points: [], steps: 0, ms: 0, error: String(error && error.message || error) });
    }
  };
}

if (typeof module !== "undefined") {
  module.exports = { refCurve, shaderSource, buildInputs, runGpuEc };
}
