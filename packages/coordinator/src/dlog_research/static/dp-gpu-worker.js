"use strict";
// Distinguished-point walker on the GPU (WebGPU compute), run in a Web Worker.
// Same message protocol as dp-worker.js: {task, walk, seconds, maxPoints} -> {points, steps, ms}.
//
// Each GPU thread runs one walk of the task's shared r-adding function x -> x * T[x mod r] mod p.
// Numbers are 6 limbs of 16 bits (p < 2^96) so every product fits WGSL's u32. The table is stored
// in Montgomery form (T*R mod p, R = 2^96), so one Montgomery multiplication returns x*T mod p in
// normal form and `x mod r` and the distinguished-point test work on x directly. The GPU only
// counts how often each table entry was used; exponents a, b are rebuilt here with BigInt.
// Every point is re-verified by the coordinator; a sample is also checked here before sending.

const L = 6;          // 16-bit limbs
const WALKS = 65536;  // concurrent walks (GPU threads): enough to fill a large GPU
const TARGET_MS = 90; // GPU time per dispatch
const RESTARTS = 64;  // precomputed restart multipliers g^u h^v
const P_OFF = 0, PINV = 6, R_IDX = 7, MASK = 8, MAXLEN = 9, STEPS = 10, NWALK = 11, POW16 = 12; // params layout

const SHADER = /* wgsl */`
@group(0) @binding(0) var<storage, read> params: array<u32>;
@group(0) @binding(1) var<storage, read> table: array<u32>;
@group(0) @binding(2) var<storage, read_write> state: array<u32>;

fn montmul(a: array<u32, 6>, j: u32) -> array<u32, 6> {
  var t: array<u32, 8>;
  let pinv = params[${PINV}u];
  for (var i = 0u; i < 6u; i++) {
    let bi = table[j * 6u + i];
    var c = 0u;
    for (var k = 0u; k < 6u; k++) {
      let s = t[k] + a[k] * bi + c;
      t[k] = s & 0xffffu; c = s >> 16u;
    }
    var s = t[6] + c; t[6] = s & 0xffffu; t[7] = s >> 16u;
    let m = (t[0] * pinv) & 0xffffu;
    s = t[0] + m * params[${P_OFF}u]; c = s >> 16u;
    for (var k = 1u; k < 6u; k++) {
      s = t[k] + m * params[${P_OFF}u + k] + c;
      t[k - 1u] = s & 0xffffu; c = s >> 16u;
    }
    s = t[6] + c; t[5] = s & 0xffffu; t[6] = t[7] + (s >> 16u); t[7] = 0u;
  }
  var ge = t[6] != 0u;
  if (!ge) {
    ge = true;
    for (var k = 5; k >= 0; k--) {
      let pk = params[${P_OFF}u + u32(k)];
      if (t[k] != pk) { ge = t[k] > pk; break; }
    }
  }
  var out: array<u32, 6>;
  if (ge) {
    var borrow = 0u;
    for (var k = 0u; k < 6u; k++) {
      let d = t[k] + 0x10000u - params[${P_OFF}u + k] - borrow;
      out[k] = d & 0xffffu; borrow = 1u - (d >> 16u);
    }
  } else {
    for (var k = 0u; k < 6u; k++) { out[k] = t[k]; }
  }
  return out;
}

@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
  let w = gid.x;
  if (w >= params[${NWALK}u]) { return; }
  let r = params[${R_IDX}u];
  let stride = 8u + r;
  let base = w * stride;
  if (state[base + 7u] != 0u) { return; }   // finished walk waiting for the host
  var x: array<u32, 6>;
  for (var k = 0u; k < 6u; k++) { x[k] = state[base + k]; }
  var len = state[base + 6u];
  var status = 0u;
  let mask = params[${MASK}u];
  let maxLen = params[${MAXLEN}u];
  let steps = params[${STEPS}u];
  for (var s = 0u; s < steps; s++) {
    if (((x[0] | (x[1] << 16u)) & mask) == 0u) { status = 1u; break; }
    if (len >= maxLen) { status = 2u; break; }
    var acc = 0u;
    for (var k = 0u; k < 6u; k++) { acc += x[k] * params[${POW16}u + k]; }
    let j = acc % r;
    state[base + 8u + j] += 1u;
    x = montmul(x, j);
    len += 1u;
  }
  for (var k = 0u; k < 6u; k++) { state[base + k] = x[k]; }
  state[base + 6u] = len;
  state[base + 7u] = status;
}`;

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
function toLimbs(v, out, at) { for (let i = 0; i < L; i++) { out[at + i] = Number((v >> BigInt(16 * i)) & 0xffffn); } }
function fromLimbs(arr, at) { let v = 0n; for (let i = L - 1; i >= 0; i--) v = (v << 16n) | BigInt(arr[at + i]); return v; }

