import { useEffect, useRef, useState } from 'react'
import {
  Alert, Button, Drawer, Input, InputNumber, Popconfirm, Select, Skeleton, Space,
  Switch, Table, Tabs, Tag, Upload, message,
} from 'antd'
import {
  ArrowDownOutlined, ArrowRightOutlined, ArrowUpOutlined, CheckCircleFilled, CloudUploadOutlined,
  DiffOutlined, DownloadOutlined, HistoryOutlined, LockOutlined, RollbackOutlined, UploadOutlined,
} from '@ant-design/icons'
import { api } from './api'
import './config.css'

type Field = { key: string; required: boolean; level: string; llm_visible: boolean; retention_days: number }
type Node = { key: string; enabled: boolean }
type Policy = { city: string; content: string; version: string }
type Station = { id: string; city: string; name: string; open_quota: number }
type Account = { id: string; role: string; enabled: boolean }
type Settings = { fields: Field[]; flow: Node[]; policies: Policy[]; stations: Station[]; accounts: Account[] }
type Live = { version: number; config: Settings }
type Revision = {
  id: number; base_version: number | null; restored_from: number | null
  status: 'draft' | 'reviewed' | 'published'; author: string; reviewer: string | null
  publisher: string | null; created_at: string; published_at: string | null
}
type Change = { path: string; before: string | boolean | number; after: string | boolean | number }
type Delivery = { version: number; status: string; sent_at: string; signature: string }
type Group = keyof Settings
type Action = 'review' | 'publish' | 'rollback'

const groups = { fields: '采集字段', flow: '对话流程', policies: '政策知识库', stations: '站点与名额', accounts: '账号与角色' }
const fieldNames: Record<string, string> = {
  birth_ym: '出生年月', area_text: '所在区域', job_type: '求职类型', has_ebike: '自有电动车',
  start_text: '到岗时间', experience_text: '相关经历', health_cert: '健康证状态',
}
const nodeNames: Record<string, string> = {
  age_gate: '年龄校验', end_minor: '未成年终止', collect: '采集报名信息', policy: '政策问答',
  station: '站点推荐', book: '预约面试', handoff: '转人工',
}
const names: Record<string, string> = { system: '系统', editor: '编辑员', reviewer: '复核员' }
const roles: Record<string, string> = { operator: '招聘运营', auditor: '业务审核', viewer: '只读分析' }
const labels: Record<string, string> = {
  ...fieldNames, ...nodeNames, ...groups, ...roles, required: '必填', level: '分级', llm_visible: '大模型可见',
  retention_days: '保留天数', enabled: '启用', key: '节点', open_quota: '名额', role: '角色',
  version: '政策版本', content: '政策内容',
}
const show = (v: Change['before']) => typeof v === 'boolean' ? (v ? '是' : '否') : String(v)
const failure = (e: unknown) => e instanceof Error ? e.message : '请求失败，请重试'
const timestamp = (iso: string) => new Date(iso).toLocaleString('zh-CN', { hour12: false })
const post = <T,>(url: string, payload?: unknown) =>
  api<T>('/config/' + url, { method: 'POST', body: payload ? JSON.stringify(payload) : undefined })

function PolicyEditor({ items, update }: { items: Policy[]; update: (index: number, patch: Partial<Policy>) => void }) {
  const [index, setIndex] = useState(0)
  const item = items[index]
  const [versions, setVersions] = useState<Policy[]>([])
  const [historyError, setHistoryError] = useState('')
  useEffect(() => {
    let active = true
    setVersions([])
    setHistoryError('')
    api<Policy[]>('/config/policies/history?city=' + encodeURIComponent(item.city))
      .then(rows => { if (active) setVersions(rows) })
      .catch(e => { if (active) setHistoryError(failure(e)) })
    return () => { active = false }
  }, [item.city])
  return <div className="cfg-policy">
    <div className="cfg-actions">
      <label>城市 <Select aria-label="城市" value={index} onChange={setIndex} style={{ minWidth: 106 }}
        options={items.map((p, value) => ({ label: p.city, value }))} /></label>
      <label>政策版本 <Input aria-label="政策版本" maxLength={32} value={item.version} style={{ width: 130 }}
        onChange={e => update(index, { version: e.target.value })} /></label>
      <Select<string> aria-label="载入已发布政策" placeholder="载入已发布政策" value={undefined} style={{minWidth: 172}}
        options={versions.filter(p => p.city === item.city).map(p => ({label: p.version, value: p.version}))}
        onChange={version => {
          const selected = versions.find(p => p.city === item.city && p.version === version)
          if (selected) update(index, {version, content: selected.content})
        }} />
      <Upload showUploadList={false} accept=".txt,.md" beforeUpload={async file => {
        try {
          if (file.size > 80000 || !/\.(txt|md)$/i.test(file.name)) throw Error('请选择 2 万字以内的 TXT 或 Markdown 文件')
          const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()).trim()
          if (!text || text.length > 20000 || text.includes('\0')) throw Error('政策正文需包含 1 至 20000 个字符')
          update(index, { content: text })
          message.success('政策已载入，请填写新版本号')
        } catch (e) {
          message.error(failure(e))
        }
        return false
      }}><Button icon={<UploadOutlined />}>导入 TXT / MD</Button></Upload>
    </div>
    {historyError && <Alert type="warning" message={historyError} />}
    <Input.TextArea aria-label="政策内容" value={item.content} rows={7} maxLength={20000} showCount
      onChange={e => update(index, { content: e.target.value })} />
    <span className="cfg-muted">修改内容需填写新版本号，已发布版本可在历史记录中回滚</span>
  </div>
}

