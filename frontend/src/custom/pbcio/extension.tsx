import { lazy } from 'react'
import { BarChart3, Landmark, Coins, ArrowLeftRight, Layers, Workflow, Activity, Database, History, Cable, FlaskConical } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const Stocks = lazy(() => import('./Stocks').then(module => ({ default: module.Stocks })))
const IndexResearch = lazy(() => import('./Stocks').then(module => ({ default: module.IndexResearch })))
const Assets = lazy(() => import('./Assets').then(module => ({ default: module.Assets })))
const Funds = lazy(() => import('./Funds').then(module => ({ default: module.Funds })))
const Strategies = lazy(() => import('./Strategies').then(module => ({ default: module.Strategies })))
const Tracking = lazy(() => import('./Strategies').then(module => ({ default: module.Tracking })))
const Sources = lazy(() => import('./Data').then(module => ({ default: module.Sources })))
const Coverage = lazy(() => import('./Data').then(module => ({ default: module.Coverage })))
const Tasks = lazy(() => import('./Data').then(module => ({ default: module.Tasks })))
const SampleData = lazy(() => import('./SampleData').then(module => ({ default: module.SampleData })))
const SourceDetail = lazy(() => import('./SourceDetail').then(module => ({ default: module.SourceDetail })))
const NativeResearchSourceDetail = lazy(() => import('./SourceDetail').then(module => ({ default: module.NativeResearchSourceDetail })))

const extension: FrontendExtension = {
  id: 'pbcio.research',
  apiVersion: 1,
  routes: [
    { id: 'stocks', path: '/research/stocks', component: Stocks },
    { id: 'indices', path: '/research/indices', component: IndexResearch },
    { id: 'bonds', path: '/research/bonds', component: Assets },
    { id: 'fx', path: '/research/fx', component: Assets },
    { id: 'commodities', path: '/research/commodities', component: Assets },
    { id: 'funds', path: '/research/funds', component: Funds },
    { id: 'strategies', path: '/research/strategies', component: Strategies },
    { id: 'tracking', path: '/research/tracking', component: Tracking },
    { id: 'sources', path: '/research/sources', component: Sources },
    { id: 'coverage', path: '/research/coverage', component: Coverage },
    { id: 'tasks', path: '/research/tasks', component: Tasks },
    { id: 'samples', path: '/research/samples', component: SampleData },
  ],
  navigation: [
    { id: 'stocks', routeId: 'stocks', label: '股票', icon: BarChart3 },
    { id: 'bonds', routeId: 'bonds', label: '债券', icon: Landmark },
    { id: 'fx', routeId: 'fx', label: '外汇', icon: ArrowLeftRight },
    { id: 'commodities', routeId: 'commodities', label: '商品', icon: Coins },
    { id: 'funds', routeId: 'funds', label: '公募基金', icon: Layers },
    { id: 'strategies', routeId: 'strategies', label: '策略库', icon: Workflow },
    { id: 'tracking', routeId: 'tracking', label: '跟踪监控', icon: Activity },
    { id: 'sources', routeId: 'sources', label: '数据源', icon: Cable },
    { id: 'coverage', routeId: 'coverage', label: '数据覆盖', icon: Database },
    { id: 'tasks', routeId: 'tasks', label: '更新任务', icon: History },
    { id: 'samples', routeId: 'samples', label: '样例数据', icon: FlaskConical },
  ],
  slots: [{
    name: 'settings.data-sources.detail', id: 'research-source-details', order: 30,
    component: SourceDetail,
  }, {
    name: 'settings.data-sources.detail-actions', id: 'native-research-source-details', order: 30,
    component: NativeResearchSourceDetail,
  }],
}

export default extension
