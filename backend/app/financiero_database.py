from sqlmodel import Session

from app.database import crear_engine_esquema, crear_tablas

_financiero_engine = None


def get_financiero_engine():
    global _financiero_engine
    if _financiero_engine is None:
        _financiero_engine = crear_engine_esquema("financiero")
    return _financiero_engine


def create_financiero_tables() -> None:
    """Crea las tablas del módulo Financiero (esquema `financiero`)."""
    from app.models.financiero import (  # noqa: F401
        FacturaProveedor, SeguimientoFinancieroSolicitud, ValidacionFactura,
        TipoGasto, CuentaContable, FacturaCuentaContable,
    )

    fin_table_names = {
        "fin_facturas", "fin_validaciones",
        "fin_tipos_gasto", "fin_cuentas_contables", "fin_factura_cuentas",
        "fin_seguimiento_solicitud",
    }
    crear_tablas(get_financiero_engine(), fin_table_names)
    print("[financiero] Tablas Financiero verificadas (esquema financiero).")


def get_financiero_db():
    with Session(get_financiero_engine()) as session:
        yield session