let gpu = null;   // {device, pipeline, ...} for the current task

async function setup(task, walk, walks) {
  if (!navigator.gpu) throw new Error("webgpu-unavailable");
  const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
  if (!adapter) throw new Error("webgpu-unavailable");
  const info = adapter.info || {};
  if (info.isFallbackAdapter || /swiftshader|llvmpipe|software/i.test(`${info.vendor} ${info.description}`)) throw new Error("only a software GPU is available");
  const device = await adapter.requestDevice();
  const p = BigInt(task.p), q = BigInt(task.q), g = BigInt(task.g), h = BigInt(task.h);
  if (p >= 1n << 96n || p % 2n === 0n) throw new Error("task modulus not supported on the GPU");
  const r = walk.r, theta = walk.theta_bits;
  if (theta > 32) throw new Error("distinguished-point mask wider than 32 bits");
  const R = 1n << 96n;
  const pinv = Number(((1n << 16n) - modpow(p, (1n << 15n) - 1n, 1n << 16n)) % (1n << 16n)); // -p^-1 mod 2^16 (odd p: p^(2^15-1))
  const params = new Uint32Array(POW16 + L);
  toLimbs(p, params, P_OFF);
  params[PINV] = pinv; params[R_IDX] = r;
  params[MASK] = theta >= 32 ? 0xffffffff : (2 ** theta) - 1;
  params[MAXLEN] = Math.min(0xffffffff, 20 * 2 ** theta); params[STEPS] = 64; params[NWALK] = walks;
  for (let i = 0; i < L; i++) params[POW16 + i] = Number((1n << BigInt(16 * i)) % BigInt(r));
  const table = new Uint32Array(r * L);
  walk.table.forEach((t, j) => toLimbs((BigInt(t) * R) % p, table, j * L));
  const stride = 8 + r;
  const mirror = new Uint32Array(walks * stride);
  const starts = new Array(walks);
  // A walk restarts from where it stopped times a random precomputed g^u h^v: one multiplication
  // instead of two exponentiations, so the host keeps up with tens of thousands of points a second.
  const restart = Array.from({ length: RESTARTS }, () => { const u = randomBelow(q), v = randomBelow(q); return [u, v, (modpow(g, u, p) * modpow(h, v, p)) % p]; });
  const seeds = Array.from({ length: 256 }, () => { const a = randomBelow(q), b = randomBelow(q); return [a, b, (modpow(g, a, p) * modpow(h, b, p)) % p]; });
  const place = (buf, w, a, b, x) => { starts[w] = [a, b]; buf.fill(0, w * stride, (w + 1) * stride); toLimbs(x, buf, w * stride); };
  for (let w = 0; w < walks; w++) {
    let [a, b, x] = seeds[w % seeds.length];
    for (let i = 0; i < 4; i++) { const [u, v, m] = restart[(Math.random() * RESTARTS) | 0]; a += u; b += v; x = (x * m) % p; }
    place(mirror, w, a % q, b % q, x);
  }
  const usage = GPUBufferUsage;
  const make = (data, flags) => { const b = device.createBuffer({ size: data.byteLength, usage: flags | usage.COPY_DST }); device.queue.writeBuffer(b, 0, data); return b; };
  const paramBuf = make(params, usage.STORAGE);
  const tableBuf = make(table, usage.STORAGE);
  const stateBuf = make(mirror, usage.STORAGE | usage.COPY_SRC);
  const readBuf = device.createBuffer({ size: mirror.byteLength, usage: usage.MAP_READ | usage.COPY_DST });
  const module = device.createShaderModule({ code: SHADER });
  const pipeline = device.createComputePipeline({ layout: "auto", compute: { module, entryPoint: "main" } });
  const bind = device.createBindGroup({ layout: pipeline.getBindGroupLayout(0), entries: [
    { binding: 0, resource: { buffer: paramBuf } }, { binding: 1, resource: { buffer: tableBuf } }, { binding: 2, resource: { buffer: stateBuf } }] });
  return { taskId: task.id, device, pipeline, bind, params, paramBuf, stateBuf, readBuf, bytes: mirror.byteLength, lens: new Uint32Array(walks), walks,
    starts, restart, place, stride, r, p, q, g, h, mask: BigInt(params[MASK]),
    sa: walk.steps_a.map(BigInt), sb: walk.steps_b.map(BigInt), stepsPerDispatch: 64, name: adapter.info ? [adapter.info.vendor, adapter.info.architecture, adapter.info.description].filter(Boolean).join(" ") : "" };
}

