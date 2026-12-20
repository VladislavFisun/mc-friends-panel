"use strict";
const $ = s => document.querySelector(s);
const peers = new Map();
let call, cfg, myTile, mic, screenTrack, sound = true, joined = false;
let warning = "", warningUntil = 0;

function hint() {
  $("#hint").textContent = Date.now() < warningUntil ? warning :
    screenTrack ? "Ваш экран видят все в комнате, включая новых участников." :
    !peers.size ? "Вы одни в комнате. Другие игроки смогут войти после допуска к игре." :
    [...peers.values()].some(p => p.failed) ? "Нет связи. Проверьте общий маршрут Tox и настройки TURN. Выйдите и войдите снова." :
    "Показывайте отдельное окно, чтобы скрыть уведомления рабочего стола.";
}
function warn(text) {
  warning = text;
  warningUntil = Date.now() + 6000;
  hint();
}
function showName(box, key, name) {
  box.querySelector(".portrait").textContent = Array.from(name)[0].toUpperCase();
  box.querySelector("b").textContent = name + (key === cfg.me ? " · Вы" : " #" + key.slice(0, 8))
    + (key === cfg.host ? " · Хост" : "");
  box.querySelector("b").title = name;
}
function tile(key, name) {
  const box = $("#tile").content.firstElementChild.cloneNode(true);
  box.style.setProperty("--h", parseInt(key.slice(0, 3), 16) % 360);
  showName(box, key, name);
  const focus = box.querySelector(".focus");
  focus.onclick = () => {
    focus.textContent = box.classList.toggle("expanded") ? "Свернуть" : "Развернуть";
  };
  $("#grid").append(box);
  return {key, box, video: box.querySelector("video"), canvas: box.querySelector("canvas"),
    label: box.querySelector(".label span"), focus};
}
function paint(p) {
  const local = p === myTile;
  const sharing = local ? !!screenTrack : p.sharing && p.connected;
  const voice = local ? !!mic : p.voice;
  p.label.textContent = !local && !p.connected ? (p.failed ? "Нет связи" : "Соединение…") :
    (voice ? "Микрофон вкл." : "Без микрофона") + (sharing ? " · Эфир" : "");
  p.video.hidden = !sharing || !!p.rx;
  p.canvas.hidden = !sharing || !p.rx;
  p.focus.hidden = !sharing;
  if (!sharing) {
    p.box.classList.remove("expanded");
    p.focus.textContent = "Развернуть";
  }
  if (!voice || (!local && !p.connected)) p.box.classList.remove("talking");
}
function announce(p) {
  if (p.channel?.readyState === "open")
    p.channel.send(String(Number(!!mic) + 2 * Number(!!screenTrack) + 4 * Number(!!p.distributed)));
}
function channel(p, dc) {
  p.channel = dc;
  dc.binaryType = "arraybuffer";
  dc.onopen = () => { relay.hello(p); announce(p); };
  dc.onclose = () => { relay.reset(p); relay.update(); };
  dc.onmessage = ({data}) => {
    if (typeof data !== "string" || !/^[0-7]$/.test(data)) return relay.message(p, data);
    p.voice = !!(data & 1);
    p.sharing = !!(data & 2);
    relay.mode(p, p.sharing && !!(data & 4));
    paint(p);
  };
}
function fail(p) {
  if (peers.get(p.key) !== p) return;
  p.failed = true;
  p.connected = false;
  paint(p);
  hint();
}
function remove(p) {
  peers.delete(p.key);
  relay.reset(p);
  clearInterval(p.retry);
  p.pc.close();
  p.audio.srcObject = p.video.srcObject = null;
  p.box.remove();
}
function send(p) {
  if (peers.get(p.key) === p && p.local)
    call.signal(p.key, p.token, p.local);
}
async function describe(p) {
  await p.pc.setLocalDescription();
  if (p.pc.iceGatheringState !== "complete") {
    await new Promise(resolve => {
      const done = () => {
        clearTimeout(timer);
        p.pc.onicegatheringstatechange = null;
        resolve();
      };
      const timer = setTimeout(done, 5500);
      p.pc.onicegatheringstatechange = () => {
        if (p.pc.iceGatheringState === "complete") done();
      };
    });
  }
  if (peers.get(p.key) !== p) return;
  p.local = p.pc.localDescription.sdp;
  send(p);
}
async function attach(p) {
  for (const t of p.pc.getTransceivers()) {
    t.direction = "sendrecv";
    const kind = t.receiver.track.kind;
    p[kind + "Sender"] = t.sender;
    if (kind === "audio") await t.sender.replaceTrack(mic || null);
    else relay.update();
  }
}
async function connect(p) {
  p.pc.onconnectionstatechange = () => {
    const state = p.pc.connectionState;
    p.connected = state === "connected";
    if (p.connected) {
      p.failed = false;
      clearInterval(p.retry);
    }
    if (state === "failed" || state === "disconnected") fail(p);
    paint(p);
  };
  p.pc.ontrack = ({track}) => {
    const el = track.kind === "audio" ? p.audio : p.video;
    el.srcObject = new MediaStream([track]);
    el.play().catch(() => warn("Не удалось воспроизвести поток."));
  };
  p.pc.ondatachannel = e => channel(p, e.channel);
  let attempts = 0;
  p.retry = setInterval(() => {
    if (++attempts >= 3) {
      clearInterval(p.retry);
      if (!p.connected) fail(p);
    } else if (p.offerer && !p.pc.remoteDescription) send(p);
  }, 11000);
  if (!p.offerer) return;
  channel(p, p.pc.createDataChannel("state"));
  for (const kind of ["audio", "video"]) p.pc.addTransceiver(kind, {direction: "sendrecv"});
  await attach(p);
  await describe(p);
}
async function receive(p, sdp) {
  if (p.pc.remoteDescription) {
    if (!p.offerer && p.remote === sdp) send(p);
    return;
  }
  if (p.busy || (p.offerer && !p.local)) return;
  p.busy = true;
  try {
    await p.pc.setRemoteDescription({type: p.offerer ? "answer" : "offer", sdp});
    p.remote = sdp;
    if (!p.offerer) {
      await attach(p);
      await describe(p);
    }
  } finally { p.busy = false; }
}
function roster({members: list, revision}) {
  for (const p of peers.values()) if (list[p.key]?.token !== p.token) remove(p);
  for (const [key, info] of Object.entries(list)) {
    const existing = key === cfg.me ? myTile : peers.get(key);
    if (existing) {
      showName(existing.box, key, info.name);
      continue;
    }
    const p = {
      ...tile(key, info.name), token: info.token, offerer: cfg.me < key,
      pc: new RTCPeerConnection({iceServers: cfg.ice, bundlePolicy: "max-bundle"}),
      audio: new Audio(),
    };
    p.audio.muted = !sound;
    peers.set(key, p);
    paint(p);
    connect(p).catch(() => fail(p));
    if (screenTrack) warn("К показу подключается " + info.name + ".");
  }
  relay.membership(revision);
  $("#lobby").hidden = true;
  $("main").hidden = false;
  $("#status").textContent = "В комнате · " + Object.keys(list).length;
  hint();
}

