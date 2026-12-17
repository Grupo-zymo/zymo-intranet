import { type ChangeEvent, useId, useState } from "react"
import { Link } from "react-router-dom"
import {
  useAceptarModificacion,
  useModificacionesPendientes,
  useRechazarModificacion,
  useSolicitarModificacion,
  type SolicitarModificacionPayload,
} from "@/hooks/useOC"
import { getApiError } from "@/hooks/useUsers"
import { FormFieldCOP } from "@/components/forms/FormFieldCOP"
import { canApproveOC } from "@/lib/permissions"
import { formatCOP } from "@/lib/formatters"
import { formatFechaHora, formatFechaRelativa } from "@/lib/dates"
import {
  recalcLineFromCantVu,
  recalcUnitarioFromCantVt,
  roundCOP,
  subtotalFromItems,
} from "@/lib/ocValoresCalculo"
import { useAuthStore } from "@/store/authStore"
import type {
  CampoModificable,
  CotizacionProveedor,
  ItemCotizacion,
  ModificacionOC,
  SolicitudOC,
} from "@/types/oc"

const ETIQUETA_CAMPO: Record<CampoModificable, string> = {
  proveedor_nombre: "Proveedor",
  proveedor_nit: "NIT",
  proveedor_email: "Correo del proveedor",
  numero_cotizacion_proveedor: "N.º cotización",
  valor_antes_iva: "Valor antes de IVA",
  valor_iva: "IVA",
  valor_total: "Valor total",
  forma_pago: "Forma de pago",
  plazo_entrega: "Plazo de entrega",
  observaciones: "Observaciones de la cotización",
  items: "Ítems",
}

const CAMPOS_DINERO: CampoModificable[] = ["valor_antes_iva", "valor_iva", "valor_total"]

function camposDe(m: ModificacionOC): CampoModificable[] {
  return (Object.keys(m.cambios) as CampoModificable[]).filter((c) => c in ETIQUETA_CAMPO)
}

const INPUT = "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-300"

// ── Valor de un campo (antes / después) ───────────────────────────────────────

function ValorCampo({ campo, valor }: { campo: CampoModificable; valor: unknown }) {
  if (campo === "items") {
    const items = Array.isArray(valor) ? (valor as ItemCotizacion[]) : []
    if (items.length === 0) return <span className="text-muted-foreground">—</span>
    return (
      <ul className="m-0 list-none space-y-0.5 p-0">
        {items.map((it, i) => (
          <li key={i}>
            {it.descripcion || "Sin descripción"}
            <span className="text-muted-foreground"> × </span>
            <span className="font-mono tabular-nums">{it.cantidad ?? "—"}</span>
            <span className="text-muted-foreground"> @ </span>
            <span className="font-mono tabular-nums">{formatCOP(it.valor_unitario ?? null)}</span>
          </li>
        ))}
      </ul>
    )
  }
  if (CAMPOS_DINERO.includes(campo)) {
    return <span className="font-mono tabular-nums">{typeof valor === "number" ? formatCOP(valor) : "—"}</span>
  }
  const texto = valor == null ? "" : String(valor).trim()
  return texto ? <span className="whitespace-pre-wrap break-words">{texto}</span> : <span className="text-muted-foreground">—</span>
}

