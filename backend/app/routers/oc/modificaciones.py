"""Modificaciones de compras: la auxiliar pide cambiar datos de la cotización y quien aprueba (mod_oc_aprobar)
las acepta o rechaza. Hasta entonces la compra no avanza (ver `services/oc_modificaciones.exigir_sin_pendiente`)."""
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from app.core.deps import get_current_user, require_compras
from app.core.permissions import user_has_permission
from app.database import get_db
from app.models.oc import CotizacionProveedor, EstadoOC, ModificacionOC, SolicitudOC
from app.models.user import User
from app.oc_database import get_oc_db
from app.routers.oc.documentos import regenerar_y_reenviar_oc
from app.services import oc_modificaciones as mods
from app.services.email_service import send_alerta_correccion_post_cierre, send_correccion_directivo
from app.services.historial import registrar_cambio_estado
from app.services.oc_proforma import obtener_solicitud_con_acceso
from app.services.oc_push import avisar_modificacion_decidida, avisar_modificacion_nueva

router = APIRouter(tags=["OC - Modificaciones"])

_MIN_MOTIVO = 10
_MIN_RECHAZO = 3


class ModificacionPayload(BaseModel):
    """Los datos como quedan en el formulario; el servidor calcula qué cambió. Un campo ausente no cambia;
    null o "" lo borra (salvo proveedor y valor total, obligatorios)."""
    motivo: str = Field(max_length=2000)
    proveedor_nombre: Optional[str] = Field(default=None, max_length=200)
    proveedor_nit: Optional[str] = Field(default=None, max_length=50)
    proveedor_email: Optional[str] = Field(default=None, max_length=200)
    numero_cotizacion_proveedor: Optional[str] = Field(default=None, max_length=100)
    valor_antes_iva: Optional[float] = Field(default=None, ge=0)
    valor_iva: Optional[float] = Field(default=None, ge=0)
    valor_total: Optional[float] = Field(default=None, ge=0)
    forma_pago: Optional[str] = Field(default=None, max_length=200)
    plazo_entrega: Optional[str] = Field(default=None, max_length=200)
    observaciones: Optional[str] = Field(default=None, max_length=5000)
    items: Optional[list[dict]] = None


class AceptarModificacionPayload(BaseModel):
    valor_aprobado: Optional[float] = Field(default=None, ge=0)
    observacion: Optional[str] = Field(default=None, max_length=1000)


class RechazarModificacionPayload(BaseModel):
    observacion: str = Field(max_length=1000)


class ModificacionRead(BaseModel):
    id: uuid.UUID
    solicitud_id: uuid.UUID
    cotizacion_id: uuid.UUID
    estado: str
    cambios: dict
    motivo: str
    autor_id: int
    autor_nombre: str
    creada_en: datetime
    decidida_por_id: Optional[int]
    decidida_por_nombre: Optional[str]
    decidida_en: Optional[datetime]
    observacion_decision: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class SolicitudResumen(BaseModel):
    id: uuid.UUID
    consecutivo_os: str
    descripcion: str
    estado: str
    nivel_prioridad: str
    solicitante_nombre: str
    area_solicitante: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class ModificacionPendienteRead(ModificacionRead):
    solicitud: SolicitudResumen


def _es_aprobador(db: Session, user: User) -> bool:
    return user_has_permission(db, user, "mod_oc_aprobar")


def _exigir_aprobador(db: Session, user: User) -> None:
    if not _es_aprobador(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo quien aprueba compras (mod_oc_aprobar) decide las modificaciones.",
        )


def _pendiente_o_error(oc_db: Session, modificacion_id: uuid.UUID) -> tuple[ModificacionOC, SolicitudOC]:
    mod = oc_db.get(ModificacionOC, modificacion_id)
    if not mod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Modificación no encontrada.")
    if mod.estado != "pendiente":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Esta modificación ya está {mod.estado}.")
    solicitud = oc_db.get(SolicitudOC, mod.solicitud_id)
    if not solicitud:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Solicitud no encontrada.")
    return mod, solicitud


def _decidir(mod: ModificacionOC, estado: str, user: User, observacion: Optional[str]) -> None:
    mod.estado = estado
    mod.decidida_por_id = user.id
    mod.decidida_por_nombre = user.full_name
    mod.decidida_en = datetime.now(timezone.utc)
    mod.observacion_decision = observacion


