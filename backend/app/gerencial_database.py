"""
Base de datos del módulo gerencial (PostgreSQL, esquema `gerencial`).

- gerencial_tareas: tareas de Andrés/Andrea con descripción gerencial
- gerencial_ordenes: órdenes directas del gerente a áreas
"""
import uuid
from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel, Session

from app.database import crear_engine_esquema, crear_tablas

_gerencial_engine = None


def get_gerencial_engine():
    global _gerencial_engine
    if _gerencial_engine is None:
        _gerencial_engine = crear_engine_esquema("gerencial")
    return _gerencial_engine


def get_gerencial_db():
    with Session(get_gerencial_engine()) as session:
        yield session


# ── Modelos ────────────────────────────────────────────────────────────────────

class GerencialTarea(SQLModel, table=True):
    __tablename__ = "gerencial_tareas"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)

    # Quién y cuándo
    subido_por_id: int
    subido_por_nombre: str = ""
    fecha: date = Field(default_factory=date.today)

    # Tiempo de ejecución
    hora_inicio: Optional[datetime] = None
    hora_cierre: Optional[datetime] = None
    tiempo_total_minutos: Optional[int] = None  # calculado

    # Clasificación
    etiqueta: str = "tareas_diarias"
    # Valores: desarrollos / actualizaciones / auditorias / implementacion_okr / tareas_diarias
    plataforma: str = "transversal"
    # Valores: logimat1 / logimat2 / imccargo / imcdeposito / transversal

    # Contenido
    titulo: str
    descripcion_tecnica: str
    descripcion_gerencial: Optional[str] = None   # ZYMO la genera
    impacto: Optional[str] = None                  # ZYMO lo evalúa

    # Estado
    estado: str = "en_progreso"
    # Valores: completada / en_progreso / bloqueada

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class GerencialOrden(SQLModel, table=True):
    __tablename__ = "gerencial_ordenes"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)

    # Quién la crea
    creada_por_id: int
    creada_por_nombre: str = ""

    # Destinatario
    destinatario_id: int
    destinatario_nombre: str = ""
    destinatario_area: str = ""

    # Contenido
    titulo: str
    descripcion: Optional[str] = None

    # Estado
    estado: str = "pendiente"
    # Valores: pendiente / en_progreso / completada

    notificacion_enviada: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# ── Creación de tablas ─────────────────────────────────────────────────────────

_GERENCIAL_TABLES = {"gerencial_tareas", "gerencial_ordenes"}


def create_gerencial_tables() -> None:
    crear_tablas(get_gerencial_engine(), _GERENCIAL_TABLES)