function TablaCambios({ modificacion }: { modificacion: ModificacionOC }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-indigo-100 bg-card">
      <table className="min-w-full text-xs">
        <thead className="bg-indigo-50/60">
          <tr>
            <th scope="col" className="px-3 py-2 text-left font-medium text-muted-foreground">Campo</th>
            <th scope="col" className="px-3 py-2 text-left font-medium text-muted-foreground">Antes</th>
            <th scope="col" className="px-3 py-2 text-left font-medium text-indigo-700">Después</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-indigo-50">
          {camposDe(modificacion).map((campo) => {
            const c = modificacion.cambios[campo]
            return (
              <tr key={campo} className="align-top">
                <th scope="row" className="px-3 py-2 text-left font-medium text-foreground whitespace-nowrap">
                  {ETIQUETA_CAMPO[campo]}
                </th>
                <td className="px-3 py-2 text-muted-foreground line-through decoration-muted-foreground/40">
                  <ValorCampo campo={campo} valor={c?.antes} />
                </td>
                <td className="px-3 py-2 font-medium text-foreground">
                  <ValorCampo campo={campo} valor={c?.despues} />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// ── Aviso en el detalle de la compra (y decisión de quien aprueba) ────────────

export function ModificacionPendienteBanner({
  modificacion: m,
  estadoSolicitud,
  esAprobador,
}: {
  modificacion: ModificacionOC
  estadoSolicitud: string
  esAprobador: boolean
}) {
  const aceptar = useAceptarModificacion()
  const rechazar = useRechazarModificacion()
  const [modo, setModo] = useState<"idle" | "aceptar" | "rechazar">("idle")
  const [observacion, setObservacion] = useState("")
  const nuevoTotal = m.cambios.valor_total?.despues
  const pideValorAprobado = !!m.cambios.valor_total && estadoSolicitud !== "pendiente_aprobacion"
  const [valorAprobado, setValorAprobado] = useState<number | undefined>(
    typeof nuevoTotal === "number" ? nuevoTotal : undefined,
  )
  const [error, setError] = useState<string | null>(null)
  const idObs = useId()
  const ocupado = aceptar.isPending || rechazar.isPending

  function abrir(nuevo: typeof modo) {
    setModo(nuevo)
    setObservacion("")
    setError(null)
  }

  function confirmar() {
    setError(null)
    const obs = observacion.trim()
    const onError = (err: unknown) => setError(getApiError(err))
    if (modo === "rechazar") {
      if (obs.length < 3) return setError("Escribe por qué rechazas la modificación (mínimo 3 caracteres).")
      rechazar.mutate({ modId: m.id, solicitudId: m.solicitud_id, observacion: obs }, { onError })
      return
    }
    if (pideValorAprobado && (valorAprobado == null || valorAprobado <= 0)) {
      return setError("Indica un valor aprobado mayor a cero.")
    }
    aceptar.mutate(
      {
        modId: m.id,
        solicitudId: m.solicitud_id,
        valor_aprobado: pideValorAprobado ? valorAprobado : undefined,
        observacion: obs || undefined,
      },
      { onError },
    )
  }

  return (
    <section
      aria-labelledby={`${idObs}-titulo`}
      className="mb-6 rounded-xl border border-indigo-200 bg-indigo-50 p-5 space-y-4 max-md:p-4 animate-in fade-in slide-in-from-top-1 duration-300 motion-reduce:animate-none"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[11px] font-semibold text-white">Modificación</span>
            <h2 id={`${idObs}-titulo`} className="text-sm font-semibold text-indigo-900">
              Pendiente de aprobación
            </h2>
          </div>
          <p className="mt-1 text-xs text-indigo-800/80">
            Pedida por <span className="font-medium text-indigo-900">{m.autor_nombre}</span> ·{" "}
            <time dateTime={m.creada_en} title={formatFechaHora(m.creada_en)}>{formatFechaRelativa(m.creada_en)}</time>
          </p>
        </div>
      </div>

      <div className="rounded-lg border border-indigo-100 bg-card px-3 py-2">
        <p className="text-xs font-medium text-muted-foreground">Motivo</p>
        <p className="mt-0.5 whitespace-pre-wrap text-sm text-foreground">{m.motivo}</p>
      </div>

      <TablaCambios modificacion={m} />

      <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
        {esAprobador
          ? "Mientras decides, la compra está en pausa: no se puede generar ni enviar la OC ni marcarla en plataforma."
          : "La compra está en pausa hasta que la directora acepte o rechace la modificación. Nada cambia hasta entonces."}
      </p>

      {esAprobador && modo === "idle" && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => abrir("aceptar")}
            className="flex-1 rounded-lg bg-green-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-green-700 transition-colors"
          >
            Aceptar
          </button>
          <button
            type="button"
            onClick={() => abrir("rechazar")}
            className="flex-1 rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-sm font-medium text-red-600 hover:bg-red-100 transition-colors"
          >
            Rechazar
          </button>
        </div>
      )}

      {esAprobador && modo !== "idle" && (
        <div
          className={`rounded-lg border bg-card p-4 space-y-3 animate-in fade-in duration-200 motion-reduce:animate-none ${
            modo === "aceptar" ? "border-green-200" : "border-red-200"
          }`}
        >
          <p className={`text-sm font-medium ${modo === "aceptar" ? "text-green-800" : "text-red-800"}`}>
            {modo === "aceptar" ? "Aceptar la modificación" : "Rechazar la modificación"}
          </p>
          {modo === "aceptar" && pideValorAprobado && (
            <FormFieldCOP
              label="Valor aprobado (el total cambia; ajústalo si aprobaste otro valor)"
              value={valorAprobado}
              onChange={setValorAprobado}
              inputClassName="w-full rounded-lg border border-border px-3 py-2 text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-green-300"
            />
          )}
          <div>
            <label htmlFor={idObs} className="block text-xs text-muted-foreground mb-1">
              {modo === "aceptar" ? "Observación (opcional)" : "Observación *"}
            </label>
            <textarea
              id={idObs}
              rows={2}
              value={observacion}
              onChange={(e) => setObservacion(e.target.value)}
              placeholder={modo === "aceptar" ? "Queda en el historial." : "Explica a compras por qué no se aplica…"}
              className={`${INPUT} resize-none`}
              autoFocus
            />
          </div>
          {error && (
            <p role="alert" className="rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-xs text-red-700">
              {error}
            </p>
          )}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={confirmar}
              disabled={ocupado || (modo === "rechazar" && observacion.trim().length < 3)}
              className={`flex-1 rounded-lg px-4 py-2 text-sm font-medium text-white disabled:opacity-50 transition-colors ${
                modo === "aceptar" ? "bg-green-600 hover:bg-green-700" : "bg-red-600 hover:bg-red-700"
              }`}
            >
              {ocupado ? "Procesando…" : modo === "aceptar" ? "Confirmar y aplicar cambios" : "Confirmar rechazo"}
            </button>
            <button
              type="button"
              onClick={() => abrir("idle")}
              disabled={ocupado}
              className="rounded-lg border border-border px-4 py-2 text-sm text-foreground hover:bg-muted disabled:opacity-50 transition-colors"
            >
              Volver
            </button>
          </div>
        </div>
      )}
    </section>
  )
}

// ── Modal: compras pide la modificación ───────────────────────────────────────

type CampoTexto = "proveedor_nombre" | "proveedor_nit" | "proveedor_email" | "numero_cotizacion_proveedor" | "forma_pago" | "plazo_entrega" | "observaciones"
type CampoDinero = "valor_antes_iva" | "valor_iva" | "valor_total"
type Formulario = Record<CampoTexto, string> & Record<CampoDinero, number | undefined>

const CAMPOS_TEXTO: CampoTexto[] = [
  "proveedor_nombre", "proveedor_nit", "proveedor_email", "numero_cotizacion_proveedor", "forma_pago", "plazo_entrega", "observaciones",
]

/** Datos de la cotización; si ya hay una modificación pendiente sobre ella, sus valores "después" encima. */
function formularioInicial(c: CotizacionProveedor, pendiente: ModificacionOC | undefined): { form: Formulario; items: ItemCotizacion[] } {
  const form: Formulario = {
    proveedor_nombre: c.proveedor_nombre ?? "",
    proveedor_nit: c.proveedor_nit ?? "",
    proveedor_email: c.proveedor_email ?? "",
    numero_cotizacion_proveedor: c.numero_cotizacion_proveedor ?? "",
    forma_pago: c.forma_pago ?? "",
    plazo_entrega: c.plazo_entrega ?? "",
    observaciones: c.observaciones ?? "",
    valor_antes_iva: c.valor_antes_iva ?? undefined,
    valor_iva: c.valor_iva ?? undefined,
    valor_total: c.valor_total ?? undefined,
  }
  let items: ItemCotizacion[] | null = c.items
  if (pendiente && pendiente.cotizacion_id === c.id) {
    for (const campo of CAMPOS_TEXTO) {
      const d = pendiente.cambios[campo]
      if (d) form[campo] = d.despues == null ? "" : String(d.despues)
    }
    for (const campo of CAMPOS_DINERO as CampoDinero[]) {
      const d = pendiente.cambios[campo]
      if (d) form[campo] = typeof d.despues === "number" ? d.despues : undefined
    }
    if (pendiente.cambios.items) items = Array.isArray(pendiente.cambios.items.despues) ? (pendiente.cambios.items.despues as ItemCotizacion[]) : []
  }
  return { form, items: (items ?? []).map((it, i) => ({ ...it, num: it.num ?? i + 1 })) }
}

export function SolicitarModificacionModal({
  solicitud,
  cotizacion,
  pendiente,
  onClose,
}: {
  solicitud: SolicitudOC
  cotizacion: CotizacionProveedor
  pendiente: ModificacionOC | undefined
  onClose: () => void
}) {
  const solicitar = useSolicitarModificacion()
  const [inicial] = useState(() => formularioInicial(cotizacion, pendiente))
  const [form, setForm] = useState<Formulario>(inicial.form)
  const [items, setItems] = useState<ItemCotizacion[]>(inicial.items)
  const [motivo, setMotivo] = useState("")
  const [error, setError] = useState<string | null>(null)
  const uid = useId()

  const texto = (campo: CampoTexto) => ({
    id: `${uid}-${campo}`,
    value: form[campo],
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      const v = e.target.value
      setForm((f) => ({ ...f, [campo]: v }))
    },
  })

  /** Cambiar cantidades o valores de los ítems recalcula el total: la suma de los ítems ES el valor total,
   *  igual que en la cotización y en «Corregir cotización». Antes de IVA e IVA se ajustan a mano. */
  function cambiarItems(next: ItemCotizacion[], recalcular: boolean) {
    setItems(next)
    if (!recalcular) return
    const total = roundCOP(subtotalFromItems(next))
    setForm((f) => ({ ...f, valor_total: total }))
  }

  function editarItem(idx: number, origen: "cantidad" | "valor_unitario" | "valor_total" | "texto", cambio: Partial<ItemCotizacion>) {
    let fila = { ...items[idx], ...cambio }
    if (origen === "cantidad" || origen === "valor_unitario") {
      const vt = recalcLineFromCantVu(fila.cantidad, fila.valor_unitario)
      if (vt != null) fila = { ...fila, valor_total: vt }
    } else if (origen === "valor_total") {
      const vu = recalcUnitarioFromCantVt(fila.cantidad, fila.valor_total)
      if (vu != null) fila = { ...fila, valor_unitario: vu }
    }
    cambiarItems(items.map((r, i) => (i === idx ? fila : r)), origen !== "texto")
  }

  const numero = (v: string) => (v === "" ? undefined : Number(v))

  function enviar() {
    setError(null)
    if (motivo.trim().length < 10) return setError("Explica el motivo de la modificación (mínimo 10 caracteres).")
    if (!form.proveedor_nombre.trim()) return setError("El nombre del proveedor es obligatorio.")
    if (form.valor_total == null || form.valor_total <= 0) return setError("Indica un valor total mayor a cero.")
    const itemsPayload = items
      .filter((it) => it.descripcion?.trim())
      .map((it, i) => ({
        num: i + 1,
        descripcion: it.descripcion.trim(),
        referencia: it.referencia?.trim() || undefined,
        cantidad: it.cantidad,
        valor_unitario: it.valor_unitario,
        valor_total: it.valor_total,
      }))
    const payload: SolicitarModificacionPayload = {
      motivo: motivo.trim(),
      valor_antes_iva: form.valor_antes_iva ?? null,
      valor_iva: form.valor_iva ?? null,
      valor_total: form.valor_total,
      // Sin ítems antes ni ahora: no se envían (no es un cambio)
      items: itemsPayload.length > 0 || (cotizacion.items?.length ?? 0) > 0 ? itemsPayload : undefined,
    }
    for (const campo of CAMPOS_TEXTO) payload[campo] = form[campo].trim()
    solicitar.mutate(
      { solicitudId: solicitud.id, payload },
      { onSuccess: onClose, onError: (err: unknown) => setError(getApiError(err)) },
    )
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div
        className="bg-card rounded-xl shadow-xl w-full max-w-3xl max-h-[90vh] flex flex-col animate-in fade-in zoom-in-95 duration-200 motion-reduce:animate-none"
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${uid}-titulo`}
      >
        <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4 shrink-0">
          <div>
            <h3 id={`${uid}-titulo`} className="text-base font-semibold text-foreground">
              Solicitar modificación de la cotización
            </h3>
            <p className="text-xs text-muted-foreground mt-1">
              Nada cambia hasta que la directora la acepte. Mientras tanto la compra queda en pausa (no se genera ni
              envía la OC ni se marca en plataforma).
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
            aria-label="Cerrar"
          >
            ×
          </button>
        </div>

        <div className="overflow-y-auto px-5 py-4 space-y-5">
          {pendiente && (
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              Ya hay una modificación pendiente de {pendiente.autor_nombre}. Si envías esta, <strong>la reemplaza</strong>.
              El formulario parte de sus valores.
            </p>
          )}
          {error && (
            <p role="alert" className="rounded-lg bg-red-50 border border-red-100 px-3 py-2 text-sm text-red-700">
              {error}
            </p>
          )}

          <div>
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Proveedor</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div className="sm:col-span-2">
                <label htmlFor={`${uid}-proveedor_nombre`} className="block text-xs text-muted-foreground mb-1">Nombre *</label>
                <input type="text" className={INPUT} {...texto("proveedor_nombre")} />
              </div>
              <div>
                <label htmlFor={`${uid}-proveedor_nit`} className="block text-xs text-muted-foreground mb-1">NIT</label>
                <input type="text" className={INPUT} {...texto("proveedor_nit")} />
              </div>
              <div>
                <label htmlFor={`${uid}-proveedor_email`} className="block text-xs text-muted-foreground mb-1">Correo</label>
                <input type="email" className={INPUT} {...texto("proveedor_email")} />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor={`${uid}-numero_cotizacion_proveedor`} className="block text-xs text-muted-foreground mb-1">N.º cotización del proveedor</label>
                <input type="text" className={INPUT} {...texto("numero_cotizacion_proveedor")} />
              </div>
            </div>
          </div>

          <div>
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Valores</p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <FormFieldCOP
                label="Valor antes de IVA"
                value={form.valor_antes_iva}
                onChange={(v) => setForm((f) => ({ ...f, valor_antes_iva: v }))}
                inputClassName={`${INPUT} tabular-nums`}
              />
              <FormFieldCOP
                label="IVA"
                value={form.valor_iva}
                onChange={(v) => setForm((f) => ({ ...f, valor_iva: v }))}
                inputClassName={`${INPUT} tabular-nums`}
              />
              <FormFieldCOP
                label="Valor total *"
                value={form.valor_total}
                onChange={(v) => setForm((f) => ({ ...f, valor_total: v }))}
                inputClassName={`${INPUT} font-semibold tabular-nums`}
              />
            </div>
          </div>

          <div>
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Condiciones</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div>
                <label htmlFor={`${uid}-forma_pago`} className="block text-xs text-muted-foreground mb-1">Forma de pago</label>
                <input type="text" className={INPUT} {...texto("forma_pago")} />
              </div>
              <div>
                <label htmlFor={`${uid}-plazo_entrega`} className="block text-xs text-muted-foreground mb-1">Plazo de entrega</label>
                <input type="text" className={INPUT} {...texto("plazo_entrega")} />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor={`${uid}-observaciones`} className="block text-xs text-muted-foreground mb-1">Observaciones (cotización)</label>
                <textarea rows={2} className={`${INPUT} resize-none`} {...texto("observaciones")} />
              </div>
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-2 mb-2">
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Ítems</p>
              <button
                type="button"
                onClick={() => cambiarItems([...items, { num: items.length + 1, descripcion: "", cantidad: 1 }], false)}
                className="text-xs font-medium text-indigo-700 hover:underline"
              >
                + Agregar ítem
              </button>
            </div>
            {items.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border px-3 py-3 text-xs text-muted-foreground">
                La cotización no tiene ítems detallados.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="min-w-full text-xs">
                  <thead className="bg-muted">
                    <tr>
                      <th scope="col" className="px-2 py-2 text-left font-medium text-muted-foreground">#</th>
                      <th scope="col" className="px-2 py-2 text-left font-medium text-muted-foreground">Descripción</th>
                      <th scope="col" className="px-2 py-2 text-left font-medium text-muted-foreground">Ref.</th>
                      <th scope="col" className="px-2 py-2 text-right font-medium text-muted-foreground">Cant.</th>
                      <th scope="col" className="px-2 py-2 text-right font-medium text-muted-foreground">V. unit.</th>
                      <th scope="col" className="px-2 py-2 text-right font-medium text-muted-foreground">V. total</th>
                      <th scope="col" className="px-1 py-2"><span className="sr-only">Quitar</span></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {items.map((row, idx) => (
                      <tr key={idx} className="bg-background">
                        <td className="px-2 py-1.5 text-muted-foreground font-mono w-8">{idx + 1}</td>
                        <td className="px-2 py-1.5">
                          <input
                            type="text"
                            aria-label={`Descripción del ítem ${idx + 1}`}
                            value={row.descripcion}
                            onChange={(e) => editarItem(idx, "texto", { descripcion: e.target.value })}
                            className="w-full min-w-[140px] rounded border border-border px-2 py-1"
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <input
                            type="text"
                            aria-label={`Referencia del ítem ${idx + 1}`}
                            value={row.referencia ?? ""}
                            onChange={(e) => editarItem(idx, "texto", { referencia: e.target.value })}
                            className="w-20 rounded border border-border px-2 py-1"
                          />
                        </td>
                        <td className="px-2 py-1.5 text-right">
                          <input
                            type="number"
                            aria-label={`Cantidad del ítem ${idx + 1}`}
                            value={row.cantidad ?? ""}
                            onChange={(e) => editarItem(idx, "cantidad", { cantidad: numero(e.target.value) })}
                            className="w-16 rounded border border-border px-2 py-1 text-right tabular-nums"
                          />
                        </td>
                        <td className="px-2 py-1.5 text-right">
                          <input
                            type="number"
                            aria-label={`Valor unitario del ítem ${idx + 1}`}
                            value={row.valor_unitario ?? ""}
                            onChange={(e) => editarItem(idx, "valor_unitario", { valor_unitario: numero(e.target.value) })}
                            className="w-24 rounded border border-border px-2 py-1 text-right tabular-nums"
                          />
                        </td>
                        <td className="px-2 py-1.5 text-right">
                          <input
                            type="number"
                            aria-label={`Valor total del ítem ${idx + 1}`}
                            value={row.valor_total ?? ""}
                            onChange={(e) => editarItem(idx, "valor_total", { valor_total: numero(e.target.value) })}
                            className="w-24 rounded border border-border px-2 py-1 text-right tabular-nums"
                          />
                        </td>
                        <td className="px-1 py-1.5">
                          <button
                            type="button"
                            onClick={() => cambiarItems(items.filter((_, i) => i !== idx), true)}
                            className="text-red-500 hover:text-red-700 text-lg leading-none"
                            aria-label={`Quitar ítem ${idx + 1}`}
                          >
                            ×
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="mt-1.5 text-[11px] text-muted-foreground">
              Al cambiar cantidades o valores de los ítems, el valor total pasa a ser la suma de los ítems. Revisa a mano el valor antes de IVA y el IVA.
            </p>
          </div>

          <div>
            <label htmlFor={`${uid}-motivo`} className="block text-xs font-medium text-foreground mb-1">
              Motivo de la modificación *
            </label>
            <textarea
              id={`${uid}-motivo`}
              rows={3}
              value={motivo}
              onChange={(e) => setMotivo(e.target.value)}
              className={`${INPUT} resize-none`}
              placeholder="Ej. El proveedor corrigió el NIT y el valor unitario en la cotización actualizada…"
            />
            <p className={`mt-1 text-[11px] ${motivo.trim().length >= 10 ? "text-muted-foreground" : "text-amber-700"}`}>
              Mínimo 10 caracteres ({motivo.trim().length}/10). Lo verá la directora al decidir.
            </p>
          </div>
        </div>

        <div className="flex gap-3 border-t border-border px-5 py-4 shrink-0 bg-muted/80 rounded-b-xl">
          <button
            type="button"
            onClick={enviar}
            disabled={solicitar.isPending || motivo.trim().length < 10}
            className="flex-1 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors"
          >
            {solicitar.isPending ? "Enviando…" : pendiente ? "Reemplazar modificación pendiente" : "Enviar a aprobación"}
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border bg-card px-4 py-2.5 text-sm text-foreground hover:bg-muted"
          >
            Cancelar
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Panel de Aprobaciones: «Modificaciones por revisar» ───────────────────────

export function ModificacionesPorRevisar() {
  const user = useAuthStore((s) => s.user)
  const aprueba = !!user && canApproveOC(user.role, user.app_permissions)
  const { data: pendientes = [] } = useModificacionesPendientes(aprueba)
  if (pendientes.length === 0) return null

  return (
    <section aria-labelledby="mod-por-revisar" className="mb-6 space-y-3">
      <div className="flex items-center gap-2">
        <h2 id="mod-por-revisar" className="text-sm font-semibold text-foreground">Modificaciones por revisar</h2>
        <span className="flex h-6 min-w-6 items-center justify-center rounded-full bg-indigo-100 px-2 text-xs font-bold text-indigo-700">
          {pendientes.length}
        </span>
      </div>
      {pendientes.map((m) => (
        <Link
          key={m.id}
          to={`/oc/solicitudes/${m.solicitud_id}`}
          className="block bg-card rounded-xl border border-indigo-100 shadow-sm p-5 hover:border-indigo-300 transition-colors max-md:p-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
        >
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[11px] font-semibold text-white">Modificación</span>
            <span className="font-mono text-xs font-bold text-primary">{m.solicitud.consecutivo_os}</span>
            <span className="text-xs text-muted-foreground">
              · {m.autor_nombre} ·{" "}
              <time dateTime={m.creada_en} title={formatFechaHora(m.creada_en)}>{formatFechaRelativa(m.creada_en)}</time>
            </span>
          </div>
          <p className="font-medium text-foreground truncate max-md:whitespace-normal max-md:line-clamp-2 max-md:text-[15px] max-md:font-bold">
            {m.solicitud.descripcion}
          </p>
          <p className="mt-1.5 text-xs text-muted-foreground max-md:text-[13px]">
            Cambia: <span className="text-foreground">{camposDe(m).map((c) => ETIQUETA_CAMPO[c]).join(", ")}</span>
          </p>
        </Link>
      ))}
    </section>
  )
}
