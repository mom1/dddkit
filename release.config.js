const {execFileSync} = require('node:child_process')
const {appendFileSync, mkdtempSync, readdirSync, rmSync} = require('node:fs')
const {tmpdir} = require('node:os')
const {join} = require('node:path')
const {pathToFileURL} = require('node:url')
const {gitIn, histories, releasePlugin, validReleaseTag} = require('./.github/publishing/products.cjs')

const load = name => import(pathToFileURL(require.resolve(name)))

function buildAssets(product, dir) {
    return {
        publish(_, {cwd, env, nextRelease: {gitTag, gitHead, version}}) {
            const git = gitIn(cwd, env)
            if (!validReleaseTag(product.name, version, gitTag) ||
                git('rev-parse', `refs/tags/${gitTag}^{commit}`).trim() !== gitHead || git('rev-parse', 'HEAD').trim() !== gitHead) {
                throw new Error(`Tag ${gitTag} does not point to the release commit`)
            }
            const {PATH, HOME, TMPDIR, UV_CACHE_DIR, UV_PYTHON, UV_PYTHON_INSTALL_DIR, UV_OFFLINE} = env
            const command = (file, args) => execFileSync(file, args, {
                cwd, stdio: 'inherit',
                env: {PATH, HOME, TMPDIR, UV_CACHE_DIR, UV_PYTHON, UV_PYTHON_INSTALL_DIR, UV_OFFLINE},
            })
            let expected
            if (product.name === null) {
                // Hatch derives the version from the library tag, which exists only after prepare.
                command('uv', ['build', '--no-python-downloads', '--no-create-gitignore', '--out-dir', dir, '--sdist', '--wheel'])
                expected = [`dddkit-${version}-py3-none-any.whl`, `dddkit-${version}.tar.gz`]
            } else {
                command(env.PYTHON || 'python3', ['-I', '-B', '.github/publishing/bundle.py', gitTag, dir])
                expected = [`${product.name}-${version}.zip`]
            }
            const assets = readdirSync(dir, {withFileTypes: true})
            if (assets.length !== expected.length || assets.some(file => !file.isFile() || !expected.includes(file.name))) {
                throw new Error(`Unexpected release assets for ${gitTag}`)
            }
        },
    }
}

function forProduct(product, dir, github) {
    const plugins = [releasePlugin(product)]
    if (product.name === null) {
        plugins.push(
            [require.resolve('@semantic-release/changelog'), {
                changelogFile: 'CHANGELOG.md', changelogTitle: '<!--next-version-placeholder-->',
            }],
            [require.resolve('@semantic-release/git'), {
                assets: ['CHANGELOG.md'], message: ':bookmark: v${nextRelease.version} [skip ci]\n\nAutomatically generated',
            }],
        )
    }
    plugins.push(buildAssets(product, dir), [{
        ...(github.verifyConditions && {verifyConditions: github.verifyConditions}),
        publish(config, context) {
            // Reserve Latest for the library. GitHub's plugin otherwise treats non-main releases as prereleases.
            const branch = product.name === null ? context.branch : {...context.branch, main: false, prerelease: false}
            return github.publish(config, {...context, branch})
        },
        // Do not register GitHub success/fail hooks: they handle comments, labels and issues.
    }, {assets: [join(dir, '*')], draftRelease: false, discussionCategoryName: false}])
    return {branches: ['main'], tagFormat: product.prefix + '${version}', dryRun: false, plugins}
}

async function run({cwd = process.cwd(), env = process.env, github} = {}) {
    const {GITHUB_SHA: sha, GITHUB_OUTPUT: output, GITHUB_TOKEN: token} = env
    if (!/^[a-f0-9]{40}$/.test(sha) || !output || (!github && !token)) {
        throw new Error('Releases require GITHUB_SHA, GITHUB_OUTPUT and GITHUB_TOKEN')
    }
    const git = gitIn(cwd, env)
    if (git('rev-parse', 'HEAD').trim() !== sha || git('rev-parse', '--is-shallow-repository').trim() !== 'false' ||
        git('status', '--porcelain')) {
        throw new Error('Releases require a clean checkout with full history at the verified SHA')
    }
    const products = histories(cwd, sha, env)
    const {default: semanticRelease} = await load('semantic-release')
    github ??= await load('@semantic-release/github')

    let library = null
    for (const product of products) {
        const dir = mkdtempSync(join(tmpdir(), 'dddkit-release-'))
        try {
            const result = await semanticRelease(forProduct(product, dir, github), {cwd, env: {...env}})
            if (product.name === null && result?.nextRelease && result.releases.length) {
                library = {tag: result.nextRelease.gitTag, sha: result.nextRelease.gitHead}
            }
        } finally {
            rmSync(dir, {recursive: true, force: true})
        }
    }
    if (library) appendFileSync(output, `tag=${library.tag}\nsha=${library.sha}\n`)
    return library
}

// semantic-release discovers this file too. Loading it must not start orchestration.
module.exports = {run, dryRun: true, plugins: []}

if (require.main === module) {
    run().catch(error => {
        console.error(error.message)
        process.exitCode = 1
    })
}
