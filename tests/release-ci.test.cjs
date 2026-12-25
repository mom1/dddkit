const {test} = require('node:test')
const assert = require('node:assert/strict')
const {mkdtempSync, readFileSync, readdirSync, rmSync} = require('node:fs')
const {tmpdir} = require('node:os')
const {join} = require('node:path')
const {spawnSync} = require('node:child_process')
const {parse} = require('yaml')

const workflow = file => parse(readFileSync(join(__dirname, '../.github/workflows', file), 'utf8'))
const release = workflow('release.yml')
const ci = workflow('ci.yml')
const check = release.jobs['check-pypi']
const publish = release.jobs['publish-pypi']

function bash(script, env = {}, cwd) {
    const result = spawnSync('bash', ['-c', script], {env: {PATH: process.env.PATH, ...env}, cwd, encoding: 'utf8'})
    if (result.error) throw result.error
    return result
}

test('GitHub release, package download and PyPI publication have separate privileges', () => {
    assert.deepEqual(release.permissions, {contents: 'read'})
    const jobs = release.jobs
    const writeJobs = Object.entries(jobs).filter(([, job]) => Object.values(job.permissions ?? {}).includes('write'))
    assert.deepEqual(writeJobs.map(([name, job]) => [name, job.permissions]), [
        ['release', {contents: 'write'}],
        ['publish-pypi', {'id-token': 'write'}],
    ])
    assert.deepEqual(check.permissions, {contents: 'read', attestations: 'read'})
    assert.equal(publish.needs, 'check-pypi')
    assert.equal(publish.environment, 'pypi')
    assert.equal(publish.steps.some(step => step.uses?.startsWith('actions/checkout@')), false)
    assert.deepEqual(check.outputs, {artifact: '${{ steps.bundle.outputs.artifact-id }}'})
    const upload = check.steps.find(step => step.id === 'bundle')
    const verify = check.steps.find(step => step.id === 'distributions')
    assert.ok(check.steps.indexOf(verify) < check.steps.indexOf(upload))
    assert.equal(verify['continue-on-error'], undefined)
    assert.equal(upload.if, undefined)
    assert.match(upload.uses, /^actions\/upload-artifact@/)
    assert.equal(upload.with['if-no-files-found'], 'error')
    const download = publish.steps.find(step => step.uses?.startsWith('actions/download-artifact@'))
    assert.equal(download.with['artifact-ids'], '${{ needs.check-pypi.outputs.artifact }}')
    assert.equal(download.with['digest-mismatch'], 'error')
    assert.match(publish.steps.at(-1).run, /uv publish --trusted-publishing always --check-url https:\/\/pypi\.org\/simple\/ dist\/\*/)
    for (const job of Object.values(jobs)) {
        for (const step of job.steps ?? []) {
            if (step.uses) assert.match(step.uses, /@[a-f0-9]{40}$/)
        }
    }
})

test('only main pushes release after CI and bundle checks; dispatch retries PyPI only', () => {
    const jobs = release.jobs
    assert.deepEqual(release.on.push.branches, ['main'])
    assert.deepEqual(Object.keys(release.on.workflow_dispatch.inputs), ['tag'])
    assert.equal(release.on.workflow_dispatch.inputs.tag.required, true)
    assert.deepEqual(ci.on.workflow_call, null)
    assert.equal(jobs.ci.uses, './.github/workflows/ci.yml')
    assert.equal(jobs.release.needs, 'ci')
    for (const job of [jobs.ci, jobs.release]) {
        assert.equal(job.if, "github.event_name == 'push' && github.ref == 'refs/heads/main'")
    }
    assert.match(check.if, /github\.ref == 'refs\/heads\/main'/)
    assert.match(check.if, /github\.event_name == 'workflow_dispatch' && needs\.release\.result == 'skipped'/)
    assert.match(check.if, /needs\.release\.result == 'success' && needs\.release\.outputs\.tag != '' && needs\.release\.outputs\.sha != ''/)
    assert.match(publish.if, /needs\.check-pypi\.result == 'success' && needs\.check-pypi\.outputs\.artifact != ''/)
    assert.deepEqual(release.concurrency, {group: 'dddkit-release', 'cancel-in-progress': false, queue: 'max'})
    assert.deepEqual(ci.jobs.test.strategy.matrix['python-version'], ['3.10', '3.11', '3.12', '3.13', '3.14'])
    assert.equal(ci.jobs.test.steps[0].with.ref, '${{ github.sha }}')
    assert.equal(jobs.release.steps[0].with.ref, '${{ github.sha }}')
    const checkout = check.steps[0]
    assert.equal(checkout.with.ref, 'refs/heads/main')
    assert.equal(checkout.with['fetch-depth'], 0)
    assert.equal(checkout.with['persist-credentials'], false)
    assert.deepEqual(jobs.release.outputs, {tag: '${{ steps.publish.outputs.tag }}', sha: '${{ steps.publish.outputs.sha }}'})
    const releaseStep = jobs.release.steps.find(step => step.id === 'publish')
    assert.deepEqual(releaseStep.env, {GITHUB_TOKEN: '${{ github.token }}'})
    assert.equal(releaseStep.run, 'node release.config.js')
    const distributionStep = check.steps.find(step => step.id === 'distributions')
    assert.equal(distributionStep.env.LIBRARY_TAG, '${{ inputs.tag || needs.release.outputs.tag }}')
    assert.equal(distributionStep.env.LIBRARY_SHA, '${{ needs.release.outputs.sha }}')
})

