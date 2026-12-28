/* The dodo of the page. Its pieces are the work done: the first checks, the download, the questions of the quiz.
   Drawn from this map, one square for each piece: # body, - the paler ones, O the beak. */
const DODO = ['...........####...', '..........#####O..', '..........##.#OOOO', '..-.......####OOOO', '.-#.......#####OOO', '.-#-......#####.OO', '#-###-########...O', '#--##########.....', '..##-########.....',
  '..###########.....', '..##-########.....', '...#-########.....', '...#########......', '.....#-####.......', '......#..#........', '......#..#........', '.....#######......'];
/* From the feet up: the head and the beak come last. */
const PIECES = DODO.flatMap((row, y) => [...row].map((kind, x) => ({ kind, x, y }))).filter(p => p.kind !== '.').reverse();
/* Almost done is not done, and barely started is not nothing. */
const pieces = done => done > 0 ? done >= 1 ? PIECES.length : Math.min(PIECES.length - 1, Math.max(1, Math.floor(done * PIECES.length))) : 0;
/* done goes from 0 to 1. before: how many pieces were already there, the new ones drop in. mood: asleep, looking, found, glad. */
function dodo(done, { mood = '', before = Infinity } = {}) {
  const n = pieces(done), COLOURS = { '#': 'ink', '-': 'pale', O: 'beak' }, square = p => `M${p.x} ${p.y}h.84v.84h-.84z`;
  const path = (cls, list, more = '') => list.length ? `<path class="${cls}"${more} d="${list.map(square).join('')}"/>` : '';
  const isHead = p => p.y < 6 && p.x > 9 || p.y === 6 && p.x === 17;
  const part = head => {
    const mine = PIECES.map((p, i) => ({ ...p, i })).filter(p => isHead(p) === head), still = mine.filter(p => p.i < Math.min(n, before));
    return path('gone', mine.filter(p => p.i >= n)) + Object.entries(COLOURS).map(([k, cls]) => path(cls, still.filter(p => p.kind === k))).join('')
      + mine.filter(p => p.i < n && p.i >= before).map(p => path('new ' + COLOURS[p.kind], [p], ` style="--i:${p.i - before}"`)).join('');
  };
  const eye = n === PIECES.length ? '<path class="eye" d="M12 2h.84v.84h-.84z"/>' : '', paper = mood === 'found' ? '<path class="paper" d="M16 7h3v1h1v4h-4z"/><path class="beak" d="M17 9h2v.5h-2zM17 10.3h2v.5h-2z"/>' : '';
  return `<svg class="dodo ${mood}" viewBox="0 0 18 17" aria-hidden="true">${part(false)}<g>${part(true)}${eye}${paper}</g></svg>`;
}
if (typeof module !== 'undefined') module.exports = { dodo, pieces };
/* It moves only when something happens. The one thing it does alone is blink. */
if (typeof document !== 'undefined') document.head.insertAdjacentHTML('beforeend', `<style>
.dodo{display:block;flex:none;height:68px;overflow:visible}.dodo path{stroke:none}.dodo .ink{fill:var(--t)}.dodo .pale{fill:var(--g1)}.dodo .beak{fill:var(--yours)}.dodo .gone{fill:var(--g3)}.dodo .paper{fill:var(--r);stroke:var(--t);stroke-width:.3}
.dodo .eye{fill:var(--t);opacity:0;animation:blink 7s 3s infinite}.dodo.asleep .eye{opacity:1;animation:none;fill:var(--g1)}.dodo.asleep g{transform:translateY(1px)}
.dodo .new{animation:drop .32s cubic-bezier(.22,1,.36,1) calc(var(--i)*14ms) both}.dodo.looking g{animation:peck 1.1s infinite}.dodo.glad{animation:hop .42s .1s 2}
@keyframes blink{0%,97.4%{opacity:0}97.5%,99.4%{opacity:1}99.5%{opacity:0}}@keyframes drop{from{transform:translateY(-7px);opacity:0}}
@keyframes hop{0%{translate:0}25%{translate:0 -4px;animation-timing-function:step-end}50%{translate:0 -8px;animation-timing-function:step-end}75%{translate:0 -4px;animation-timing-function:step-end}100%{translate:0}}
@keyframes peck{0%,100%{transform:none;animation-timing-function:step-end}20%{transform:translate(1px,3px);animation-timing-function:step-end}28%{transform:translate(2px,6px);animation-timing-function:step-end}40%{transform:translate(1px,5px);animation-timing-function:step-end}48%{transform:translate(2px,6px);animation-timing-function:step-end}66%{transform:translate(1px,3px);animation-timing-function:step-end}76%{transform:none;animation-timing-function:step-end}}
@media(max-width:560px){.dodo{height:51px}}@media(prefers-reduced-motion:reduce){.dodo,.dodo *{animation:none!important}}</style>`);
