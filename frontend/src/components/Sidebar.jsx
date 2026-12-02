import { useRef, useState } from 'react'
import { uploadPolicy } from '../api'

export default function Sidebar({ policies, selected, onToggle, onClear, onUploaded, open, onClose }) {
  const fileRef = useRef(null)
  const [file, setFile] = useState(null)
  const [policyId, setPolicyId] = useState('')
  const [policyName, setPolicyName] = useState('')
  const [status, setStatus] = useState(null) // { type: 'ok' | 'error' | 'busy', text }

  const handleUpload = async () => {
    if (!file) return
    setStatus({ type: 'busy', text: 'Indexing PDF... this can take a few seconds.' })
    try {
      const res = await uploadPolicy(file, policyId.trim(), policyName.trim())
      setStatus({ type: 'ok', text: `Indexed ${res.policy.chunks} chunks from ${res.policy.pages} pages.` })
      setFile(null)
      setPolicyId('')
      setPolicyName('')
      if (fileRef.current) fileRef.current.value = ''
      onUploaded()
    } catch (e) {
      setStatus({ type: 'error', text: e.message })
    }
  }

  const statusColor =
    status?.type === 'ok' ? 'text-emerald-400' : status?.type === 'error' ? 'text-rose-400' : 'text-slate-400'

  return (
    <>
      {open && <div className="fixed inset-0 z-20 bg-black/60 lg:hidden" onClick={onClose} />}
      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-72 flex-col border-r border-slate-800 bg-slate-950 transition-transform lg:static lg:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center gap-3 border-b border-slate-800 px-5 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500/15 text-lg">🎓</div>
          <div>
            <h1 className="text-sm font-semibold text-white">HEC Policy Assistant</h1>
            <p className="text-xs text-slate-400">Multi-agent RAG</p>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-4 py-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Policies</h2>
            <button
              onClick={onClear}
              className={`text-xs ${selected.length ? 'text-emerald-400 hover:underline' : 'text-slate-600'}`}
            >
              Search all
            </button>
          </div>

          <p className="mb-3 text-xs text-slate-500">
            {selected.length === 0 ? 'Searching all policies' : `Filtering ${selected.length} selected`}
          </p>

          <ul className="space-y-2">
            {policies.map((p) => {
              const active = selected.includes(p.policy_id)
              return (
                <li key={p.policy_id}>
                  <button
                    onClick={() => onToggle(p.policy_id)}
                    className={`w-full rounded-lg border px-3 py-2.5 text-left transition ${
                      active
                        ? 'border-emerald-500/60 bg-emerald-500/10'
                        : 'border-slate-800 bg-slate-900 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-start gap-2">
                      <span
                        className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] ${
                          active ? 'border-emerald-400 bg-emerald-500 text-slate-950' : 'border-slate-600'
                        }`}
                      >
                        {active ? '✓' : ''}
                      </span>
                      <div className="min-w-0">
                        <p className="text-sm leading-snug text-slate-100">{p.policy_name}</p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {p.pages} pages · {p.chunks} chunks
                        </p>
                      </div>
                    </div>
                  </button>
                </li>
              )
            })}
            {policies.length === 0 && <li className="text-sm text-slate-500">No policies loaded yet.</li>}
          </ul>

          <h2 className="mb-2 mt-6 text-xs font-semibold uppercase tracking-wider text-slate-500">Add a policy</h2>
          <div className="space-y-2 rounded-lg border border-dashed border-slate-700 p-3">
            <input
              ref={fileRef}
              type="file"
              accept="application/pdf"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="block w-full text-xs text-slate-400 file:mr-3 file:rounded-md file:border-0 file:bg-slate-800 file:px-3 file:py-1.5 file:text-xs file:text-slate-200 hover:file:bg-slate-700"
            />
            <input
              value={policyId}
              onChange={(e) => setPolicyId(e.target.value)}
              placeholder="Policy ID (optional, e.g. hostel)"
              className="w-full rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 placeholder-slate-600 outline-none focus:border-emerald-500"
            />
            <input
              value={policyName}
              onChange={(e) => setPolicyName(e.target.value)}
              placeholder="Display name (optional)"
              className="w-full rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 placeholder-slate-600 outline-none focus:border-emerald-500"
            />
            <button
              onClick={handleUpload}
              disabled={!file || status?.type === 'busy'}
              className="w-full rounded-md bg-emerald-500 px-3 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Upload and index
            </button>
            {status && <p className={`text-xs ${statusColor}`}>{status.text}</p>}
          </div>
        </div>
      </aside>
    </>
  )
}