import DefaultTheme from 'vitepress/theme'
import type { Theme } from 'vitepress'
import { tokenizeSearch } from '../search'
import './custom.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ siteData }) {
    // Functions are not included in the serialized site configuration.
    const search = siteData.value.themeConfig.search
    if (search?.provider === 'local') {
      search.options.miniSearch.options = { tokenize: tokenizeSearch }
    }
  },
} satisfies Theme
