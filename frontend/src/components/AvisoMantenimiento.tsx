import { useEffect, useState } from "react"
import { Wrench, X } from "lucide-react"
import { useAuthStore } from "@/store/authStore"

// ponytail: aviso puntual con fechas fijas; se borra este archivo cuando pase el mantenimiento.
const INICIO = Date.parse("2026-12-03T20:00:00-05:00")
const VENCE = Date.parse("2026-12-04T06:00:00-05:00")

export function AvisoMantenimiento() {
  const user = useAuthStore((s) => s.user)
  const [ahora, setAhora] = useState(() => Date.now())
  const [cerradoEn, setCerradoEn] = useState<"antes" | "durante" | null>(null)

  useEffect(() => {
    const id = window.setInterval(() => setAhora(Date.now()), 30_000)
    return () => window.clearInterval(id)
  }, [])

  const fase = ahora < INICIO ? "antes" : "durante"
  if (!user || ahora >= VENCE || cerradoEn === fase) return null

  return (
    <div
      role="alert"
      className="fixed inset-x-3 top-[calc(env(safe-area-inset-top)+0.75rem)] z-[1900] mx-auto flex max-w-xl items-start gap-3 rounded-2xl bg-[#18181B] p-4 text-white shadow-[0_12px_32px_rgba(0,0,0,0.35)] animate-in fade-in slide-in-from-top-4 duration-300 motion-reduce:animate-none"
    >
      <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-[#C3182A]">
        <Wrench className="size-5" aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="m-0 text-[15px] font-bold leading-snug">
          {fase === "antes"
            ? "Mantenimiento programado hoy a las 8:00 p. m. (Colombia)"
            : "Mantenimiento en curso desde las 8:00 p. m. (Colombia)"}
        </p>
        <p className="m-0 mt-1 text-sm leading-snug text-zinc-200">
          {user.full_name ?? user.email}, se hacen cambios fuera del horario laboral.{" "}
          {fase === "antes" ? "A esa hora no podrás realizar cambios." : "En este momento no realices cambios."}
        </p>
      </div>
      <button
        type="button"
        onClick={() => setCerradoEn(fase)}
        aria-label="Cerrar aviso"
        className="-mr-1 -mt-1 grid size-11 shrink-0 place-items-center rounded-xl text-zinc-300 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-white"
      >
        <X className="size-5" aria-hidden="true" />
      </button>
    </div>
  )
}
