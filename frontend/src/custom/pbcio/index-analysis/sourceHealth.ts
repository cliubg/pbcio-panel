import type { ResearchRow, ResearchSource } from '@/lib/pbcioTypes'

export const INDEX_HEALTH_DATASETS = ['daily', 'index_valuation', 'yield_curve'] as const
export type IndexHealthDataset = (typeof INDEX_HEALTH_DATASETS)[number]

const DATASET_LABELS: Record<IndexHealthDataset, string> = {
  daily: '指数日线',
  index_valuation: '指数估值',
  yield_curve: '国债曲线',
}

export interface IndexSourceHealthEntry {
  source: ResearchSource
  dataset: IndexHealthDataset
  health: ResearchRow
  status: string
}

export function healthLabel(status: unknown): string {
  return ({ succeeded: '同步正常', partial: '同步部分完成', failed: '最近同步失败', running: '同步进行中', queued: '等待同步', skipped: '已跳过' } as Record<string, string>)[String(status || '')] || String(status || '')
}

export function datasetLabel(dataset: IndexHealthDataset): string {
  return DATASET_LABELS[dataset]
}

export function sourceHealth(
  sources: ResearchSource[] | undefined,
  source: string,
  dataset: IndexHealthDataset,
): ResearchRow | undefined {
  return sources?.find(item => item.name === source)?.health?.[dataset]
}

export function collectIndexSourceHealth(sources: ResearchSource[] | undefined): IndexSourceHealthEntry[] {
  return (sources ?? []).flatMap(source => INDEX_HEALTH_DATASETS.flatMap(dataset => {
    const health = source.health?.[dataset]
    if (!health) return []
    return [{ source, dataset, health, status: String(health.status || '') }]
  }))
}
