#!/usr/bin/env python3
"""Chequeo del script de migración.

    python scripts/migrar_sqlite_a_pg_selfcheck.py

Sin variables revisa las conversiones y los rechazos de archivos. Con PG_PRUEBA_URL apuntando a un PostgreSQL
DESECHABLE y vacío (nunca el de producción) hace además una migración completa con datos inventados.
"""
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import migrar_sqlite_a_pg as m  # noqa: E402


def falla(fn, *args) -> str:
    try:
        fn(*args)
    except (ValueError, m.Fallo) as exc:
        return str(exc)
    raise AssertionError(f"{fn.__name__}{args} debía fallar")


def conversiones() -> None:
    assert m.convertir(0, "boolean") is False and m.convertir("1", "boolean") is True
    falla(m.convertir, 2, "boolean")
    assert m.convertir("2026-01-02 03:04:05.000006", "timestamp") == datetime(2026, 1, 2, 3, 4, 5, 6)
    assert m.convertir("2026-01-02T03:00:00-05:00", "timestamp") == datetime(2026, 1, 2, 8)
    assert m.convertir("2026-01-02", "date") == date(2026, 1, 2)
    falla(m.convertir, "2026-01-02 10:00:00", "date")
    falla(m.convertir, "ayer", "timestamp")
    assert m.convertir("0" * 31 + "a", "uuid") == "00000000-0000-0000-0000-00000000000a"
    assert m.convertir('[{"a": "ñ"}]', "json") == '[{"a": "ñ"}]'
    falla(m.convertir, "{roto", "json")
    assert m.convertir(3.0, "integer") == 3
    falla(m.convertir, 3.5, "integer")
    assert m.convertir("", "text") == "" and m.convertir("", "date") is None and m.convertir(None, "boolean") is None
    falla(m.convertir, b"x", "text")
    falla(m.convertir, "a\x00b", "text")


def crear_bases(carpeta: Path) -> None:
    for nombre in m.BASES:
        sqlite3.connect(carpeta / nombre).close()

    def sql(nombre: str, script: str) -> None:
        con = sqlite3.connect(carpeta / nombre)
        con.executescript(script)
        con.close()

    sql("oc.db", """CREATE TABLE oc_config (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO oc_config VALUES ('consecutivo:OS-2026-', '7');
        CREATE TABLE mnt_solicitudes (id INTEGER PRIMARY KEY, consecutivo TEXT, titulo TEXT, descripcion TEXT,
          tipo_mantenimiento TEXT, clasificacion TEXT, modalidad TEXT, estado TEXT, solicitante_id INTEGER,
          created_at DATETIME, updated_at DATETIME, monto_real REAL);
        INSERT INTO mnt_solicitudes VALUES (41, 'MNT-1', 'Montacargas dañado en la bodega número uno', 'd', 't', 'c', 'm',
          'solicitud', 1, '2026-01-01 10:00:00', '2026-01-01 10:00:00', 1234567.89);""")
    sql("financiero.db", """CREATE TABLE fin_tipos_gasto (id INTEGER PRIMARY KEY, nombre TEXT, activo BOOLEAN, created_at DATETIME);
        INSERT INTO fin_tipos_gasto VALUES (3, 'Operación', 1, '2026-01-01 00:00:00');""")
    sql("personal.db", """CREATE TABLE ptc_config (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO ptc_config VALUES ('organigrama_seed_v2', 'done');
        CREATE TABLE ptc_empresa (id INTEGER PRIMARY KEY, nombre TEXT);
        INSERT INTO ptc_empresa VALUES (1, 'Antigua');""")
    sql("sgc.db", "CREATE TABLE sgc_proveedores (id CHAR(32) PRIMARY KEY, nombre TEXT, activo BOOLEAN, created_at DATETIME, sobra TEXT);")
    sql("gerencial.db", """CREATE TABLE gerencial_ordenes (id TEXT PRIMARY KEY, creada_por_id INTEGER, creada_por_nombre TEXT,
        destinatario_id INTEGER, destinatario_nombre TEXT, destinatario_area TEXT, titulo TEXT, descripcion TEXT, estado TEXT,
        notificacion_enviada BOOLEAN, created_at DATETIME, updated_at DATETIME);""")


def completa(url: str) -> None:
    from sqlalchemy import create_engine, text

    with tempfile.TemporaryDirectory() as tmp:
        carpeta = Path(tmp)
        crear_bases(carpeta)
        assert "sobra" in falla(m.migrar, carpeta, url), "una columna sin destino debe cancelar"
        motor = create_engine(url)
        with motor.connect() as c:
            assert c.execute(text("SELECT COUNT(*) FROM compras.oc_config")).scalar() == 0, "cancelado = nada cargado"
        con = sqlite3.connect(carpeta / "sgc.db")
        con.execute("ALTER TABLE sgc_proveedores DROP COLUMN sobra")
        con.commit()
        con.close()
        m.migrar(carpeta, url)
        with motor.begin() as c:
            assert float(c.execute(text("SELECT monto_real FROM compras.mnt_solicitudes WHERE id=41")).scalar()) == 1234567.89
            assert c.execute(text("SELECT nextval(pg_get_serial_sequence('compras.mnt_solicitudes', 'id'))")).scalar() == 42
            assert c.execute(text("SELECT nombre FROM personal.ptc_empresa")).scalar() == "Antigua"
            assert c.execute(text("SELECT personal.sin_acentos('NIÑO Lucía')")).scalar() == "nino lucia"
        assert "YA TIENE DATOS" in falla(m.migrar, carpeta, url)
        motor.dispose()


if __name__ == "__main__":
    conversiones()
    with tempfile.TemporaryDirectory() as tmp:
        assert "falta oc.db" in falla(m.revisar_archivos, Path(tmp))
        crear_bases(Path(tmp))
        sqlite3.connect(Path(tmp) / "otra.db").close()
        assert "otra.db" in falla(m.revisar_archivos, Path(tmp))
    if os.environ.get("PG_PRUEBA_URL"):
        completa(os.environ["PG_PRUEBA_URL"])
        print("OK: conversiones y migración completa")
    else:
        print("OK: conversiones (define PG_PRUEBA_URL para la migración completa)")
