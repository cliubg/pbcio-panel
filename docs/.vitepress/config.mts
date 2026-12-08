import { defineConfig } from 'vitepress'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { tokenizeSearch } from './search'

const version = readFileSync(fileURLToPath(new URL('../../PBCIO_VERSION', import.meta.url)), 'utf8').trim()
const repository = 'https://github.com/cliubg/pbcio-panel'
const sourceRef = version.includes('-') ? 'custom/quant-workbench' : 'main'

export default defineConfig({
  lang: 'zh-CN',
  title: 'PBCIO',
  description: '私人银行投研工作台：资产研究、策略研究与数据管理。',
  base: '/pbcio-panel/',
  srcDir: 'guide',
  cleanUrls: false,
  lastUpdated: true,
  head: [
    ['link', { rel: 'icon', type: 'image/svg+xml', href: '/pbcio-panel/pbcio-mark.svg' }],
    ['meta', { name: 'theme-color', content: '#173c66' }],
    ['meta', { property: 'og:title', content: 'PBCIO 私人银行投研工作台' }],
    ['meta', { property: 'og:description', content: '研究资产，检验策略，管理可追溯的数据。' }],
  ],
  sitemap: { hostname: 'https://cliubg.github.io/pbcio-panel/' },
  transformPageData(page) {
    if (page.relativePath === 'releases.md') page.frontmatter.pbcioVersion = version
    const actions = page.frontmatter.hero?.actions
    if (page.relativePath === 'index.md' && Array.isArray(actions)) {
      actions.push({
        theme: 'alt', text: '查看项目 README', link: `${repository}/blob/${sourceRef}/README.md`,
      })
    }
  },
  themeConfig: {
    logo: '/pbcio-mark.svg',
    siteTitle: 'PBCIO',
    nav: [
      { text: '开始使用', link: '/quick-start' },
      { text: '使用指南', link: '/navigation' },
      { text: '数据与配置', link: '/data-sources' },
      { text: '开发维护', link: '/development' },
      { text: version, link: '/releases' },
    ],
    sidebar: [
      { text: '开始使用', items: [
        { text: '工作台是什么', link: '/' },
        { text: '安装与首次运行', link: '/quick-start' },
        { text: '导航与常用流程', link: '/navigation' },
        { text: '功能与验收范围', link: '/scope' },
      ] },
      { text: '研究工作', items: [
        { text: '股票与财务报表', link: '/stocks' },
        { text: '指数与股指期货基差', link: '/indices' },
        { text: '债券、汇率与商品', link: '/multi-asset' },
        { text: '境内公募基金', link: '/funds' },
        { text: '策略、回放与模拟', link: '/strategies' },
        { text: '使用 AI 助手', link: '/ai' },
      ] },
      { text: '数据与维护', items: [
        { text: '配置与管理数据源', link: '/data-sources' },
        { text: '同步与自动更新', link: '/updates' },
        { text: '运行配置', link: '/configuration' },
        { text: '架构与开发', link: '/development' },
        { text: '升级、备份与恢复', link: '/maintenance' },
        { text: '常见问题', link: '/faq' },
        { text: '版本与下载', link: '/releases' },
        { text: '许可与数据权益', link: '/licenses' },
      ] },
    ],
    socialLinks: [{ icon: 'github', link: `${repository}/tree/${sourceRef}` }],
    search: { provider: 'local', options: {
      miniSearch: { options: { tokenize: tokenizeSearch }, searchOptions: { combineWith: 'AND' } },
      locales: { root: { translations: {
        button: { buttonText: '搜索说明', buttonAriaLabel: '搜索使用说明' },
        modal: { noResultsText: '没有找到相关说明', resetButtonTitle: '清空搜索', footer: { selectText: '选择', navigateText: '切换', closeText: '关闭' } },
      } } },
    } },
    outline: { label: '本页内容', level: [2, 3] },
    docFooter: { prev: '上一篇', next: '下一篇' },
    lastUpdated: { text: '最近提交', formatOptions: { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Shanghai' } },
    returnToTopLabel: '返回顶部',
    sidebarMenuLabel: '使用目录',
    darkModeSwitchLabel: '外观',
    footer: {
      message: '基于 TSP v0.4.3 演进 · 许可与数据权益按组件和来源分别核查',
      copyright: 'PBCIO contributors · 保留上游作者署名',
    },
  },
})
