// Records one spoken request and returns it as 16 kHz mono WAV.

const RATE = 16_000, MAX_MS = 45_000, CHECK_MS = 100;
const SPEECH = 0.015;       // louder than this counts as talking
const END_SILENCE_MS = 1600;  // this much quiet after talking ends the recording
const NO_SPEECH_MS = 8000;

export async function record({onLevel, signal}) {
  const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true}});
  const context = new AudioContext();
  try {
    await context.resume();
    const meter = context.createAnalyser();
    meter.fftSize = 2048;
    context.createMediaStreamSource(stream).connect(meter);
    const recorder = new MediaRecorder(stream), parts = [], samples = new Float32Array(meter.fftSize);
    recorder.ondataavailable = event => parts.push(event.data);
    const stopped = new Promise(resolve => { recorder.onstop = resolve; });
    recorder.start();
    const started = performance.now();
    let lastSpeech = null;
    await new Promise(resolve => {
      const finish = () => { clearInterval(timer); resolve(); };
      const timer = setInterval(() => {
        meter.getFloatTimeDomainData(samples);
        const level = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length), now = performance.now();
        onLevel(level);
        if (level > SPEECH) lastSpeech = now;
        if (now - started > MAX_MS || (lastSpeech ? now - lastSpeech > END_SILENCE_MS : now - started > NO_SPEECH_MS)) finish();
      }, CHECK_MS);
      signal.addEventListener('abort', finish, {once: true});
    });
    recorder.stop();
    await stopped;
    return wav(await context.decodeAudioData(await new Blob(parts, {type: recorder.mimeType}).arrayBuffer()));
  } finally {
    for (const track of stream.getTracks()) track.stop();
    await context.close();
  }
}

async function wav(audio) {
  const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(audio.duration * RATE)), RATE), source = offline.createBufferSource();
  source.buffer = audio;
  source.connect(offline.destination);
  source.start();
  const samples = (await offline.startRendering()).getChannelData(0);
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at, value) => [...value].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)));
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVEfmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, samples.length * 2, true);
  samples.forEach((value, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, value)) * 32767, true));
  return new Blob([view], {type: 'audio/wav'});
}
