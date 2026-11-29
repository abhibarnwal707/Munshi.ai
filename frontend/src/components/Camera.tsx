import { useEffect, useRef, useState } from 'react'

/** F7: hands-free capture. Opens the rear camera and auto-captures after a 3-2-1 countdown ("photo le lo"). */
export function CameraOverlay({ kind, auto, onCapture, onClose }: {
  kind: 'challan' | 'truck'; auto: boolean; onCapture: (b: Blob, kind: 'challan' | 'truck') => void; onClose: () => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const file = useRef<HTMLInputElement>(null)
  const [count, setCount] = useState<number | null>(null)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    let stream: MediaStream | null = null
    navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } } })
      .then((s) => { stream = s; if (video.current) { video.current.srcObject = s; video.current.play() } if (auto) setCount(3) })
      .catch((e) => setErr(e.message))
    return () => stream?.getTracks().forEach((t) => t.stop())
  }, [auto])

  useEffect(() => {
    if (count == null) return
    if (count === 0) { snap(); return }
    const t = setTimeout(() => setCount(count - 1), 900)
    return () => clearTimeout(t)
  }, [count])

  function snap() {
    const v = video.current
    if (!v || !v.videoWidth) return
    const c = document.createElement('canvas')
    c.width = v.videoWidth; c.height = v.videoHeight
    c.getContext('2d')!.drawImage(v, 0, 0)
    navigator.vibrate?.(40)
    c.toBlob((b) => b && onCapture(b, kind), 'image/jpeg', 0.88)
  }

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-black">
      <div className="flex items-center justify-between p-4 text-white">
        <span className="font-semibold">{kind === 'truck' ? '🚚 Truck number plate' : '📄 Challan photo'}</span>
        <button className="text-2xl" onClick={onClose}>✕</button>
      </div>
      <div className="relative flex-1">
        {err ? <div className="p-6 text-white">Camera unavailable: {err}. Use the gallery below.</div>
          : <video ref={video} playsInline muted className="h-full w-full object-cover" />}
        {count != null && count > 0 && <div className="absolute inset-0 grid place-items-center text-9xl font-black text-white/90 drop-shadow-lg">{count}</div>}
        <div className="pointer-events-none absolute inset-8 rounded-2xl border-4 border-dashed border-white/50" />
      </div>
      <div className="flex items-center justify-around p-6">
        <button className="rounded-full border border-white/40 px-4 py-2 text-white" onClick={() => file.current?.click()}>Gallery</button>
        <button className="h-20 w-20 rounded-full border-4 border-white bg-saffron" onClick={snap} aria-label="capture" />
        <span className="w-[72px]" />
      </div>
      <input ref={file} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onCapture(f, kind) }} />
    </div>
  )
}