test('pull requests and release candidates run the same read-only preflight', () => {
    assert.ok(ci.on.pull_request.branches.includes('main'))
    assert.deepEqual(ci.permissions, {contents: 'read'})
    const job = ci.jobs.preflight
    assert.equal(job.if, undefined)
    assert.equal(job.permissions, undefined)
    assert.equal(job.steps[0].with.ref, '${{ github.sha }}')
    assert.equal(job.steps[0].with['persist-credentials'], false)
})

test('release checks and publication use the same pinned Node tooling', () => {
    const packages = [
        'semantic-release@26.0.2', 'yaml@2.9.1', 'semver@7.8.6',
        'handlebars@4.7.10', 'node-emoji@2.2.0',
        '@semantic-release/git@12.0.0', '@semantic-release/changelog@8.0.0',
        '@semantic-release/github@13.0.0',
    ]
    for (const {steps} of [ci.jobs.preflight, release.jobs.release]) {
        const node = steps.find(step => step.uses?.startsWith('actions/setup-node@'))
        assert.equal(node.with['node-version'], '26.13.1')
        const install = steps.find(step => step.run?.includes('npm install')).run
        assert.match(install, /npm install --prefix "\$RUNNER_TEMP\/release-tools" --ignore-scripts/)
        assert.deepEqual(install.match(/[@\w/-]+@\d+\.\d+\.\d+/g), packages)
        assert.match(install, /NODE_PATH=\W?\$RUNNER_TEMP\/release-tools\/node_modules/)
    }
})

for (const stage of ['ruff check', 'ruff format', 'basedpyright', 'pytest -W', 'pytest tests --cov', 'build']) {
    test(`failure of ${stage} stops the check script`, () => {
        const script = ci.jobs.test.steps.find(step => step.id === 'checks')?.run
        assert.ok(script)
        const result = bash(`uv() { case "$*" in *"$STAGE"*) return 37;; esac; }\n${script}\nexit 0`, {STAGE: stage})
        assert.equal(result.status, 37, result.stderr)
    })
}

for (const [command, stage] of [
    ['node', '--test --test-isolation=none'],
    ['uvx', 'agentskills validate'],
    ['node', '.github/publishing/check-bundles.cjs'],
]) {
    test(`failure of ${stage} stops release checks`, () => {
        const script = ci.jobs.preflight.steps.at(-1).run
        const result = bash(`
            check() { if [[ $1 == "$COMMAND" && $* == *"$STAGE"* ]]; then return 42; fi; }
            npm() { :; }
            node() { check node "$@"; }
            uvx() { check uvx "$@"; }
            ${script}
            exit 0`, {COMMAND: command, STAGE: stage, RUNNER_TEMP: tmpdir()}, join(__dirname, '..'))
        assert.equal(result.status, 42, result.stderr)
    })
}

const sha = 'a'.repeat(40)
const filenames = ['dddkit-1.2.3-py3-none-any.whl', 'dddkit-1.2.3.tar.gz']
const stubGitAndGh = String.raw`
    git() {
        printf 'git %s\n' "$1" >&2
        case "$*" in
            'rev-parse --verify refs/tags/v1.2.3^{commit}') printf '%s\n' "$TAG_SHA" ;;
            "merge-base --is-ancestor $TAG_SHA HEAD") [[ $ON_MAIN == yes ]] ;;
            *) return 90 ;;
        esac
    }
    gh() {
        case "$*" in
            'release view v1.2.3 --repo fixture/dddkit --json tagName,isDraft,isPrerelease,publishedAt')
                printf '%s\n' "$RELEASE" ;;
            'release verify v1.2.3 --repo fixture/dddkit')
                printf 'verify release\n'
                [[ $REJECT != release ]] ;;
            "release verify-asset v1.2.3 $RUNNER_TEMP/pypi-dist/"*" --repo fixture/dddkit")
                [[ -s "$4" ]] || return 92
                name=$(basename "$4")
                printf 'verify %s\n' "$name"
                [[ $REJECT != "$name" ]] ;;
            "release download v1.2.3 --repo fixture/dddkit --dir $RUNNER_TEMP/pypi-dist --pattern dddkit-1.2.3-py3-none-any.whl --pattern dddkit-1.2.3.tar.gz")
                printf 'download\n'
                for name in $ASSET_NAMES; do printf 'fixture' > "$RUNNER_TEMP/pypi-dist/$name"; done ;;
            *) return 91 ;;
        esac
    }
`

