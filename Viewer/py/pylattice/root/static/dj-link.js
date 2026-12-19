// DJ Link: the player its sync follows - the tempo master, or one by number -
// from the devices the MIDI router sees, and the one chosen if it is not seen.
const SCREEN = 'DJ Link';
const POLL_MS = 1000;

const list = document.getElementById('dj-link-follow');
let timer = null;

function row(follow, chosen, label, detail, present = true) {
  const button = document.createElement('button');
  button.className = `midi-input${follow === chosen ? ' chosen' : ''}${present ? '' : ' absent'}`;
  const b = document.createElement('b');
  b.textContent = label;
  const span = document.createElement('span');
  span.textContent = detail;
  button.append(b, span);
  button.onclick = () => choose(follow);
  return button;
}

function describe({ name, bpm, playing, master }) {
  return [name, bpm === null ? 'no track' : `${bpm} BPM`,
          ...(playing ? ['playing'] : []), ...(master ? ['master'] : [])].join(' · ');
}

async function refresh() {
  const { follow, devices } = await (await fetch('/dj-link')).json();
  const master = devices.find(device => device.master);
  const rows = [row(null, follow, 'Tempo master', master ? `Player ${master.number}` : 'none')];
  for (const device of devices.sort((a, b) => a.number - b.number))
    rows.push(row(device.number, follow, `Player ${device.number}`, describe(device)));
  if (follow !== null && !devices.some(device => device.number === follow))
    rows.push(row(follow, follow, `Player ${follow}`, 'not seen', false));
  list.replaceChildren(...rows);
}

async function choose(follow) {
  await fetch('/dj-link', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ follow }),
  });
  refresh();
}

// Look for devices coming and going only while the screen shows.
document.addEventListener('screen', ({ detail: name }) => {
  clearInterval(timer);
  timer = null;
  if (name !== SCREEN) return;
  refresh();
  timer = setInterval(refresh, POLL_MS);
});
