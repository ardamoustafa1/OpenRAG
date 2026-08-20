import { Loader2 } from 'lucide-react'

export default function Loading() {
  return (
    <div className="flex h-screen w-full items-center justify-center bg-zinc-50 dark:bg-zinc-950">
      <div className="flex flex-col items-center space-y-4 text-zinc-500 dark:text-zinc-400">
        <Loader2 className="h-8 w-8 animate-spin" />
        <p className="text-sm font-medium tracking-wide">Loading OpenRAG...</p>
      </div>
    </div>
  )
}
