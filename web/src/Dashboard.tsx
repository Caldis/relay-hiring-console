import { useEffect, useId, useRef, useState } from 'react'
import {
  Alert, Button, DatePicker, Drawer, Dropdown, Empty, Grid, Select, Skeleton, Space, message,
} from 'antd'
import {
  AuditOutlined, CalendarOutlined, CheckCircleOutlined, ClockCircleOutlined,
  CustomerServiceOutlined, DownloadOutlined, DownOutlined, FileExcelOutlined,
  FileTextOutlined, HistoryOutlined, ReloadOutlined, RobotOutlined, TeamOutlined,
} from '@ant-design/icons'
import dayjs from 'dayjs'
import { api, download } from './api'
import './dashboard.css'

type Station = {id: string; label: string; city: string}
type Options = {
  channels: string[]; cities: string[]; stations: Station[]
  start: string; end: string; event_count: number
}
type Filters = {channel?: string; city?: string; station?: string; start: string; end: string}
type Report = {
  metrics: {
    inbound: number; ai_rate: number; complete_rate: number; first_avg_ms: number
    first_p95_ms: number; attendance_rate: number; handoff_rate: number; hired: number
  }
  funnel: {stage: string; value: number}[]
  channels: {channel: string; inbound: number; completed: number; booked: number; attended: number; hired: number}[]
  stations: (Station & {quota: number; hired: number; gap: number})[]
  concurrency: {time: string; active: number; capacity: number}[]
  quality: {sampled: number; violations: number; gaps: {topic: string; count: number}[]}
}
type ExportLog = {items: {id: string; format: string; actor: string; created_at: string; watermark: string}[]}

const number = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2})
const fmt = (n: number) => n == null ? '—' : number.format(n)
const pct = (n: number) => n == null ? '—' : (100 * n).toFixed(2) + '%'
const ratio = (a: number, b: number) => b ? pct(a / b) : '—'
const width = (n: number, max: number) => max ? Math.max(0, Math.min(100, 100 * n / max)) + '%' : '0%'
const failure = (e: unknown) => e instanceof Error ? e.message : '网络异常，请重试'

function useQuery<T>(url: string, user: string) {
  const [attempt, retry] = useState(0)
  const key = JSON.stringify([user, url, attempt])
  const [result, setResult] = useState<{key: string; data?: T; error?: string}>()
  useEffect(() => {
    let current = true
    api<T>(url).then(
      data => { if (current) setResult({key, data}) },
      e => { if (current) setResult({key, error: failure(e)}) },
    )
    return () => { current = false }
  }, [key, url])
  return {
    data: result?.key === key ? result.data : undefined,
    error: result?.key === key ? result.error : undefined,
    retry: () => retry(n => n + 1),
  }
}

function Failed({reason, retry}: {reason: string; retry: () => void}) {
  return <Alert type="error" showIcon message={reason} action={<Button size="small" onClick={retry}>重试</Button>} />
}

function Metrics({metrics: m}: {metrics: Report['metrics']}) {
  const values = [
    {title: '进线', icon: <TeamOutlined />, value: fmt(m.inbound), tone: 'blue'},
    {title: 'AI 接待率', icon: <RobotOutlined />, value: pct(m.ai_rate), tone: 'violet'},
    {title: '报名完整率', icon: <AuditOutlined />, value: pct(m.complete_rate), tone: 'teal'},
    {title: 'AI 首响均值', icon: <ClockCircleOutlined />, value: fmt(m.first_avg_ms), tone: 'blue', latency: true},
    {title: '预约到面率', icon: <CalendarOutlined />, value: pct(m.attendance_rate), tone: 'violet'},
    {title: '转人工率', icon: <CustomerServiceOutlined />, value: pct(m.handoff_rate), tone: 'amber'},
    {title: '入职', icon: <CheckCircleOutlined />, value: fmt(m.hired), tone: 'teal'},
  ]
  return <section aria-label="核心指标" className="rd-panel rd-metrics">
    {values.map(v => <div key={v.title} className="rd-metric">
      <div className="rd-metric-label"><span className={'rd-symbol rd-' + v.tone}>{v.icon}</span>{v.title}</div>
      <div className="rd-figure">{v.value}{v.latency && <small> ms</small>}</div>
      {v.latency && <span className="rd-p95">P95 {fmt(m.first_p95_ms)} ms</span>}
    </div>)}
    <div className="rd-metric rd-small-latency">
      <div className="rd-metric-label"><span className="rd-symbol rd-blue"><ClockCircleOutlined /></span>AI 首响 P95</div>
      <div className="rd-figure">{fmt(m.first_p95_ms)}<small> ms</small></div>
    </div>
  </section>
}