function FormTables({ data, update, move }: {
  data: Settings
  update: <K extends Group>(group: K, index: number, patch: Partial<Settings[K][number]>) => void
  move: (index: number, direction: number) => void
}) {
  const pagination = false as const
  const shared = { pagination, scroll: { x: 660 }, size: 'middle' as const }
  const tables = {
    fields: <Table<Field> {...shared} rowKey="key" dataSource={data.fields} columns={[
      { title: '字段名称', render: (_, f) => <div className="cfg-label">{fieldNames[f.key]}<small>{f.key}</small></div> },
      { title: '必填', render: (_, f, i) => <Switch aria-label={fieldNames[f.key] + '必填'} disabled={i === 0}
        checked={f.required} onChange={required => update('fields', i, { required })} /> },
      { title: '敏感分级', render: (_, f, i) => <Select aria-label={fieldNames[f.key] + '分级'} value={f.level}
        options={['L1', 'L2', 'L3'].map(value => ({ value }))} onChange={level => update('fields', i, { level })} /> },
      { title: '大模型可见', render: (_, f, i) => <Switch aria-label={fieldNames[f.key] + '大模型可见'}
        checked={f.llm_visible} onChange={llm_visible => update('fields', i, { llm_visible })} /> },
      { title: '保留期 (天)', render: (_, f, i) => <InputNumber aria-label={fieldNames[f.key] + '保留天数'}
        value={f.retention_days} min={1} max={3650} precision={0}
        onChange={n => n !== null && update('fields', i, { retention_days: n })} /> },
    ]} />,
    flow: <Table<Node> {...shared} rowKey="key" dataSource={data.flow} columns={[
      { title: '执行顺序', width: 120, render: (_, _n, i) => String(i + 1).padStart(2, '0') },
      { title: '节点名称', render: (_, n, i) => <Space>{nodeNames[n.key]}{i < 2 && <Tag icon={<LockOutlined />}>固定</Tag>}</Space> },
      { title: '启用', render: (_, n, i) => <Switch aria-label={nodeNames[n.key] + '启用'} disabled={i < 2}
        checked={n.enabled} onChange={enabled => update('flow', i, { enabled })} /> },
      { title: '调整顺序', render: (_, n, i) => <Space>
        <Button size="small" disabled={i <= 2} aria-label={'上移' + nodeNames[n.key]} icon={<ArrowUpOutlined />} onClick={() => move(i, -1)} />
        <Button size="small" disabled={i < 2 || i === data.flow.length - 1} aria-label={'下移' + nodeNames[n.key]} icon={<ArrowDownOutlined />} onClick={() => move(i, 1)} />
      </Space> },
    ]} />,
    policies: <PolicyEditor items={data.policies} update={(i, p) => update('policies', i, p)} />,
    stations: <Table<Station> {...shared} rowKey="id" dataSource={data.stations} columns={[
      { title: '站点编号', dataIndex: 'id' }, { title: '城市', dataIndex: 'city' }, { title: '站点', dataIndex: 'name' },
      { title: '开放名额 (人)', render: (_, s, i) => <InputNumber aria-label={s.name + '开放名额'} min={0} max={100000}
        precision={0} value={s.open_quota} onChange={n => n !== null && update('stations', i, { open_quota: n })} /> },
    ]} />,
    accounts: <Table<Account> {...shared} rowKey="id" dataSource={data.accounts} columns={[
      { title: '模拟业务账号', dataIndex: 'id' },
      { title: '业务角色', render: (_, a, i) => <Select aria-label={a.id + '业务角色'} style={{ minWidth: 132 }} value={a.role}
        options={Object.entries(roles).map(([value, label]) => ({ label, value }))} onChange={role => update('accounts', i, { role })} /> },
      { title: '启用', render: (_, a, i) => <Switch aria-label={a.id + '启用'} checked={a.enabled}
        onChange={enabled => update('accounts', i, { enabled })} /> },
    ]} />,
  }
  return <Tabs items={(Object.keys(groups) as Group[]).map(key => ({ key, label: groups[key], children: tables[key] }))} />
}

