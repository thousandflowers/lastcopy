/* The dodo of the page. Its pieces are the work done: the first checks, the download, the questions of the quiz.
   Drawn from this map, one square for each piece: # body, - the paler ones, O the beak. */
const DODO = ['...........####...', '..........#####O..', '..........##.#OOOO', '..-.......####OOOO', '.-#.......#####OOO', '.-#-......#####.OO', '#-###-########...O', '#--##########.....', '..##-########.....',
  '..###########.....', '..##-########.....', '...#-########.....', '...#########......', '.....#-####.......', '......#..#........', '......#..#........', '.....#######......'];
/* From the feet up, each row from the left. The beak comes last: it is the colour of your copy. */
const PIECES = DODO.map((row, y) => [...row].map((kind, x) => ({ kind, x, y }))).reverse().flat().filter(p => p.kind !== '.').sort((a, b) => (a.kind === 'O') - (b.kind === 'O'));
/* Almost done is not done, and barely started is not nothing. */
const pieces = done => done > 0 ? done >= 1 ? PIECES.length : Math.min(PIECES.length - 1, Math.max(1, Math.floor(done * PIECES.length))) : 0;
/* A sheet that hangs from the beak, inside the same grid: O is what is written on it. */
const SHEET = ['.---', '----', '-OO-', '----', '-OO-', '----'].flatMap((row, y) => [...row].map((kind, x) => ({ kind, x: x + 14, y: y + 7 }))).filter(p => p.kind !== '.');
const CLASSES = { '#': 'ink', '-': 'pale', O: 'beak' }, FILL = 14, LONGEST = 700;  // ms from one piece to the next, and for all of them
/* It starts slowly, runs, then slows down; before the beak it takes a breath. x: from 0 to 1, the place in the queue. */
const BREATH = 110, pace = x => Math.acos(1 - 2 * x) / Math.PI;
/* done goes from 0 to 1. before: how many pieces were already there. Every piece stays in its place: the new ones fill the shadow, one after the other.
   mood: asleep, looking, found, glad. */
function dodo(done, { mood = '', before = Infinity } = {}) {
  const n = pieces(done), old = Math.min(n, before), whole = n === PIECES.length, square = p => `M${p.x} ${p.y}h.875v.875h-.875z`;
  const path = (cls, list) => list.length ? `<path class="${cls}" d="${list.map(square).join('')}"/>` : '';
  const byColour = list => Object.entries(CLASSES).map(([k, cls]) => path(cls, list.filter(p => p.kind === k))).join('');
  const oneByOne = list => list.map((p, i) => `<path class="new ${CLASSES[p.kind]}" style="animation-delay:${Math.round(pace(i / list.length) * Math.min(FILL * list.length, LONGEST) + (p.kind === 'O' && list[0].kind !== 'O' ? BREATH : 0))}ms" d="${square(p)}"/>`).join('');
  const isHead = p => p.y < 6 && p.x > 9 || p.y === 6 && p.x === 17, EYE = [{ x: 12, y: 2 }];
  const eye = !whole ? '' : mood === 'looking' ? path('ink', EYE) + path('hole', EYE) : path('eye', EYE);
  return `<svg class="dodo ${mood}" viewBox="0 0 18 17" aria-hidden="true">${path('gone', PIECES.slice(old))}${byColour(PIECES.slice(0, old).filter(p => !isHead(p)))}<g>${byColour(PIECES.slice(0, old).filter(isHead))}${eye}</g>${oneByOne(PIECES.slice(old, n))}${mood === 'found' ? oneByOne(SHEET) : ''}</svg>`;
}
if (typeof module !== 'undefined') module.exports = { dodo, pieces };
/* One piece is 4.5 pixels, 3 on a phone. It moves only when something happens. The one thing it does alone is blink. */
if (typeof document !== 'undefined') document.head.insertAdjacentHTML('beforeend', `<style>
.dodo{display:block;flex:none;width:81px;height:76.5px;shape-rendering:crispEdges}.dodo path{stroke:none}.dodo .ink{fill:var(--t)}.dodo .pale{fill:var(--g1)}.dodo .beak{fill:var(--yours)}.dodo .gone{fill:var(--g3)}.dodo .hole{fill:var(--f)}
.dodo .eye{fill:var(--t);opacity:0;animation:blink 7s 3s infinite}.dodo.asleep .eye{opacity:1;animation:none;fill:var(--g1)}.dodo.asleep g{transform:translateY(1px)}
.dodo .new{transform-box:fill-box;transform-origin:center;animation:fill .28s both}.dodo.looking .hole{animation:look 2.8s step-end infinite}.dodo.glad{transform-origin:50% 100%;animation:hop .64s .12s}
@keyframes blink{0%,94.9%{opacity:0}95%,96.6%{opacity:1}96.7%,98.1%{opacity:0}98.2%,99.4%{opacity:1}99.5%{opacity:0}}
@keyframes fill{0%{opacity:0;transform:scale(.2);animation-timing-function:cubic-bezier(.2,.8,.3,1)}55%{opacity:1;transform:scale(1.14);animation-timing-function:ease-in-out}}
@keyframes look{0%{transform:translateX(-1px)}35%{transform:none}50%{transform:translateX(1px)}85%{transform:none}}
@keyframes hop{0%{animation-timing-function:ease-out}20%{transform:scale(1.05,.9);animation-timing-function:cubic-bezier(.2,.7,.4,1)}44%{transform:translateY(-13%) scale(.97,1.04);animation-timing-function:cubic-bezier(.6,0,.9,.4)}66%{transform:scale(1.06,.9);animation-timing-function:ease-out}84%{transform:translateY(-2%)}}
@media(max-width:560px){.dodo{width:54px;height:51px}}@media(prefers-reduced-motion:reduce){.dodo,.dodo *{animation:none!important}}</style>`);
