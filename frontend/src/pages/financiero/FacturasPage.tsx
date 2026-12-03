import { abrirBlobEnNuevaVentana } from "@/lib/archivos"
import { useState, useMemo, useRef } from "react"
import { Link } from "react-router-dom"
import { Search } from "lucide-react"
import { FinancieroShell } from "@/components/financiero/FinancieroShell"
import { useSolicitudesFinanciero } from "@/hooks/useFinanciero"
import type { EstadoFactura, SolicitudConFactura } from "@/types/financiero"
import { api } from "@/lib/api"
import { VistaFacturacionModal } from "@/components/financiero/VistaFacturacionModal"
import { Combobox } from "@/components/ui/Combobox"
import type { ComboboxOption } from "@/components/ui/Combobox"
import { Button } from "@/components/ui/button"
import { OcSolicitudesPagination } from "@/components/oc/OcSolicitudesPagination"
import { fechaLocal } from "@/lib/fechaLocal"

const POR_PAGINA = 20

const ESTADO_COMPRA: Record<string, string> = {
  aprobada: "Aprobada",
  oc_enviada: "OC enviada",
  oc_en_plataforma: "En plataforma",
  entregada: "Entregada",
  cerrada: "Cerrada",
}

type CampoFecha = "fecha_solicitud" | "fecha_factura"

// ── Tipos de tab ──────────────────────────────────────────────────────────────

type TabKey = "todas" | "sin_factura" | "pendiente" | "validada" | "con_diferencias"

const TABS: { key: TabKey; label: string; descripcion: string }[] = [
  { key: "todas", label: "Todas", descripcion: "Todas las OCs elegibles para facturación." },
  { key: "sin_factura", label: "Sin factura", descripcion: "OC aprobada pero sin factura registrada aún." },
  { key: "pendiente", label: "Sin validar", descripcion: "Factura cargada pero pendiente de validación frente a la OC." },
  { key: "validada", label: "Validadas", descripcion: "Facturas que coinciden con la OC en todos los campos clave." },
  { key: "con_diferencias", label: "Con diferencias", descripcion: "Facturas con campos que no coinciden con la referencia de la OC." },
]

