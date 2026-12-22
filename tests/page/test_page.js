// Offline test of index.html: jsdom for the page, Python DuckDB for the SQL (DuckDB-WASM needs a real browser).
//   cd tests/page && npm install jsdom@24 && node test_page.js ../..
// Checks that every control and view does what it says, and that the page shows the same numbers as the Python scripts.
const fs = require('fs'), path = require('path'), {spawn} = require('child_process'), readline = require('readline');
const {JSDOM} = require('jsdom');
const ROOT = path.resolve(process.argv[2] || path.join(__dirname, '..', '..'));
const py = spawn('python3', ['-I', path.join(__dirname, 'bridge.py')]);
const pending = new Map(); let nid = 0;
readline.createInterface({input: py.stdout}).on('line', l => { const m = JSON.parse(l); const p = pending.get(m.id); pending.delete(m.id); m.err ? p.rej(new Error(m.err)) : p.res(m.ok); });
const call = msg => new Promise((res, rej) => { const id = ++nid; pending.set(id, {res, rej}); py.stdin.write(JSON.stringify({...msg, id}) + '\n'); });
const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8').replace('<script type="module">', '<script>');
const errors = [];
const dom = new JSDOM(html, {runScripts: 'dangerously', url: 'http://localhost/agent-pricing-lab/', pretendToBeVisual: true,
  beforeParse(w) {
    w.__APL_TEST_DB__ = {version: 'v1.1 (python bridge)', init: async () => {}, register: (name, text) => call({op: 'register', name, text}),
      query: sql => call({op: 'query', sql})};
    w.fetch = async f => {
      const p = path.join(ROOT, String(f).replace(/^https?:\/\/[^/]+\/agent-pricing-lab\//, ''));
      if (!fs.existsSync(p)) return {ok: false, text: async () => ''};
      return {ok: true, text: async () => fs.readFileSync(p, 'utf8')};
    };
    w.console.error = (...a) => errors.push(a.map(String).join(' '));
  }});
const w = dom.window, $ = s => w.document.querySelector(s), $$ = s => [...w.document.querySelectorAll(s)];
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(f, ms = 120000) { const t = Date.now(); while (!f()) { if (Date.now() - t > ms) throw new Error('timeout'); await sleep(50); } }
let ok = 0, bad = 0;
const check = (name, cond, detail = '') => { cond ? ok++ : bad++; console.log(`${cond ? 'pass' : 'FAIL'}  ${name}${detail ? '  (' + detail + ')' : ''}`); };
async function settle() { const n = w.__APL_DONE__ || 0; await until(() => (w.__APL_DONE__ || 0) > n); await sleep(30); }
const pick = async (id, v) => { const s = $('#' + id); s.value = v; s.dispatchEvent(new w.Event('change')); await settle(); };
const slide = async (id, v) => { const s = $('#' + id); s.value = String(v); s.dispatchEvent(new w.Event('input')); await settle(); };
const scoreRow = id => $$('#scoreTable tr').find(r => r.cells[0].textContent.startsWith(id));
const growthSolution = () => $$('#marginTable tr').find(r => r.cells[0].textContent === 'Growth').cells[3].textContent;

(async () => {
  try {
    await until(() => w.__APL_READY__ || $('#answer .err'));
    check('page loads with no error', !$('#answer .err') && !errors.length, errors.join(' | ') || $('#answer').textContent);
    check('opens on v2, volume set', /Agent v2, 1,200-email volume set/.test($('#answerSub').textContent), $('#answerSub').textContent);
    check('badge counts both samples', /1,277<\/b> sample emails/.test($('#badge').innerHTML), $('#badge').textContent);
    check('scorecard has 9 metrics', $$('#scoreTable tr').length === 10, String($$('#scoreTable tr').length));
    check('decision: v1 iterate on G1 and G2, v2 ship', /v1 iterate missed G1, G2; v2 ship every target met/.test($('#decisionLine').textContent), $('#decisionLine').textContent);
    check('M1 shows v1 7.53 and v2 7.64 minutes', /7\.53 min/.test(scoreRow('M1').cells[3].textContent) && /7\.64 min/.test(scoreRow('M1').cells[4].textContent), scoreRow('M1').textContent);
    check('G1 shows the counts behind the bound', /12 wrong of 1019 entered/.test(scoreRow('G1').textContent) && /0 wrong of 990/.test(scoreRow('G1').textContent));
    check('G2 missed in v1, met in v2', /missed/.test(scoreRow('G2').cells[3].textContent) && /met/.test(scoreRow('G2').cells[4].textContent), scoreRow('G2').textContent);
    check('G1 by hand is not measured', /not measured/.test(scoreRow('G1').cells[1].textContent));
    check('v2 Growth Solution margin 71%', /^71%/.test(growthSolution()), growthSolution());

    await pick('agent_version', 'v1');
    check('v1: Growth Solution margin falls to 42%', /^42%/.test(growthSolution()), growthSolution());
    check('v1: credits show in the chosen cost bar', /\$0\.21/.test($('#bars .bar.on').textContent), $('#bars .bar.on').textContent);
    await pick('model_tier', 'small');
    check('v1 small model: stop', /v1 stop/.test($('#decisionLine').textContent), $('#decisionLine').textContent);
    await pick('agent_version', 'v2');
    check('v2 small model: iterate on D2', /v2 iterate missed D2/.test($('#decisionLine').textContent), $('#decisionLine').textContent);
    await pick('model_tier', 'mid');
    await pick('sample', 'golden');
    check('golden set: too few orders for G1', /too few orders/.test($('#decisionLine').textContent) && /iterate missed G1/.test($('#decisionLine').textContent), $('#decisionLine').textContent);
    await pick('sample', 'volume');

    $('[data-show="changed"]').click(); await settle();
    const changed = $$('#runsTable [data-email]');
    check('29 emails change between v1 and v2 (12 held, 17 false holds)', changed.length === 29, String(changed.length));
    changed[0].click(); await sleep(400);
    check('email view shows what v1 and v2 did', /v1: .*· v2: /.test($('#emailView').textContent), $('#emailView').textContent.slice(0, 200));
    $('[data-show="all"]').click(); await settle();
    check('all runs listed for the volume set', $$('#runsTable [data-email]').length === 1200, String($$('#runsTable [data-email]').length));

    await slide('error_credit', 50);
    check('credit slider reruns the SQL', /\$50/.test($('#o_error_credit').textContent));
    $('#reset').click(); await settle();
    check('reset goes back to defaults', $('#agent_version').value === 'v2' && $('#sample').value === 'volume' && /^71%/.test(growthSolution()));

    $('#memoBox').open = true; $('#memoBox').dispatchEvent(new w.Event('toggle')); await sleep(800);
    check('one-pager built', /Margin case: Order Desk Agent/.test($('#memo').textContent) && /minutes saved per order email/.test($('#memo').textContent), $('#memo').textContent.slice(0, 120));

    $('#runEvals').click(); await settle();
    const rows = $$('#evalTable tr').slice(1);
    const fails = rows.filter(r => r.cells[5].textContent === 'Fail').map(r => r.cells[0].textContent);
    const gateNo = rows.filter(r => r.cells[0].textContent === 'A6' && /Does not ship/.test(r.cells[5].textContent)).map(r => r.cells[2].textContent);
    check('every eval passes in the page', rows.length >= 30 && !fails.length, `${rows.length} rows, failed: ${fails.join(',')}`);
    check('release gate: only v1 small and v1 mid fail', gateNo.length === 4 && gateNo.every(s => /^v1 \/ (small|mid)/.test(s)), gateNo.join(' | '));
    check('settings restored after the what-ifs', /^71%/.test(growthSolution()) && $('#model_tier').value === 'mid');
    check('query log shown', Number($('#qcount').textContent) > 10);
    check('no console errors', !errors.length, errors.join(' | '));
  } catch (e) { bad++; console.log('FAIL  harness: ' + e.message + ' | ' + errors.join(' | ')); }
  console.log(`\n${ok} of ${ok + bad} page checks pass`);
  py.kill(); process.exit(bad ? 1 : 0);
})();
