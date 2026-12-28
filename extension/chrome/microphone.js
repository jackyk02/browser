// Chrome cannot show the microphone question inside a side panel, so it is asked here once.
const say = (title, text) => { document.getElementById('title').textContent = title; document.getElementById('text').textContent = text; };
navigator.mediaDevices.getUserMedia({audio: true}).then(stream => {
  for (const track of stream.getTracks()) track.stop();
  say('The microphone is ready', 'Close this tab, then press the microphone button in the side panel and speak.');
}, () => say('The microphone is blocked', 'Click the icon to the left of the address bar, allow the microphone, then reload this page. If no microphone is connected, connect one first.'));