function Compare({ revisions, selected, close }: {
  revisions: Revision[]; selected: Revision; close: () => void
}) {
  const [before, setBefore] = useState(selected.base_version || selected.id)
  const [after, setAfter] = useState(selected.id)
  const [changes, setChanges] = useState<Change[]>()
  const [error, setError] = useState<string>()
  useEffect(() => {
    let live = true
    setChanges(undefined)
    setError(undefined)
    api<Change[]>(`/config/diff?before=${before}&after=${after}`)
      .then(data => { if (live) setChanges(data) })
      .catch(e => { if (live) setError(failure(e)) })
    return () => { live = false }
  }, [before, after])
  const opts = revisions.map(v => ({ label: 'v' + v.id, value: v.id }))
  return <Drawer open width={640} title="版本差异" onClose={close}>
    <Space className="cfg-compare"><Select aria-label="对照版本" style={{ width: 110 }} value={before} options={opts} onChange={setBefore} />
      <ArrowRightOutlined /><Select aria-label="变更版本" style={{ width: 110 }} value={after} options={opts} onChange={setAfter} />
      {changes && <span className="cfg-muted">{changes.length} 处变化</span>}
    </Space>
    {error ? <Alert type="error" message={error} /> : <Table<Change> rowKey="path" size="small" loading={!changes}
      pagination={false} dataSource={changes} locale={{emptyText: '两个版本内容一致'}} tableLayout="fixed" columns={[
        { title: '配置项', dataIndex: 'path', render: (p: string) => <span className="cfg-val">{p.split('.').map(k => labels[k] || k).join(' / ')}</span> },
        { title: '变更前', render: (_, d) => <span className="cfg-val">{show(d.before)}</span> },
        { title: '变更后', render: (_, d) => <span className="cfg-val cfg-new">{show(d.after)}</span> },
      ]} />}
  </Drawer>
}

