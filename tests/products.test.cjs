const assert = require('node:assert/strict')
const {execFileSync} = require('node:child_process')
const {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} = require('node:fs')
const {tmpdir} = require('node:os')
const {dirname, join} = require('node:path')
const {test} = require('node:test')
const {pathToFileURL} = require('node:url')

const modulePath = join(__dirname, '../.github/publishing/products.cjs')

function fixture(t) {
    const cwd = mkdtempSync(join(tmpdir(), 'products-'))
    const env = {
        PATH: process.env.PATH, HOME: cwd, TMPDIR: tmpdir(),
        GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: '/dev/null', GIT_ALLOW_PROTOCOL: 'file',
        PYTHON: process.env.PYTHON || 'python3', UV_CACHE_DIR: process.env.UV_CACHE_DIR,
        UV_PYTHON: process.env.UV_PYTHON, UV_PYTHON_INSTALL_DIR: process.env.UV_PYTHON_INSTALL_DIR,
        UV_OFFLINE: process.env.UV_OFFLINE,
    }
    const git = (...args) => execFileSync('git', args, {cwd, env, encoding: 'utf8'}).trim()
    git('init', '-q', '-b', 'main')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    function write(path, content) {
        const absolute = join(cwd, path)
        mkdirSync(join(absolute, '..'), {recursive: true})
        writeFileSync(absolute, content)
    }
    function skill(dir, name = dir, description = 'Example') {
        write(`skills/${dir}/SKILL.md`, `---\nname: ${JSON.stringify(name)}\ndescription: ${JSON.stringify(description)}\n---\n`)
    }
    function commit(message) {
        git('add', '.')
        git('commit', '-qm', message)
        return git('rev-parse', 'HEAD')
    }
    t.after(() => rmSync(cwd, {recursive: true}))
    return {cwd, env, git, write, skill, commit}
}

function releaseFixture(t) {
    const fixtureFiles = fixture(t)
    const {cwd, env, git, write} = fixtureFiles
    const root = mkdtempSync(join(tmpdir(), 'release-remote-'))
    t.after(() => rmSync(root, {recursive: true}))
    for (const path of ['release.config.js', '.github/publishing/products.cjs', '.github/publishing/bundle.py',
        '.github/publishing/notes.cjs', '.github/templates/template.hbs', '.github/templates/commit-template.hbs']) {
        write(path, readFileSync(join(__dirname, '..', path)))
    }
    function start(sha) {
        const remote = join(root, 'remote.git')
        git('clone', '--bare', '-q', '.', remote)
        git('remote', 'add', 'origin', pathToFileURL(remote).href)
        git('switch', '-q', '--detach')
        const remoteGit = (...args) => git('--git-dir', remote, ...args)
        const options = {
            cwd,
            env: {...env, GITHUB_ACTIONS: 'true', GITHUB_EVENT_NAME: 'push', GITHUB_REF: 'refs/heads/main',
                GITHUB_SHA: sha, GITHUB_OUTPUT: join(root, 'output')},
        }
        return {remoteGit, options}
    }
    return {...fixtureFiles, start}
}

