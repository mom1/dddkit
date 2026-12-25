const {execFileSync} = require('node:child_process')
const {compare} = require('semver')
const {parse} = require('yaml')
const {releaseNotes} = require('./notes.cjs')

function gitIn(cwd, env = process.env, encoding = 'utf8') {
    return (...args) => execFileSync('git', args, {cwd, env, encoding, maxBuffer: 32 * 1024 * 1024})
}

function manifest(readGit, entry) {
    const [mode, type, hash] = entry.header.split(' ')
    if (type !== 'blob' || !['100644', '100755'].includes(mode)) {
        throw new Error(`${entry.path}: expected a regular file`)
    }
    const lines = readGit('cat-file', 'blob', hash).split(/\r?\n/)
    const end = lines.findIndex((line, i) => i > 0 && line.trimEnd() === '---')
    if (lines[0].trimEnd() !== '---' || end < 1) throw new Error(`${entry.path}: missing YAML front matter`)
    try {
        return parse(lines.slice(1, end).join('\n'))
    } catch (error) {
        throw new Error(`${entry.path}: ${error.message}`, {cause: error})
    }
}

function validSkillName(name) {
    if (typeof name !== 'string') return false
    return [name, name.normalize('NFKC')].every(value => value === value.toLowerCase() &&
        [...value].length <= 64 && /^[\p{L}\p{N}]+(?:-[\p{L}\p{N}]+)*$/u.test(value))
}

function discover(cwd, sha, env = process.env) {
    const readGit = gitIn(cwd, env)
    const skills = []
    const names = new Set()
    const tree = readGit('ls-tree', '-rz', sha, '--', 'skills/')
    for (const record of tree.split('\0')) {
        const tab = record.indexOf('\t')
        const path = record.slice(tab + 1)
        const match = /^skills\/([^/]+)\/SKILL\.md$/.exec(path)
        if (!match) continue
        const fields = manifest(readGit, {path, header: record.slice(0, tab)})
        const name = fields?.name
        if (typeof name !== 'string') throw new Error(`${path}: name must be a string`)
        const key = name.normalize('NFC').toLowerCase()
        if (names.has(key)) throw new Error(`${path}: Duplicate skill name: ${name}`)
        names.add(key)
        if (name !== match[1] || !validSkillName(name)) {
            throw new Error(`${path}: invalid skill name or directory name mismatch`)
        }
        const description = fields.description
        if (typeof description !== 'string' || !description.trim() || [...description].length > 1024) {
            throw new Error(`${path}: invalid description`)
        }
        if (fields.metadata != null && Object.hasOwn(fields.metadata, 'version')) {
            throw new Error(`${path}: the Git tag defines the skill version, not metadata.version`)
        }
        skills.push({name, prefix: `skills/${name}/v`, root: `skills/${name}/`})
    }
    return [...skills, {name: null, prefix: 'v', root: 'src/dddkit/'}]
}

const stableVersion = /^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}$/

function validReleaseTag(name, version, tag) {
    return typeof version === 'string' && stableVersion.test(version) &&
        tag === `${name === null ? '' : `skills/${name}/`}v${version}`
}

function releaseBase(readGit, tags, prefix) {
    const stable = tags.filter(tag => tag.startsWith(prefix) && stableVersion.test(tag.slice(prefix.length)))
    stable.sort((a, b) => compare(a.slice(prefix.length), b.slice(prefix.length)))
    for (let i = 1; i < stable.length; i++) {
        const previous = `refs/tags/${stable[i - 1]}`
        const current = `refs/tags/${stable[i]}`
        if (readGit('rev-list', '--count', `${current}..${previous}`).trim() !== '0') {
            throw new Error(`Incompatible histories: ${previous} and ${current}`)
        }
    }
    return stable.at(-1) ?? null
}

const invalidPackageSettings = 'null'

function packageSettings(readGitBytes, sha, {PYTHON, PATH}, historical = false) {
    if (!sha || !readGitBytes('ls-tree', sha, '--', 'pyproject.toml').length) return null
    const input = readGitBytes('show', `${sha}:pyproject.toml`)
    return execFileSync(PYTHON || 'python3', ['-I', '-c', `
import json, sys, tomllib
try:
    data = tomllib.load(sys.stdin.buffer)
except (tomllib.TOMLDecodeError, UnicodeDecodeError):
    if sys.argv[1] != 'historical':
        raise
    print('null')
    sys.exit(0)
tool = data.get('tool', {})
hatch = tool.get('hatch', {})
print(json.dumps([data.get('project', {}), data.get('build-system'),
                  {k: hatch.get(k) for k in ('build', 'version', 'metadata')},
                  tool.get('uv-dynamic-versioning')], sort_keys=True))
`, historical ? 'historical' : 'candidate'], {input, env: {PATH}, encoding: 'utf8'}).trim()
}

