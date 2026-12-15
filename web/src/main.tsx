import { lazy, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Alert, Button, ConfigProvider, Modal, Popover, Segmented, Skeleton,
} from 'antd'
import {
  AppstoreOutlined, AuditOutlined, EditOutlined, QuestionCircleOutlined, SettingOutlined,
} from '@ant-design/icons'
import zhCN from 'antd/locale/zh_CN'
import dayjs from 'dayjs'
import 'dayjs/locale/zh-cn'
import 'antd/dist/reset.css'
import { type Actor, login } from './api'
import Dashboard from './Dashboard'
import './main.css'

const Config = lazy(() => import('./Config'))
const tabs = [
  {key: 'report', title: '管理驾驶舱', icon: <AppstoreOutlined />},
  {key: 'settings', title: '配置后台', icon: <SettingOutlined />},
] as const
type Tab = (typeof tabs)[number]['key']

dayjs.locale('zh-cn')

function App() {
  const [user, setUser] = useState<Actor>()
  const [tab, setTab] = useState<Tab>('report')
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [dialog, context] = Modal.useModal()

  async function signIn(actor: Actor) {
    setBusy(true)
    setError('')
    try {
      await login(actor)
      setUser(actor)
      setEditing(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : '登录失败')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => { void signIn('editor') }, [])
  useEffect(() => {
    if (!editing) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [editing])

  function leave(action: () => void) {
    if (busy) return
    if (!editing) return action()
    dialog.confirm({
      title: '当前配置有未保存的修改',
      content: '切换页面或身份会清空这些修改。',
      okText: '放弃修改并切换', cancelText: '继续编辑', onOk: action,
    })
  }
  return <>
    {context}
    <header className="relay-header"><div className="relay-shell">
      <div className="relay-wordmark"><img src="/relay.svg" alt="" width="33" height="33" />Relay</div>
      <nav aria-label="主要功能">
        {tabs.map(t => <button key={t.key} aria-current={tab === t.key ? 'page' : undefined}
          onClick={() => {
            if (t.key !== tab) leave(() => { setEditing(false); setTab(t.key) })
          }}>{t.icon}{t.title}</button>)}
      </nav>
      <div className="relay-session">
        <Popover title="演示身份" trigger="click" placement="bottomRight"
          content={<div className="relay-help">报表使用合成数据。编辑员可保存配置草稿，切换至复核员后可查看差异、复核并发布。身份切换模拟两名员工，任务 1 的接收服务也采用本地模拟。</div>}>
          <Button type="text" icon={<QuestionCircleOutlined />} aria-label="演示说明"><span>演示说明</span></Button>
        </Popover>
        <Segmented<Actor> disabled={busy} aria-label="切换演示身份" value={user || 'editor'}
          options={[{label:'编辑员', value:'editor', icon:<EditOutlined />},
            {label:'复核员', value:'reviewer', icon:<AuditOutlined />}]} onChange={actor => leave(() => void signIn(actor))}/>
      </div>
    </div></header>
    <main className="relay-shell relay-main">
      <div className="relay-title">
        <h1>{tabs.find(t => t.key === tab)?.title}</h1>
        <span><i/>合成数据</span>
      </div>
      {error && <Alert showIcon type="error" message={error}
        action={<Button size="small" onClick={() => void signIn(user || 'editor')}>重新登录</Button>} />}
      <Suspense fallback={<Skeleton active />}>
        {user ? (tab === 'report' ? <Dashboard user={user} /> :
          <Config key={user} user={user} onEditing={setEditing} />) : busy && <Skeleton active />}
      </Suspense>
    </main>
  </>
}

createRoot(document.getElementById('root')!).render(
  <ConfigProvider locale={zhCN} theme={{token:{
    colorPrimary: '#195dde', colorText: '#182b46', colorBorder: '#dce3ed',
    borderRadius: 8, fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
  }}}><App /></ConfigProvider>,
)
