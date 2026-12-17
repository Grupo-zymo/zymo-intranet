"""Modificaciones de compras: cambios a la cotización que piden las auxiliares y que no se aplican hasta que
quien aprueba (mod_oc_aprobar) los acepta. Mientras hay una pendiente, la compra no avanza."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlmodel import Session, select

from app.models.oc import CotizacionProveedor, EstadoOC, ModificacionOC, SolicitudOC

CAMPOS_TEXTO = (
    "proveedor_nombre", "proveedor_nit", "proveedor_email", "numero_cotizacion_proveedor",
    "forma_pago", "plazo_entrega", "observaciones",
)
CAMPOS_VALOR = ("valor_antes_iva", "valor_iva", "valor_total")
# Los mismos que corrige la directora con «Corregir cotización» (sin el valor aprobado).
CAMPOS = CAMPOS_TEXTO + CAMPOS_VALOR + ("items",)

ETIQUETAS = {
    "proveedor_nombre": "Proveedor",
    "proveedor_nit": "NIT",
    "proveedor_email": "Correo del proveedor",
    "numero_cotizacion_proveedor": "N.º cotización",
    "valor_antes_iva": "Valor antes de IVA",
    "valor_iva": "IVA",
    "valor_total": "Valor total",
    "forma_pago": "Forma de pago",
    "plazo_entrega": "Plazo de entrega",
    "observaciones": "Observaciones de la cotización",
    "items": "Ítems",
}

# Estados con una cotización que corregir. Antes (nueva, en cotización, en corrección) la auxiliar trabaja como siempre.
ESTADOS_MODIFICABLES = frozenset({
    EstadoOC.pendiente_aprobacion,
    EstadoOC.aprobada,
    EstadoOC.oc_enviada,
    EstadoOC.oc_en_plataforma,
    EstadoOC.entregada,
    EstadoOC.cerrada,
})

MSG_PENDIENTE = (
    "La compra tiene una modificación pendiente de aprobación; "
    "quien aprueba debe aceptarla o rechazarla antes de continuar."
)

_ITEM_CLAVES = ("descripcion", "referencia", "cantidad", "valor_unitario", "valor_total")


def pendiente(oc_db: Session, solicitud_id: uuid.UUID) -> Optional[ModificacionOC]:
    return oc_db.exec(
        select(ModificacionOC).where(
            ModificacionOC.solicitud_id == solicitud_id,
            ModificacionOC.estado == "pendiente",
        )
    ).first()


def exigir_sin_pendiente(oc_db: Session, solicitud_id: uuid.UUID) -> None:
    """409 si la compra está detenida por una modificación pendiente."""
    if pendiente(oc_db, solicitud_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=MSG_PENDIENTE)


def descartar_pendiente(oc_db: Session, solicitud_id: uuid.UUID, usuario_id: Optional[int],
                        usuario_nombre: Optional[str]) -> Optional[ModificacionOC]:
    """Al cancelar la compra, la modificación pendiente (si hay) queda descartada. No hace commit."""
    mod = pendiente(oc_db, solicitud_id)
    if mod:
        mod.estado = "descartada"
        mod.decidida_por_id = usuario_id
        mod.decidida_por_nombre = usuario_nombre
        mod.decidida_en = datetime.now(timezone.utc)
        mod.observacion_decision = "Compra cancelada."
        oc_db.add(mod)
    return mod


def cotizacion_objetivo(oc_db: Session, solicitud: SolicitudOC) -> Optional[CotizacionProveedor]:
    """La cotización que se modifica: la que espera aprobación (cotización lista) o la aprobada más reciente."""
    cond = (
        CotizacionProveedor.aprobada.is_(None)
        if solicitud.estado == EstadoOC.pendiente_aprobacion
        else CotizacionProveedor.aprobada == True  # noqa: E712
    )
    return oc_db.exec(
        select(CotizacionProveedor)
        .where(CotizacionProveedor.solicitud_id == solicitud.id, cond)
        .order_by(CotizacionProveedor.created_at.desc())
    ).first()


def normalizar_items(items: Optional[list]) -> Optional[list]:
    if not items:
        return None
    return [{**item, "num": item.get("num") or (i + 1)} for i, item in enumerate(items)]


def _num(v: Any) -> Any:
    return round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def _items_comparables(items: Optional[list]) -> list[dict]:
    """Ítems sin claves vacías ni el número de fila: dos listas iguales en contenido comparan iguales."""
    return [
        {k: _num(it.get(k)) for k in _ITEM_CLAVES if it.get(k) not in (None, "")}
        for it in (items or [])
    ]


def _normalizar(campo: str, valor: Any) -> Any:
    if campo == "items":
        return normalizar_items(valor)
    if campo in CAMPOS_TEXTO:
        return (valor.strip() or None) if isinstance(valor, str) else valor
    return _num(valor)


def calcular_cambios(cotizacion: CotizacionProveedor, propuesta: dict) -> dict:
    """Solo los campos que cambian: {campo: {"antes", "despues"}}. `propuesta` trae solo los campos enviados;
    enviar null o un texto vacío ("") borra el dato (el que llama rechaza borrar los obligatorios)."""
    cambios: dict = {}
    for campo in CAMPOS:
        if campo not in propuesta:
            continue
        nuevo = _normalizar(campo, propuesta[campo])
        antes = _normalizar(campo, getattr(cotizacion, campo))
        igual = (
            _items_comparables(nuevo) == _items_comparables(antes)
            if campo == "items"
            else nuevo == antes
        )
        if not igual:
            cambios[campo] = {"antes": antes, "despues": nuevo}
    return cambios


def aplicar(cotizacion: CotizacionProveedor, valores: dict) -> None:
    """Escribe los valores en la cotización (solo campos de CAMPOS). Compartido por la corrección de la directora."""
    for campo, valor in valores.items():
        if campo in CAMPOS:
            setattr(cotizacion, campo, normalizar_items(valor) if campo == "items" else valor)


def fijar_valor_aprobado(cotizacion: CotizacionProveedor, valor: float) -> None:
    """Cambia el valor aprobado guardando el original la primera vez (trazabilidad)."""
    if cotizacion.valor_aprobado_original is None and cotizacion.valor_aprobado != valor:
        cotizacion.valor_aprobado_original = cotizacion.valor_aprobado
    cotizacion.valor_aprobado = valor


def _fmt(v: Any) -> str:
    if v is None or v == "":
        return "(vacío)"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v:,.0f}".replace(",", ".") if float(v).is_integer() else f"{v:,.2f}"
    return str(v)


def resumen(cambios: dict) -> str:
    """Texto para el historial: «Valor total: 1.000 → 1.200; Ítems: modificados»."""
    partes = []
    for campo, c in cambios.items():
        etiqueta = ETIQUETAS.get(campo, campo)
        if campo == "items":
            partes.append(f"{etiqueta}: modificados")
        else:
            partes.append(f"{etiqueta}: {_fmt(c.get('antes'))} → {_fmt(c.get('despues'))}")
    return "; ".join(partes)


if __name__ == "__main__":  # self-check de las partes puras: python -m app.services.oc_modificaciones
    cot = CotizacionProveedor(
        solicitud_id=uuid.uuid4(), proveedor_nombre="Prov", proveedor_nit="900", valor_unitario=10, valor_total=20,
        items=[{"num": 1, "descripcion": "Silla", "cantidad": 2, "valor_unitario": 10, "valor_total": 20, "referencia": None}],
    )
    sin_cambio = {"proveedor_nombre": " Prov ", "valor_total": 20.0,
                  "items": [{"descripcion": "Silla", "cantidad": 2.0, "valor_unitario": 10, "valor_total": 20, "referencia": ""}]}
    assert calcular_cambios(cot, sin_cambio) == {}, calcular_cambios(cot, sin_cambio)
    c = calcular_cambios(cot, {"valor_total": 25, "proveedor_nit": "", "forma_pago": None})  # forma_pago ya estaba vacía
    assert c == {"proveedor_nit": {"antes": "900", "despues": None}, "valor_total": {"antes": 20.0, "despues": 25.0}}, c
    assert resumen(c) == "NIT: 900 → (vacío); Valor total: 20 → 25", resumen(c)
    aplicar(cot, {k: v["despues"] for k, v in c.items()})
    assert (cot.valor_total, cot.proveedor_nit) == (25.0, None)
    print("ok")