function histories(cwd, sha, env = process.env) {
    const readGit = gitIn(cwd, env)
    const tags = readGit('tag', '--merged', sha, '--sort=refname').split('\n')
    const pathsByCommit = new Map()
    const products = discover(cwd, sha, env)
    const readGitBytes = gitIn(cwd, env, 'buffer')
    // Validate the candidate even when its TOML is not reached by the filtered history.
    const candidateSettings = packageSettings(readGitBytes, sha, env)
    const settingsAt = ref => ref === sha ? candidateSettings : packageSettings(readGitBytes, ref, env, true)
    return products.map(product => {
        const base = releaseBase(readGit, tags, product.prefix)
        const range = base ? `refs/tags/${base}..${sha}` : sha
        const log = readGit('log', '--no-merges', '--topo-order', '--reverse', '-z', '--format=%H%x00%P%x00%s%x00%b%x00%ct', range)
        const records = log.split('\0')
        const commits = []
        const manifestPath = `${product.root}SKILL.md`
        for (let i = 0; i < records.length - 1; i += 5) {
            const [hash, parent, subject, body, timestamp] = records.slice(i, i + 5)
            let paths = pathsByCommit.get(hash)
            if (!paths) {
                paths = readGit('diff-tree', '--root', '--no-renames', '--no-commit-id', '-r', '-z', '--name-only', hash).split('\0')
                pathsByCommit.set(hash, paths)
            }
            const owned = paths.some(path => path.startsWith(product.root) &&
                !path.endsWith('/AGENTS.md') && path !== `${product.root}CHANGELOG.md`)
            // First appearance is an ancestry property, not current presence or traversal order.
            if (owned && product.name &&
                !readGit('log', '--full-history', '-1', '--format=%H', hash, '--', manifestPath)) continue
            const licenseChanged = product.name === null && paths.includes('LICENSE')
            if (!owned && !licenseChanged) {
                if (product.name !== null || !paths.includes('pyproject.toml')) continue
                const before = settingsAt(parent)
                const after = settingsAt(hash)
                if (before === after && before !== invalidPackageSettings) continue
            }
            commits.push({hash, subject, body: body.trimEnd(), timestamp: Number(timestamp)})
        }
        return {...product, base, commits}
    })
}

const rules = new Map([
    ['💥', 'major'], [':boom:', 'major'],
    ['✨', 'minor'], [':sparkles:', 'minor'],
    ['🐛', 'patch'], [':bug:', 'patch'],
    ['♻', 'patch'], [':recycle:', 'patch'],
    ['📝', 'docs'], [':memo:', 'docs'],
    ['✅', null], [':white_check_mark:', null],
    ['🔧', null], [':wrench:', null],
    ['⬆', null], [':arrow_up:', null],
])

function releasePlugin({base, commits, name, prefix}) {
    return {
        analyzeCommits(_, {logger = console} = {}) {
            const levels = new Set()
            for (const {subject, hash} of commits) {
                const marker = subject.split(/\s/, 1)[0].replace(/\uFE0F$/, '')
                const rule = rules.get(marker)
                if (rule === undefined) logger.log('Unknown release marker: %s (%s)', marker, hash)
                levels.add(rule === 'docs' && name ? 'patch' : rule)
            }
            return ['major', 'minor', 'patch'].find(level => levels.has(level)) ?? null
        },
        verifyRelease(_, {lastRelease}) {
            // Stock semantic-release also accepts SemVer build suffixes. Never release from a different range.
            if ((lastRelease.gitTag ?? null) !== base) {
                throw new Error(`The semantic-release base tag for ${prefix} does not match the product history`)
            }
        },
        generateNotes(_, {nextRelease, env = process.env} = {}) {
            return releaseNotes(commits, name === null ? nextRelease : null, env.GITHUB_REPOSITORY)
        },
    }
}

module.exports = {discover, gitIn, histories, releasePlugin, validReleaseTag}