async function dispatch(s) {
  const encoder = s.device.createCommandEncoder();
  const pass = encoder.beginComputePass();
  pass.setPipeline(s.pipeline);
  pass.setBindGroup(0, s.bind);
  pass.dispatchWorkgroups(Math.ceil(s.walks / 64));
  pass.end();
  encoder.copyBufferToBuffer(s.stateBuf, 0, s.readBuf, 0, s.bytes);
  s.device.queue.submit([encoder.finish()]);
  await s.readBuf.mapAsync(GPUMapMode.READ);
  const result = new Uint32Array(s.readBuf.getMappedRange().slice(0));
  s.readBuf.unmap();
  return result;
}

async function run({ task, walk, seconds, maxPoints, walks }) {
  walks = walks || WALKS;
  if (!gpu || gpu.taskId !== task.id || gpu.walks !== walks) {
    if (gpu) gpu.device.destroy();
    gpu = null;
    gpu = await setup(task, walk, walks);
  }
  const s = gpu;
  const points = [];
  let steps = 0, checked = 0;
  const started = performance.now();
  const deadline = started + seconds * 1000;
  while (performance.now() < deadline && points.length < maxPoints) {
    const t0 = performance.now();
    const out = await dispatch(s);
    const took = performance.now() - t0;
    s.stepsPerDispatch = Math.max(16, Math.min(1 << 16, Math.round(s.stepsPerDispatch * Math.min(2, Math.max(0.5, TARGET_MS / Math.max(took, 1))))));
    let dirty = false;
    for (let w = 0; w < s.walks; w++) {
      const at = w * s.stride;
      const len = out[at + 6];
      steps += len - s.lens[w];
      s.lens[w] = len;
      const status = out[at + 7];
      if (status === 0) continue;
      let [a, b] = s.starts[w];
      for (let j = 0; j < s.r; j++) {
        const n = out[at + 8 + j];
        if (n) { a += BigInt(n) * s.sa[j]; b += BigInt(n) * s.sb[j]; }
      }
      a %= s.q; b %= s.q;
      const x = fromLimbs(out, at);
      if (status === 1 && points.length < maxPoints) {
        if (checked < 2) { // spot-check the GPU against BigInt before trusting this batch
          checked++;
          if ((x & s.mask) !== 0n || (modpow(s.g, a, s.p) * modpow(s.h, b, s.p)) % s.p !== x) throw new Error("GPU result failed verification");
        }
        points.push([x.toString(), a.toString(), b.toString()]);
      }
      // continue from here times a random g^u h^v (also breaks the rare cycle of an over-long walk)
      const [u, v, m] = s.restart[(Math.random() * RESTARTS) | 0];
      s.place(out, w, (a + u) % s.q, (b + v) % s.q, (x * m) % s.p);
      s.lens[w] = 0;
      dirty = true;
    }
    s.params[STEPS] = s.stepsPerDispatch;
    s.device.queue.writeBuffer(s.paramBuf, 0, s.params);
    if (dirty) s.device.queue.writeBuffer(s.stateBuf, 0, out);
  }
  return { points, steps, ms: performance.now() - started, engine: "webgpu", adapter: s.name };
}

self.onmessage = (event) => {
  run(event.data).then((result) => self.postMessage(result), (error) => {
    if (gpu) { try { gpu.device.destroy(); } catch { /* already gone */ } gpu = null; }
    self.postMessage({ error: String(error && error.message || error) });
  });
};
