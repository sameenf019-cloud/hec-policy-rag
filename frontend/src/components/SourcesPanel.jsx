export default function SourcesPanel({ sources, subQueries, open, onClose }) {
  return (
    <>
      {open && <div className="fixed inset-0 z-20 bg-black/60 lg:hidden" onClick={onClose} />}
      <aside
        className={`fixed inset-y-0 right-0 z-30 flex w-full max-w-sm flex-col border-l border-slate-800 bg-slate-950 transition-transform lg:static lg:w-80 lg:max-w-none lg:translate-x-0 ${
          open ? 'translate-x-0' : 'translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-4">
          <h2 className="text-sm font-semibold text-white">Cited sources</h2>
          <button onClick={onClose} className="rounded-md bg-slate-800 px-2 py-1 text-xs text-slate-300 lg:hidden">
            Close
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {sources.length === 0 && (
            <p className="text-sm text-slate-500">
              Jawab ke neeche "Sources" button dabayein, yahan exact policy, section aur page dikhega.
            </p>
          )}

          {sources.map((s) => (
            <div key={s.ref} className="rounded-lg border border-slate-800 bg-slate-900 p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-xs font-semibold text-emerald-300">
                  {s.ref}
                </span>
                <span className="text-[11px] text-slate-500">match {Math.round((s.score || 0) * 100)}%</span>
              </div>
              <p className="text-xs font-medium leading-snug text-slate-100">{s.citation}</p>
              <p className="mt-2 line-clamp-6 text-xs leading-relaxed text-slate-400">{s.snippet}</p>
            </div>
          ))}

          {subQueries.length > 0 && (
            <div className="rounded-lg border border-slate-800 p-3">
              <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-500">Search queries used</p>
              <ul className="list-disc space-y-1 pl-4 text-xs text-slate-400">
                {subQueries.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </aside>
    </>
  )
}