@router.post(
    "/solicitudes/{solicitud_id}/modificacion",
    response_model=ModificacionRead,
    status_code=status.HTTP_201_CREATED,
)
def solicitar_modificacion(
    solicitud_id: uuid.UUID,
    payload: ModificacionPayload,
    current_user: User = Depends(require_compras),
    db: Session = Depends(get_db),
    oc_db: Session = Depends(get_oc_db),
):
    """Compras pide cambiar datos de la cotización. No cambia nada hasta que quien aprueba la acepta;
    si ya había una pendiente, la nueva la reemplaza."""
    if _es_aprobador(db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Quien aprueba corrige directamente con «Corregir cotización».",
        )
    solicitud = oc_db.get(SolicitudOC, solicitud_id)
    if not solicitud:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Solicitud no encontrada.")
    if solicitud.estado not in mods.ESTADOS_MODIFICABLES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"En la etapa '{solicitud.estado}' no hay una cotización que modificar.",
        )
    motivo = payload.motivo.strip()
    if len(motivo) < _MIN_MOTIVO:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Explica el motivo de la modificación (al menos {_MIN_MOTIVO} caracteres).",
        )
    cotizacion = mods.cotizacion_objetivo(oc_db, solicitud)
    if not cotizacion:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="La compra no tiene una cotización que modificar.")

    enviados = payload.model_fields_set - {"motivo"}
    cambios = mods.calcular_cambios(cotizacion, payload.model_dump(include=enviados))
    if not cambios:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="No cambiaste ningún dato.")
    for campo, etiqueta in (("proveedor_nombre", "El nombre del proveedor"), ("valor_total", "El valor total")):
        if campo in cambios and cambios[campo]["despues"] in (None, ""):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{etiqueta} es obligatorio.")

    anterior = mods.pendiente(oc_db, solicitud.id)
    if anterior:
        anterior.estado = "reemplazada"
        anterior.decidida_en = datetime.now(timezone.utc)
        anterior.observacion_decision = f"Reemplazada por una nueva modificación de {current_user.full_name}."
        oc_db.add(anterior)
        oc_db.flush()  # libera el índice de «una pendiente por compra» antes de insertar la nueva

    mod = ModificacionOC(
        solicitud_id=solicitud.id,
        cotizacion_id=cotizacion.id,
        cambios=cambios,
        motivo=motivo,
        autor_id=current_user.id,
        autor_nombre=current_user.full_name or current_user.email,
    )
    oc_db.add(mod)
    registrar_cambio_estado(
        oc_db, solicitud.id, solicitud.estado, solicitud.estado,
        usuario_id=current_user.id,
        usuario_nombre=current_user.full_name,
        notas=f"{mods.resumen(cambios)}. Motivo: {motivo}",
        tipo_accion="modificacion_solicitada",
    )
    oc_db.commit()
    oc_db.refresh(mod)
    avisar_modificacion_nueva(solicitud, current_user.email)
    return mod


@router.get("/solicitudes/{solicitud_id}/modificaciones", response_model=list[ModificacionRead])
def listar_modificaciones(
    solicitud_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oc_db: Session = Depends(get_oc_db),
):
    """Todas las modificaciones de la compra, la más reciente primero."""
    obtener_solicitud_con_acceso(solicitud_id, current_user, db, oc_db)
    return oc_db.exec(
        select(ModificacionOC)
        .where(ModificacionOC.solicitud_id == solicitud_id)
        .order_by(ModificacionOC.creada_en.desc())
    ).all()


@router.get("/modificaciones/pendientes", response_model=list[ModificacionPendienteRead])
def listar_pendientes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oc_db: Session = Depends(get_oc_db),
):
    """Panel de aprobaciones: modificaciones por decidir, la que más espera primero."""
    _exigir_aprobador(db, current_user)
    filas = oc_db.exec(
        select(ModificacionOC, SolicitudOC)
        .join(SolicitudOC, SolicitudOC.id == ModificacionOC.solicitud_id)
        .where(ModificacionOC.estado == "pendiente", SolicitudOC.archivada == False)  # noqa: E712
        .order_by(ModificacionOC.creada_en)
    ).all()
    return [
        ModificacionPendienteRead(
            **ModificacionRead.model_validate(m).model_dump(),
            solicitud=SolicitudResumen.model_validate(s),
        )
        for m, s in filas
    ]


