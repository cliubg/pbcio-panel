import { createHash } from 'node:crypto'
import { readFileSync, readdirSync } from 'node:fs'
import { basename, resolve } from 'node:path'
import { normalizePath, type Plugin } from 'vite'

const NOTICE_NAME = /^(license|licence|notice|copying|copyright|ofl)(?:$|[._ -])/i
const PACKAGE_NAME = /^(?:@[a-z0-9._-]+\/)?[a-z0-9._-]+$/i
const PACKAGE_VERSION = /^[0-9][a-z0-9.+-]*$/i

interface OriginalNotice {
  path: string
  sha256: string
  source: string
}

interface Distribution {
  name: string
  version: string
  notices: OriginalNotice[]
}

interface SupplementalNotice {
  version: string
  file: string
  sha256: string
  source: string
}

function packageDirectory(id: string, root: string): string | undefined {
  if (id.startsWith('\0vite/') || id === '\0commonjsHelpers.js') {
    // Vite's original notice includes the vendored CommonJS helper.
    return resolve(root, 'node_modules/vite')
  }
  const file = normalizePath(resolve(root, id.replace(/^\0/, '').split('?')[0]))
  const marker = '/node_modules/'
  const parent = file.lastIndexOf(marker)
  if (parent === -1) return undefined
  const begin = parent + marker.length
  const parts = file.slice(begin).split('/')
  const name = parts[0].startsWith('@') ? parts.slice(0, 2).join('/') : parts[0]
  return PACKAGE_NAME.test(name) ? file.slice(0, begin) + name : undefined
}

/** Carry the original notices of modules and assets used by the production app. */
export function thirdPartyNotices(): Plugin {
  let root: string
  return {
    name: 'pbcio-third-party-notices',
    apply: 'build',
    configResolved(config) {
      root = config.root
    },
    generateBundle(_options, bundle) {
      const modules = new Set<string>()
      for (const id of this.getModuleIds()) {
        if (this.getModuleInfo(id)?.isIncluded) modules.add(id)
      }
      for (const output of Object.values(bundle)) {
        if (output.type === 'asset') {
          for (const name of output.originalFileNames) modules.add(name)
          continue
        }
        for (const [id, module] of Object.entries(output.modules)) {
          if (module.renderedLength > 0) modules.add(id)
        }
      }

      const roots = new Set<string>()
      for (const id of modules) {
        const directory = packageDirectory(id, root)
        if (directory) roots.add(directory)
      }
      const supplemental = resolve(root, '../packaging/third-party-notices')
      const sources: Record<string, SupplementalNotice> = JSON.parse(
        readFileSync(resolve(supplemental, 'sources.json'), 'utf8'),
      )
      const distributions = new Map<string, Distribution>()
      for (const directory of roots) {
        const { name, version } = JSON.parse(readFileSync(resolve(directory, 'package.json'), 'utf8'))
        if (!PACKAGE_NAME.test(name) || !PACKAGE_VERSION.test(version)) {
          this.error('前端发行包的名称或版本无法确认')
        }
        const key = `${name}@${version}`
        if (distributions.has(key)) continue
        const notices: OriginalNotice[] = []
        const add = (file: string, bytes: Buffer, source: string) => {
          const path = `distributions/${name}/${version}/${file}`
          const sha256 = createHash('sha256').update(bytes).digest('hex')
          this.emitFile({ type: 'asset', fileName: `third-party/${path}`, source: bytes })
          notices.push({ path, sha256, source })
        }
        const files = readdirSync(directory, { withFileTypes: true })
          .filter(entry => entry.isFile() && NOTICE_NAME.test(entry.name))
          .map(entry => entry.name)
          .sort()
        for (const file of files) add(file, readFileSync(resolve(directory, file)), file)
        if (!notices.length) {
          const fallback = sources[name]
          if (!fallback || fallback.version !== version || basename(fallback.file) !== fallback.file) {
            this.error(`前端发行包缺许可原文：${key}`)
          }
          const bytes = readFileSync(resolve(supplemental, fallback.file))
          if (createHash('sha256').update(bytes).digest('hex') !== fallback.sha256) {
            this.error(`锁定的前端许可原文校验失败：${key}`)
          }
          add('LICENSE', bytes, fallback.source)
        }
        distributions.set(key, { name, version, notices })
      }
      if (!distributions.size) this.error('无法从前端构建确认发行包许可')
      this.emitFile({
        type: 'asset',
        fileName: 'third-party/frontend-notices.json',
        source: JSON.stringify({
          schema_version: 1,
          distributions: Array.from(distributions.values())
            .sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version)),
        }, null, 2) + '\n',
      })
    },
  }
}