function Funnel({steps}: {steps: Report['funnel']}) {
  const first = steps[0]?.value || 0
  return <section className="rd-panel">
    <div className="rd-title"><h2>招聘漏斗</h2>
      <span className="rd-badge">进线至入职 {ratio(steps[steps.length - 1]?.value, first)}</span>
    </div>
    <div className="rd-funnel">
      <div className="rd-funnel-line rd-caption"><span>阶段</span><span/><span>人数</span><span>较上一步</span></div>
      {steps.map(({stage, value}, i) =>
        <div key={stage} className="rd-funnel-line">
          <span>{stage}</span>
          <div className="rd-track"><div style={{width: width(value, first)}}/></div>
          <strong>{fmt(value)}</strong>
          <span>{i ? ratio(value, steps[i - 1].value) : '—'}</span>
        </div>)}
    </div>
  </section>
}

function Concurrency({points}: {points: Report['concurrency']}) {
  const id = useId()
  const frame = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState(570)
  const [focus, setFocus] = useState<number | null>(null)
  useEffect(() => {
    if (!frame.current) return
    const observer = new ResizeObserver(([entry]) => setSize(Math.max(240, entry.contentRect.width)))
    observer.observe(frame.current)
    return () => observer.disconnect()
  }, [])
  const plot = {left: 36, right: size - 21, top: 21, bottom: 188}
  const peak = points.reduce((idx, p, i) => p.active > points[idx].active ? i : idx, 0)
  const max = Math.max(1, ...points.map(p => Math.max(p.active, p.capacity)))
  const magnitude = Math.pow(10, Math.floor(Math.log10(max / 4)))
  const step = Math.max(1, Math.ceil(max / 4 / magnitude) * magnitude)
  const x = (i: number) => plot.left + (plot.right - plot.left) * (points.length > 1 ? i / (points.length - 1) : 0.5)
  const y = (n: number) => plot.bottom - (plot.bottom - plot.top) * n / (4 * step)
  const path = (key: 'active' | 'capacity') => points.map((p, i) =>
    (i === 0 ? 'M' : 'L') + x(i) + ' ' + y(p[key])).join(' ')
  const line = path('active')
  const selected = focus ?? peak
  const sample = points[selected]
  const skip = Math.max(1, Math.ceil((points.length - 1) / Math.max(1, Math.floor((size - 60) / 67))))
  return <section className="rd-panel">
    <div className="rd-title"><h2>会话并发</h2><div className="rd-legend"><span>每小时峰值</span><span>设计容量 {points[0]?.capacity}</span></div></div>
    <div className="rd-chart" ref={frame}>
      {!sample ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无会话数据" /> :
        <svg viewBox={'0 0 ' + size + ' 220'} width="100%" height="220" role="img"
          aria-label={sample.time + ' 并发会话 ' + sample.active + '，设计容量 ' + sample.capacity}
          tabIndex={0} onBlur={() => setFocus(null)}
          onKeyDown={e => {
            if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
              e.preventDefault()
              setFocus(Math.max(0, Math.min(points.length - 1, selected + (e.key === 'ArrowRight' ? 1 : -1))))
            }
          }}
          onPointerMove={e => {
            const px = e.clientX - e.currentTarget.getBoundingClientRect().left
            setFocus(Math.round(Math.min(1, Math.max(0, (px - plot.left) / (plot.right - plot.left))) * (points.length - 1)))
          }}
          onPointerLeave={() => setFocus(null)}>
          <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="#387bfa" stopOpacity=".22" />
            <stop offset="100%" stopColor="#387bfa" stopOpacity=".015" />
          </linearGradient></defs>
          {[0, 1, 2, 3, 4].map(n => <g key={n}>
            <line x1={plot.left} x2={plot.right} y1={y(n * step)} y2={y(n * step)} stroke="#e7edf5" />
            <text x={plot.left - 9} y={y(n * step) + 4} textAnchor="end">{n * step}</text>
          </g>)}
          {points.map((p, i) => i === points.length - 1 || (i % skip === 0 && points.length - 1 - i >= skip)
            ? <text key={i} x={x(i)} y="211" textAnchor="middle">{p.time}</text> : null)}
          <path d={line + ' L' + x(points.length - 1) + ' ' + plot.bottom + ' L' + x(0) + ' ' + plot.bottom + ' Z'} fill={'url(#' + id + ')'} />
          <path d={path('capacity')} fill="none" stroke="#e89938" strokeDasharray="6 5" strokeWidth="1.7" />
          <path d={line} stroke="#226bdf" fill="none" strokeWidth="2.6" strokeLinejoin="round" strokeLinecap="round" />
          <line x1={x(selected)} x2={x(selected)} y1={y(sample.active)} y2={plot.bottom} stroke="#99bbee" strokeDasharray="3 4" />
          <circle cx={x(selected)} cy={y(sample.active)} r="4.5" stroke="#2169dd" strokeWidth="2.5" fill="white"/>
          {focus === null && <text className="rd-peak" x={Math.min(size - 37, Math.max(52, x(peak)))} y={y(sample.active) - 11} textAnchor="middle">峰值 {fmt(sample.active)}</text>}
        </svg>}
      {sample && focus !== null && <div className="rd-hint" style={{left: Math.min(size - 136, Math.max(0, x(selected) + (x(selected) > size / 2 ? -147 : 12)))}}>
        <strong>{sample.time}</strong><div>并发会话 {fmt(sample.active)}</div><div>设计容量 {fmt(sample.capacity)}</div>
      </div>}
    </div>
  </section>
}

