import type { ReactNode } from "react"
import { Link, NavLink } from "react-router-dom"
import { ArrowLeft } from "lucide-react"

import { MesaCampana } from "@/components/layout/MesaCampana"
import { PageLayout } from "@/components/layout/PageLayout"
import { useIsMobile } from "@/hooks/use-mobile"
import { cn } from "@/lib/utils"
import { useAuthStore } from "@/store/authStore"

const enlace = ({ isActive }: { isActive: boolean }) =>
  cn(
    "flex h-14 items-center border-b-2 px-1 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-primary",
    isActive ? "border-primary text-zinc-950" : "border-transparent text-zinc-600 hover:text-zinc-950",
  )

/** Marco propio de Financiero: pantalla completa sin el menú de la intranet, en la misma pestaña
 *  (se vuelve con el botón "Intranet"). En teléfono y APK se conserva el marco normal. */
export function FinancieroShell({ children, mainClassName }: { children: ReactNode; mainClassName?: string }) {
  const esMovil = useIsMobile()
  const user = useAuthStore((s) => s.user)

  if (esMovil) {
    return (
      <PageLayout title="Financiero" mainClassName={mainClassName}>
        {children}
      </PageLayout>
    )
  }

  return (
    <div className="flex h-dvh flex-col bg-zinc-100 text-zinc-900">
      <header className="flex h-14 shrink-0 items-center gap-8 border-b border-zinc-200 bg-white px-6">
        <div className="flex items-center gap-3">
          <img src="/zymo-logo.png" alt="Zymo" className="h-9 w-auto" />
          <span className="h-5 w-px bg-zinc-300" aria-hidden="true" />
          <span className="text-base font-bold tracking-tight">Financiero</span>
        </div>
        <nav aria-label="Financiero" className="flex gap-6">
          <NavLink to="/financiero/facturas" className={enlace}>Facturas de proveedores</NavLink>
          {user?.role === "admin" && <NavLink to="/financiero/configuracion" className={enlace}>Configuración</NavLink>}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          <MesaCampana />
          <span className="text-sm text-zinc-600">{user?.full_name}</span>
          <Link
            to="/dashboard"
            className="flex items-center gap-1.5 rounded-md border border-zinc-300 px-3 py-1.5 text-sm font-medium transition-colors hover:bg-zinc-100 focus-visible:outline-2 focus-visible:outline-primary"
          >
            <ArrowLeft className="size-4" aria-hidden="true" />
            Intranet
          </Link>
        </div>
      </header>
      {/* relative: sin él, los textos sr-only (absolutos) estiran la página y sale una segunda barra */}
      <main className={cn("relative", mainClassName ?? "flex-1 overflow-y-auto px-6 py-6")}>{children}</main>
    </div>
  )
}
