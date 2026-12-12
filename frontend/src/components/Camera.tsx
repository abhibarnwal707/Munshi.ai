import { useEffect, useRef, useState } from 'react'
import { Icon } from './ui'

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

  const tries = useRef(0)
  useEffect(() => {
    if (count == null) return
    if (count === 0) { snap(); return }
    const t = setTimeout(() => setCount(count - 1), 900)
    return () => clearTimeout(t)
  }, [count]) // eslint-disable-line react-hooks/exhaustive-deps

  /** Capture a frame. If the camera isn't streaming yet (slow phones), retry for up to ~3 s instead of doing nothing. */
  function snap() {
    const v = video.current
    if (!v || !v.videoWidth) {
      if (tries.current++ < 10) setTimeout(snap, 300)
      else setErr('the camera did not start')
      return
    }
    tries.current = 0
    const c = document.createElement('canvas')
    c.width = v.videoWidth; c.height = v.videoHeight
    c.getContext('2d')!.drawImage(v, 0, 0)
    navigator.vibrate?.(40)
    c.toBlob((b) => b && onCapture(b, kind), 'image/jpeg', 0.88)
  }

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-black" role="dialog" aria-modal="true" aria-label={kind === 'truck' ? 'Truck plate photo' : 'Challan photo'}>
      <div className="flex items-center justify-between px-4 pb-3 pt-[max(1rem,env(safe-area-inset-top))] text-white">
        <span className="flex items-center gap-2 text-[15px] font-semibold"><Icon name={kind === 'truck' ? 'truck' : 'file'} />{kind === 'truck' ? 'Truck number plate' : 'Challan photo'}</span>
        <button className="press grid h-10 w-10 place-items-center rounded-[3px] hover:bg-white/10" onClick={onClose} aria-label="Close camera"><Icon name="x" size={22} /></button>
      </div>
      <div className="relative flex-1">
        {err ? <div className="p-6 text-[15px] text-white">Camera not available ({err}). Choose a photo from the gallery below.</div>
          : <video ref={video} playsInline muted className="h-full w-full object-cover" />}
        {count != null && count > 0 && <div className="absolute inset-0 grid place-items-center text-[140px] font-bold text-white/90">{count}</div>}
        <div className="pointer-events-none absolute inset-8 border-2 border-white/60" aria-hidden="true">
          <span className="absolute -left-0.5 -top-0.5 h-6 w-6 border-l-4 border-t-4 border-signal" /><span className="absolute -right-0.5 -top-0.5 h-6 w-6 border-r-4 border-t-4 border-signal" />
          <span className="absolute -bottom-0.5 -left-0.5 h-6 w-6 border-b-4 border-l-4 border-signal" /><span className="absolute -bottom-0.5 -right-0.5 h-6 w-6 border-b-4 border-r-4 border-signal" />
        </div>
        <div className="absolute inset-x-0 bottom-3 text-center text-[13px] text-white/80">{count != null && count > 0 ? 'Hold still' : 'Fit the whole page inside the frame'}</div>
      </div>
      <div className="flex items-center justify-around px-6 pb-[max(1.5rem,env(safe-area-inset-bottom))] pt-5">
        <button className="press flex w-20 flex-col items-center gap-1 text-[13px] text-white" onClick={() => file.current?.click()}><Icon name="photo" size={24} />Gallery</button>
        <button className="press h-20 w-20 rounded-full border-4 border-white bg-signal" onClick={snap} aria-label="Take photo" />
        <span className="w-20" />
      </div>
      <input ref={file} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onCapture(f, kind) }} />
    </div>
  )
}