function controls() {
  for (const [id, value, label] of [
    ["mic", mic, mic ? "Выключить микрофон" : "Включить микрофон"],
    ["share", screenTrack, screenTrack ? "Остановить показ" : "Показать экран"],
    ["sound", sound, sound ? "Звук включён" : "Звук выключен"],
  ]) {
    $("#" + id).setAttribute("aria-pressed", !!value);
    $("#" + id + " span").textContent = label;
  }
  call.status(!!mic, !!screenTrack);
  if (myTile.video.srcObject?.getVideoTracks()[0] !== screenTrack)
    myTile.video.srcObject = screenTrack ? new MediaStream([screenTrack]) : null;
  paint(myTile);
  hint();
}
function publish(kind, track) {
  const prev = kind === "audio" ? mic : screenTrack;
  if (kind === "audio") mic = track;
  else screenTrack = track;
  prev?.stop();
  if (track) track.onended = () => {
    if (track === mic || track === screenTrack) publish(kind, null);
  };
  controls();
  if (kind === "video") return relay.start(track);
  for (const p of peers.values()) {
    const sender = p[kind + "Sender"];
    if (sender) sender.replaceTrack(track).then(() => announce(p)).catch(() => {
      warn("Не удалось передать поток. Войдите в комнату заново.");
      remove(p);
    });
  }
}
async function capture(audio) {
  const kind = audio ? "audio" : "video";
  if (audio ? mic : screenTrack) return publish(kind, null);
  const button = audio ? $("#mic") : $("#share");
  button.disabled = true;
  try {
    const stream = audio
      ? await navigator.mediaDevices.getUserMedia({audio: {
          echoCancellation: true, noiseSuppression: true, autoGainControl: true,
        }, video: false})
      : await navigator.mediaDevices.getDisplayMedia({video: {
          width: {ideal: 1280, max: 1280}, height: {ideal: 720, max: 720}, frameRate: {ideal: 15, max: 20},
        }, audio: false});
    const track = stream.getTracks()[0];
    if (joined) publish(kind, track);
    else track.stop();
  } catch {
    warn(audio ? "Микрофон недоступен. Проверьте разрешение и устройство в Windows."
      : "Показ отменён или окно недоступно. Попробуйте выбрать другой источник.");
  } finally { button.disabled = false; }
}
$("#mic").onclick = () => capture(true);
$("#share").onclick = () => capture(false);
$("#sound").onclick = () => {
  sound = !sound;
  for (const p of peers.values()) p.audio.muted = !sound;
  controls();
};
function stop() {
  joined = false;
  relay.closeSource();
  mic?.stop();
  screenTrack?.stop();
  for (const p of peers.values()) remove(p);
}
window.addEventListener("pagehide", stop);
$("#leave").onclick = () => { stop(); call.leave(); };
$("#join").onclick = () => {
  if (!$("#contribute").checked || joined) return;
  $("#join").disabled = true;
  $("#status").textContent = "Запрашиваем вход…";
  joined = true;
  myTile = tile(cfg.me, cfg.name);
  controls();
  call.join(true);
};
setInterval(() => {
  if (!joined) return;
  relay.stats();
  hint();
  for (const p of peers.values()) {
    if (!p.connected || !p.voice) continue;
    p.pc.getStats().then(stats => stats.forEach(s => {
      if (s.type === "inbound-rtp" && s.kind === "audio")
        p.box.classList.toggle("talking", p.voice && s.audioLevel > 0.02);
    })).catch(() => {});
  }
}, 400);
new QWebChannel(qt.webChannelTransport, channel => {
  call = channel.objects.call;
  call.event.connect((kind, raw) => {
    if (!joined) return;
    const data = JSON.parse(raw);
    if (kind === "members") roster(data);
    if (kind === "names") {
      for (const [key, name] of Object.entries(data)) {
        const participant = key === cfg.me ? myTile : peers.get(key);
        if (participant) showName(participant.box, key, name);
      }
    }
    if (kind === "signal") {
      const p = peers.get(data.key);
      if (p && p.token === data.token) receive(p, data.sdp).catch(() => fail(p));
    }
  });
  call.config(raw => {
    cfg = JSON.parse(raw);
    $("#title").textContent = cfg.title;
    $("#privacy").textContent = "При прямом соединении участники могут узнать ваш IP." +
      (cfg.ice.length ? " Для связи используются " + cfg.ice.map(x => x.urls.split(":")[1]).join(", ") + "." : "");
    try {
      if (!navigator.mediaDevices?.getDisplayMedia) throw Error();
      new RTCPeerConnection({iceServers: cfg.ice}).close();
      $("#status").textContent = "Перед входом";
      $("#contribute").onchange = () => { $("#join").disabled = !$("#contribute").checked; };
    } catch { $("#status").textContent = "Проверьте Qt WebEngine и настройки ICE"; }
  });
});
