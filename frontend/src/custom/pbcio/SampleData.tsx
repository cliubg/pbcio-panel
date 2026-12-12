import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, pbcioFirstSuccessUrl } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { SampleCatalogTask } from '@/lib/pbcioTypes'
import { Metrics, Notice, Records, ResearchHeader, statusLabel } from './ui'

function taskView(task: SampleCatalogTask) {
  const object = task.object as { kind?: unknown; id?: unknown } | undefined
  const datasets = Array.isArray(task.datasets) ? task.datasets : []
  const objectLabel = object ? [object.kind, object.id].map(part => String(part ?? '')).filter(Boolean).join(' ') : ''
  return {
    label: String(task.label || task.task_id || ''),
    object: objectLabel,
    datasets: datasets.map(dataset => String(dataset)).join('、'),
  }
}

export function SampleData() {
  const query = useQuery({ queryKey: QK.pbcioSamples, queryFn: api.pbcioSamples })
  const catalog = query.data
  return <>
    <ResearchHeader title="样例数据" path="数据管理 / 样例数据" context={{ page_id: 'data.samples', action_ids: [], domain: '数据管理', dataset: 'samples' }} />
    <div className="pbcio-body space-y-5">
      <section className="space-y-2 rounded-lg border border-border p-4">
        <h2 className="font-medium">离线样本、无需密钥</h2>
        <p className="text-sm text-secondary">样例数据随应用内置、离线读取：无需配置任何数据源密钥、无需联网，打开本页即可查看。数据为合成演示数据（synthetic），只读，不写入正式行情数据。</p>
      </section>
      <Notice error={query.error} loading={query.isLoading} empty={!query.isLoading && !catalog?.tasks.length ? '当前样例包没有任务清单。' : undefined} />
      {catalog && <>
        <Metrics items={[
          { label: '样例包', value: catalog.active_bundle_id },
          { label: '数据截止', value: catalog.as_of },
          { label: '数据来源', value: catalog.data_origin, note: catalog.read_only ? '只读' : undefined },
          { label: '健康状态', value: statusLabel(catalog.health.status) },
          { label: '样例任务', value: String(catalog.tasks.length) + ' 项' },
        ]} />
        <section className="space-y-3" aria-label="样例数据集清单">
          <h2 className="font-medium">样例数据集清单</h2>
          <p className="text-xs text-secondary">每项样例任务对应一组可直接打开的数据集，字段与正式研究页一致，只是取自内置样本包。</p>
          <Records rows={catalog.tasks.map(taskView)} columns={[['label', '样例任务'], ['object', '研究对象'], ['datasets', '数据集']]} />
        </section>
        <section className="space-y-2" aria-label="样例研究入口">
          <h2 className="font-medium">直接打开样例研究</h2>
          <p className="text-xs text-secondary">以下链接以样本模式打开研究页，读取的就是上方清单中的样例数据。</p>
          <div className="flex flex-wrap gap-4 text-sm">
            <Link className="text-accent underline" to={pbcioFirstSuccessUrl()}>股票样本研究（600519.SH）</Link>
            <Link className="text-accent underline" to={pbcioFirstSuccessUrl(undefined, '000300.SH', 'index')}>指数样本研究（000300.SH）</Link>
          </div>
        </section>
      </>}
    </div>
  </>
}
