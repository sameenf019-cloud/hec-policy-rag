import { useEffect, useRef, useState } from 'react'
import MessageBubble from './MessageBubble'

const EXAMPLES = [
  'What is the maximum similarity index allowed in a thesis?',
  'Mera CGPA 3.0 hai, kya PhD admission mil sakta hai?',
  'How do I file a harassment complaint?',
  'Mere MS thesis ka similarity index 25% hai, kya ye theek hai?',
]

export default function ChatWindow({ messages, loading, activeId, onSend, onShowSources, onOpenSidebar, selectedNames }) {
  const [text, setText] = useState('')
  const endRef = useRef(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const submit = () => {
    const value = text.trim()
    if (!value || loading) return
    onSend(value)
    setText('')
  }

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <main className="flex min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
        <button
          onClick={onOpenSidebar}
          className="rounded-md bg-slate-800 px-2.5 py-1.5 text-sm text-slate-200 lg:hidden"
          aria-label="Open policies"
        >
          ☰
        </button>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-white">Ask about HEC policies</h2>
          <p className="truncate text-xs text-slate-500">
            {selectedNames.length ? `Scope: ${selectedNames.join(', ')}` : 'Scope: all policies'}
          </p>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto px-4 py-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {messages.length === 0 && (
            <div className="pt-10 text-center">
              <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-500/15 text-3xl">
                🎓
              </div>
              <h3 className="text-xl font-semibold text-white">Poochiye, policy se jawab milega</h3>
              <p className="mx-auto mt-2 max-w-md text-sm text-slate-400">
                Every answer is checked against the official HEC PDFs and comes with the exact policy, section and page.
                You can write in English or Roman Urdu.
              </p>
              <div className="mx-auto mt-6 grid max-w-2xl gap-2 sm:grid-cols-2">
                {EXAMPLES.map((q) => (
                  <button
                    key={q}
                    onClick={() => onSend(q)}
                    className="rounded-xl border border-slate-800 bg-slate-900 p-3 text-left text-sm text-slate-300 transition hover:border-emerald-500/50 hover:bg-slate-800"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => (
            <MessageBubble
              key={m.id}
              message={m}
              active={m.id === activeId}
              onShowSources={() => onShowSources(m.id)}
            />
          ))}

          {loading && (
            <div className="flex">
              <div className="flex items-center gap-3 rounded-2xl rounded-bl-sm border border-slate-800 bg-slate-900 px-4 py-3">
                <span className="flex gap-1">
                  <span className="h-2 w-2 animate-bounce rounded-full bg-emerald-400 [animation-delay:-0.3s]" />
                  <span className="h-2 w-2 animate-bounce rounded-full bg-emerald-400 [animation-delay:-0.15s]" />
                  <span className="h-2 w-2 animate-bounce rounded-full bg-emerald-400" />
                </span>
                <span className="text-xs text-slate-400">Searching policies and checking compliance...</span>
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>
      </div>

      <div className="border-t border-slate-800 px-4 py-3">
        <div className="mx-auto flex max-w-3xl items-end gap-2">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            maxLength={2000}
            placeholder="Apna sawal ya scenario likhein... (Enter = send, Shift+Enter = new line)"
            className="max-h-40 min-h-[44px] flex-1 resize-none rounded-xl border border-slate-700 bg-slate-900 px-4 py-2.5 text-sm text-slate-100 placeholder-slate-600 outline-none focus:border-emerald-500"
          />
          <button
            onClick={submit}
            disabled={loading || !text.trim()}
            className="h-[44px] rounded-xl bg-emerald-500 px-5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Send
          </button>
        </div>
        <p className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-slate-600">
          Answers come only from the indexed HEC policies. This is not legal advice; check the official document for decisions.
        </p>
      </div>
    </main>
  )
}