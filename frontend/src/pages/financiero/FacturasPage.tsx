import { abrirBlobEnNuevaVentana } from "@/lib/archivos"
import { useState, useMemo, useRef } from "react"
import { Link } from "react-router-dom"
import { ChevronDown, Search, SlidersHorizontal } from "lucide-react"
import { FinancieroShell } from "@/components/financiero/FinancieroShell"
import { useSolicitudesFinanciero } from "@/hooks/useFinanciero"
import type { EstadoFactura, SolicitudConFactura } from "@/types/financiero"
import { api } from "@/lib/api"
import { VistaFacturacionModal } from "@/components/financiero/VistaFacturacionModal"
import { Combobox } from "@/components/ui/Combobox"
import type { ComboboxOption } from "@/components/ui/Combobox"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { OcSolicitudesPagination } from "@/components/oc/OcSolicitudesPagination"
import { fechaCorta, fechaLocal } from "@/lib/fechaLocal"
import { useEstadoSesion } from "@/lib/useEstadoSesion"

const POR_PAGINA = 20

/** Estado de la compra (OC), distinto del estado de la factura que van en las pestañas. */
const ESTADO_COMPRA: Record<string, string> = {
  aprobada: "Aprobada",
  oc_enviada: "OC enviada",
  oc_en_plataforma: "En plataforma",
  entregada: "Entregada",
  cerrada: "Cerrada",
  cancelada: "Cancelada",
}

// Etiqueta arriba y controles del mismo alto y borde que el Combobox: la fila de filtros queda alineada.
const CAMPO = "flex min-w-0 flex-col gap-1.5 text-xs font-medium text-muted-foreground"
const CONTROL = "h-[38px] w-full rounded-lg border border-gray-200 bg-white px-3 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

type CampoFecha = "fecha_solicitud" | "fecha_factura"

// ── Tipos de tab ──────────────────────────────────────────────────────────────

type TabKey = "todas" | "sin_factura" | "pendiente" | "validada" | "con_diferencias"

const TABS: { key: TabKey; label: string; descripcion: string }[] = [
  { key: "todas", label: "Todas", descripcion: "Todas las OCs elegibles para facturación." },
  { key: "pendiente", label: "Pendiente", descripcion: "Factura cargada pero pendiente de validación frente a la OC." },
  { key: "sin_factura", label: "Sin factura", descripcion: "OC aprobada pero sin factura registrada aún." },
  { key: "validada", label: "Validadas", descripcion: "Facturas que coinciden con la OC en todos los campos clave." },
  { key: "con_diferencias", label: "Con diferencias", descripcion: "Facturas con campos que no coinciden con la referencia de la OC." },
]

