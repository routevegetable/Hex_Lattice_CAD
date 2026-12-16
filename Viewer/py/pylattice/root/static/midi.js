// The MIDI input the instrument listens to: every input there is, and the one
// configured if it is not there, one tap to choose. The instrument opens the
// chosen one within a second, and again whenever it comes back.
const SCREEN = 'MIDI';
const POLL_MS = 2000;

const list = document.getElementById('midi-list');
let timer = null;

async function refresh() {
  const { in_port: chosen, inputs } = await (await fetch('/midi')).json();
  list.replaceChildren(...inputs.map(({ name, label, present }) => {
    const button = document.createElement('button');
    button.className = `midi-input${name === chosen ? ' chosen' : ''}${present ? '' : ' absent'}`;
    const b = document.createElement('b');
    b.textContent = label;
    const span = document.createElement('span');
    span.textContent = present ? name : `${name} - not connected`;
    button.append(b, span);
    button.onclick = () => choose(name);
    return button;
  }));
  if (!inputs.length) list.textContent = 'no MIDI inputs';
}

async function choose(name) {
  await fetch('/midi', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ in_port: name }),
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