test('publishes the skill ZIP first, then the tagged library wheel and sdist; outputs only the library', async t => {
    const {cwd, git, write, skill, commit, start, env} = releaseFixture(t)
    write('pyproject.toml', readFileSync(join(__dirname, '../pyproject.toml')))
    write('README.md', '# DDDKit fixture')
    write('CHANGELOG.md', '<!--next-version-placeholder-->\n\n## v0.5.0\n\nPrevious release\n')
    write('src/dddkit/__init__.py', '')
    write('src/dddkit/model.py', 'revision = 1\n')
    skill('b')
    commit('✨ initial history')
    git('tag', 'v0.5.0')
    git('tag', 'skills/b/v2.0.0')
    skill('a')
    write('skills/a/assets/example.txt', 'tagged asset')
    commit('📝 skill docs')
    write('src/dddkit/model.py', 'revision = 2\n')
    const candidate = commit(':bug: library fix\n\nPreserve the previous API')
    const {options, remoteGit} = start(candidate)
    const {run} = require('../release.config.js')
    const github = await import(pathToFileURL(require.resolve('@semantic-release/github')))
    const githubUrl = 'https://github.com/fixture/dddkit.git'
    const published = []
    let rejectLibrary = false
    async function releaseStep(step, config, context) {
        const {gitTag, version} = context.nextRelease ?? {}
        const isLibrary = gitTag?.startsWith('v')
        const latest = String(isLibrary)
        const uploads = []
        class Octokit {
            async request(route, params) {
                switch (route) {
                    case 'GET /repos/{owner}/{repo}':
                        return {data: {permissions: {push: true}, clone_url: githubUrl}}
                    case 'POST /repos/{owner}/{repo}/releases':
                        assert.equal(params.tag_name, gitTag)
                        assert.equal(params.prerelease, false, `${gitTag} must be a stable release`)
                        assert.equal(params.make_latest, latest)
                        assert.equal(params.body, context.nextRelease.notes)
                        assert.equal(params.draft, true)
                        return {data: {upload_url: 'https://example.invalid/upload', id: 1}}
                    case 'PATCH /repos/{owner}/{repo}/releases/{release_id}':
                        assert.equal(params.make_latest, latest)
                        assert.equal(params.draft, false)
                        assert.deepEqual(uploads.sort(), isLibrary
                            ? [`dddkit-${version}-py3-none-any.whl`, `dddkit-${version}.tar.gz`]
                            : [`a-${version}.zip`])
                        if (rejectLibrary) throw new Error('Rejected GitHub release')
                        return {data: {html_url: 'https://example.invalid/release'}}
                    default:
                        assert.equal(route.url, 'https://example.invalid/upload')
                        assert.ok(route.data.length)
                        uploads.push(route.name)
                        return {data: {browser_download_url: 'https://example.invalid/download'}}
                }
            }
        }
        return github[step](config, {...context, env: {...context.env, GITHUB_TOKEN: 'fixture-only'},
            options: {...context.options, repositoryUrl: githubUrl}}, {Octokit})
    }
    options.github = {
        verifyConditions: (config, context) => releaseStep('verifyConditions', config, context),
        success() { assert.fail('GitHub issue/PR success hook should not run') },
        fail() { assert.fail('GitHub failure issue hook should not run') },
        async publish(config, context) {
            const {assets} = config
            const {nextRelease: {gitTag, gitHead, notes}, branch} = context
            const out = dirname(assets[0])
            const names = readdirSync(out).sort()
            assert.equal(remoteGit('rev-parse', `refs/tags/${gitTag}`), gitHead, 'publish runs after the tag push')
            assert.equal(existsSync(options.env.GITHUB_OUTPUT), false, 'no partial outputs during publish')
            assert.equal(remoteGit('rev-parse', 'refs/heads/main'), gitHead)
            if (rejectLibrary) {
                assert.equal(gitTag, 'v0.5.2')
                return releaseStep('publish', config, context)
            }
            if (gitTag === 'v0.5.1') {
                assert.equal(branch.main, true)
                assert.equal(git('rev-parse', `${gitHead}^`), candidate)
                assert.equal(git('diff-tree', '--no-commit-id', '--name-only', '-r', gitHead), 'CHANGELOG.md')
                const changelog = git('show', `${gitHead}:CHANGELOG.md`)
                assert.ok(changelog.startsWith(`<!--next-version-placeholder-->\n\n${notes.trim()}\n\n## v0.5.0`))
                assert.match(changelog, /Previous release/)
                assert.match(git('show', '-s', '--format=%s', gitHead), /^:bookmark: v0\.5\.1 \[skip ci\]$/)
                assert.match(notes, /^## v0\.5\.1 \(\d{4}-\d{2}-\d{2}\)\n\n### 🐛 Bugs\n-  library fix\n\n    Preserve the previous API/)
                assert.doesNotMatch(notes, /skill docs/)
                assert.deepEqual(names, ['dddkit-0.5.1-py3-none-any.whl', 'dddkit-0.5.1.tar.gz'])
                execFileSync(env.PYTHON, ['-I', '-c', `
from pathlib import Path
from tarfile import open as tar_open
from zipfile import ZipFile
import sys
wheel, sdist = map(Path, sys.argv[1:])
with ZipFile(wheel) as archive:
    assert b'Version: 0.5.1\\n' in archive.read('dddkit-0.5.1.dist-info/METADATA')
    assert archive.read('dddkit/model.py') == b'revision = 2\\n'
    assert not any('skills/' in name for name in archive.namelist())
with tar_open(sdist) as archive:
    assert b'Version: 0.5.1\\n' in archive.extractfile('dddkit-0.5.1/PKG-INFO').read()
    assert archive.extractfile('dddkit-0.5.1/src/dddkit/model.py').read() == b'revision = 2\\n'
    assert not any('skills/' in name for name in archive.getnames())
`, ...names.map(name => join(out, name))], {env, cwd})
            } else {
                assert.equal(branch.main, false)
                assert.equal(gitHead, options.env.GITHUB_SHA)
                assert.match(notes, /^### (📝 Documentation\n-  skill docs|🐛 Bugs\n-  skill update)/)
                assert.doesNotMatch(notes, /library fix/)
                assert.deepEqual(names, [`a-${gitTag.split('/v')[1]}.zip`])
                assert.equal(execFileSync(env.PYTHON, ['-I', '-c', `
from zipfile import ZipFile
import sys
with ZipFile(sys.argv[1]) as archive:
    assert sorted(archive.namelist()) == ['a/SKILL.md', 'a/assets/example.txt']
    print(archive.read('a/assets/example.txt').decode(), end='')
`, join(out, names[0])], {cwd, env, encoding: 'utf8'}), published.length ? 'new asset' : 'tagged asset')
            }
            const result = await releaseStep('publish', config, context)
            published.push(gitTag)
            return result
        },
    }
    const library = await run(options)
    assert.deepEqual(published, ['skills/a/v1.0.0', 'v0.5.1'])
    assert.deepEqual(library, {tag: 'v0.5.1', sha: remoteGit('rev-parse', 'refs/tags/v0.5.1')})
    assert.equal(readFileSync(options.env.GITHUB_OUTPUT, 'utf8'), `tag=${library.tag}\nsha=${library.sha}\n`)
    assert.equal(remoteGit('tag', '--list'), 'skills/a/v1.0.0\nskills/b/v2.0.0\nv0.5.0\nv0.5.1')

    write('skills/a/assets/example.txt', 'new asset')
    const skillCandidate = commit('🐛 skill update')
    git('push', '-q', 'origin', 'HEAD:main')
    options.env.GITHUB_SHA = skillCandidate
    options.env.GITHUB_OUTPUT += '-skill'
    assert.equal(await run(options), null)
    assert.equal(existsSync(options.env.GITHUB_OUTPUT), false)
    assert.equal(published.at(-1), 'skills/a/v1.0.1')
    assert.equal(remoteGit('tag', '--list', 'v*'), 'v0.5.0\nv0.5.1')

    rejectLibrary = true
    write('src/dddkit/model.py', 'revision = 3\n')
    options.env.GITHUB_SHA = commit('🐛 another library fix')
    options.env.GITHUB_OUTPUT += '-failed'
    git('push', '-q', 'origin', 'HEAD:main')
    await assert.rejects(run(options), /Rejected GitHub release/)
    assert.equal(existsSync(options.env.GITHUB_OUTPUT), false)
    assert.equal(remoteGit('rev-parse', 'refs/tags/v0.5.2^'), options.env.GITHUB_SHA)
})

test('discover products only in the selected commit', t => {
    const {cwd, write, skill, commit} = fixture(t)
    write('skills/AGENTS.md', 'instructions')
    write('skills/dddkit-reports/summary.md', 'report')
    skill('dddkit')
    const before = commit('✨ first')
    skill('other')
    const after = commit('✨ second')
    skill('untracked')
    assert.ok(existsSync(modulePath), 'product discovery entry point')
    const {discover} = require(modulePath)
    const tags = sha => discover(cwd, sha).map(product => product.prefix)
    assert.deepEqual(tags(before), ['skills/dddkit/v', 'v'])
    assert.deepEqual(tags(after), ['skills/dddkit/v', 'skills/other/v', 'v'])
})

test('reject invalid and colliding manifests before planning', t => {
    const {cwd, skill, commit} = fixture(t)
    const {discover} = require(modulePath)
    for (const [name, description] of [['wrong'], ['Bad'], ['bad--name'], ['x'.repeat(65)], ['ok', ' '], ['ok', 'x'.repeat(1025)]]) {
        skill('ok', name, description)
        assert.throws(() => discover(cwd, commit('bad manifest')), /skills\/ok\/SKILL.md/)
    }
    skill('ok')
    skill('café')
    skill('other', 'cafe\u0301')
    assert.throws(() => discover(cwd, commit('duplicate')), /Duplicate skill name/)
})

test('frontmatter delimiters allow trailing spaces', t => {
    const {cwd, write, commit} = fixture(t)
    write('skills/a/SKILL.md', '---  \r\nname: a\r\ndescription: Example\r\n--- \r\n')
    assert.equal(require(modulePath).discover(cwd, commit('manifest'))[0].name, 'a')
})

test('a parallel branch before the manifest is excluded with and without a skill tag in either merge order', t => {
    const {cwd, git, write, skill, commit} = fixture(t)
    const {histories} = require(modulePath)
    write('README.md', 'base')
    commit('base')
    git('switch', '-qc', 'parallel')
    write('skills/a/example', 'old')
    const old = commit('💥 before skill')
    git('switch', '-q', 'main')
    skill('a')
    const first = commit('✨ skill')
    write('skills/a/assets/current', 'after manifest')
    const update = commit('🐛 asset update')
    git('merge', '--no-ff', '-qm', 'merge', 'parallel')
    const tree = git('rev-parse', 'HEAD^{tree}')
    const heads = [[old, update], [update, old]].map(([left, right]) =>
        git('commit-tree', tree, '-p', left, '-p', right, '-m', 'merge'))
    for (const head of heads) {
        assert.deepEqual(histories(cwd, head)[0].commits.map(c => c.hash), [first, update])
    }
    git('tag', 'skills/a/v1.0.0', first)
    for (const head of heads) {
        const [plan] = histories(cwd, head)
        assert.equal(plan.base, 'skills/a/v1.0.0')
        assert.deepEqual(plan.commits.map(c => c.hash), [update])
    }
})

test('a manifest added by a merge starts history without counting the merge message', t => {
    const {cwd, git, write, skill, commit} = fixture(t)
    write('README.md', 'base')
    commit('base')
    git('switch', '-qc', 'other')
    write('other', 'content')
    commit('other')
    git('switch', '-q', 'main')
    git('merge', '-q', '--no-ff', '--no-commit', 'other')
    skill('a')
    commit('💥 merge')
    write('skills/a/assets/example', 'new')
    const head = commit('🐛 asset')
    assert.deepEqual(require(modulePath).histories(cwd, head)[0].commits.map(c => c.hash), [head])
})

test('a temporary manifest deletion cannot hide intervening asset changes', t => {
    const {cwd, git, write, skill, commit} = fixture(t)
    skill('a')
    commit('✅ add')
    git('rm', '-q', 'skills/a/SKILL.md')
    commit('✅ remove')
    write('skills/a/assets/example', 'changed')
    const change = commit('💥 asset change')
    skill('a')
    const head = commit('✅ restore')
    const {histories, releasePlugin} = require(modulePath)
    const product = histories(cwd, head)[0]
    const plugin = releasePlugin(product)
    assert.equal(plugin.analyzeCommits(), 'major')
    assert.ok(product.commits.some(c => c.hash === change))
    assert.match(plugin.generateNotes(), /### 💥 Breaking changes\n-  asset change/)
})

test('release base does not depend on Git versionsort.suffix', t => {
    const {cwd, git, write, commit} = fixture(t)
    write('src/dddkit/model.py', 'old')
    const head = commit('base')
    git('tag', 'v0.9.0')
    git('tag', 'v0.10.0')
    git('config', 'versionsort.suffix', '10.0')
    assert.equal(require(modulePath).histories(cwd, head)[0].base, 'v0.10.0')
})

test('a different upstream base cannot release from the canonical product history', async t => {
    const {cwd, git, write, commit, start, env} = releaseFixture(t)
    write('src/dddkit/model.py', 'old')
    commit('base')
    git('tag', 'v0.5.0')
    git('tag', 'v0.6.0+repack')
    write('src/dddkit/model.py', 'new')
    const head = commit('🐛 fix')
    assert.equal(require(modulePath).histories(cwd, head, env)[0].base, 'v0.5.0')
    const {options, remoteGit} = start(head)
    const before = remoteGit('for-each-ref', '--format=%(refname) %(objectname)')
    const {run} = require('../release.config.js')
    options.github = {publish() { assert.fail('publish after inconsistent history') }}
    await assert.rejects(run(options), /semantic-release base tag/)
    assert.equal(remoteGit('for-each-ref', '--format=%(refname) %(objectname)'), before)
    assert.equal(existsSync(options.env.GITHUB_OUTPUT), false)
})

test('Hatch development environments do not change the distribution', t => {
    const {cwd, git, write, commit} = fixture(t)
    write('pyproject.toml', '[tool.hatch.envs.test]\ndependencies = ["pytest==8"]')
    commit('base')
    git('tag', 'v1.0.0')
    write('pyproject.toml', '[tool.hatch.envs.test]\ndependencies = ["pytest==9"]')
    commit('✨ dev only')
    write('pyproject.toml', '[tool.hatch.build]\nexclude = ["docs"]')
    const head = commit('🐛 build')
    assert.deepEqual(require(modulePath).histories(cwd, head)[0].commits.map(c => c.hash), [head])
})

test('malformed historical TOML conservatively counts as library changes', t => {
    const {cwd, env, git, write, commit} = fixture(t)
    const project = '[project]\nname = "dddkit"\n'
    write('pyproject.toml', project)
    commit('base')
    git('tag', 'v1.0.0')
    write('pyproject.toml', `${project}version = [\n`)
    const broken = commit('🐛 malformed TOML')
    write('pyproject.toml', `${project}version = {\n`)
    const stillBroken = commit('🐛 still malformed TOML')
    write('pyproject.toml', Buffer.from('[project]\nname = "\xff"\n', 'latin1'))
    const invalidEncoding = commit('🐛 invalid TOML encoding')
    write('pyproject.toml', project)
    const repaired = commit('🐛 restore valid TOML')
    write('pyproject.toml', `# Formatting only\n${project}`)
    const head = commit('💥 formatting only')
    const [library] = require(modulePath).histories(cwd, head, env)
    assert.deepEqual(library.commits.map(c => c.hash), [broken, stillBroken, invalidEncoding, repaired])
})

test('malformed candidate TOML is rejected even when the commit changes library source', t => {
    const {cwd, env, write, commit} = fixture(t)
    write('pyproject.toml', '[project\n')
    write('src/dddkit/model.py', 'revision = 1\n')
    const head = commit('🐛 code and malformed TOML')
    assert.throws(() => require(modulePath).histories(cwd, head, env), /TOMLDecodeError/)
})

test('malformed UTF-8 in candidate TOML is rejected', t => {
    const {cwd, env, write, commit} = fixture(t)
    write('pyproject.toml', Buffer.from('[project]\nname = "\xff"\n', 'latin1'))
    const head = commit('🐛 invalid TOML encoding')
    assert.throws(() => require(modulePath).histories(cwd, head, env), /UnicodeDecodeError/)
})

test('the absence of a Python executable is not treated as malformed TOML', t => {
    const {cwd, env, write, commit} = fixture(t)
    write('pyproject.toml', '[project]\nname = "dddkit"\n')
    const head = commit('🐛 package metadata')
    assert.throws(() => require(modulePath).histories(cwd, head, {...env, PYTHON: join(cwd, 'missing-python')}),
        {code: 'ENOENT'})
})

test('shipped project metadata changes belong only to library release history', t => {
    const {cwd, env, git, write, skill, commit} = fixture(t)
    const {histories, releasePlugin} = require(modulePath)
    let project = '[project]\nname = "dddkit"\nversion = "1.0.0"\n'
    write('pyproject.toml', project)
    skill('a')
    commit('base')
    git('tag', 'v1.0.0')
    git('tag', 'skills/a/v1.0.0')

    const changes = [
        ['package description', 'description = "Library for DDD"\n'],
        ['package URLs', '[project.urls]\nRepository = "https://example.invalid/dddkit"\n'],
        ['console scripts', '[project.scripts]\ndddkit = "dddkit.cli:main"\n'],
        ['GUI scripts', '[project.gui-scripts]\ndddkit-gui = "dddkit.gui:main"\n'],
        ['plugin entry points', '[project.entry-points."dddkit.plugins"]\nplugin = "dddkit.plugin:register"\n'],
    ]
    const shippedCommits = changes.map(([subject, settings]) => {
        project += settings
        write('pyproject.toml', project)
        return commit(`🐛 ${subject}`)
    })
    project = project.replace('name = "dddkit"\nversion = "1.0.0"', 'version = "1.0.0"\nname = "dddkit"')
    write('pyproject.toml', `# Formatting only\n${project}`)
    commit('💥 formatting only')
    write('pyproject.toml', `${project}[dependency-groups]\ndev = ["pytest"]\n[tool.ruff]\nfix = true\n`)
    const head = commit('💥 development tools only')

    const [skillPlan, library] = histories(cwd, head, env)
    assert.deepEqual(skillPlan.commits, [])
    assert.deepEqual(library.commits.map(c => c.hash), shippedCommits)
    const plugin = releasePlugin(library)
    assert.equal(plugin.analyzeCommits(), 'patch')
    const notes = plugin.generateNotes()
    for (const [subject] of changes) assert.ok(notes.includes(`-  ${subject}\n`))
    assert.doesNotMatch(notes, /formatting only|development tools only/)
})

test('a root LICENSE-only change belongs to library notes and version analysis, not skill releases', t => {
    const {cwd, env, git, write, skill, commit} = fixture(t)
    const {histories, releasePlugin} = require(modulePath)
    skill('a')
    write('LICENSE', 'original notice')
    commit('base')
    git('tag', 'v1.0.0')
    git('tag', 'skills/a/v1.0.0')

    write('LICENSE', 'updated notice')
    const noticeChange = commit('🐛 Update the shipped license notice')
    write('docs/LICENSE', 'documentation-only notice')
    const head = commit('💥 Unshipped license')

    const [skillPlan, library] = histories(cwd, head, env)
    assert.deepEqual(skillPlan.commits, [])
    assert.equal(releasePlugin(skillPlan).analyzeCommits(), null)
    assert.deepEqual(library.commits.map(c => c.hash), [noticeChange])
    const plugin = releasePlugin(library)
    assert.equal(plugin.analyzeCommits(), 'patch')
    assert.match(plugin.generateNotes(), /Update the shipped license notice/)
})

function gitCalls(trace, command) {
    return readFileSync(trace, 'utf8').trim().split('\n').map(line => JSON.parse(line))
        .filter(e => e.event === 'start' && e.argv[1] === command)
}

test('overlapping product histories read each commit diff once', t => {
    const {cwd, env, skill, commit} = fixture(t)
    skill('a')
    skill('b')
    const head = commit('✨ both')
    const trace = join(cwd, 'trace')
    const plans = require(modulePath).histories(cwd, head, {...env, GIT_TRACE2_EVENT: trace})
    assert.deepEqual(plans.map(p => p.commits.length), [1, 1, 0])
    assert.equal(gitCalls(trace, 'diff-tree').length, 1)
})

test('candidate ZIP accepts a skill without package metadata and rejects developer files', t => {
    const {cwd, env, skill, write, commit} = fixture(t)
    skill('a')
    const check = sha => execFileSync(process.execPath, [join(__dirname, '../.github/publishing/check-bundles.cjs')], {
        cwd, env: {...env, NODE_PATH: process.env.NODE_PATH, GITHUB_SHA: sha}, stdio: 'pipe',
    })
    const head = commit('✨ example')
    check(head)
    write('skills/a/AGENTS.md', 'not for distribution')
    assert.throws(() => check(head), /clean checkout/)
    const invalid = commit('invalid bundle')
    assert.throws(() => check(head), /clean checkout/)
    assert.throws(() => check(invalid), /Invalid path or mode: AGENTS\.md/)
})

test('candidate ZIP requires both distributed notices to match the committed root LICENSE', t => {
    const {cwd, env, skill, write, commit} = fixture(t)
    const notice = readFileSync(join(__dirname, '../LICENSE'))
    const check = sha => execFileSync(process.execPath, [join(__dirname, '../.github/publishing/check-bundles.cjs')], {
        cwd, env: {...env, NODE_PATH: process.env.NODE_PATH, GITHUB_SHA: sha}, stdio: 'pipe',
    })
    skill('dddkit')
    skill('domain-discovery')
    write('LICENSE', notice)
    assert.throws(() => check(commit('missing notices')), /dddkit\/LICENSE\.md must match the root LICENSE/)

    write('skills/dddkit/LICENSE.md', `# ${notice}`)
    write('skills/domain-discovery/LICENSE.md', 'MIT\n')
    assert.throws(() => check(commit('stale notice')), /domain-discovery\/LICENSE\.md must match the root LICENSE/)

    write('skills/domain-discovery/LICENSE.md', `# ${notice}`)
    const candidate = commit('matching notices')
    write('LICENSE', 'changed outside the candidate commit')
    check(candidate)
})

test('skill versions belong to tags, not manifest metadata', t => {
    const {cwd, write, commit} = fixture(t)
    write('skills/a/SKILL.md', '---\nname: a\ndescription: Example\nmetadata:\n  version: "1.0.0"\n---\n')
    assert.throws(() => require(modulePath).discover(cwd, commit('versioned skill')), /metadata\.version/)
})

test('one product history for notes and version analysis', t => {
    const {cwd, git, write, skill, commit} = fixture(t)
    const {histories} = require(modulePath)
    assert.equal(typeof histories, 'function')
    write('skills/a/old', 'before manifest')
    write('src/dddkit/model.py', 'old')
    write('pyproject.toml', '[project]\ndependencies = ["x"]\n')
    commit('✨ library')
    git('tag', 'v0.9.0')
    skill('a')
    skill('b')
    const first = commit('✨ both')
    git('tag', 'skills/b/v1.0.0')
    git('tag', 'v0.10.0')
    git('switch', '-qc', 'feature')
    write('skills/a/assets/test.py', 'test')
    const feature = commit('✅ test')
    git('switch', '-q', 'main')
    write('skills/a/AGENTS.md', 'local')
    write('skills/a/CHANGELOG.md', 'generated')
    write('CHANGELOG.md', 'journal')
    write('tests/test.py', 'root')
    write('src/dddkit/AGENTS.md', 'local')
    write('pyproject.toml', '[project]\ndependencies = ["x"]\n[tool.ruff]\nfix = true\n')
    commit('✨ ignored')
    git('merge', '--no-ff', '-qm', '💥 merge', 'feature')
    git('mv', 'skills/a/old', 'skills/b/new')
    const move = commit('🐛 move')
    git('rm', '-q', 'skills/b/new')
    write('src/dddkit/model.py', 'new')
    const mixed = commit(':bookmark: not generated')
    git('switch', '-qc', 'squashed')
    write('skills/b/doc.md', 'doc')
    commit('💥 discarded')
    git('tag', 'skills/b/v9.0.0')
    git('switch', '-q', 'main')
    git('merge', '-q', '--squash', 'squashed')
    const squash = commit('📝 squash')
    write('pyproject.toml', '[project]\ndependencies = ["y"]\n')
    const head = commit('🐛 runtime')
    const plans = histories(cwd, head)
    assert.deepEqual(plans.map(p => p.base), [null, 'skills/b/v1.0.0', 'v0.10.0'])
    assert.deepEqual(plans.map(p => p.commits.map(c => c.hash)), [[first, feature, move], [move, mixed, squash], [mixed, head]])
    const {releasePlugin} = require(modulePath)
    for (const [index, expected] of ['minor', 'patch', 'patch'].entries()) {
        const plugin = releasePlugin(plans[index])
        assert.equal(plugin.analyzeCommits(), expected)
        const notes = plugin.generateNotes()
        for (const commit of plans.flatMap(p => p.commits)) {
            const visible = !commit.subject.startsWith(':bookmark:') && plans[index].commits.some(c => c.hash === commit.hash)
            assert.equal(notes.includes(`-  ${commit.subject.slice(commit.subject.indexOf(' ') + 1)}\n`), visible)
        }
        assert.doesNotMatch(notes, /ignored|discarded|merge|before manifest/)
    }
    git('tag', 'v0.11.0', feature)
    git('tag', 'v0.12.0', `${feature}^`)
    assert.throws(() => histories(cwd, head), /Incompatible histories/)
})
