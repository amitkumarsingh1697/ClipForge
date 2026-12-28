import { Search as Icon } from 'lucide-react'
import { useEffect, useState } from 'react'

/** Tells `onFind` when the typing stops, so that the list is not asked for with every letter. */
export function SearchBox({ label, value, onFind }: { label: string; value: string; onFind: (text: string) => void }) {
  const [text, setText] = useState(value)
  const [last, setLast] = useState(value)
  if (value !== last) {
    // Changed from outside: the back button, or "Clear filters"
    setLast(value)
    setText(value)
  }
  useEffect(() => {
    if (text.trim() === value) return
    const t = setTimeout(() => {
      setLast(text.trim())
      onFind(text.trim())
    }, 300)
    return () => clearTimeout(t)
  }, [text, value, onFind])
  return (
    <div className="relative min-w-48 grow sm:max-w-72">
      <Icon size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-text-3" aria-hidden />
      <input
        type="search"
        aria-label={label}
        placeholder={label}
        value={text}
        maxLength={100}
        onChange={(e) => setText(e.target.value)}
        className="h-9 w-full rounded-control border border-line-strong bg-canvas pr-3 pl-9 placeholder:text-text-3 max-md:h-11 max-md:text-lg"
      />
    </div>
  )
}
