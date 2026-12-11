import { useEffect, useRef, useState } from "react"
import { Wrench } from "lucide-react"
import { useAuthStore } from "@/store/authStore"

// ponytail: aviso puntual con fechas fijas; se borra este archivo cuando pase el mantenimiento.
const INICIO = Date.parse("2026-12-11T10:00:00-05:00")
const VENCE = Date.parse("2026-12-11T11:00:00-05:00")

const leido = (clave: string) => {
  try {
    return localStorage.getItem(clave) === "1"
  } catch {
    return false
  }
}

export function AvisoMantenimiento() {
  const user = useAuthStore((s) => s.user)
  const [ahora, setAhora] = useState(() => Date.now())
  const [cerrada, setCerrada] = useState("")

  useEffect(() => {
    const id = window.setInterval(() => setAhora(Date.now()), 5_000)
    return () => window.clearInterval(id)
  }, [])

  const fase = ahora < INICIO ? "antes" : "durante"
  // El aviso previo se confirma una vez por persona; al llegar la hora vuelve como bloqueo.
  const clave = `aviso-mnt-2026-12-11:${user?.id}:${fase}`
  // Durante la ventana es un bloqueo: no se puede cerrar y se quita solo al vencer.
  if (!user || ahora >= VENCE || (fase === "antes" && (cerrada === clave || leido(clave)))) return null

  const cerrar = () => {
    try {
      localStorage.setItem(clave, "1")
    } catch {
      // sin almacenamiento: solo se cierra en esta pantalla
    }
    setCerrada(clave)
  }

  return <Cuadro key={clave} nombre={user.full_name ?? user.email} antes={fase === "antes"} alCerrar={cerrar} />
}

function Cuadro({ nombre, antes, alCerrar }: { nombre: string; antes: boolean; alCerrar: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const [entiendo, setEntiendo] = useState(false)

  useEffect(() => {
    if (ref.current && !ref.current.open) ref.current.showModal()
  }, [])

  return (
    <dialog
      ref={ref}
      onCancel={(e) => e.preventDefault()}
      onKeyDown={(e) => e.key === "Escape" && e.preventDefault()}
      onClose={(e) => !antes && e.currentTarget.showModal()}
      aria-labelledby="aviso-mnt-titulo"
      aria-describedby="aviso-mnt-texto"
      className="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-3xl border-0 bg-white p-0 text-[#18181B] shadow-[0_24px_64px_rgba(0,0,0,0.35)] backdrop:bg-black/60 animate-in fade-in zoom-in-95 duration-300 motion-reduce:animate-none"
    >
      <div className="bg-[#18181B] px-6 py-7 text-white sm:px-10">
        <span className="mx-auto grid size-16 place-items-center rounded-2xl bg-[#C3182A]">
          <Wrench className="size-8" aria-hidden="true" />
        </span>
        <h2 id="aviso-mnt-titulo" className="m-0 mt-5 text-balance text-center text-2xl font-bold leading-tight sm:text-3xl">
          {antes ? "Hoy a las 10:00 a. m. se bloqueará el servicio durante 1 hora" : "Servicio bloqueado de 10:00 a 11:00 a. m."}
        </h2>
      </div>
      <div className="px-6 pb-6 sm:px-10 sm:pb-9">
        <p id="aviso-mnt-texto" className="m-0 mt-6 text-center text-lg leading-relaxed sm:text-xl">
          <strong>{nombre}</strong>, vamos a trasladar el nuevo servidor al rack.{" "}
          {antes ? "Guarda tu trabajo antes de esa hora." : "En este momento no realices cambios."}
        </p>
        {antes && (
          <>
            <label className="mt-7 flex min-h-14 cursor-pointer items-center gap-4 rounded-2xl border-2 border-zinc-300 px-5 py-3 text-lg font-semibold transition-colors has-[:checked]:border-[#18181B] has-[:checked]:bg-zinc-100">
              <input
                type="checkbox"
                checked={entiendo}
                onChange={(e) => setEntiendo(e.target.checked)}
                className="size-6 shrink-0 cursor-pointer accent-[#C3182A]"
              />
              He leído y entiendo
            </label>
            <button
              type="button"
              disabled={!entiendo}
              onClick={alCerrar}
              className="mt-4 min-h-14 w-full rounded-2xl bg-[#18181B] px-5 text-lg font-semibold text-white transition-[transform,background-color] active:scale-[0.99] disabled:cursor-not-allowed disabled:bg-zinc-200 disabled:text-zinc-600"
            >
              Cerrar anuncio
            </button>
          </>
        )}
      </div>
    </dialog>
  )
}
