from sqlalchemy import String, text
from sqlmodel import SQLModel, create_engine, Session
from app.config import settings

_engine = None


def _url() -> str:
    if not settings.zymo_database_url:
        raise RuntimeError("ZYMO_DATABASE_URL no está configurada: el backend funciona solo con PostgreSQL.")
    return settings.zymo_database_url


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(_url())
    return _engine


def crear_engine_esquema(esquema: str):
    """Engine de un módulo: el mismo PostgreSQL, en su propio esquema (search_path). Las consultas no llevan prefijo.
    TimeZone=UTC: las columnas son `timestamp` sin zona y el código guarda datetimes UTC con zona."""
    with get_engine().begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {esquema}"))
    return create_engine(
        _url(),
        connect_args={"options": f"-c search_path={esquema} -c timezone=UTC"},
        pool_pre_ping=True,
    )


def crear_tablas(engine, nombres) -> None:
    """create_all para las tablas de un módulo, sin llaves foráneas ni topes de longitud: estas tablas vienen de SQLite,
    que nunca exigió ninguno de los dos (hay datos históricos que no los cumplen y flujos de borrado que cuentan con ello)."""
    tablas = [SQLModel.metadata.tables[n] for n in sorted(nombres)]
    for tabla in tablas:
        for fk in tabla.foreign_key_constraints:
            fk.ddl_if(dialect="sqlite")
        for columna in tabla.columns:
            if getattr(getattr(columna.type, "impl", columna.type), "length", None):
                columna.type = String()
    SQLModel.metadata.create_all(engine, tables=tablas)


def create_db_and_tables() -> None:
    """Crea solo las tablas de la intranet (esquema public)."""
    from app.models.user import User
    from app.models.role import Role
    from app.models.area import Area
    from app.models.sede import Sede
    from app.models.area_sede import AreaSede
    from app.models.plataforma_perfil import PlataformaPerfil
    from app.models.draft import FormDraft
    from app.models.learned_synonym import LearnedSynonym
    from app.models.user_tool import UserTool
    from app.models.global_config import GlobalConfig
    from app.models.area_acceso import UsuarioPermiso, HerramientaAcceso

    intranet_table_names = {
        "user", "role", "area", "sede", "area_sede", "plataforma_perfil", "form_drafts",
        "learned_synonyms",
        "user_tools", "global_config",
        "usuario_permiso", "herramienta_acceso",
    }
    tables = [
        SQLModel.metadata.tables[t]
        for t in intranet_table_names
        if t in SQLModel.metadata.tables
    ]
    SQLModel.metadata.create_all(get_engine(), tables=tables)


def get_db():
    with Session(get_engine()) as session:
        yield session
