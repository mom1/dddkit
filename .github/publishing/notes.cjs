const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const Handlebars = require('handlebars')
const {emojify} = require('node-emoji')

const ignored = new Set(['🔀', '⏪', '🚨', '🚧', '💚', '👌', '📄', '🧑‍💻', '💸', '🧑💻', '🔖'])
const sections = [
    ['💥 Breaking changes', ['💥']],
    ['✨ New', ['✨', '🎉']],
    ['♻ Changes', ['🎨', '✏', '⚡', '♻', '🔧', '👽', '🚚', '🍱', '♿', '💬', '🗃', '🚸', '🏗', '📱', '🔥', '🏷', '🚩', '🛂', '🦺']],
    ['🐛 Bugs', ['🐛', '🚑', '🩹']],
    ['⬆ Dependencies', ['⬆', '⬇', '➕', '➖', '📌']],
    ['📝 Documentation', ['📝']],
    ['👔 Business logic', ['👔']],
    ['🌱 Other', []],
]

function groupCommits(commits, repository) {
    const groups = sections.map(([label, markers]) => ({label, markers, is_dep: markers.includes('⬆'), commits: []}))
    for (const {subject, body = '', timestamp} of commits) {
        const title = emojify(subject)
        const emoji = /^(?:🧑💻|\p{RGI_Emoji}|\p{Extended_Pictographic})/v.exec(title)?.[0]
        if (!emoji) continue
        const marker = emoji.replaceAll('\uFE0F', '')
        if (ignored.has(marker)) continue
        const group = groups.find(g => g.markers.includes(marker)) ?? groups.at(-1)
        const issues = []
        const message = `${subject}\n${body}`.replace(/wip#(\d+)/g, '#$1')
        for (const [text, slug, id] of message.matchAll(/(?:\b([\w.-]+\/[\w.-]+)|\B)#([1-9]\d*)\b/g)) {
            if (slug || repository) issues.push({text, link: `https://github.com/${slug || repository}/issues/${id}`})
        }
        group.commits.push({subject: title.slice(emoji.length), body, timestamp, issues})
    }
    for (const group of groups) group.commits.sort((a, b) => b.timestamp - a.timestamp)
    return groups.filter(group => group.commits.length)
}

const template = name => Handlebars.compile(readFileSync(join(__dirname, '../templates', name), 'utf8'))
const render = template('template.hbs')
const commitTemplate = template('commit-template.hbs')

function releaseNotes(commits, nextRelease, repository) {
    return render({nextRelease, sections: groupCommits(commits, repository)}, {
        partials: {commitTemplate},
        helpers: {split_by_line: text => text.split('\n'), datetime: () => new Date().toISOString().slice(0, 10)},
    })
}

module.exports = {releaseNotes}
