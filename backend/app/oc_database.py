import logging

from sqlalchemy import text
from sqlmodel import Session

from app.database import crear_engine_esquema, crear_tablas

log = logging.getLogger(__name__)

_oc_engine = None


def get_oc_engine():
    global _oc_engine
    if _oc_engine is None:
        _oc_engine = crear_engine_esquema("compras")
    return _oc_engine


def create_oc_tables() -> None:
    """Crea las tablas de Compras y Mantenimiento (esquema `compras`). Solo estructura: no inserta datos.
    Una columna nueva en una tabla que ya existe se agrega aquí con `ADD COLUMN IF NOT EXISTS`."""
    # Importar modelos para registrarlos en SQLModel.metadata
    from app.models.oc import SolicitudOC, CotizacionProveedor, OrdenCompra, Proveedor, OcConfig, HistorialEstado, PaqueteSolicitud, EliminacionOC, ModificacionOC  # noqa: F401
    from app.models.mantenimiento import SolicitudMantenimiento, TipoMantenimientoConfig, HistorialMantenimiento, MntAprobacion, MntActivoQR, MntConfig, MntAuxiliarPortal  # noqa: F401

    oc_table_names = {
        "oc_solicitudes", "oc_cotizaciones", "oc_ordenes", "oc_proveedores",
        "oc_config", "oc_historial_estados", "oc_paquetes", "oc_eliminaciones", "oc_modificaciones",
        "mnt_solicitudes", "mnt_tipos_config", "mnt_historial",
        "mnt_aprobaciones", "mnt_activos_qr", "mnt_config", "mnt_auxiliar_portal",
    }
    crear_tablas(get_oc_engine(), oc_table_names)

    with get_oc_engine().begin() as conn:
        for sql in (
            "CREATE INDEX IF NOT EXISTS ix_historial_es_reproceso ON oc_historial_estados (es_reproceso, fecha DESC)",
            "CREATE INDEX IF NOT EXISTS ix_historial_tipo_accion ON oc_historial_estados (tipo_accion)",
            "CREATE INDEX IF NOT EXISTS ix_historial_solicitud_fecha ON oc_historial_estados (solicitud_id, fecha ASC)",
            "CREATE INDEX IF NOT EXISTS ix_oc_solicitudes_origen_solicitud_id ON oc_solicitudes (origen_solicitud_id)",
            # Una sola modificación pendiente por solicitud (tabla nueva: no hay datos que lo incumplan)
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_oc_modificaciones_pendiente ON oc_modificaciones (solicitud_id) WHERE estado = 'pendiente'",
            # Migración FSM v2: evaluacion→programado, cerrado→completado
            "UPDATE mnt_solicitudes SET estado='programado' WHERE estado='evaluacion'",
            "UPDATE mnt_solicitudes SET estado='completado' WHERE estado='cerrado'",
        ):
            conn.execute(text(sql))

    # Número de OC único. Si ya hay duplicados el índice no se crea (se avisa en el log) y el consecutivo sigue
    # funcionando, solo sin la red de seguridad de la base de datos. Va en su propia transacción.
    try:
        with get_oc_engine().begin() as conn:
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_oc_ordenes_numero_oc ON oc_ordenes (numero_oc)"))
    except Exception:
        log.warning("[oc_db] No se creó el índice único de oc_ordenes.numero_oc: hay números de OC repetidos.")

    log.info("[oc] Tablas OC verificadas (esquema compras).")


def get_oc_db():
    with Session(get_oc_engine()) as session:
        yield session
