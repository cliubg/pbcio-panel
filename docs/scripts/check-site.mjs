import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { parse } from 'parse5'

const base = '/pbcio-panel/'
const origin = 'https://cliubg.github.io'
const output = new URL('../.vitepress/dist/', import.meta.url)
const documents = new Map()
const errors = []

function page(file) {
  if (documents.has(file)) return documents.get(file)
  const ids = new Set()
  const references = []
  function visit(node) {
    for (const { name, value } of node.attrs ?? []) {
      if (name === 'id') ids.add(value)
      if (['href', 'src'].includes(name)) references.push(value)
    }
    for (const child of node.childNodes ?? []) visit(child)
  }
  visit(parse(readFileSync(new URL(file, output), 'utf8')))
  const parsed = { ids, references }
  documents.set(file, parsed)
  return parsed
}

function findPages(dir = '') {
  return readdirSync(new URL(dir || './', output), { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    if (entry.isDirectory() && entry.name !== 'assets') return findPages(path + '/')
    return entry.isFile() && path.endsWith('.html') ? [path] : []
  })
}

const files = findPages()
let verified = 0
for (const file of files) {
  const current = new URL(base + file, origin)
  for (const link of page(file).references) {
    if (!link || link === '#') continue
    const url = new URL(link, current)
    if (url.origin !== origin) continue
    if (!url.pathname.startsWith(base)) {
      errors.push(`${file}: path is outside ${base}: ${link}`)
      continue
    }
    const path = decodeURIComponent(url.pathname.slice(base.length))
    const target = path === '' || path.endsWith('/') ? path + 'index.html' : path
    if (!existsSync(new URL(target, output)) || target.startsWith('../')) {
      errors.push(`${file}: missing file: ${link}`)
      continue
    }
    if (url.hash && target.endsWith('.html') && !page(target).ids.has(decodeURIComponent(url.hash.slice(1)))) {
      errors.push(`${file}: missing section: ${link}`)
      continue
    }
    verified += 1
  }
}

if (!files.includes('index.html')) errors.push('Missing documentation home page')
if (!files.includes('quick-start.html')) errors.push('Missing quick-start page')
if (errors.length) {
  console.error([...new Set(errors)].join('\n'))
  process.exitCode = 1
} else {
  console.log(`Checked ${files.length} HTML pages and ${verified} local links, assets, and section anchors.`)
}