/** Cuenta los ítems de un tab sobre el conjunto ya pre-filtrado por proveedor/plataforma. */
function contarPorTab(base: SolicitudConFactura[], key: TabKey): number {
  if (key === "todas") return base.length
  if (key === "sin_factura") return base.filter((s) => !s.factura_estado).length
  return base.filter((s) => s.factura_estado === key).length
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function formatCOP(value: number | null): string {
  if (value === null) return "—"
  return new Intl.NumberFormat("es-CO", {
    style: "currency",
    currency: "COP",
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  }).format(value)
}

function FacturaEstadoBadge({ estado }: { estado: EstadoFactura | null }) {
  if (!estado) {
    return (
      <span className="inline-block rounded-full px-2.5 py-0.5 text-xs font-medium bg-muted text-muted-foreground">
        Sin factura
      </span>
    )
  }
  const cfg: Record<EstadoFactura, { label: string; className: string }> = {
    pendiente: { label: "Pendiente", className: "bg-yellow-100 text-yellow-700" },
    validada: { label: "Validada", className: "bg-green-100 text-green-700" },
    con_diferencias: { label: "Con diferencias", className: "bg-red-100 text-red-700" },
  }
  const { label, className } = cfg[estado]
  return (
    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${className}`}>
      {label}
    </span>
  )
}

// ── Page ──────────────────────────────────────────────────────────────────────

export function FacturasPage() {
  const { data: solicitudes = [], isLoading } = useSolicitudesFinanciero()
  const [tab, setTab] = useState<TabKey>("todas")
  const [vistaSolicitud, setVistaSolicitud] = useState<SolicitudConFactura | null>(null)
  const [filtroProveedor, setFiltroProveedor] = useState<string | null>(null)
  const [filtroPlataforma, setFiltroPlataforma] = useState<string | null>(null)
  const [filtroArea, setFiltroArea] = useState<string | null>(null)
  const [filtroEstado, setFiltroEstado] = useState<string | null>(null)
  const [campoFecha, setCampoFecha] = useState<CampoFecha>("fecha_solicitud")
  const [desde, setDesde] = useState("")
  const [busqueda, setBusqueda] = useState("")
  const [hasta, setHasta] = useState("")
  const inicioLista = useRef<HTMLDivElement>(null)

  // Opciones únicas para los combobox, derivadas de los datos cargados
  const opcionesProveedor: ComboboxOption[] = useMemo(() => {
    const nombres = new Set<string>()
    for (const s of solicitudes) {
      if (s.proveedor_nombre) nombres.add(s.proveedor_nombre)
    }
    return Array.from(nombres)
      .sort((a, b) => a.localeCompare(b, "es"))
      .map((n) => ({ value: n, label: n }))
  }, [solicitudes])

  const opcionesPlataforma: ComboboxOption[] = useMemo(() => {
    const vals = new Set<string>()
    for (const s of solicitudes) {
      if (s.plataforma) vals.add(s.plataforma)
    }
    return Array.from(vals)
      .sort((a, b) => a.localeCompare(b, "es"))
      .map((p) => ({ value: p, label: p }))
  }, [solicitudes])

  const opcionesArea: ComboboxOption[] = useMemo(() => {
    const vals = new Set<string>()
    for (const s of solicitudes) {
      if (s.area_solicitante) vals.add(s.area_solicitante)
    }
    return Array.from(vals)
      .sort((a, b) => a.localeCompare(b, "es"))
      .map((a) => ({ value: a, label: a }))
  }, [solicitudes])

  const opcionesEstado: ComboboxOption[] = useMemo(
    () =>
      Object.entries(ESTADO_COMPRA)
        .filter(([estado]) => solicitudes.some((s) => s.estado === estado))
        .map(([value, label]) => ({ value, label })),
    [solicitudes],
  )

  // Todo menos el estado de la compra: alimenta los conteos de sus botones
  const sinEstado = useMemo(() => {
    const texto = busqueda.trim().toLowerCase()
    return solicitudes.filter((s) => {
      if (texto && ![s.consecutivo_os, s.numero_oc, s.numero_factura, s.proveedor_nombre, s.descripcion].some((v) => v?.toLowerCase().includes(texto))) return false
      if (filtroProveedor && s.proveedor_nombre !== filtroProveedor) return false
      if (filtroPlataforma && s.plataforma !== filtroPlataforma) return false
      if (filtroArea && s.area_solicitante !== filtroArea) return false
      if (desde || hasta) {
        const fecha = fechaLocal(s[campoFecha])
        if (!fecha || (desde && fecha < desde) || (hasta && fecha > hasta)) return false
      }
      return true
    })
  }, [solicitudes, busqueda, filtroProveedor, filtroPlataforma, filtroArea, campoFecha, desde, hasta])

  const filtradoBase = useMemo(
    () => (filtroEstado ? sinEstado.filter((s) => s.estado === filtroEstado) : sinEstado),
    [sinEstado, filtroEstado],
  )

  // Filtrado final: proveedor + plataforma + tab activo
  const filtradas = useMemo(() => {
    if (tab === "todas") return filtradoBase
    if (tab === "sin_factura") return filtradoBase.filter((s) => !s.factura_estado)
    return filtradoBase.filter((s) => s.factura_estado === tab)
  }, [filtradoBase, tab])

  // La página elegida solo vale para su combinación de filtros; con otra combinación se muestra la 1.
  const claveFiltros = [tab, busqueda, filtroProveedor, filtroPlataforma, filtroArea, filtroEstado, campoFecha, desde, hasta].join("|")
  const [paginacion, setPaginacion] = useState({ clave: claveFiltros, pagina: 1 })
  const totalPaginas = Math.max(1, Math.ceil(filtradas.length / POR_PAGINA))
  const pagina = paginacion.clave === claveFiltros ? Math.min(paginacion.pagina, totalPaginas) : 1
  const visibles = filtradas.slice((pagina - 1) * POR_PAGINA, pagina * POR_PAGINA)

  function irAPagina(n: number) {
    setPaginacion({ clave: claveFiltros, pagina: n })
    inicioLista.current?.scrollIntoView({ block: "start" })
  }

  const hayFiltrosActivos =
    filtroProveedor !== null || filtroPlataforma !== null || filtroArea !== null || filtroEstado !== null || busqueda !== "" || desde !== "" || hasta !== ""

  function limpiarFiltros() {
    setFiltroProveedor(null)
    setFiltroPlataforma(null)
    setFiltroArea(null)
    setFiltroEstado(null)
    setBusqueda("")
    setDesde("")
    setHasta("")
  }

  const campo = "flex min-w-0 flex-col gap-1.5 text-xs font-medium text-zinc-600"
  const control = "h-10 w-full rounded-md border border-zinc-300 bg-white px-3 text-sm text-zinc-900 focus:outline-none focus:ring-2 focus:ring-ring"

  return (
    <>
      {vistaSolicitud && (
        <VistaFacturacionModal open onClose={() => setVistaSolicitud(null)} solicitud={vistaSolicitud} factura={null} />
      )}
      <FinancieroShell mainClassName="flex-1 overflow-y-auto px-4 py-4 md:px-6 md:py-6">
        <div className="mx-auto flex max-w-[1400px] flex-col gap-4 md:flex-row md:items-start md:gap-6">
          {/* Colas de factura */}
          <nav aria-label="Estado de la factura" className="flex gap-1 overflow-x-auto md:sticky md:top-0 md:w-56 md:shrink-0 md:flex-col">
            <h2 className="hidden px-3 pb-2 text-sm font-bold md:block">Factura</h2>
            {TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                aria-pressed={tab === t.key}
                onClick={() => setTab(t.key)}
                className={`flex shrink-0 items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-primary ${
                  tab === t.key ? "bg-primary text-primary-foreground" : "text-zinc-700 hover:bg-white"
                }`}
              >
                {t.label}
                <span className="font-mono text-xs tabular-nums">{contarPorTab(filtradoBase, t.key)}</span>
              </button>
            ))}
          </nav>

          <div className="min-w-0 flex-1 space-y-4">
            <section aria-label="Filtros" className="space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
              <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Estado de la compra">
                <span className="mr-1 text-sm font-bold">Estado de la compra</span>
                {[{ value: null, label: "Todos" }, ...opcionesEstado].map((o) => {
                  const valor = o.value as string | null
                  const activo = filtroEstado === valor
                  const total = valor ? sinEstado.filter((s) => s.estado === valor).length : sinEstado.length
                  return (
                    <button
                      key={valor ?? "todos"}
                      type="button"
                      aria-pressed={activo}
                      onClick={() => setFiltroEstado(valor)}
                      className={`flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-primary ${
                        activo ? "border-zinc-950 bg-zinc-950 text-white" : "border-zinc-300 text-zinc-700 hover:border-zinc-500"
                      }`}
                    >
                      {o.label}
                      <span className="font-mono text-xs tabular-nums">{total}</span>
                    </button>
                  )
                })}
              </div>

              <label className="relative block">
                <span className="sr-only">Buscar</span>
                <Search className="pointer-events-none absolute left-3 top-3 size-4 text-zinc-500" aria-hidden="true" />
                <input
                  type="search"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="Buscar por OS, OC, factura, proveedor o descripción"
                  className={`${control} pl-9`}
                />
              </label>

              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <div className={campo}>
                  Proveedor
                  <Combobox options={opcionesProveedor} value={filtroProveedor} onChange={(v) => setFiltroProveedor(v as string | null)} placeholder="Todos" />
                </div>
                <div className={campo}>
                  Plataforma
                  <Combobox options={opcionesPlataforma} value={filtroPlataforma} onChange={(v) => setFiltroPlataforma(v as string | null)} placeholder="Todas" />
                </div>
                <div className={campo}>
                  Área
                  <Combobox options={opcionesArea} value={filtroArea} onChange={(v) => setFiltroArea(v as string | null)} placeholder="Todas" />
                </div>
                <label className={campo}>
                  Filtrar por fecha de
                  <select value={campoFecha} onChange={(e) => setCampoFecha(e.target.value as CampoFecha)} className={control}>
                    <option value="fecha_solicitud">Solicitud</option>
                    <option value="fecha_factura">Factura</option>
                  </select>
                </label>
                <label className={campo}>
                  Desde
                  <input type="date" value={desde} max={hasta || undefined} onChange={(e) => setDesde(e.target.value)} className={control} />
                </label>
                <label className={campo}>
                  Hasta
                  <input type="date" value={hasta} min={desde || undefined} onChange={(e) => setHasta(e.target.value)} className={control} />
                </label>
              </div>
            </section>

            <div ref={inicioLista} className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-sm text-zinc-600" role="status">
                <span className="font-mono font-bold text-zinc-950">{filtradas.length}</span>{" "}
                {filtradas.length === 1 ? "registro" : "registros"} · {TABS.find((t) => t.key === tab)?.descripcion}
              </p>
              {hayFiltrosActivos && (
                <button type="button" onClick={limpiarFiltros} className="text-sm font-medium text-primary underline-offset-4 hover:underline">
                  Limpiar filtros
                </button>
              )}
            </div>

            {isLoading && <p className="py-20 text-center text-sm text-zinc-600">Cargando facturas…</p>}

            {!isLoading && filtradas.length === 0 && (
              <p className="rounded-xl border border-dashed border-zinc-300 bg-white py-16 text-center text-sm text-zinc-600">
                Ningún registro cumple estos filtros.
              </p>
            )}

            {!isLoading && filtradas.length > 0 && (
              <>
                <ul className="animate-in fade-in divide-y divide-zinc-200 overflow-hidden rounded-xl border border-zinc-200 bg-white duration-300">
                  {visibles.map((s) => (
                    <FacturaFila key={s.solicitud_id} solicitud={s} onVistaFacturacion={() => setVistaSolicitud(s)} />
                  ))}
                </ul>
                <OcSolicitudesPagination currentPage={pagina} totalItems={filtradas.length} pageSize={POR_PAGINA} onPageChange={irAPagina} />
              </>
            )}
          </div>
        </div>
      </FinancieroShell>
    </>
  )
}

// ── Fila ──────────────────────────────────────────────────────────────────────

function FacturaFila({ solicitud: s, onVistaFacturacion }: { solicitud: SolicitudConFactura; onVistaFacturacion: () => void }) {
  async function verProforma() {
    const resp = await api.get(`/api/financiero/facturas/${s.solicitud_id}/proforma`, { responseType: "blob" })
    await abrirBlobEnNuevaVentana(resp.data as Blob, "proforma")
  }

  return (
    <li className="grid gap-3 px-4 py-3.5 transition-colors hover:bg-zinc-50 lg:grid-cols-[minmax(0,1fr)_9rem_8rem_auto] lg:items-center">
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-zinc-600">
          <span className="font-mono font-bold text-primary">{s.consecutivo_os ?? "—"}</span>
          {s.numero_oc && <span className="font-mono">{s.numero_oc}</span>}
          <span>{s.empresa_compra_nombre ?? s.plataforma}</span>
        </p>
        <Link to={`/financiero/facturas/${s.solicitud_id}`} className="block truncate text-sm font-semibold text-zinc-950 underline-offset-4 hover:underline">
          {s.descripcion ?? "Sin descripción"}
        </Link>
        <p className="truncate text-xs text-zinc-600">
          {[s.proveedor_nombre, s.area_solicitante, s.condicion, s.forma_pago].filter((v) => v?.trim()).join(" · ")}
        </p>
        {(s.tiene_proforma || s.observaciones_seguimiento?.trim()) && (
          <p className="mt-1 flex flex-wrap gap-3 text-xs font-medium text-amber-800">
            {s.tiene_proforma && (s.proforma_path
              ? <button type="button" onClick={() => void verProforma()} className="underline underline-offset-2">Anticipo: ver proforma</button>
              : <span>Anticipo: proforma pendiente de subir por compras</span>)}
            {s.observaciones_seguimiento?.trim() && <span>Tiene bitácora</span>}
          </p>
        )}
      </div>
      <div className="flex items-center gap-2 lg:flex-col lg:items-start lg:gap-1">
        <FacturaEstadoBadge estado={s.factura_estado} />
        <span className="text-xs text-zinc-600">Compra: {ESTADO_COMPRA[s.estado] ?? s.estado}</span>
      </div>
      <p className="font-mono text-sm font-semibold tabular-nums lg:text-right">
        <span className="sr-only">Valor aprobado </span>
        {formatCOP(s.valor_aprobado)}
      </p>
      <div className="flex gap-2 lg:justify-end">
        <Button type="button" variant="ghost" size="sm" onClick={onVistaFacturacion}>Vista facturación</Button>
        <Button variant="outline" size="sm" asChild>
          <Link to={`/financiero/facturas/${s.solicitud_id}`}>Ver detalle</Link>
        </Button>
      </div>
    </li>
  )
}