/** Registros de una pestaña sobre el conjunto ya filtrado; también da su conteo. */
function filtrarPorTab(base: SolicitudConFactura[], key: TabKey): SolicitudConFactura[] {
  if (key === "todas") return base
  if (key === "sin_factura") return base.filter((s) => !s.factura_estado)
  return base.filter((s) => s.factura_estado === key)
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
  const [tab, setTab] = useEstadoSesion<TabKey>("fin.facturas.tab", "todas")
  const [vistaSolicitud, setVistaSolicitud] = useState<SolicitudConFactura | null>(null)
  const [filtroProveedor, setFiltroProveedor] = useEstadoSesion<string | null>("fin.facturas.filtroProveedor", null)
  const [filtroPlataforma, setFiltroPlataforma] = useEstadoSesion<string | null>("fin.facturas.filtroPlataforma", null)
  const [filtroArea, setFiltroArea] = useEstadoSesion<string | null>("fin.facturas.filtroArea", null)
  const [filtroCompra, setFiltroCompra] = useEstadoSesion("fin.facturas.filtroCompra", "")
  const [filtroAnticipo, setFiltroAnticipo] = useEstadoSesion<"" | "con" | "sin">("fin.facturas.filtroAnticipo", "")
  const [busqueda, setBusqueda] = useEstadoSesion("fin.facturas.busqueda", "")
  const [filtrosAbiertos, setFiltrosAbiertos] = useEstadoSesion("fin.facturas.filtrosAbiertos", false)
  const [campoFecha, setCampoFecha] = useEstadoSesion<CampoFecha>("fin.facturas.campoFecha", "fecha_solicitud")
  const [desde, setDesde] = useEstadoSesion("fin.facturas.desde", "")
  const [hasta, setHasta] = useEstadoSesion("fin.facturas.hasta", "")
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

  // Todos los filtros salvo las pestañas — alimenta los conteos de cada pestaña
  const filtradoBase = useMemo(() => {
    const texto = busqueda.trim().toLowerCase()
    return solicitudes.filter((s) => {
        if (filtroCompra && s.estado !== filtroCompra) return false
        if (filtroAnticipo && Boolean(s.tiene_proforma) !== (filtroAnticipo === "con")) return false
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
  }, [solicitudes, filtroCompra, filtroAnticipo, busqueda, filtroProveedor, filtroPlataforma, filtroArea, campoFecha, desde, hasta])

  // Estados de compra presentes en los datos, con cuántas hay de cada uno
  const opcionesCompra = useMemo(
    () =>
      Object.entries(ESTADO_COMPRA)
        .map(([value, label]) => ({ value, label, total: solicitudes.filter((s) => s.estado === value).length }))
        .filter((o) => o.total > 0),
    [solicitudes],
  )

  // Filtrado final: pestaña activa
  const filtradas = useMemo(() => filtrarPorTab(filtradoBase, tab), [filtradoBase, tab])

  // La página elegida solo vale para su combinación de filtros; con otra combinación se muestra la 1.
  const claveFiltros = [tab, filtroCompra, filtroAnticipo, busqueda, filtroProveedor, filtroPlataforma, filtroArea, campoFecha, desde, hasta].join("|")
  const [paginacion, setPaginacion] = useEstadoSesion("fin.facturas.paginacion", { clave: claveFiltros, pagina: 1 })
  const totalPaginas = Math.max(1, Math.ceil(filtradas.length / POR_PAGINA))
  const pagina = paginacion.clave === claveFiltros ? Math.min(paginacion.pagina, totalPaginas) : 1
  const visibles = filtradas.slice((pagina - 1) * POR_PAGINA, pagina * POR_PAGINA)

  function irAPagina(n: number) {
    setPaginacion({ clave: claveFiltros, pagina: n })
    inicioLista.current?.scrollIntoView({ block: "start" })
  }

  const hayFiltrosActivos =
    filtroCompra !== "" || filtroAnticipo !== "" || busqueda !== "" || filtroProveedor !== null || filtroPlataforma !== null || filtroArea !== null || desde !== "" || hasta !== ""

  // Cuántos filtros del panel hay puestos: con el panel cerrado es la única pista de que la lista está recortada
  const filtrosPuestos = [filtroCompra, filtroAnticipo, filtroProveedor, filtroPlataforma, filtroArea, desde || hasta].filter(Boolean).length

  function limpiarFiltros() {
    setFiltroCompra("")
    setFiltroAnticipo("")
    setBusqueda("")
    setFiltroProveedor(null)
    setFiltroPlataforma(null)
    setFiltroArea(null)
    setDesde("")
    setHasta("")
  }

  return (
    <>
      {vistaSolicitud && (
        <VistaFacturacionModal
          open
          onClose={() => setVistaSolicitud(null)}
          solicitud={vistaSolicitud}
          factura={null}
        />
      )}
      <FinancieroShell>
        <div className="mx-auto max-w-[1400px]">
          {/* Header — "← Volver" ya no aplica: /financiero redirige a esta misma lista */}
          <div className="mb-5">
            <h1 className="text-xl font-bold text-foreground">Facturas de Proveedores</h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              OCs elegibles para facturación
            </p>
          </div>

          {/* Buscador siempre a mano; el resto de filtros, plegado por defecto. Cada criterio una sola vez */}
          <div className="mb-5 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <label className="min-w-[220px] flex-1">
                <span className="sr-only">Buscar</span>
              <span className="relative block">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                <input
                  type="search"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="OS, OC, factura, proveedor o descripción…"
                  autoComplete="off"
                  className={`${CONTROL} pl-9`}
                />
              </span>
              </label>
              <Button
                type="button"
                variant="outline"
                aria-expanded={filtrosAbiertos}
                aria-controls="fin-filtros"
                onClick={() => setFiltrosAbiertos((v) => !v)}
                className="h-[38px] gap-2 bg-card"
              >
                <SlidersHorizontal className="size-4" aria-hidden="true" />
                Filtros
                {filtrosPuestos > 0 && (
                  <span className="rounded-full bg-primary px-1.5 py-0.5 font-mono text-[10px] font-medium leading-none text-primary-foreground">
                    {filtrosPuestos}
                  </span>
                )}
                <ChevronDown className={`size-4 transition-transform ${filtrosAbiertos ? "rotate-180" : ""}`} aria-hidden="true" />
              </Button>
              {hayFiltrosActivos && (
                <Button type="button" variant="ghost" size="sm" onClick={limpiarFiltros} className="text-xs font-medium text-primary hover:text-primary/70">
                  Limpiar filtros
                </Button>
              )}
            </div>
            {filtrosAbiertos && (
              <div id="fin-filtros" className="animate-in fade-in slide-in-from-top-1 grid grid-cols-2 items-end gap-3 rounded-xl border border-border bg-card p-4 duration-200 lg:grid-cols-4">
              <label className={`${CAMPO} col-span-2 sm:col-span-1`}>
                <span className="font-semibold text-foreground">Estado de la compra</span>
                <select
                  value={filtroCompra}
                  onChange={(e) => setFiltroCompra(e.target.value)}
                  className={`${CONTROL} ${filtroCompra ? "border-primary font-medium" : ""}`}
                >
                  <option value="">Todos los estados</option>
                  {opcionesCompra.map((o) => (
                    <option key={o.value} value={o.value}>{o.label} ({o.total})</option>
                  ))}
                </select>
              </label>
              <label className={`${CAMPO} col-span-2 sm:col-span-1`}>
                <span className="font-semibold text-foreground">Anticipo</span>
                <select
                  value={filtroAnticipo}
                  onChange={(e) => setFiltroAnticipo(e.target.value as "" | "con" | "sin")}
                  className={`${CONTROL} ${filtroAnticipo ? "border-primary font-medium" : ""}`}
                >
                  <option value="">Todas</option>
                  <option value="con">Con anticipo ({solicitudes.filter((s) => s.tiene_proforma).length})</option>
                  <option value="sin">Sin anticipo ({solicitudes.filter((s) => !s.tiene_proforma).length})</option>
                </select>
              </label>
              <label className={`${CAMPO} col-span-2 sm:col-span-1`}>
                Proveedor
                <Combobox
                  options={opcionesProveedor}
                  value={filtroProveedor}
                  onChange={(v) => setFiltroProveedor(v as string | null)}
                  placeholder="Todos los proveedores"
                />
              </label>
              <label className={CAMPO}>
                Plataforma
                <Combobox
                  options={opcionesPlataforma}
                  value={filtroPlataforma}
                  onChange={(v) => setFiltroPlataforma(v as string | null)}
                  placeholder="Todas"
                />
              </label>
              <label className={CAMPO}>
                Área
                <Combobox
                  options={opcionesArea}
                  value={filtroArea}
                  onChange={(v) => setFiltroArea(v as string | null)}
                  placeholder="Todas"
                />
              </label>
              <label className={CAMPO}>
                Filtrar fecha de
                <select value={campoFecha} onChange={(e) => setCampoFecha(e.target.value as CampoFecha)} className={CONTROL}>
                  <option value="fecha_solicitud">Solicitud</option>
                  <option value="fecha_factura">Factura</option>
                </select>
              </label>
              <label className={CAMPO}>
                Desde
                <Input type="date" value={desde} max={hasta || undefined} onChange={(e) => setDesde(e.target.value)} className="h-[38px] rounded-lg border-gray-200 bg-white text-sm" />
              </label>
              <label className={CAMPO}>
                Hasta
                <Input type="date" value={hasta} min={desde || undefined} onChange={(e) => setHasta(e.target.value)} className="h-[38px] rounded-lg border-gray-200 bg-white text-sm" />
              </label>
              </div>
            )}
          </div>

          {/* Tabs: estado de la factura */}
          <div ref={inicioLista} className="scroll-mt-4" />
          <p className="mb-1 text-xs font-semibold text-foreground">Estado de la factura</p>
          <div role="tablist" aria-label="Estado de la factura" className="flex flex-wrap gap-x-1 border-b border-border">
            {TABS.map((t) => {
              const conteo = filtrarPorTab(filtradoBase, t.key).length
              return (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={tab === t.key}
                  onClick={() => setTab(t.key)}
                  className={`flex shrink-0 items-center gap-1.5 px-4 py-2 text-sm font-medium border-b-2 transition-colors focus-visible:outline-2 focus-visible:outline-primary ${
                    tab === t.key
                      ? "border-primary text-primary"
                      : "border-transparent text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {t.label}
                  <span
                    className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-medium leading-none tabular-nums ${
                      tab === t.key
                        ? "bg-primary/10 text-primary"
                        : "bg-muted text-muted-foreground"
                    }`}
                  >
                    {conteo}
                  </span>
                </button>
              )
            })}
          </div>
          {/* Descripción de la tab activa + total */}
          <p className="text-xs text-muted-foreground mt-2 mb-5" role="status">
            <span className="font-mono font-medium text-foreground">{filtradas.length}</span>{" "}
            {filtradas.length === 1 ? "registro" : "registros"} · {TABS.find((t) => t.key === tab)?.descripcion}
          </p>

          {/* Loading */}
          {isLoading && (
            <div className="flex items-center justify-center py-24 text-muted-foreground text-sm">
              <svg aria-hidden="true" className="animate-spin h-5 w-5 mr-2 text-primary" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
              Cargando facturas…
            </div>
          )}

          {/* Empty */}
          {!isLoading && filtradas.length === 0 && (
            <div className="flex flex-col items-center justify-center py-24 text-muted-foreground">
              <svg aria-hidden="true" className="w-12 h-12 mb-3 text-border" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M4 4a2 2 0 0 1 2-2h4.586A2 2 0 0 1 12 2.586L15.414 6A2 2 0 0 1 16 7.414V16a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4Z" clipRule="evenodd" />
              </svg>
              <p className="text-sm">No hay facturas en esta categoría</p>
            </div>
          )}

          {/* Lista */}
          {!isLoading && filtradas.length > 0 && (
            <div className="space-y-3">
              {visibles.map((s) => (
                <FacturaCard key={s.solicitud_id} solicitud={s} onVistaFacturacion={() => setVistaSolicitud(s)} />
              ))}
              <OcSolicitudesPagination
                currentPage={pagina}
                totalItems={filtradas.length}
                pageSize={POR_PAGINA}
                onPageChange={irAPagina}
              />
            </div>
          )}
        </div>
      </FinancieroShell>
    </>
  )
}

// ── Tarjeta ───────────────────────────────────────────────────────────────────

function FacturaCard({
  solicitud: s,
  onVistaFacturacion,
}: {
  solicitud: SolicitudConFactura
  onVistaFacturacion: () => void
}) {
  return (
    <div className="bg-card rounded-xl border border-border shadow-sm overflow-hidden hover:shadow-md transition-shadow">
      <div className="p-5">
        <div className="flex items-start justify-between gap-4">
          {/* Left — info principal */}
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 mb-1 flex-wrap">
              <span className="font-mono text-xs font-medium text-primary">
                {s.consecutivo_os ?? "—"}
              </span>
              {(s.empresa_compra_nombre || s.plataforma) && (
                <span
                  className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-[10px] font-semibold text-slate-700 uppercase tracking-wide border border-slate-200"
                  title="Empresa / plataforma de la compra"
                >
                  {s.empresa_compra_nombre ?? s.plataforma}
                </span>
              )}
              <FacturaEstadoBadge estado={s.factura_estado} />
              <span className="text-xs text-muted-foreground">
                Compra: <span className={`font-medium ${s.estado === "cancelada" ? "text-red-600" : "text-foreground"}`}>{ESTADO_COMPRA[s.estado] ?? s.estado}</span>
              </span>
            </div>
            <p className="text-sm font-semibold text-foreground truncate">
              {s.descripcion ?? "Sin descripción"}
            </p>
            <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
              {s.fecha_solicitud && (
                <span>Solicitud: <span className="font-mono font-medium text-foreground">{fechaCorta(s.fecha_solicitud)}</span></span>
              )}
              {s.fecha_factura && (
                <span>Factura: <span className="font-mono font-medium text-foreground">{fechaCorta(s.fecha_factura)}</span></span>
              )}
              {s.proveedor_nombre && (
                <span>Proveedor: <span className="text-foreground">{s.proveedor_nombre}</span></span>
              )}
              {s.area_solicitante && (
                <span>Área: <span className="text-foreground">{s.area_solicitante}</span></span>
              )}
              {s.condicion && String(s.condicion).trim() !== "" && (
                <span>Condición: <span className="text-foreground">{s.condicion}</span></span>
              )}
              {s.numero_oc && (
                <span>OC: <span className="text-foreground font-mono">{s.numero_oc}</span></span>
              )}
              {s.forma_pago && (
                <span>Pago: <span className="text-foreground">{s.forma_pago}</span></span>
              )}
              {s.tiene_proforma && (
                <span className="inline-flex items-center gap-1 rounded-full bg-yellow-100 px-2 py-0.5 text-[10px] font-bold text-yellow-700 uppercase tracking-wide">
                  Anticipo
                </span>
              )}
              {s.observaciones_seguimiento && String(s.observaciones_seguimiento).trim() !== "" && (
                <span
                  className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800 border border-amber-100"
                  title="Hay notas en la bitácora financiera"
                >
                  Bitácora
                </span>
              )}
            </div>
            {/* Botón proforma */}
            {s.tiene_proforma && s.proforma_path && (
              <button
                type="button"
                onClick={async (e) => {
                  e.stopPropagation()
                  const resp = await api.get(
                    `/api/financiero/facturas/${s.solicitud_id}/proforma`,
                    { responseType: "blob" }
                  )
                  await abrirBlobEnNuevaVentana(resp.data as Blob, "proforma")
                }}
                className="mt-2 flex items-center gap-1.5 text-xs font-medium text-yellow-700 underline hover:text-yellow-900"
              >
                <svg aria-hidden="true" className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                  <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.477 0 8.268 2.943 9.542 7-1.274 4.057-5.065 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                </svg>
                Ver proforma
              </button>
            )}
            {s.tiene_proforma && !s.proforma_path && (
              <p className="mt-1 text-[10px] italic text-yellow-600">Proforma pendiente de subir por compras</p>
            )}
          </div>

          {/* Center — valor */}
          <div className="shrink-0 text-right hidden sm:block">
            <p className="text-xs text-muted-foreground">Valor aprobado</p>
            <p className="font-mono text-sm font-medium tabular-nums text-foreground">{formatCOP(s.valor_aprobado)}</p>
          </div>

          {/* Right — acciones */}
          <div className="shrink-0 flex flex-col sm:flex-row gap-2 items-stretch sm:items-center">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={(e) => {
                e.stopPropagation()
                onVistaFacturacion()
              }}
            >
              Vista facturación
            </Button>
            <Button
              asChild
              variant="ghost"
              size="sm"
              className="text-primary hover:text-primary hover:bg-primary/10"
            >
              <Link to={`/financiero/facturas/${s.solicitud_id}`}>Ver detalle</Link>
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}
