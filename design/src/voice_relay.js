"use strict";
// Each compressed frame takes one extra hop at most. Only the publisher can
// authorize a frame, via its direct ordered channel to every recipient.
const relay = (() => {
  const part = 12288, maxBytes = 512 * 1024;
  const capable = !!(window.VideoEncoder && window.VideoDecoder &&
    window.MediaStreamTrackProcessor && window.crypto?.subtle);
  let room = "", source, serial = 0, cursor = 0, sent = 0, received = 0;
  let previousBytes = 0, lastSample = performance.now();

  function post(p, obj) {
    if (p?.channel?.readyState !== "open" || p.channel.bufferedAmount > maxBytes) return false;
    try {
      p.channel.send(JSON.stringify(obj));
      return true;
    } catch { return false; }
  }
  function transmit(p, owner, id, buf) {
    if (!post(p, {owner, id, size: buf.length})) return false;
    try {
      for (let i = 0; i < buf.length; i += part) p.channel.send(buf.subarray(i, i + part));
      return true;
    } catch { return false; }
  }
  async function digest(buf) {
    const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", buf));
    return btoa(String.fromCharCode(...bytes));
  }
  function eligible(p) {
    return p.remoteRoom === room && p.channel?.readyState === "open" && !p.direct;
  }
  function update() {
    if (!joined) return;
    const count = [...peers.values()].filter(eligible).length;
    for (const p of peers.values()) {
      if (!p.videoSender) continue;
      const distributed = !!(source && count >= 2 && eligible(p));
      const track = distributed ? null : screenTrack || null;
      if (p.distributed === distributed && p.videoSender.track === track) continue;
      p.distributed = distributed;
      if (source) source.needKey = true;
      p.videoSender.replaceTrack(track).then(() => announce(p)).catch(() => fail(p));
    }
  }
  function closeSource() {
    const old = source;
    source = null;
    if (!old) return;
    clearInterval(old.timer);
    old.reader.cancel().catch(() => {});
    old.last?.close();
    if (old.encoder.state !== "closed") old.encoder.close();
  }
  function fallback(s) {
    if (source !== s) return;
    closeSource();
    update();
    warn("Раздача кадров недоступна. Экран передаётся напрямую.");
  }
  async function distribute(s, chunk) {
    if (source !== s || chunk.byteLength > maxBytes) return fallback(s);
    const buf = new Uint8Array(chunk.byteLength);
    chunk.copyTo(buf);
    const hash = await digest(buf);
    if (!joined || source !== s) return;
    const viewers = [...peers.values()].filter(p => p.distributed && eligible(p));
    if (!viewers.length) return;
    const via = viewers[cursor++ % viewers.length];
    const meta = {id: ++serial, hash, via: via.key, key: chunk.type === "key", room};
    for (const p of viewers) post(p, meta);
    if (!transmit(via, cfg.me, meta.id, buf)) s.needKey = true;
  }
  function encode(s, frame) {
    if (![...peers.values()].some(p => p.distributed) || s.encoder.encodeQueueSize > 2) return;
    const now = performance.now();
    const width = frame.displayWidth, height = frame.displayHeight;
    if (s.width !== width || s.height !== height) {
      s.width = width;
      s.height = height;
      s.encoder.configure({codec: "vp8", width, height, bitrate: 1500000,
        framerate: 15, latencyMode: "realtime"});
      s.needKey = true;
    }
    const keyFrame = s.needKey || now - s.lastKey >= 1000;
    if (keyFrame) s.lastKey = now;
    s.needKey = false;
    s.lastTime = now;
    s.encoder.encode(frame, {keyFrame});
  }
  async function read(s) {
    try {
      while (source === s) {
        const {value, done} = await s.reader.read();
        if (done) break;
        if (source !== s) { value.close(); break; }
        s.last?.close();
        s.last = value;
        encode(s, value);
      }
    } catch { fallback(s); }
  }
  function start(track) {
    closeSource();
    for (const p of peers.values()) p.direct = false;
    if (track && capable) {
      const s = {lastTime: 0, needKey: true, queue: Promise.resolve()};
      try {
        s.reader = new MediaStreamTrackProcessor({track}).readable.getReader();
        s.encoder = new VideoEncoder({
          output(chunk) {
            s.queue = s.queue.then(() => distribute(s, chunk)).catch(() => fallback(s));
          },
          error: () => fallback(s),
        });
        source = s;
        // A static screen also needs a fresh key frame for late arrivals.
        s.timer = setInterval(() => {
          if (s.last && (s.needKey || performance.now() - s.lastTime >= 1000)) {
            try { encode(s, s.last); } catch { fallback(s); }
          }
        }, 500);
        read(s);
      } catch { s.reader?.cancel().catch(() => {}); }
    }
    update();
  }

  function reset(p) {
    const r = p.rx;
    p.rx = null;
    if (!r) return;
    if (r.decoder.state !== "closed") r.decoder.close();
    p.canvas.width = 0;
    p.canvas.hidden = true;
  }
  function requestDirect(p) {
    if (!p.rx) return;
    if (!post(p, {direct: true})) return;
    reset(p);
    paint(p);
  }
  function mode(p, active) {
    if (!active) return reset(p);
    if (p.rx) return;
    const r = {frames: new Map(), next: 0, last: performance.now()};
    r.decoder = new VideoDecoder({
      output(frame) {
        try {
          if (p.rx !== r || !joined) return;
          const el = p.canvas;
          if (el.width !== frame.displayWidth || el.height !== frame.displayHeight) {
            el.width = frame.displayWidth;
            el.height = frame.displayHeight;
          }
          el.getContext("2d").drawImage(frame, 0, 0);
          r.last = performance.now();
          paint(p);
        } finally { frame.close(); }
      },
      error: () => { if (p.rx === r) requestDirect(p); },
    });
    p.rx = r;
    r.decoder.configure({codec: "vp8", optimizeForLatency: true});
  }
  function decode(p, r) {
    for (const [id, f] of r.frames) {
      if (!f.ready || !f.meta.key || id < r.next) continue;
      r.next = id;
      for (const older of r.frames.keys()) if (older < id) r.frames.delete(older);
    }
    while (r.frames.get(r.next)?.ready) {
      const f = r.frames.get(r.next);
      r.frames.delete(r.next++);
      r.decoder.decode(new EncodedVideoChunk({type: f.meta.key ? "key" : "delta",
        timestamp: f.meta.id * 66667, data: f.buf}));
    }
  }
  async function collect(p, id, meta, from, buf) {
    const r = p.rx;
    if (!r || id < r.next || !Number.isSafeInteger(id) || id < 1) return;
    let f = r.frames.get(id);
    if (!f) {
      if (r.frames.size >= 24) r.frames.delete(r.frames.keys().next().value);
      f = {};
      r.frames.set(id, f);
    }
    if (f.checking) return;
    if (meta) f.meta = meta;
    if (buf) { f.buf = buf; f.from = from; }
    if (!f.buf || !f.meta) return;
    const info = f.meta;
    const forward = info.via === cfg.me;
    if (f.from !== (forward ? p.key : info.via)) return;
    f.checking = true;
    const data = f.buf;
    const hash = await digest(data);
    if (!joined || p.rx !== r || info.room !== room || hash !== info.hash ||
        r.frames.get(id) !== f) return;
    f.buf = data;
    f.ready = true;
    if (forward) {
      for (const target of peers.values()) {
        if (target !== p && target.remoteRoom === room && transmit(target, p.key, id, data))
          sent += data.length;
      }
    } else received += data.length;
    decode(p, r);
  }
  function message(p, data) {
    if (!joined || peers.get(p.key) !== p) return;
    if (data instanceof ArrayBuffer) {
      const h = p.header;
      if (!h || data.byteLength > part || h.pos + data.byteLength > h.buf.length) return;
      h.buf.set(new Uint8Array(data), h.pos);
      h.pos += data.byteLength;
      if (h.pos === h.buf.length) {
        p.header = null;
        const owner = peers.get(h.owner);
        if (owner?.rx === h.rx && h.rx)
          collect(owner, h.id, null, p.key, h.buf).catch(() => requestDirect(owner));
      }
      return;
    }
    if (typeof data !== "string" || data.length > 512) return;
    let obj;
    try { obj = JSON.parse(data); } catch { return; }
    if (!obj || typeof obj !== "object") return;
    if (obj.hello && capable && /^[a-f0-9]{64}$/.test(obj.hello)) {
      p.remoteRoom = obj.hello;
      update();
      if (p.remoteRoom === room) {
        if (source) source.needKey = true;
        announce(p);
      }
    } else if (obj.direct === true) {
      p.direct = true;
      update();
    } else if (obj.room === room && p.rx && typeof obj.key === "boolean" &&
               typeof obj.hash === "string" && (obj.via === cfg.me || peers.has(obj.via))) {
      collect(p, obj.id, obj).catch(() => requestDirect(p));
    } else if (peers.has(obj.owner) && Number.isInteger(obj.size) && obj.size > 0 && obj.size <= maxBytes) {
      const rx = peers.get(obj.owner).rx;
      p.header = rx ? {owner: obj.owner, id: obj.id, rx, buf: new Uint8Array(obj.size), pos: 0} : null;
    }
  }
  function hello(p) {
    if (capable) post(p, {hello: room});
  }
  function membership(revision) {
    room = revision;
    for (const p of peers.values()) {
      p.header = null;
      p.direct = false;
      reset(p);
      hello(p);
      announce(p);
    }
    update();
  }
  function stats() {
    const now = performance.now();
    for (const p of peers.values()) if (p.rx && now - p.rx.last > 3800) requestDirect(p);
    if (now - lastSample < 1000) return;
    const rate = Math.round(8 * (sent - previousBytes) / (now - lastSample));
    previousBytes = sent;
    lastSample = now;
    const sharing = [...peers.values()].some(p => p.distributed);
    $("#load").textContent = (sharing ? "Распределённый показ" :
      screenTrack ? "Прямой показ" : "Обмен видео") + "  ·  Пересылка с вашего ПК " + rate + " кбит/с";
  }
  return {start, update, message, membership, mode, reset, stats, hello, closeSource,
    get sent() { return sent; }, get received() { return received; }};
})();
