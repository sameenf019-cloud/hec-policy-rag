import { useState } from 'react'
import RichText from './RichText'

const VERDICTS = {
  compliant: { label: 'Compliant', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40' },
  non_compliant: { label: 'Not compliant', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/40' },
  partially_compliant: { label: 'Partially compliant', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/40' },
  insufficient_information: { label: 'Not enough information', cls: 'bg-slate-500/15 text-slate-300 border-slate-500/40' },
}

const STATUS = {
  met: { label: 'Met', cls: 'text-emerald-300 bg-emerald-500/10' },
  violated: { label: 'Violated', cls: 'text-rose-300 bg-rose-500/10' },
  unclear: { label: 'Unclear', cls: 'text-amber-300 bg-amber-500/10' },
  info: { label: 'Info', cls: 'text-sky-300 bg-sky-500/10' },
}

export default function MessageBubble({ message, active, onShowSources }) {
  const [showFindings, setShowFindings] = useState(false)

  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-emerald-600 px-4 py-2.5 text-sm text-white shadow">
          {message.content}
        </div>
      </div>
    )
  }

  if (message.error) {
    return (
      <div className="flex">
        <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          <p className="font-semibold">Something went wrong</p>
          <p className="mt-1 text-rose-300/90">{message.content}</p>
        </div>
      </div>
    )
  }

  const d = message.data || {}
  const verdict = VERDICTS[d.verdict]
  const sources = d.sources || []
  const findings = d.findings || []
  const missing = d.missing_info || []

  return (
    <div className="flex">
      <div
        className={`w-full max-w-[92%] rounded-2xl rounded-bl-sm border bg-slate-900 p-4 shadow ${
          active ? 'border-emerald-500/50' : 'border-slate-800'
        }`}
      >
        {verdict && (
          <span className={`mb-3 inline-block rounded-full border px-3 py-1 text-xs font-semibold ${verdict.cls}`}>
            {verdict.label}
          </span>
        )}

        <RichText text={message.content} />

        {missing.length > 0 && (
          <div className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
            <p className="text-xs font-semibold text-amber-300">Information that would help</p>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-amber-200/90">
              {missing.map((m, i) => (
                <li key={i}>{m}</li>
              ))}
            </ul>
          </div>
        )}

        {findings.length > 0 && showFindings && (
          <ul className="mt-4 space-y-2 border-t border-slate-800 pt-3">
            {findings.map((f, i) => {
              const s = STATUS[f.status] || STATUS.info
              return (
                <li key={i} className="flex gap-2 text-xs text-slate-300">
                  <span className={`h-fit shrink-0 rounded px-1.5 py-0.5 font-semibold ${s.cls}`}>{s.label}</span>
                  <span>
                    {f.point} <span className="text-slate-500">[{(f.source_ids || []).join(', ')}]</span>
                  </span>
                </li>
              )
            })}
          </ul>
        )}

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3">
          {sources.length > 0 && (
            <button
              onClick={onShowSources}
              className="rounded-md bg-slate-800 px-3 py-1.5 text-xs text-slate-200 transition hover:bg-slate-700"
            >
              📄 Sources ({sources.length})
            </button>
          )}
          {findings.length > 0 && (
            <button
              onClick={() => setShowFindings((v) => !v)}
              className="rounded-md bg-slate-800 px-3 py-1.5 text-xs text-slate-200 transition hover:bg-slate-700"
            >
              {showFindings ? 'Hide' : 'Show'} audit details
            </button>
          )}
          {d.timings && (
            <span className="ml-auto text-[11px] text-slate-600">
              {(d.timings.retrieval + (d.timings.auditor || 0) + (d.timings.citation || 0)).toFixed(1)}s
            </span>
          )}
        </div>
      </div>
    </div>
  )
}