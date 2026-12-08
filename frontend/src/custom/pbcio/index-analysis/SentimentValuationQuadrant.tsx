import type { ErpResult, FearGreedResult } from '@/lib/pbcioTypes'

function clamp(value: number): number {
  return Math.max(0, Math.min(100, value))
}

function stateLabel(valuationPercentile: number, sentimentScore: number): { label: string; detail: string; tone: string } {
  if (valuationPercentile < 50 && sentimentScore < 50) {
    return {
      label: '低估偏恐惧',
      detail: '估值历史分位低于 50%，同时情绪处于恐惧或极度恐惧区间；只描述当前位置，不代表已经见底。',
      tone: 'border-accent/25 bg-accent/5 text-accent',
    }
  }
  if (valuationPercentile < 50) {
    return {
      label: '低估偏乐观',
      detail: '估值历史分位低于 50%，情绪已处于中性以上；关注估值修复是否已由情绪先行反映。',
      tone: 'border-warning/30 bg-warning/5 text-warning',
    }
  }
  if (sentimentScore < 50) {
    return {
      label: '高估偏恐惧',
      detail: '估值历史分位不低于 50%，但情绪处于恐惧区间；同时观察估值压力和风险偏好变化。',
      tone: 'border-warning/30 bg-warning/5 text-warning',
    }
  }
  return {
    label: '高估偏乐观',
    detail: '估值历史分位不低于 50%，同时情绪处于中性以上；高位乐观需要结合盈利和债券收益率继续核对。',
    tone: 'border-danger/30 bg-danger/5 text-danger',
  }
}

export function SentimentValuationQuadrant({ fear, erp }: { fear: FearGreedResult; erp: ErpResult }) {
  if (!fear.available || !erp.available || typeof fear.score !== 'number' || typeof erp.percentile !== 'number') return null
  const score = clamp(fear.score)
  const percentile = clamp(erp.percentile)
  const state = stateLabel(percentile, score)
  const plotLeft = 42
  const plotRight = 390
  const plotTop = 20
  const plotBottom = 256
  const middleX = (plotLeft + plotRight) / 2
  const middleY = (plotTop + plotBottom) / 2
  const pointX = plotLeft + percentile / 100 * (plotRight - plotLeft)
  const pointY = plotTop + (100 - score) / 100 * (plotBottom - plotTop)
  const datesDiffer = fear.as_of && erp.latest_date && fear.as_of !== erp.latest_date
  return (
    <section className="space-y-3 rounded-lg border border-border p-3" aria-label="情绪与估值联合象限">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">情绪 × 估值联合象限</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">横轴为 ERP 历史分位，纵轴为恐贪指数；50% 和 50 分只作为联合观察分界，不是买卖信号。</p>
        </div>
        <span className={`rounded-full border px-2 py-1 text-[10px] ${state.tone}`}>{state.label}</span>
      </div>
      <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_15rem]">
        <svg viewBox="0 0 420 300" className="h-64 w-full" role="img" aria-label={`情绪与估值联合象限，ERP分位 ${percentile.toFixed(1)}%，恐贪 ${score.toFixed(1)}`}>
          <rect x={plotLeft} y={plotTop} width={middleX - plotLeft} height={middleY - plotTop} rx="5" className="fill-accent/5" />
          <rect x={middleX} y={plotTop} width={plotRight - middleX} height={middleY - plotTop} rx="5" className="fill-warning/5" />
          <rect x={plotLeft} y={middleY} width={middleX - plotLeft} height={plotBottom - middleY} rx="5" className="fill-success/5" />
          <rect x={middleX} y={middleY} width={plotRight - middleX} height={plotBottom - middleY} rx="5" className="fill-danger/5" />
          <line x1={plotLeft} x2={plotRight} y1={middleY} y2={middleY} className="stroke-border" strokeDasharray="5 5" />
          <line x1={middleX} x2={middleX} y1={plotTop} y2={plotBottom} className="stroke-border" strokeDasharray="5 5" />
          <text x={plotLeft + 6} y={plotTop + 16} className="fill-current text-[10px] text-muted">低估 · 乐观</text>
          <text x={plotRight - 6} y={plotTop + 16} textAnchor="end" className="fill-current text-[10px] text-muted">高估 · 乐观</text>
          <text x={plotLeft + 6} y={plotBottom - 8} className="fill-current text-[10px] text-muted">低估 · 恐惧</text>
          <text x={plotRight - 6} y={plotBottom - 8} textAnchor="end" className="fill-current text-[10px] text-muted">高估 · 恐惧</text>
          <text x={plotLeft} y="285" className="fill-current text-[10px] text-muted">低估 ← 估值历史分位 → 高估</text>
          <text x="12" y={middleY} transform={`rotate(-90 12 ${middleY})`} textAnchor="middle" className="fill-current text-[10px] text-muted">恐惧 ← 恐贪分数 → 贪婪</text>
          <circle cx={pointX} cy={pointY} r="13" className="fill-warning/15" />
          <circle cx={pointX} cy={pointY} r="5" className="fill-warning stroke-surface" strokeWidth="2" />
          <text x={Math.min(340, Math.max(54, pointX + 12))} y={Math.max(18, pointY - 12)} className="fill-current text-[10px] font-medium text-foreground">
            {state.label}
          </text>
        </svg>
        <div className="grid grid-cols-2 gap-2 xl:grid-cols-1">
          <div className="rounded-md border border-border bg-base/40 p-2">
            <div className="text-[10px] text-muted">ERP 历史分位</div>
            <div className="mt-1 font-mono text-lg font-semibold text-foreground">{percentile.toFixed(1)}%</div>
            <div className="text-[10px] text-muted">截至 {erp.latest_date || '—'}</div>
          </div>
          <div className="rounded-md border border-border bg-base/40 p-2">
            <div className="text-[10px] text-muted">恐贪指数</div>
            <div className="mt-1 font-mono text-lg font-semibold text-foreground">{score.toFixed(1)}</div>
            <div className="text-[10px] text-muted">{fear.label || '—'} · 截至 {fear.as_of || '—'}</div>
          </div>
          <div className="rounded-md border border-border bg-base/40 p-2">
            <div className="text-[10px] text-muted">联合状态</div>
            <div className="mt-1 text-sm font-semibold text-foreground">{state.label}</div>
              <div className="text-[10px] text-muted">估值分位 &lt;50% / ≥50%</div>
          </div>
        </div>
      </div>
      {datesDiffer && <p className="rounded-md border border-warning/30 bg-warning/5 px-2 py-1.5 text-[10px] leading-4 text-warning">两个输入日期不同：ERP {erp.latest_date}，恐贪 {fear.as_of}；看图时保留各自截止日，不把估值或情绪外推。</p>}
      <p className={`rounded-md border px-2 py-1.5 text-[10px] leading-4 ${state.tone}`}>{state.detail}</p>
    </section>
  )
}
