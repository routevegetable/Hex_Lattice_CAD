// The hexnet gateway's modules on a grid the lattice's size, placed by touch:
// pick a module from the list, which flags it, then the square it goes in.
const GATEWAY = `http://${location.hostname}:8080`;
const SCREEN = 'Hexnet Gateway';
const POLL_MS = 1500;

const macId = (mac) => mac.replace(/:/g, '');
const macTail = (mac) => macId(mac).slice(-4);
const gw = (path, init) => fetch(`${GATEWAY}${path}`, { cache: 'no-store', ...init });

let size = null;        // the lattice in modules: {cols, rows}
let modules = {};       // mac -> the gateway's view of that module
let selected = null;    // mac of the module picked to move
let timer = null;

function statusClass(v) {
  if (!v.seen || (v.age_s ?? 999) > 5) return 's-stale';
  if (v.desired_crc && !v.converged) return 's-pushing';
  return v.loaded ? 's-loaded' : 's-idle';
}

// The classes showing a module's status, its flag and whether it is picked.
function marks(mac) {
  const v = modules[mac];
  return `${statusClass(v)}${v.flagged ? ' flagged' : ''}${mac === selected ? ' selected' : ''}`;
}

// A button with a bold first line and a small second one.
function labelled(className, main, sub, onclick) {
  const button = document.createElement('button');
  button.className = className;
  const b = document.createElement('b');
  b.textContent = main;
  const span = document.createElement('span');
  span.textContent = sub;
  button.append(b, span);
  button.onclick = onclick;
  return button;
}

function render() {
  const grid = document.getElementById('gw-grid');
  grid.style.gridTemplateColumns = `repeat(${size.cols}, 1fr)`;
  grid.style.gridTemplateRows = `repeat(${size.rows}, 1fr)`;

  const at = {};
  for (const [mac, v] of Object.entries(modules)) if (v.name) at[v.name] = mac;

  const cells = [], mapped = new Set();
  for (let y = size.rows - 1; y >= 0; y--) {          // y up, as the gateway's own page has it
    for (let x = 0; x < size.cols; x++) {
      const coord = `${x}-${y}`, mac = at[coord];
      if (mac) mapped.add(mac);
      cells.push(labelled(`gw-cell ${mac ? marks(mac) : ''}`, mac ? macTail(mac) : '', coord,
                          () => tapSquare(coord, mac)));
    }
  }
  grid.replaceChildren(...cells);

  const list = document.getElementById('gw-list');
  // Only the modules with no square on this grid.
  const macs = Object.keys(modules).filter((mac) => !mapped.has(mac));
  list.replaceChildren(...macs.map((mac) => {
    const item = document.createElement('div');
    item.className = 'gw-item';
    const trash = document.createElement('button');
    trash.className = 'gw-forget';
    trash.textContent = '🗑';
    trash.onclick = () => forget(mac);
    item.append(labelled(`gw-module ${marks(mac)}`, macTail(mac), modules[mac].name ?? '—',
                         () => pick(mac)), trash);
    return item;
  }));
  if (!macs.length) list.textContent = 'every module is mapped';
}

async function refresh() {
  try {
    modules = await (await gw('/modules')).json();
  } catch {
    document.getElementById('gw-list').textContent = 'gateway not answering';
    return;
  }
  render();
}

// The gateway has one flag, and flagging the module holding it clears it.
async function setFlag(mac, on) {
  if (Boolean(modules[mac]?.flagged) !== on)
    await gw(`/modules/${macId(mac)}/flag`, { method: 'POST' });
}

async function pick(mac) {
  if (mac === selected) {
    selected = null;
    await setFlag(mac, false);
  } else {
    selected = mac;
    await setFlag(mac, true);
  }
  refresh();
}

// A module on the square is picked, unless another one is already picked to
// go there - it takes the square, and the module on it becomes unmapped.
function tapSquare(coord, mac) {
  if (mac && (!selected || mac === selected)) pick(mac);
  else place(coord);
}

async function place(coord) {
  if (!selected) return;
  const mac = selected;
  selected = null;
  await gw(`/modules/${macId(mac)}/assign`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: coord }),
  });
  await setFlag(mac, false);
  refresh();
}

// Drop the module from the gateway's config. One still connected comes back.
async function forget(mac) {
  if (!confirm(`Delete ${macTail(mac)}?`)) return;
  if (mac === selected) {
    selected = null;
    await setFlag(mac, false);
  }
  await gw(`/modules/${macId(mac)}/forget`, { method: 'POST' });
  refresh();
}

// Poll only while the screen shows; leaving it puts down any module picked up.
document.addEventListener('screen', async ({ detail: name }) => {
  clearInterval(timer);
  timer = null;
  if (name !== SCREEN) {
    if (selected) {
      const mac = selected;
      selected = null;
      await setFlag(mac, false);
    }
    return;
  }
  const { cols, rows } = await (await fetch('/geometry')).json();
  size = { cols: cols / 2, rows };
  await refresh();
  timer = setInterval(refresh, POLL_MS);
});
