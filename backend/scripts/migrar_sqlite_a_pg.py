#!/usr/bin/env python3
"""
Migra los SQLite del backend (oc, financiero, personal, sgc, gerencial) a PostgreSQL, un esquema por base.

    python scripts/migrar_sqlite_a_pg.py <carpeta_con_los_.db> [url_postgres]     (sin url usa ZYMO_DATABASE_URL)

Correr con el backend DETENIDO y antes de arrancar la versión nueva (si ya arrancó, las tablas pueden tener datos y el
script se niega a cargar). Los .db se abren en solo lectura. Todo va en una transacción: o cuadra completo o no queda nada.
Día del corte (en el servidor). El push a master despliega solo: si el backend nuevo arranca ANTES de migrar, los usuarios
ven los módulos vacíos y el script se niega a cargar.
    1. ops/backup/daily-copy.sh  (con el backend aún arriba) y confirmar que terminó OK.
    2. Desactivar temporalmente el webhook de despliegue (~/webhook/deploy-intranet.sh).
    3. docker compose stop backend
    4. Subir la rama a master, git pull en el servidor y docker compose build backend   (sin `up`)
    5. docker compose run --rm --no-deps backend python scripts/migrar_sqlite_a_pg.py /app/data
    6. Solo si terminó con "MIGRACIÓN OK": docker compose up -d backend, probar y reactivar el webhook.
Si falla en el paso 5 no queda ningún dato cargado: se vuelve al commit anterior, build y up (los .db siguen intactos).
Una vez que los usuarios escriben en PostgreSQL ya no hay regreso a los .db sin perder esos cambios.

Sale con código 1 si una tabla o columna del origen no tiene destino, si un valor no se puede convertir, si una tabla
destino ya tiene datos o si al final no cuadran los conteos o las sumas de las columnas decimales (dinero).
"""
import json
import math
import os
import sqlite3
import sys
import uuid
from datetime import date, datetime, time, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# archivo → esquema
BASES = {"oc.db": "compras", "financiero.db": "financiero", "personal.db": "personal", "sgc.db": "sgc", "gerencial.db": "gerencial"}
# Heredadas: el código ya no las lee. NO se migran; se listan con sus conteos y los archivos se conservan.
HEREDADAS = {"intranet.db": "la base principal vive en PostgreSQL (public) desde antes", "agents.db": "agentes de IA retirados"}
# Tablas y columnas que existen en producción pero ya no tienen modelo: se copian tal cual para no perder datos.
TABLAS_SIN_MODELO = {"personal": {"ptc_area_config", "ptc_empresa", "ptc_evento_documento", "ptc_orden_dia"}}
COLUMNAS_SIN_MODELO = {"personal": {"ptc_evento": {"teams_join_url", "teams_event_id"},
                                    "ptc_evento_persona": {"evaluacion_puntaje", "motivo_inasistencia"}}}


class Fallo(Exception):
    """La migración no puede continuar o no cuadra."""


def convertir(valor, tipo: str):
    """Valor leído de SQLite → valor para la columna PostgreSQL de `tipo`. ValueError si no se puede sin perder información."""
    if valor is None or (valor == "" and tipo != "text"):
        return None
    if isinstance(valor, bytes):
        raise ValueError("valor binario")
    if tipo == "boolean":
        v = str(valor).strip().lower()
        if v in ("1", "true"):
            return True
        if v in ("0", "false"):
            return False
        raise ValueError("no es booleano")
    if tipo == "timestamp":
        d = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
        return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d
    if tipo == "date":
        d = datetime.fromisoformat(str(valor).strip())
        if d.time() != time.min:
            raise ValueError("fecha con hora")
        return d.date()
    if tipo == "uuid":
        return str(uuid.UUID(str(valor)))
    if tipo == "integer":
        n = float(valor)
        if not n.is_integer():
            raise ValueError("no es entero")
        return int(n) if isinstance(valor, str) else int(valor)
    if tipo == "float":
        n = float(valor)
        if not math.isfinite(n):
            raise ValueError("número no finito")
        return n
    if tipo == "json":
        texto = str(valor)
        json.loads(texto)
        return texto  # el texto original, sin re-serializar
    texto = str(valor)
    if "\x00" in texto:
        raise ValueError("contiene el carácter NUL")
    return texto


