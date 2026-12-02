// Tiny renderer for the answer text: paragraphs, "* " / "- " bullets and **bold**
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? (
      <strong key={i} className="font-semibold text-white">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <span key={i}>{part}</span>
    ),
  )
}

export default function RichText({ text }) {
  const blocks = []
  let list = []

  const flush = () => {
    if (list.length) {
      blocks.push({ type: 'list', items: list })
      list = []
    }
  }

  for (const raw of (text || '').split('\n')) {
    const line = raw.trim()
    if (!line) {
      flush()
      continue
    }
    const bullet = line.match(/^[*\-\u2022]\s+(.*)$/)
    if (bullet) {
      list.push(bullet[1])
    } else {
      flush()
      blocks.push({ type: 'p', text: line })
    }
  }
  flush()

  return (
    <div className="space-y-3 text-sm leading-relaxed text-slate-200">
      {blocks.map((b, i) =>
        b.type === 'p' ? (
          <p key={i}>{inline(b.text)}</p>
        ) : (
          <ul key={i} className="space-y-2">
            {b.items.map((item, j) => (
              <li key={j} className="flex gap-2">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                <span>{inline(item)}</span>
              </li>
            ))}
          </ul>
        ),
      )}
    </div>
  )
}