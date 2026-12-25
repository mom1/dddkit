const {execFileSync} = require('node:child_process')
const {join} = require('node:path')
const {discover, gitIn} = require('./products.cjs')

const cwd = process.cwd()
const git = gitIn(cwd)
const head = git('rev-parse', 'HEAD').trim()
if (head !== process.env.GITHUB_SHA || git('status', '--porcelain', '--untracked-files=all', '--', 'skills')) {
    throw new Error('Bundle checks require a clean checkout of the skills at the specified SHA')
}
const skills = discover(cwd, head).map(product => product.name).filter(Boolean)
if (skills.length) {
    execFileSync('python3', ['-I', join(__dirname, 'bundle.py'), '--check', head, ...skills], {stdio: 'inherit'})
}
