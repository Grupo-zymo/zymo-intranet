from sqlmodel import Session

from app.database import crear_engine_esquema, crear_tablas

_sgc_engine = None


def get_sgc_engine():
    global _sgc_engine
    if _sgc_engine is None:
        _sgc_engine = crear_engine_esquema("sgc")
    return _sgc_engine


def create_sgc_tables() -> None:
    """Crea las tablas del módulo SGC (esquema `sgc`)."""
    from app.models.sgc import ProveedorSGC  # noqa: F401

    sgc_table_names = {"sgc_proveedores"}
    crear_tablas(get_sgc_engine(), sgc_table_names)
    print("[sgc] Tablas SGC verificadas (esquema sgc).")


def get_sgc_db():
    with Session(get_sgc_engine()) as session:
        yield session
