const assert = require('node:assert/strict')
const {test} = require('node:test')
const {releasePlugin} = require('../.github/publishing/products.cjs')

function analyze(name, markers, logger = console) {
    const commits = markers.map(marker => ({hash: 'abc1234', subject: `${marker} change`}))
    return releasePlugin({name, commits}).analyzeCommits({}, {logger})
}

for (const [symbol, code, library, skill] of [
    ['💥', ':boom:', 'major', 'major'],
    ['✨', ':sparkles:', 'minor', 'minor'],
    ['🐛', ':bug:', 'patch', 'patch'],
    ['♻️', ':recycle:', 'patch', 'patch'],
    ['📝', ':memo:', null, 'patch'],
    ['✅', ':white_check_mark:', null, null],
    ['🔧', ':wrench:', null, null],
    ['⬆️', ':arrow_up:', null, null],
]) {
    test(`${symbol} and ${code} have the same product-specific effect`, () => {
        for (const marker of [symbol, code]) {
            assert.equal(analyze(null, [marker]), library)
            assert.equal(analyze('dddkit', [marker]), skill)
        }
    })
}

test('strongest change wins regardless of order; unknown markers are reported', () => {
    for (const name of [null, 'dddkit']) {
        assert.equal(analyze(name, ['🐛', ':boom:', '✨']), 'major')
        assert.equal(analyze(name, ['✨', '♻️']), 'minor')
        const messages = []
        assert.equal(analyze(name, [':unknown:'], {log: (...args) => messages.push(args)}), null)
        assert.ok(messages.flat().includes(':unknown:'))
    }
})

test('only the leading emoji is removed, even without a space after it', () => {
    const commits = [{subject: '🐛Fix input'}, {subject: '🧑‍💻Local tooling'}, {subject: 'Not a marker 🐛'}]
    const notes = releasePlugin({name: 'dddkit', commits}).generateNotes()
    assert.equal(notes.trim(), '### 🐛 Bugs\n- Fix input')
})

test('library and skill notes share ordered Gitmoji sections, not the library heading', t => {
    t.mock.timers.enable({apis: ['Date'], now: Date.parse('2026-04-13T23:59:00Z')})
    const commits = [
        {subject: '🐛 earlier', timestamp: 1},
        {subject: ':arrow_up: upgrade', body: 'hidden dependency details'},
        {subject: '✅ tests'}, {subject: '👔 policy'}, {subject: ':memo: guide'},
        {subject: ':bug: later', timestamp: 2, body: 'Fixes #17\nSee org/repo#42'},
        {subject: '♻️ refactor'}, {subject: ':sparkles: feature'}, {subject: '💥 breaking'},
        {subject: ':bookmark: hidden tag'}, {subject: '🔀 hidden merge'},
    ].map((commit, i) => ({...commit, hash: String(i).padStart(40, '0')}))
    const render = name => releasePlugin({name, commits}).generateNotes({}, {
        nextRelease: {version: '1.2.3', gitTag: 'v1.2.3'}, env: {GITHUB_REPOSITORY: 'owner/project'},
    })
    const sections = render('dddkit')
    assert.equal(render(null), `## v1.2.3 (2026-04-13)\n\n${sections}`)
    assert.deepEqual(sections.match(/^### .+$/gm), [
        '### 💥 Breaking changes', '### ✨ New', '### ♻ Changes', '### 🐛 Bugs',
        '### ⬆ Dependencies', '### 📝 Documentation', '### 👔 Business logic', '### 🌱 Other',
    ])
    assert.match(sections, /### 🐛 Bugs\n-  later .*\n\n    Fixes #17\n    See org\/repo#42[\s\S]*-  earlier/)
    assert.ok(sections.includes('[`#17`](https://github.com/owner/project/issues/17)'))
    assert.ok(sections.includes('[`org/repo#42`](https://github.com/org/repo/issues/42)'))
    assert.doesNotMatch(sections, /hidden|^## /m)
})