@router.patch("/modificaciones/{modificacion_id}/aceptar", response_model=ModificacionRead)
def aceptar_modificacion(
    modificacion_id: uuid.UUID,
    payload: AceptarModificacionPayload,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oc_db: Session = Depends(get_oc_db),
):
    """Aplica solo los campos modificados. Si la cotización ya estaba aprobada y cambió el total, el valor aprobado
    pasa a ser el que confirme quien aprueba (por defecto el nuevo total; se conserva el original). La compra
    sigue en su etapa; la OC se rehace y, si ya se había enviado, se reenvía al proveedor."""
    _exigir_aprobador(db, current_user)
    mod, solicitud = _pendiente_o_error(oc_db, modificacion_id)
    cotizacion = oc_db.get(CotizacionProveedor, mod.cotizacion_id)
    if not cotizacion:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cotización no encontrada.")

    mods.aplicar(cotizacion, {campo: c["despues"] for campo, c in mod.cambios.items()})
    if cotizacion.aprobada:
        if payload.valor_aprobado is not None:
            mods.fijar_valor_aprobado(cotizacion, payload.valor_aprobado)
        elif "valor_total" in mod.cambios:
            mods.fijar_valor_aprobado(cotizacion, cotizacion.valor_total)
        cotizacion.aprobado_por_id = current_user.id  # quien firma la OC corregida
    oc_db.add(cotizacion)

    observacion = (payload.observacion or "").strip() or None
    _decidir(mod, "aceptada", current_user, observacion)
    oc_db.add(mod)
    notas = f"{mods.resumen(mod.cambios)}. Pedida por {mod.autor_nombre}: {mod.motivo}"
    if observacion:
        notas += f". Observación: {observacion}"
    registrar_cambio_estado(
        oc_db, solicitud.id, solicitud.estado, solicitud.estado,
        usuario_id=current_user.id,
        usuario_nombre=current_user.full_name,
        notas=notas,
        es_reproceso=True,
        tipo_accion="modificacion_aceptada",
    )
    oc_db.commit()
    oc_db.refresh(mod)

    auxiliar = db.get(User, solicitud.auxiliar_id) if solicitud.auxiliar_id else None
    auxiliar_email = auxiliar.email if auxiliar else None
    regenerar_y_reenviar_oc(oc_db, db, solicitud, background_tasks, auxiliar_email)
    if solicitud.estado != EstadoOC.pendiente_aprobacion:  # antes de aprobar no hay OC que avisar
        oc_db.refresh(cotizacion)
        background_tasks.add_task(
            send_correccion_directivo, solicitud, cotizacion, observacion or mod.motivo,
            current_user.full_name, auxiliar_email,
        )
        if solicitud.estado in (EstadoOC.entregada, EstadoOC.cerrada) and current_user.email:
            background_tasks.add_task(
                send_alerta_correccion_post_cierre, solicitud, current_user.full_name, current_user.email,
                mod.motivo, observacion or "",
            )
    avisar_modificacion_decidida(solicitud, mod.autor_id, aceptada=True)
    return mod


@router.patch("/modificaciones/{modificacion_id}/rechazar", response_model=ModificacionRead)
def rechazar_modificacion(
    modificacion_id: uuid.UUID,
    payload: RechazarModificacionPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oc_db: Session = Depends(get_oc_db),
):
    """No cambia ningún dato: la compra sigue con los originales."""
    _exigir_aprobador(db, current_user)
    observacion = payload.observacion.strip()
    if len(observacion) < _MIN_RECHAZO:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Escribe por qué rechazas la modificación.",
        )
    mod, solicitud = _pendiente_o_error(oc_db, modificacion_id)
    _decidir(mod, "rechazada", current_user, observacion)
    oc_db.add(mod)
    registrar_cambio_estado(
        oc_db, solicitud.id, solicitud.estado, solicitud.estado,
        usuario_id=current_user.id,
        usuario_nombre=current_user.full_name,
        notas=f"{mods.resumen(mod.cambios)}. Pedida por {mod.autor_nombre}. Observación: {observacion}",
        tipo_accion="modificacion_rechazada",
    )
    oc_db.commit()
    oc_db.refresh(mod)
    avisar_modificacion_decidida(solicitud, mod.autor_id, aceptada=False)
    return mod
