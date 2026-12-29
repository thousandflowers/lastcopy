/* The dodo of the page. Its pieces are the work done: the first checks, the download, the questions of the quiz.
   Drawn from this map, one square for each piece: # body, - the paler ones, O the beak. */
const DODO = ['...........####...', '..........#####O..', '..........##.#OOOO', '..-.......####OOOO', '.-#.......#####OOO', '.-#-......#####.OO', '#-###-########...O', '#--##########.....', '..##-########.....',
  '..###########.....', '..##-########.....', '...#-########.....', '...#########......', '.....#-####.......', '......#...#.......', '......#...#.......', '.....###.###......'];
/* It fills from the eye outwards, a little untidily, fast at first. start: the second in which a piece appears. */
const bezier = (a, b, u) => 3 * a * u * (1 - u) ** 2 + 3 * b * u * u * (1 - u) + u ** 3;
const solve = (a, b, v) => { let low = 0, high = 1; for (let i = 0; i < 18; i++) { const u = (low + high) / 2; if (bezier(a, b, u) < v) low = u; else high = u; } return low; };
const chance = i => { const v = Math.sin(i * 127.1 + 311.7) * 43758.5453; return v - Math.floor(v); }, clamp = v => Math.min(1, Math.max(0, v));
const PIECES = (() => {
  const all = DODO.flatMap((row, y) => [...row].map((kind, x) => ({ kind, x, y, far: Math.hypot(x - 12, y - 2) }))).filter(p => p.kind !== '.'), far = all.map(p => p.far), near = Math.min(...far), wide = Math.max(...far) - near;
  return all.map(p => ({ ...p, start: 1.2 * bezier(.26, 1, solve(1, .73, clamp((p.far - near) / wide + .3 * (chance(p.y * 18 + p.x + 7) - .5)))) })).sort((a, b) => a.start - b.start);
})();
/* Almost done is not done, and barely started is not nothing. */
const pieces = done => done > 0 ? done >= 1 ? PIECES.length : Math.min(PIECES.length - 1, Math.max(1, Math.floor(done * PIECES.length))) : 0;
/* A sheet that hangs from the beak, inside the same grid: O is what is written on it. */
const SHEET = ['.---', '----', '-OO-', '----', '-OO-', '----'].flatMap((row, y) => [...row].map((kind, x) => ({ kind, x: x + 14, y: y + 7 }))).filter(p => p.kind !== '.').map((p, i) => ({ ...p, start: i * .03 }));
const CLASSES = { '#': 'ink', '-': 'pale', O: 'beak' }, FILLED = 1.5;  // seconds, for the whole dodo
/* Glad, it hops three times, each a little different: how high, in pieces, how slow, how much it is squashed on landing. */
const HOPS = [[1.2, .95, .16], [1.75, 1.1, .21], [.85, .85, .13]], CROUCH = .16, UP = .14, STILL = .02, DOWN = .12, LAND = .26, HOPPING = HOPS.reduce((t, [, slow]) => t + slow * (UP + STILL + DOWN + LAND), CROUCH);
const ease = (a, b, q) => a + (b - a) * (1 - (1 - clamp(q)) ** 2), along = ([x1, y1, x2, y2], q) => bezier(y1, y2, solve(x1, x2, q));
/* At second t: how high it is, how tall, and whether it is in the air. */
function hop(t) {
  if (t <= 0 || t >= HOPPING) return { high: 0, tall: 1, air: false };
  if (t < CROUCH) return { high: 0, tall: ease(1, .9, t / CROUCH), air: false };
  t -= CROUCH;
  for (const [i, [high, slow, squash]] of HOPS.entries()) {
    const s = t / slow, q = (s - UP - STILL) / DOWN, l = (s - UP - STILL - DOWN) / LAND;
    if (s < UP) return { high: high * along([.59, .65, .4, 1], s / UP), tall: s / UP < .4 ? ease(i ? 1 : .9, 1.04, s / UP / .4) : ease(1.04, 1, (s / UP - .4) / .6), air: s > .03 };
    if (q < 0) return { high, tall: 1, air: true };
    if (q < 1) return { high: high * (1 - along([1, .36, .22, .93], q)), tall: 1 + .04 * q, air: true };
    if (l < 1) return { high: 0, tall: l < .3 ? ease(1.04, 1 - squash, l / .3) : l < .7 ? ease(1 - squash, 1 + squash * .15, (l - .3) / .4) : 1 + squash * .15 * (1 - l) / .3, air: false };
    t -= slow * (UP + STILL + DOWN + LAND);
  }
}
const frames = (name, draw) => `@keyframes ${name}{${Array.from({ length: 101 }, (_, i) => `${i}%{${draw(hop(i / 100 * HOPPING))}}`).join('')}}`;
const HOP_CSS = frames('hop', h => `transform:translateY(${(-h.high / 17 * 100).toFixed(2)}%) scale(${(1.5 - h.tall / 2).toFixed(3)},${h.tall.toFixed(3)})`) + frames('shut', h => `opacity:${+h.air}`);
/* done goes from 0 to 1. before: how many pieces were already there. Every piece stays in its place: the new ones fill the shadow, one after the other.
   mood: asleep, looking, found, glad. */
