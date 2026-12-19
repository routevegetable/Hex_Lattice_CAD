// The MIDI router's two inputs: the track input, whose notes and CCs go to the
// instrument, and the sync source, whose clock goes to every output. Each lists
// every input there is, and the one chosen if it is not there; one tap chooses.
// The sync source can be DJ Link too, which is not a port.
const SCREEN = 'MIDI';
const DJ_LINK = 'DJ Link';
const POLL_MS = 2000;

const lists = {
  track_input: document.getElementById('midi-track'),
  sync_source: document.getElementById('midi-sync'),
};
let chosen = {};
let timer = null;

function row(role, name, label, detail, present = true) {
  const button = document.createElement('button');
  button.className = `midi-input${name === chosen[role] ? ' chosen' : ''}${present ? '' : ' absent'}`;
  const b = document.createElement('b');
  b.textContent = label;
  const span = document.createElement('span');
  span.textContent = detail;
  button.append(b, span);
  button.onclick = () => choose(role, name);
  return button;
}

async function refresh() {
  const { inputs, manual_sync, ...picked } = await (await fetch('/midi')).json();
  chosen = picked;
  for (const [role, list] of Object.entries(lists)) {
    list.replaceChildren(
      row(role, null, 'None', 'nothing'),
      ...(role === 'sync_source' ? [row(role, DJ_LINK, DJ_LINK, 'players on the network')] : []),
      ...inputs.map(({ name, label, present }) =>
        row(role, name, label, present ? name : `${name} - not connected`, present)));
  }
}

async function choose(role, name) {
  await fetch('/midi', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...chosen, [role]: name }),
  });
  refresh();
}

// Look for inputs coming and going only while the screen shows.
document.addEventListener('screen', ({ detail: name }) => {
  clearInterval(timer);
  timer = null;
  if (name !== SCREEN) return;
  refresh();
  timer = setInterval(refresh, POLL_MS);
});
