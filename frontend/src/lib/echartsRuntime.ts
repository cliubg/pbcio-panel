import { use } from 'echarts/core'
import { BarChart, CandlestickChart, CustomChart, HeatmapChart, LineChart, PieChart } from 'echarts/charts'
import {
  AxisPointerComponent,
  DataZoomComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  TitleComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([
  CanvasRenderer,
  BarChart, CandlestickChart, CustomChart, HeatmapChart, LineChart, PieChart,
  AxisPointerComponent, DataZoomComponent, GraphicComponent, GridComponent, LegendComponent,
  MarkAreaComponent, MarkLineComponent, MarkPointComponent, TitleComponent, TooltipComponent, VisualMapComponent,
])

export { connect, getInstanceByDom, init } from 'echarts/core'
export type { EChartsType as ECharts } from 'echarts/core'
export type { EChartsOption } from 'echarts'