function dodo(done, { mood = '', before = Infinity } = {}) {
  const n = pieces(done), old = Math.min(n, before), whole = n === PIECES.length, square = p => `M${p.x} ${p.y}h.875v.875h-.875z`;
  const path = (cls, list) => list.length ? `<path class="${cls}" d="${list.map(square).join('')}"/>` : '';
  const byColour = list => Object.entries(CLASSES).map(([k, cls]) => path(cls, list.filter(p => p.kind === k))).join('');
  const oneByOne = list => list.map(p => `<path class="new ${CLASSES[p.kind]}" style="animation-delay:${Math.round((p.start - list[0].start) * 1000)}ms" d="${square(p)}"/>`).join('');
  const isHead = p => p.y < 6 && p.x > 9 || p.y === 6 && p.x === 17, EYE = [{ x: 12, y: 2 }];
  const eye = !whole ? '' : mood === 'looking' ? path('ink', EYE) + path('hole', EYE) : path('eye', EYE);
  return `<svg class="dodo ${mood}" style="--wait:${n > old ? FILLED + .15 : .15}s" viewBox="0 0 18 17" aria-hidden="true">${path('gone', PIECES.slice(old))}${byColour(PIECES.slice(0, old).filter(p => !isHead(p)))}<g>${byColour(PIECES.slice(0, old).filter(isHead))}${eye}</g>${oneByOne(PIECES.slice(old, n))}${mood === 'found' ? oneByOne(SHEET) : ''}</svg>`;
}
if (typeof module !== 'undefined') module.exports = { dodo, pieces, PIECES, hop, HOPPING, HOP_CSS };
/* One piece is 4.5 pixels, 3 on a phone. It moves only when something happens. The one thing it does alone is blink. */
if (typeof document !== 'undefined') document.head.insertAdjacentHTML('beforeend', `<style>
.dodo{display:block;flex:none;width:81px;height:76.5px;shape-rendering:crispEdges}.dodo path{stroke:none}.dodo .ink{fill:var(--t)}.dodo .pale{fill:var(--g1)}.dodo .beak{fill:var(--yours)}.dodo .gone{fill:var(--g3)}.dodo .hole{fill:var(--f)}
.dodo .eye{fill:var(--t);opacity:0;animation:blink 7s 3s infinite}.dodo.asleep .eye{opacity:1;animation:none;fill:var(--g1)}.dodo.asleep g{transform:translateY(1px)}
.dodo .new{transform-box:fill-box;transform-origin:center;animation:fill .3s both}.dodo.looking .hole{animation:look 2.8s step-end infinite}.dodo.glad{transform-origin:50% 100%;animation:hop ${HOPPING}s var(--wait) linear}.dodo.glad .eye{animation:shut ${HOPPING}s var(--wait) step-end,blink 7s 5s infinite}
@keyframes blink{0%,94.9%{opacity:0}95%,96.6%{opacity:1}96.7%,98.1%{opacity:0}98.2%,99.4%{opacity:1}99.5%{opacity:0}}
@keyframes fill{0%{transform:scale(0);animation-timing-function:cubic-bezier(.2,.7,.4,1)}55%{transform:scale(1.07);animation-timing-function:ease-in-out}}
@keyframes look{0%{transform:translateX(-1px)}35%{transform:none}50%{transform:translateX(1px)}85%{transform:none}}
${HOP_CSS}
@media(max-width:560px){.dodo{width:54px;height:51px}}@media(prefers-reduced-motion:reduce){.dodo,.dodo *{animation:none!important}}</style>`);