function Channels({rows}: {rows: Report['channels']}) {
  return <section className="rd-panel">
    <div className="rd-title"><h2>渠道效果</h2></div>
    <div className="rd-scroll">
      <table className="rd-channels"><thead><tr>{['渠道','进线','报名','预约','到面','入职','入职率'].map(x =>
        <th key={x}>{x}</th>)}</tr></thead>
        <tbody>{rows.map(c => <tr key={c.channel}>
          <th scope="row">{c.channel}</th>
          <td>{fmt(c.inbound)}</td><td>{fmt(c.completed)}</td><td>{fmt(c.booked)}</td>
          <td>{fmt(c.attended)}</td><td>{fmt(c.hired)}</td>
          <td className="rd-rate">{ratio(c.hired, c.inbound)}</td>
        </tr>)}</tbody>
      </table>
      {!rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无渠道数据" />}
    </div>
  </section>
}

function Stations({rows}: {rows: Report['stations']}) {
  const stations = [...rows].sort((a, b) => b.gap - a.gap)
  return <section className="rd-panel">
    <div className="rd-title"><h2>站点名额缺口</h2><span className="rd-caption">合计 {fmt(rows.reduce((s, r) => s + r.gap, 0))} 人</span></div>
    <div className="rd-scroll">
      <table><thead><tr><th>站点</th><th>入职 / 名额</th><th>缺口</th></tr></thead>
        <tbody>{stations.map(s => <tr key={s.id}>
          <th scope="row">{s.label.includes(s.city) ? s.label : s.city + ' · ' + s.label}</th>
          <td><div className="rd-quota"><div className="rd-track"><div style={{width: width(s.hired, s.quota)}}/></div>{fmt(s.hired)} / {fmt(s.quota)}</div></td>
          <td className={s.gap > 0 ? 'rd-open' : ''}>{fmt(s.gap)}</td>
        </tr>)}</tbody>
      </table>
      {!rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无站点数据" />}
    </div>
  </section>
}

function Quality({data}: {data: Report['quality']}) {
  const gaps = [...data.gaps].sort((a, b) => b.count - a.count)
  return <section className="rd-panel rd-quality">
    <div className="rd-title"><h2>AI 质检</h2></div>
    <div className="rd-pairs"><div>抽检数<strong>{fmt(data.sampled)}</strong></div>
      <div>违规数<strong className={data.violations ? 'rd-warning' : ''}>{fmt(data.violations)}</strong></div>
    </div>
    <h3>知识缺口{gaps.length > 0 && ' TOP ' + gaps.length}</h3>
    {gaps.map((g, i) => <div key={g.topic} className="rd-gap"><span>{i + 1}</span>
      <div>{g.topic}</div><strong>{fmt(g.count)}</strong></div>)}
    {!gaps.length && <span className="rd-caption">暂无知识缺口</span>}
  </section>
}

function ExportRecords({user}: {user: string}) {
  const {data, error, retry} = useQuery<ExportLog>('/exports', user)
  if (error) return <Failed reason={error} retry={retry} />
  if (!data) return <Skeleton active />
  if (!data.items.length) return <Empty description="暂无导出记录" />
  return <div className="rd-history">{data.items.map(row => <div key={row.id}>
    <strong>{row.format.toUpperCase()}</strong> · {row.actor}
    <time>{dayjs(row.created_at).format('YYYY-MM-DD HH:mm:ss')}</time>
    <div>水印 {row.watermark}</div>
  </div>)}</div>
}

function DashboardView({user, options}: {user: string; options: Options}) {
  const initial = {start: options.start, end: options.end}
  const [filters, setFilters] = useState<Filters>(initial)
  const [history, setHistory] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [toast, context] = message.useMessage()
  const narrow = Grid.useBreakpoint().sm === false
  const params = new URLSearchParams()
  for (const [name, value] of Object.entries(filters)) if (value) params.set(name, value)
  const query = '?' + params.toString()
  const {data, error, retry} = useQuery<Report>('/analytics/report' + query, user)
  const stations = options.stations.filter(s => !filters.city || s.city === filters.city)
  const exportReport = async (format: string) => {
    setExporting(true)
    try {
      await download('/exports/' + format + query, '招聘汇总_' + filters.start + '_' + filters.end + '.' + format)
      toast.success('报表已导出')
    } catch (e) {
      toast.error(failure(e))
    } finally {
      setExporting(false)
    }
  }
  return <div className="rd-board">
    {context}
    <div className="rd-toolbar">
      {narrow ? <Space.Compact className="rd-dates">
        <DatePicker aria-label="开始日期" inputReadOnly allowClear={false} value={dayjs(filters.start)}
          minDate={dayjs(options.start)} maxDate={dayjs(filters.end)}
          onChange={day => setFilters({...filters, start: day.format('YYYY-MM-DD')})} />
        <DatePicker aria-label="结束日期" inputReadOnly allowClear={false} value={dayjs(filters.end)}
          minDate={dayjs(filters.start)} maxDate={dayjs(options.end)}
          onChange={day => setFilters({...filters, end: day.format('YYYY-MM-DD')})} />
      </Space.Compact> : <DatePicker.RangePicker allowClear={false} value={[dayjs(filters.start), dayjs(filters.end)]}
        minDate={dayjs(options.start)} maxDate={dayjs(options.end)}
        onChange={dates => {
          if (dates?.[0] && dates[1]) setFilters({...filters, start: dates[0].format('YYYY-MM-DD'), end: dates[1].format('YYYY-MM-DD')})
        }} />}
      <Select aria-label="渠道" allowClear placeholder="全部渠道" value={filters.channel}
        options={options.channels.map(value => ({value, label: value}))}
        onChange={channel => setFilters({...filters, channel})} />
      <Select aria-label="城市" allowClear placeholder="全部城市" value={filters.city}
        options={options.cities.map(value => ({value, label: value}))}
        onChange={city => setFilters({...filters, city, station: undefined})} />
      <Select aria-label="站点" allowClear placeholder="全部站点" value={filters.station}
        options={stations.map(s => ({value: s.id, label: s.label}))}
        onChange={station => setFilters({...filters, station})} />
      <Button type="text" icon={<ReloadOutlined />} onClick={() => setFilters(initial)}>重置</Button>
      <Space className="rd-actions">
        <Button icon={<HistoryOutlined />} onClick={() => setHistory(true)}>导出记录</Button>
        <Dropdown trigger={['click']} disabled={!data || exporting} menu={{
          items: [{key:'xlsx', label:'Excel (.xlsx)', icon:<FileExcelOutlined />}, {key:'csv', label:'CSV (.csv)', icon:<FileTextOutlined />}],
          onClick: ({key}) => void exportReport(key),
        }}>
          <Button type="primary" icon={<DownloadOutlined />} loading={exporting} disabled={!data}>导出报表 <DownOutlined /></Button>
        </Dropdown>
      </Space>
    </div>
    <Drawer open={history} title="导出记录" width={460} onClose={() => setHistory(false)}>
      {history && <ExportRecords user={user} />}
    </Drawer>
    {error ? <Failed reason={error} retry={retry} /> : !data ? <Skeleton active paragraph={{rows: 10}} /> : <>
      <Metrics metrics={data.metrics} />
      <div className="rd-charts"><Funnel steps={data.funnel} /><Concurrency points={data.concurrency} /></div>
      <div className="rd-details">
        <Channels rows={data.channels} /><Stations rows={data.stations} /><Quality data={data.quality} />
      </div>
    </>}
  </div>
}

export default function Dashboard({user}: {user: string}) {
  const {data, error, retry} = useQuery<Options>('/analytics/options', user)
  if (error) return <Failed reason={error} retry={retry} />
  if (!data) return <Skeleton active paragraph={{rows: 10}} />
  return <DashboardView key={user} user={user} options={data} />
}