for (const [scenario, overrides, metadata, assets, expectDownload, expectSuccess] of [
    ['new library release', {}, {}, filenames, true, true],
    ['manual retry of a released library', {GITHUB_EVENT_NAME: 'workflow_dispatch', LIBRARY_SHA: ''}, {}, filenames, true, true],
    ['missing release attestation', {REJECT: 'release'}, {}, filenames, false, false],
    ['unverified wheel', {REJECT: filenames[0]}, {}, filenames, true, false],
    ['unverified sdist', {REJECT: filenames[1]}, {}, filenames, true, false],
    ['retry without attestation', {GITHUB_EVENT_NAME: 'workflow_dispatch', LIBRARY_SHA: '', REJECT: 'release'}, {}, filenames, false, false],
    ['retry with a replaced wheel', {GITHUB_EVENT_NAME: 'workflow_dispatch', LIBRARY_SHA: '', REJECT: filenames[0]}, {}, filenames, true, false],
    ['manual retry of a skill', {GITHUB_EVENT_NAME: 'workflow_dispatch', LIBRARY_TAG: 'skills/dddkit/v1.2.3'}, {}, filenames, false, false],
    ['manual retry of a noncanonical tag', {GITHUB_EVENT_NAME: 'workflow_dispatch', LIBRARY_TAG: 'v01.2.3'}, {}, filenames, false, false],
    ['tag at a different release SHA', {LIBRARY_SHA: 'b'.repeat(40)}, {}, filenames, false, false],
    ['tag outside main', {ON_MAIN: 'no'}, {}, filenames, false, false],
    ['draft GitHub release', {}, {isDraft: true}, filenames, false, false],
    ['prerelease on GitHub', {}, {isPrerelease: true}, filenames, false, false],
    ['unpublished GitHub release', {}, {publishedAt: null}, filenames, false, false],
    ['mismatched GitHub release tag', {}, {tagName: 'v1.2.4'}, filenames, false, false],
    ['missing sdist', {}, {}, filenames.slice(0, 1), true, false],
    ['wrong wheel version', {}, {}, ['dddkit-1.2.4-py3-none-any.whl', filenames[1]], true, false],
    ['extra asset', {}, {}, [...filenames, 'dddkit-skill.zip'], true, false],
]) {
    test(`PyPI asset download: ${scenario}`, t => {
        const script = check.steps.find(step => step.id === 'distributions')?.run
        assert.ok(script)
        const dir = mkdtempSync(join(tmpdir(), 'dddkit-release-ci-'))
        t.after(() => rmSync(dir, {recursive: true, force: true}))
        const result = bash(`${stubGitAndGh}\n${script}`, {
            GITHUB_EVENT_NAME: 'push', GITHUB_REPOSITORY: 'fixture/dddkit', LIBRARY_TAG: 'v1.2.3',
            LIBRARY_SHA: sha, TAG_SHA: sha, ON_MAIN: 'yes', RUNNER_TEMP: dir,
            RELEASE: JSON.stringify({tagName: 'v1.2.3', isDraft: false, isPrerelease: false,
                publishedAt: '2026-01-01T00:00:00Z', ...metadata}),
            ASSET_NAMES: assets.join(' '), REJECT: '', ...overrides,
        }, dir)
        if (overrides.LIBRARY_TAG) assert.doesNotMatch(result.stderr, /git rev-parse\n/)
        assert.equal(result.stdout.includes('download\n'), expectDownload, result.stderr)
        assert.equal(result.status === 0, expectSuccess, result.stderr)
        if (overrides.REJECT) assert.ok(result.stdout.includes(`verify ${overrides.REJECT}\n`), result.stderr)
        if (expectSuccess) {
            assert.deepEqual(result.stdout.trim().split('\n'), ['verify release', 'download', ...filenames.map(name => `verify ${name}`)])
            assert.deepEqual(readdirSync(join(dir, 'pypi-dist')).sort(), filenames)
        }
    })
}
