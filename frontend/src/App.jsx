import { useCallback, useEffect, useState } from 'react'
import { getPolicies, sendChat } from './api'
import Sidebar from './components/Sidebar'
import ChatWindow from './components/ChatWindow'
import SourcesPanel from './components/SourcesPanel'

const HISTORY_LIMIT = 4 // same idea as HISTORY_TURNS in agents.py

export default function App() {
  const [policies, setPolicies] = useState([])
  const [selected, setSelected] = useState([])
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [activeId, setActiveId] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [loadError, setLoadError] = useState('')

  const loadPolicies = useCallback(async () => {
    try {
      setPolicies(await getPolicies())
      setLoadError('')
    } catch (e) {
      setLoadError(e.message)
    }
  }, [])

  useEffect(() => {
    loadPolicies()
  }, [loadPolicies])

  const toggle = (id) => setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))

  const send = async (text) => {
    const history = messages
      .filter((m) => !m.error)
      .slice(-HISTORY_LIMIT)
      .map((m) => ({ role: m.role, content: m.content }))

    const userMsg = { id: crypto.randomUUID(), role: 'user', content: text }
    setMessages((cur) => [...cur, userMsg])
    setLoading(true)

    try {
      const data = await sendChat(text, selected, history)
      const reply = { id: crypto.randomUUID(), role: 'assistant', content: data.answer, data }
      setMessages((cur) => [...cur, reply])
      setActiveId(reply.id)
    } catch (e) {
      setMessages((cur) => [...cur, { id: crypto.randomUUID(), role: 'assistant', content: e.message, error: true }])
    } finally {
      setLoading(false)
    }
  }

  const activeMessage = messages.find((m) => m.id === activeId)
  const sources = activeMessage?.data?.sources || []
  const subQueries = activeMessage?.data?.sub_queries || []
  const selectedNames = policies.filter((p) => selected.includes(p.policy_id)).map((p) => p.policy_name)

  return (
    <div className="flex h-full flex-col bg-slate-950">
      {loadError && (
        <div className="bg-rose-600 px-4 py-2 text-center text-xs text-white">{loadError}</div>
      )}
      <div className="flex min-h-0 flex-1">
        <Sidebar
          policies={policies}
          selected={selected}
          onToggle={toggle}
          onClear={() => setSelected([])}
          onUploaded={loadPolicies}
          open={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
        />
        <ChatWindow
          messages={messages}
          loading={loading}
          activeId={activeId}
          onSend={send}
          onShowSources={(id) => {
            setActiveId(id)
            setSourcesOpen(true)
          }}
          onOpenSidebar={() => setSidebarOpen(true)}
          selectedNames={selectedNames}
        />
        <SourcesPanel
          sources={sources}
          subQueries={subQueries}
          open={sourcesOpen}
          onClose={() => setSourcesOpen(false)}
        />
      </div>
    </div>
  )
}