export default function Config({ user, onEditing }: { user: string; onEditing: (editing: boolean) => void }) {
  const [live, setLive] = useState<Live>()
  const [data, setData] = useState<Settings>()
  const [revisions, setRevisions] = useState<Revision[]>([])
  const [receipts, setReceipts] = useState<Delivery[]>([])
  const [selected, setSelected] = useState<Revision>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const epoch = useRef(0)
  const history = useRef<HTMLElement>(null)
  const dirty = JSON.stringify(live?.config) !== JSON.stringify(data)
  useEffect(() => { onEditing(dirty) }, [dirty, onEditing])
  async function load() {
    const request = ++epoch.current
    setError(undefined)
    try {
      const [next, versions, events] = await Promise.all([
        api<Live>('/config'), api<Revision[]>('/config/versions'), api<Delivery[]>('/config/outbox'),
      ])
      if (request !== epoch.current) return
      setLive(next)
      setData(next.config)
      setRevisions(versions)
      setReceipts(events)
    } catch (e) {
      if (request === epoch.current) setError(failure(e))
    }
  }
  useEffect(() => {
    setLive(undefined)
    setData(undefined)
    setSelected(undefined)
    void load()
    return () => { ++epoch.current }
  }, [user])
  function update<K extends Group>(group: K, i: number, patch: Partial<Settings[K][number]>) {
    setData(old => old && ({ ...old, [group]: old[group].map((row, j) => j === i ? { ...row, ...patch } : row) }))
  }
  function move(i: number, step: number) {
    if (!data) return
    const flow = data.flow.slice()
    const [node] = flow.splice(i, 1)
    flow.splice(i + step, 0, node)
    setData({ ...data, flow })
  }
  async function submit(action: Action | 'draft', revision?: Revision) {
    if (!live || busy) return
    setBusy(true)
    const request = epoch.current
    try {
      const result = await post<Revision>(revision ? `versions/${revision.id}/${action}` : 'drafts',
        action === 'draft' ? {base_version: live.version, config: data} :
          action === 'rollback' ? {base_version: live.version} : undefined)
      if (request !== epoch.current) return
      const hint = { draft: '已保存，请另一位员工复核', review: '复核通过，可发布', publish: '已发布', rollback: '回滚草稿已创建，请另一位员工复核' }
      message.success(`v${result.id} ${hint[action]}`)
      await load()
      history.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    } catch (e) {
      message.error(failure(e))
    } finally {
      setBusy(false)
    }
  }
  async function download() {
    try {
      const value = await api<{version: number}>('/config/task1')
      const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }))
      const link = document.createElement('a')
      link.href = url
      link.download = `task1-v${value.version}.json`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) { message.error(failure(e)) }
  }
  if (error) return <Alert type="error" message={error} action={<Button onClick={load}>重新加载</Button>} />
  if (!live || !data) return <Skeleton active />
  const outdated = (v: Revision) => v.status !== 'published' && v.base_version !== live.version
  const receipt = receipts.find(r => r.version === live.version)
  const blocked = busy || dirty
  return <div className="cfg">
    <section className="cfg-card">
      <div className="cfg-bar">
        <div className="cfg-actions">
          <span className="cfg-live"><CheckCircleFilled /> 生效中 · v{live.version}</span>
          {dirty ? <Tag color="orange">未保存</Tag> : receipt?.status === 'mock_ack' &&
            <span className="cfg-muted" title={receipt.signature}>任务 1 已模拟签收 · {timestamp(receipt.sent_at)}</span>}
        </div>
        <div className="cfg-actions">
          <Button icon={<DownloadOutlined />} onClick={download}>导出生效配置</Button>
          {dirty && <Button disabled={busy} onClick={() => setData(live.config)}>撤销修改</Button>}
          <Button type="primary" icon={<CloudUploadOutlined />} disabled={!dirty || busy} onClick={() => submit('draft')}>保存草稿</Button>
        </div>
      </div>
      <fieldset className="cfg-fieldset" disabled={busy}>
        <FormTables key={live.version} data={data} update={update} move={move} />
      </fieldset>
    </section>
    <section ref={history} className="cfg-card">
      <div className="cfg-bar">
        <h3><HistoryOutlined /> 版本历史</h3>
        <Button icon={<DiffOutlined />} disabled={revisions.length < 2} onClick={() => setSelected(revisions[0])}>版本对比</Button>
      </div>
      <Table<Revision> rowKey="id" size="middle" scroll={{x: 890}} dataSource={revisions}
        pagination={revisions.length > 6 ? { pageSize: 6, showSizeChanger: false } : false} columns={[
          {title: '版本', render: (_, v) => <span>v{v.id}{v.restored_from && <small className="cfg-muted"> · 回滚自 v{v.restored_from}</small>}</span>},
          {title: '状态', render: (_, v) => v.id === live.version ? <Tag color="green">生效中</Tag> :
            outdated(v) ? <Tag>已过期</Tag> : v.status === 'draft' ? <Tag color="orange">待复核</Tag> :
            v.status === 'reviewed' ? <Tag color="blue">待发布</Tag> : <Tag>历史版本</Tag>},
          {title: '创建人', render: (_, v) => names[v.author]},
          {title: '复核人', render: (_, v) => names[v.reviewer || ''] || '—'},
          {title: '创建时间', render: (_, v) => timestamp(v.created_at)},
          {title: '操作', render: (_, v) => <Space size={0}>
            <Button type="link" size="small" disabled={revisions.length === 1} onClick={() => setSelected(v)}>查看差异</Button>
            {!outdated(v) && v.status === 'draft' && (v.author === user ?
              <span className="cfg-muted">待他人复核</span> :
              <Button type="link" size="small" disabled={blocked} onClick={() => submit('review', v)}>复核通过</Button>)}
            {!outdated(v) && v.status === 'reviewed' && <Popconfirm title={`发布 v${v.id} 并通知任务 1`} onConfirm={() => submit('publish', v)}>
              <Button type="link" size="small" disabled={blocked}>发布</Button>
            </Popconfirm>}
            {v.id !== live.version && v.status === 'published' &&
              <Button type="link" size="small" icon={<RollbackOutlined />} disabled={blocked} onClick={() => submit('rollback', v)}>回滚</Button>}
          </Space>},
        ]} />
    </section>
    {selected && <Compare revisions={revisions} selected={selected} close={() => setSelected(undefined)} />}
  </div>
}