def tipo_destino(data_type: str) -> str:
    t = data_type.lower()
    if t.startswith("timestamp"):
        return "timestamp"
    if t in ("boolean", "date", "uuid", "json"):
        return t
    if t in ("smallint", "integer", "bigint"):
        return "integer"
    if t in ("double precision", "real", "numeric"):
        return "float"
    return "text"


def tipo_ddl(declarado: str) -> str:
    """Tipo PostgreSQL para una tabla/columna sin modelo, a partir del tipo declarado en SQLite."""
    t = declarado.upper()
    if "BOOL" in t:
        return "boolean"
    if "INT" in t:
        return "integer"
    if any(x in t for x in ("FLOA", "REAL", "DOUB")):
        return "double precision"
    if "DATETIME" in t or "TIMESTAMP" in t:
        return "timestamp"
    if t == "DATE":
        return "date"
    return "text"


def q(nombre: str) -> str:
    return '"' + nombre.replace('"', '""') + '"'


def abrir(ruta: Path) -> sqlite3.Connection:
    return sqlite3.connect(ruta.resolve().as_uri() + "?mode=ro", uri=True)


def tablas_sqlite(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def columnas_sqlite(con, tabla):
    """[(nombre, tipo_declarado, posición_en_pk)]"""
    return [(r[1], r[2], r[5]) for r in con.execute(f"PRAGMA table_info({q(tabla)})")]


def revisar_archivos(carpeta: Path) -> None:
    presentes = {p.name for p in carpeta.glob("*.db")}
    problemas = [f"falta {n} en {carpeta}" for n in BASES if n not in presentes]
    problemas += [f"{n}: base desconocida, no tiene destino" for n in sorted(presentes - set(BASES) - set(HEREDADAS))]
    for nombre in sorted(presentes & set(HEREDADAS)):
        con = abrir(carpeta / nombre)
        conteos = ", ".join(f"{t}={con.execute(f'SELECT COUNT(*) FROM {q(t)}').fetchone()[0]}" for t in tablas_sqlite(con))
        con.close()
        print(f"[NO SE MIGRA] {nombre} ({HEREDADAS[nombre]}): {conteos or 'sin tablas'}")
    if problemas:
        raise Fallo("\n".join(problemas))


def migrar(carpeta: Path, url: str) -> None:
    revisar_archivos(carpeta)

    from psycopg2.extras import execute_values
    from sqlalchemy import inspect, text
    from sqlmodel import SQLModel

    from app.config import settings
    settings.zymo_database_url = url
    from app import database
    from app.financiero_database import create_financiero_tables
    from app.gerencial_database import create_gerencial_tables
    from app.oc_database import create_oc_tables
    from app.personal_database import create_personal_tables
    from app.sgc_database import create_sgc_tables
    import app.models.financiero, app.models.mantenimiento, app.models.oc, app.models.sgc  # noqa: E401,F401

    # 1) Estructura vacía (sin semillas)
    for crear in (create_oc_tables, create_financiero_tables, create_personal_tables, create_sgc_tables, create_gerencial_tables):
        crear()

    modelos = SQLModel.metadata.tables
    orden = {t.name: i for i, t in enumerate(SQLModel.metadata.sorted_tables)}  # padres antes que hijos

    fuentes = {archivo: abrir(carpeta / archivo) for archivo in BASES}
    resumen = []
    try:
        with database.get_engine().begin() as conn:  # una sola transacción para todo
            cursor = conn.connection.cursor()
            problemas: list[str] = []
            avisos: list[str] = []
            plan = []  # (archivo, esquema, tabla, columnas_origen, columnas_destino)

            # 2) Cada tabla y columna del origen debe tener destino, y el destino debe estar vacío
            for archivo, esquema in BASES.items():
                con = fuentes[archivo]
                tablas = tablas_sqlite(con)
                if not tablas:
                    problemas.append(f"{archivo}: no tiene tablas")
                for t in tablas:
                    cols = columnas_sqlite(con, t)
                    if t in TABLAS_SIN_MODELO.get(esquema, ()):
                        defs = [f"{q(n)} {tipo_ddl(d)}" for n, d, _ in cols]
                        pk = [q(n) for n, _, i in sorted(cols, key=lambda c: c[2]) if i]
                        if pk:
                            defs.append(f"PRIMARY KEY ({', '.join(pk)})")
                        conn.execute(text(f"CREATE TABLE IF NOT EXISTS {esquema}.{q(t)} ({', '.join(defs)})"))
                    for n, d, _ in cols:
                        if n in COLUMNAS_SIN_MODELO.get(esquema, {}).get(t, ()):
                            conn.execute(text(f"ALTER TABLE {esquema}.{q(t)} ADD COLUMN IF NOT EXISTS {q(n)} {tipo_ddl(d)}"))

                insp = inspect(conn)
                destino = set(insp.get_table_names(schema=esquema))
                for t in sorted(destino):
                    if conn.execute(text(f"SELECT EXISTS (SELECT 1 FROM {esquema}.{q(t)})")).scalar():
                        problemas.append(f"{esquema}.{t}: la tabla destino YA TIENE DATOS; no se carga encima")
                for t in sorted(destino - set(tablas)):
                    avisos.append(f"{esquema}.{t}: no existe en {archivo}, queda vacía")
                for t in sorted(tablas, key=lambda n: (orden.get(n, len(orden)), n)):
                    origen = [c[0] for c in columnas_sqlite(con, t)]
                    if t not in destino:
                        n = con.execute(f"SELECT COUNT(*) FROM {q(t)}").fetchone()[0]
                        problemas.append(f"{archivo}: la tabla {t} ({n} filas) no tiene destino")
                        continue
                    cols_destino = {c["name"]: c for c in insp.get_columns(t, schema=esquema)}
                    sobran = [c for c in origen if c not in cols_destino]
                    if sobran:
                        problemas.append(f"{archivo}: columnas de {t} sin destino: {', '.join(sobran)}")
                        continue
                    plan.append((archivo, esquema, t, origen, cols_destino))
            if problemas:
                raise Fallo("\n".join(problemas))

            # 3) Conversión y carga
            for archivo, esquema, t, origen, cols_destino in plan:
                tipos = {n: tipo_destino(str(c["type"]).replace("DOUBLE_PRECISION", "double precision")) for n, c in cols_destino.items()}
                relleno = {}  # columnas del destino que el origen no tiene
                for n, c in cols_destino.items():
                    if n in origen:
                        continue
                    defecto = modelos[t].columns[n].default if t in modelos and n in modelos[t].columns else None
                    if defecto is not None and (defecto.is_scalar or defecto.is_callable):
                        relleno[n] = defecto.arg if defecto.is_scalar else defecto.arg(None)
                        avisos.append(f"{esquema}.{t}.{n}: no está en el origen, se llena con el valor por defecto")
                    elif not c["nullable"]:
                        problemas.append(f"{esquema}.{t}.{n}: obligatoria, no está en el origen y no tiene valor por defecto")
                    else:
                        avisos.append(f"{esquema}.{t}.{n}: no está en el origen, queda en NULL")

                filas = []
                nulas: set[str] = set()
                vacias: dict[str, int] = {}
                cursor_origen = fuentes[archivo].execute(f"SELECT {', '.join(map(q, origen))} FROM {q(t)}")
                for numero, fila in enumerate(cursor_origen, start=1):
                    nueva = []
                    for n, valor in zip(origen, fila):
                        try:
                            v = convertir(valor, tipos[n])
                        except (ValueError, TypeError, OverflowError) as exc:
                            problemas.append(f"{archivo}: {t}.{n}, fila {numero}: {exc} ({valor!r:.40}) → {tipos[n]}")
                            v = None
                        else:
                            if v is None:
                                nulas.add(n)
                                if valor == "":
                                    vacias[n] = vacias.get(n, 0) + 1
                        nueva.append(v)
                    filas.append(tuple(nueva) + tuple(relleno.values()))
                for n, k in vacias.items():
                    avisos.append(f"{esquema}.{t}.{n}: {k} texto(s) vacío(s) en columna {tipos[n]} pasan a NULL")
                # SQLite dejaba NULL donde el modelo no lo admite: se conserva el dato y se relaja la columna
                for n in sorted(nulas):
                    if not cols_destino[n]["nullable"]:
                        conn.execute(text(f"ALTER TABLE {esquema}.{q(t)} ALTER COLUMN {q(n)} DROP NOT NULL"))
                        avisos.append(f"{esquema}.{t}.{n}: el origen trae NULL; se quitó NOT NULL en el destino")
                if problemas:
                    continue  # seguir revisando para reportar todo de una vez
                if filas:
                    columnas = ", ".join(map(q, [*origen, *relleno]))
                    execute_values(cursor, f"INSERT INTO {esquema}.{q(t)} ({columnas}) VALUES %s", filas, page_size=500)
            if problemas:
                raise Fallo("\n".join(problemas[:50]) + (f"\n… y {len(problemas) - 50} más" if len(problemas) > 50 else ""))

            # 4) Secuencias: continúan después del mayor id (o del contador AUTOINCREMENT de SQLite, si es mayor)
            for archivo, esquema, t, origen, cols_destino in plan:
                for n in cols_destino:
                    seq = conn.execute(text("SELECT pg_get_serial_sequence(:t, :c)"), {"t": f"{esquema}.{t}", "c": n}).scalar()
                    if not seq:
                        continue
                    ultimo = conn.execute(text(f"SELECT COALESCE(MAX({q(n)}), 0) FROM {esquema}.{q(t)}")).scalar()
                    con = fuentes[archivo]
                    if con.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone():
                        fila = con.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (t,)).fetchone()
                        ultimo = max(ultimo, int(fila[0]) if fila else 0)
                    conn.execute(text("SELECT setval(CAST(:s AS regclass), :v, :usado)"), {"s": seq, "v": max(ultimo, 1), "usado": ultimo > 0})

            # 5) Verificación: conteos por tabla y sumas de las columnas decimales (el dinero)
            for archivo, esquema, t, origen, cols_destino in plan:
                con = fuentes[archivo]
                antes = con.execute(f"SELECT COUNT(*) FROM {q(t)}").fetchone()[0]
                despues = conn.execute(text(f"SELECT COUNT(*) FROM {esquema}.{q(t)}")).scalar()
                if antes != despues:
                    problemas.append(f"{esquema}.{t}: {antes} filas en origen, {despues} en destino")
                sumas = []
                for n in origen:
                    if tipo_destino(str(cols_destino[n]["type"]).replace("DOUBLE_PRECISION", "double precision")) != "float":
                        continue
                    a = math.fsum(float(r[0]) for r in con.execute(f"SELECT {q(n)} FROM {q(t)}") if r[0] not in (None, ""))
                    b = math.fsum(float(r[0]) for r in conn.execute(text(f"SELECT {q(n)} FROM {esquema}.{q(t)}")) if r[0] is not None)
                    if not math.isclose(a, b, rel_tol=1e-12, abs_tol=0.001):
                        problemas.append(f"{esquema}.{t}.{n}: suma origen {a!r} ≠ destino {b!r}")
                    sumas.append(f"suma {n}={b:,.2f}")
                resumen.append(f"  {esquema}.{t}: {despues} filas  {' '.join(sumas)}")
            if problemas:
                raise Fallo("\n".join(problemas))
    finally:
        for con in fuentes.values():
            con.close()

    for a in avisos:
        print(f"[aviso] {a}")
    print("\n".join(resumen))
    print(f"MIGRACIÓN OK: {len(resumen)} tablas cuadran.")


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 2
    url = sys.argv[2] if len(sys.argv) == 3 else os.environ.get("ZYMO_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        print("Falta la URL de PostgreSQL (segundo argumento o ZYMO_DATABASE_URL).")
        return 2
    try:
        migrar(Path(sys.argv[1]), url)
    except Fallo as exc:
        print(f"MIGRACIÓN CANCELADA (no se cargó ningún dato):\n{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
