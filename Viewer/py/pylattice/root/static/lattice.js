// The lattice's size in modules, set with steppers and applied by saving it to
// lattice-config.json and reloading the instrument, which reads it as it starts.
// A module is two of the instrument's graph columns.
const SCREEN = 'Lattice';

const across = document.getElementById('lat-across');
const down = document.getElementById('lat-down');
const apply = document.getElementById('lat-apply');
const note = document.getElementById('lat-note');

let saved = null;       // {across, down} as lattice-config.json has it

function show() {
  const changed = Number(across.value) !== saved.across || Number(down.value) !== saved.down;
  apply.disabled = !changed;
  note.textContent = changed ? 'not applied yet' : '';
}

for (const button of document.querySelectorAll('.lat-step')) {
  button.onclick = () => {
    const input = document.getElementById(button.dataset.for);
    input.value = Math.max(1, Number(input.value) + Number(button.dataset.by));
    show();
  };
}

apply.onclick = async () => {
  apply.disabled = true;
  note.textContent = 'applying…';
  const response = await fetch('/geometry', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cols: Number(across.value) * 2, rows: Number(down.value) }),
  });
  if (!response.ok) {
    note.textContent = (await response.json()).detail;
    return;
  }
  await fetch('/instrument/reload', { method: 'POST' });
  saved = { across: Number(across.value), down: Number(down.value) };
  note.textContent = 'applied - the instrument is restarting';
  apply.disabled = true;
};

document.addEventListener('screen', async ({ detail: name }) => {
  if (name !== SCREEN) return;
  const { cols, rows } = await (await fetch('/geometry')).json();
  saved = { across: cols / 2, down: rows };
  across.value = saved.across;
  down.value = saved.down;
  show();
});
