"""Pruebas del módulo de compras (OC): consecutivos, número de OC único, eliminar solicitud,
acceso a la solicitud, gestionar y transiciones de estado.

Todo corre contra SQLite en memoria (bases OC, principal y Financiero separadas, como en producción).
No se prueban correos, PDF real, extractor de cotizaciones ni pantallas.
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi import BackgroundTasks, HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import oc_database
from app.core.deps import require_admin
from app.models.financiero import FacturaProveedor
from app.models.oc import (
    CotizacionProveedor, EliminacionOC, EstadoOC, HistorialEstado, OrdenCompra, SolicitudOC,
)
from app.models.role import Role  # noqa: F401  (registra la tabla)
from app.models.area_acceso import UsuarioPermiso  # noqa: F401
from app.models.user import User
from app.routers.oc import documentos, solicitudes as sol
from app.services.consecutivos import liberar_consecutivo, siguiente_consecutivo
from app.services.oc_proforma import obtener_solicitud_con_acceso

OS = "OS-2026-"


def memoria():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@pytest.fixture
def oc():
    eng = memoria()
    with patch.object(oc_database, "get_oc_engine", return_value=eng):
        oc_database.create_oc_tables()  # mismas tablas e índices únicos que en producción
    with Session(eng) as s:
        yield s


@pytest.fixture
def db():
    eng = memoria()
    SQLModel.metadata.create_all(
        eng, tables=[SQLModel.metadata.tables[t] for t in ("user", "role", "usuario_permiso", "herramienta_acceso")]
    )
    with Session(eng) as s:
        s.add_all([
            User(id=1, email="admin@x.co", hashed_password="x", role="admin", full_name="Admin"),
            User(id=2, email="compras@x.co", hashed_password="x", area="Compras", full_name="Compras"),
            User(id=3, email="sol@x.co", hashed_password="x", area="Comercial", full_name="Solicitante"),
            User(id=4, email="otro@x.co", hashed_password="x", area="Comercial", full_name="Otro"),
        ])
        s.commit()
        yield s


@pytest.fixture
def fin():
    eng = memoria()
    SQLModel.metadata.create_all(eng, tables=[SQLModel.metadata.tables["fin_facturas"]])
    with Session(eng) as s:
        yield s


@pytest.fixture(autouse=True)
def sin_disco(tmp_path, monkeypatch):
    """Ninguna prueba toca /app/data: los directorios de archivos apuntan a una carpeta temporal."""
    monkeypatch.setattr(sol, "_SOLICITUDES_DIR", tmp_path / "solicitudes")
    monkeypatch.setattr(sol, "_COTIZACIONES_DIR_SOL", tmp_path / "cotizaciones")
    monkeypatch.setattr(documentos, "OC_DOCS_DIR", tmp_path / "oc_docs")
    monkeypatch.setattr(documentos, "_generar_pdf", lambda *a, **k: None)


def nueva(oc: Session, estado: EstadoOC = EstadoOC.nueva, **kw) -> SolicitudOC:
    s = SolicitudOC(
        consecutivo_os=kw.pop("consecutivo_os", None) or siguiente_consecutivo(oc, OS, SolicitudOC.consecutivo_os),
        descripcion="Sillas", cantidad=2, solicitante_nombre="Solicitante",
        solicitante_email="sol@x.co", estado=estado, **kw,
    )
    oc.add(s)
    oc.commit()
    return s


def con_cotizacion_aprobada(oc: Session, s: SolicitudOC) -> CotizacionProveedor:
    c = CotizacionProveedor(solicitud_id=s.id, proveedor_nombre="Prov", valor_unitario=10, valor_total=20, aprobada=True)
    oc.add(c)
    oc.commit()
    return c


def generar_oc(oc, db, s, **kw) -> OrdenCompra:
    return documentos.generar_orden_compra(s.id, current_user=db.get(User, 2), oc_db=oc, db=db, **kw)


def eliminar(oc, db, fin, s, motivo="Duplicada por error", liberar=False):
    payload = sol.EliminarSolicitudPayload(motivo=motivo, liberar_numero=liberar)
    return sol.eliminar_solicitud(s.id, payload, current_user=db.get(User, 1), oc_db=oc, fin_db=fin)


# ── Consecutivos OS/OC ────────────────────────────────────────────────────────

def test_consecutivo_empieza_en_uno_y_avanza(oc):
    assert [nueva(oc).consecutivo_os for _ in range(3)] == [f"{OS}0001", f"{OS}0002", f"{OS}0003"]


def test_consecutivo_no_se_reutiliza_tras_borrar_la_fila(oc):
    s = nueva(oc)
    oc.delete(s)
    oc.commit()
    assert nueva(oc).consecutivo_os == f"{OS}0002"


def test_consecutivo_respeta_numeros_mayores_ya_existentes(oc):
    nueva(oc, consecutivo_os=f"{OS}0040")  # fila importada a mano con un número alto
    assert nueva(oc).consecutivo_os == f"{OS}0041"


def test_numero_liberado_pero_ocupado_no_se_entrega(oc):
    for _ in range(3):
        nueva(oc)
    liberar_consecutivo(oc, f"{OS}0002")  # liberado pero sigue ocupado: no se entrega
    assert siguiente_consecutivo(oc, OS, SolicitudOC.consecutivo_os) == f"{OS}0004"


# ── Número de OC único ────────────────────────────────────────────────────────

def test_indice_unico_impide_dos_ordenes_con_el_mismo_numero(oc):
    s = nueva(oc)
    c = con_cotizacion_aprobada(oc, s)
    oc.add_all([OrdenCompra(solicitud_id=s.id, cotizacion_id=c.id, numero_oc="OC-2026-0001") for _ in range(2)])
    with pytest.raises(IntegrityError):
        oc.commit()


def test_generar_oc_numera_seguido_y_regenerar_conserva_el_numero(oc, db):
    a, b = nueva(oc), nueva(oc)
    con_cotizacion_aprobada(oc, a)
    con_cotizacion_aprobada(oc, b)
    na = generar_oc(oc, db, a).numero_oc
    nb = generar_oc(oc, db, b).numero_oc
    assert na.endswith("-0001") and nb.endswith("-0002")
    assert generar_oc(oc, db, a, forzar=True).numero_oc == na
    assert len(oc.exec(select(OrdenCompra)).all()) == 2


def test_si_falla_el_pdf_el_numero_de_oc_queda_consumido(oc, db, monkeypatch):
    a, b = nueva(oc), nueva(oc)
    con_cotizacion_aprobada(oc, a)
    con_cotizacion_aprobada(oc, b)

    def falla(*_a, **_k):
        raise RuntimeError("PDF")

    monkeypatch.setattr(documentos, "_generar_pdf", falla)
    with pytest.raises(RuntimeError):
        generar_oc(oc, db, a)
    assert oc.exec(select(OrdenCompra)).all() == []
    monkeypatch.setattr(documentos, "_generar_pdf", lambda *x, **k: None)
    assert generar_oc(oc, db, b).numero_oc.endswith("-0002")


# ── Eliminar solicitud ────────────────────────────────────────────────────────

def test_eliminar_exige_motivo():
    with pytest.raises(ValidationError):
        sol.EliminarSolicitudPayload(motivo="  ")
    with pytest.raises(ValidationError):
        sol.EliminarSolicitudPayload()


def test_eliminar_solo_admin(db):
    with pytest.raises(HTTPException) as e:
        require_admin(db.get(User, 2))
    assert e.value.status_code == 403


def test_eliminar_con_facturas_responde_409_y_no_borra(oc, db, fin):
    s = nueva(oc)
    fin.add(FacturaProveedor(solicitud_id=s.id, cotizacion_id=uuid.uuid4()))
    fin.commit()
    with pytest.raises(HTTPException) as e:
        eliminar(oc, db, fin, s)
    assert e.value.status_code == 409
    assert oc.get(SolicitudOC, s.id) is not None


def test_eliminar_borra_todo_deja_bitacora_y_no_reutiliza_numeros(oc, db, fin):
    s = nueva(oc, EstadoOC.aprobada)
    con_cotizacion_aprobada(oc, s)
    numero_oc = generar_oc(oc, db, s).numero_oc
    oc.add(HistorialEstado(solicitud_id=s.id, estado_nuevo="aprobada"))
    oc.commit()
    sid = s.id
    eliminar(oc, db, fin, s, motivo="  Duplicada por error  ")
    oc.expire_all()
    assert oc.get(SolicitudOC, sid) is None
    for modelo in (CotizacionProveedor, OrdenCompra, HistorialEstado):
        assert oc.exec(select(modelo).where(modelo.solicitud_id == sid)).all() == []
    b = oc.exec(select(EliminacionOC)).one()
    assert (b.motivo, b.consecutivo_os, b.numeros_oc, b.numero_liberado) == (
        "Duplicada por error", f"{OS}0001", numero_oc, False)
    assert nueva(oc).consecutivo_os == f"{OS}0002"


def test_eliminar_con_liberar_numero_permite_reusar_os_y_oc(oc, db, fin):
    s = nueva(oc)
    con_cotizacion_aprobada(oc, s)
    numero_oc = generar_oc(oc, db, s).numero_oc
    eliminar(oc, db, fin, s, liberar=True)
    t = nueva(oc)
    con_cotizacion_aprobada(oc, t)
    assert t.consecutivo_os == f"{OS}0001"
    assert generar_oc(oc, db, t).numero_oc == numero_oc


# ── Acceso a la solicitud (solicitante, compras, admin) ───────────────────────

@pytest.mark.parametrize("user_id, permitido", [(1, True), (2, True), (3, True), (4, False)])
def test_acceso_a_solicitud_historial_y_orden(oc, db, user_id, permitido):
    s = nueva(oc)
    con_cotizacion_aprobada(oc, s)
    generar_oc(oc, db, s)
    u = db.get(User, user_id)
    lecturas = [
        lambda: sol.get_solicitud(s.id, current_user=u, db=db, oc_db=oc),
        lambda: sol.get_historial_estados(s.id, current_user=u, db=db, oc_db=oc),
        lambda: documentos.obtener_orden_por_solicitud(s.id, current_user=u, db=db, oc_db=oc),
        lambda: obtener_solicitud_con_acceso(s.id, u, db, oc),  # adjuntos y cotizaciones usan este mismo control
    ]
    for leer in lecturas:
        if permitido:
            leer()
        else:
            with pytest.raises(HTTPException) as e:
                leer()
            assert e.value.status_code == 403


def test_acceso_inexistente_404_y_adjuntos_bloqueados_si_cerrada(oc, db):
    with pytest.raises(HTTPException) as e:
        obtener_solicitud_con_acceso(uuid.uuid4(), db.get(User, 1), db, oc)
    assert e.value.status_code == 404
    s = nueva(oc, EstadoOC.cerrada)
    obtener_solicitud_con_acceso(s.id, db.get(User, 3), db, oc)  # leer sí
    with pytest.raises(HTTPException) as e:
        obtener_solicitud_con_acceso(s.id, db.get(User, 3), db, oc, modifica=True)
    assert e.value.status_code == 409


# ── Gestionar solicitud ───────────────────────────────────────────────────────

def test_gestionar_no_edita_aval_ni_datos_de_factura(oc, db):
    s = nueva(oc, EstadoOC.aprobada, aval_compra="Directora", numero_factura="F-1")
    payload = sol.GestionPayload(plataforma="SAP", aval_compra="Otro", numero_factura="F-9",
                                 observacion_contabilidad="x")
    r = sol.gestionar_solicitud(s.id, payload, current_user=db.get(User, 2), oc_db=oc)
    assert (r.plataforma, r.aval_compra, r.numero_factura, r.observacion_contabilidad) == (
        "SAP", "Directora", "F-1", None)


@pytest.mark.parametrize("estado", [EstadoOC.cerrada, EstadoOC.cancelada])
def test_gestionar_bloqueado_si_cerrada_o_cancelada(oc, db, estado):
    s = nueva(oc, estado)
    with pytest.raises(HTTPException) as e:
        sol.gestionar_solicitud(s.id, sol.GestionPayload(plataforma="SAP"), current_user=db.get(User, 2), oc_db=oc)
    assert e.value.status_code == 409


# ── Transiciones de estado ────────────────────────────────────────────────────

def cambiar(oc, db, s, estado):
    return sol.cambiar_estado(s.id, sol.EstadoPayload(estado=estado), BackgroundTasks(),
                              current_user=db.get(User, 2), oc_db=oc)


def test_flujo_completo_registra_historial(oc, db):
    s = nueva(oc)
    camino = [EstadoOC.en_cotizacion, EstadoOC.pendiente_aprobacion, EstadoOC.aprobada,
              EstadoOC.oc_enviada, EstadoOC.oc_en_plataforma, EstadoOC.cerrada]
    for estado in camino:
        assert cambiar(oc, db, s, estado).estado == estado
    hist = oc.exec(select(HistorialEstado).where(HistorialEstado.solicitud_id == s.id)
                   .order_by(HistorialEstado.fecha)).all()
    assert [h.estado_nuevo for h in hist] == [e.value for e in camino]


@pytest.mark.parametrize("desde, hacia", [
    (EstadoOC.nueva, EstadoOC.aprobada),
    (EstadoOC.en_cotizacion, EstadoOC.oc_enviada),
    (EstadoOC.aprobada, EstadoOC.cerrada),
    (EstadoOC.cerrada, EstadoOC.en_cotizacion),
    (EstadoOC.cancelada, EstadoOC.en_cotizacion),
    (EstadoOC.en_correccion, EstadoOC.aprobada),
])
def test_transiciones_invalidas_responden_422(oc, db, desde, hacia):
    s = nueva(oc, desde)
    with pytest.raises(HTTPException) as e:
        cambiar(oc, db, s, hacia)
    assert e.value.status_code == 422
    oc.refresh(s)
    assert s.estado == desde


# ── Cancelación directiva y modificaciones de compras (2026-12-16) ────────────

import asyncio  # noqa: E402

from app.models.oc import ModificacionOC  # noqa: E402
from app.models.role import Role as _Role  # noqa: E402
from app.routers.financiero import facturas as fin_facturas  # noqa: E402
from app.routers.oc import cotizaciones as cot, modificaciones as mod  # noqa: E402
from app.services import historial as historial_svc  # noqa: E402

DIRECTORA = 5
OBS_OK = "El proveedor no entregó; se anula la compra."


@pytest.fixture
def dir_db(db):
    """La base principal con una directora: rol con mod_oc_aprobar (no es admin)."""
    db.add(_Role(name="directora", label="Directora", app_permissions=["mod_oc_ver", "mod_oc_aprobar"]))
    db.add(User(id=DIRECTORA, email="dir@x.co", hashed_password="x", role="directora", full_name="Directora"))
    db.commit()
    return db


def compra(oc, db, estado=EstadoOC.aprobada, con_oc=True, **kw):
    s = nueva(oc, estado, auxiliar_id=2, **kw)
    c = con_cotizacion_aprobada(oc, s)
    c.valor_aprobado = 20
    oc.add(c)
    oc.commit()
    if con_oc:
        generar_oc(oc, db, s)
    return s, c


def cancelar(oc, db, s, user_id, texto=OBS_OK):
    return sol.cancelar_solicitud(s.id, sol.CancelacionPayload(justificacion=texto), BackgroundTasks(),
                                  current_user=db.get(User, user_id), db=db, oc_db=oc)


def proponer(oc, db, s, user_id=2, motivo="El proveedor corrigió el precio", **campos):
    return mod.solicitar_modificacion(s.id, mod.ModificacionPayload(motivo=motivo, **campos),
                                      current_user=db.get(User, user_id), db=db, oc_db=oc)


def aceptar(oc, db, m, **kw):
    return mod.aceptar_modificacion(m.id, mod.AceptarModificacionPayload(**kw), BackgroundTasks(),
                                    current_user=db.get(User, DIRECTORA), db=db, oc_db=oc)


def rechazar_mod(oc, db, m, observacion="No corresponde"):
    return mod.rechazar_modificacion(m.id, mod.RechazarModificacionPayload(observacion=observacion),
                                     current_user=db.get(User, DIRECTORA), db=db, oc_db=oc)


def codigo(fn) -> int:
    with pytest.raises(HTTPException) as e:
        fn()
    return e.value.status_code


def acciones(oc, h_sid):
    return [h.tipo_accion for h in oc.exec(select(HistorialEstado).where(HistorialEstado.solicitud_id == h_sid)
                                           .order_by(HistorialEstado.fecha)).all()]


@pytest.mark.parametrize("estado", [EstadoOC.cerrada, EstadoOC.entregada, EstadoOC.oc_en_plataforma])
def test_directora_cancela_en_cualquier_etapa_con_observacion(oc, dir_db, estado):
    s, _ = compra(oc, dir_db, estado)
    assert codigo(lambda: cancelar(oc, dir_db, s, DIRECTORA, "corto")) == 422
    assert cancelar(oc, dir_db, s, DIRECTORA).estado == EstadoOC.cancelada
    assert acciones(oc, s.id)[-1] == "cancelacion_directivo"


def test_compras_sin_aprobar_no_cancela_compra_cerrada(oc, dir_db):
    s, _ = compra(oc, dir_db, EstadoOC.cerrada)
    assert codigo(lambda: cancelar(oc, dir_db, s, 2)) == 422
    oc.refresh(s)
    assert s.estado == EstadoOC.cerrada


def test_cancelar_desde_la_cotizacion_solo_con_cotizacion_lista(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.cerrada)
    fn = lambda: cot.cancelar_cotizacion(c.id, cot.CancelarCotizacionPayload(justificacion=OBS_OK), BackgroundTasks(),  # noqa: E731
                                         current_user=dir_db.get(User, DIRECTORA), db=dir_db, oc_db=oc)
    assert codigo(fn) == 409
    oc.refresh(s)
    assert s.estado == EstadoOC.cerrada


def test_modificacion_no_cambia_nada_y_detiene_la_compra(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.aprobada)
    m = proponer(oc, dir_db, s, valor_total=25, proveedor_nombre="Prov")  # el nombre no cambia: no cuenta
    assert m.estado == "pendiente" and m.cambios == {"valor_total": {"antes": 20.0, "despues": 25.0}}
    oc.refresh(c)
    assert (c.valor_total, s.estado) == (20, EstadoOC.aprobada)
    user = dir_db.get(User, 2)
    enviar = lambda: asyncio.run(documentos.marcar_oc_enviada(  # noqa: E731
        s.id, documentos.MarcarEnviadaPayload(), BackgroundTasks(), current_user=user, oc_db=oc, db=dir_db))
    assert codigo(enviar) == 409
    assert codigo(lambda: cambiar(oc, dir_db, s, EstadoOC.oc_enviada)) == 409
    assert codigo(lambda: cot.corregir_directivo(c.id, cot.CorregirDirectivoPayload(valor_total=30), BackgroundTasks(),
                                                 current_user=dir_db.get(User, DIRECTORA), db=dir_db, oc_db=oc)) == 409
    generar_oc(oc, dir_db, s, forzar=True)  # «Otro formato» sigue libre
    aceptar(oc, dir_db, m)
    enviar()  # decidida la modificación, la compra sigue
    oc.refresh(s)
    assert s.estado == EstadoOC.oc_enviada


def test_aceptar_aplica_solo_lo_cambiado_y_ajusta_el_valor_aprobado(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.cerrada)
    m = proponer(oc, dir_db, s, valor_total=25, proveedor_nit="901")
    r = aceptar(oc, dir_db, m, valor_aprobado=24)
    oc.refresh(c)
    oc.refresh(s)
    assert r.estado == "aceptada" and r.decidida_por_id == DIRECTORA
    assert (c.valor_total, c.proveedor_nit, c.proveedor_nombre) == (25, "901", "Prov")
    assert (c.valor_aprobado, c.valor_aprobado_original) == (24, 20)
    assert s.estado == EstadoOC.cerrada
    assert acciones(oc, s.id)[-2:] == ["modificacion_solicitada", "modificacion_aceptada"]
    assert codigo(lambda: aceptar(oc, dir_db, m)) == 409  # ya decidida


def test_aceptar_sin_valor_aprobado_toma_el_nuevo_total(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.oc_enviada)
    aceptar(oc, dir_db, proponer(oc, dir_db, s, valor_total=30))
    oc.refresh(c)
    assert (c.valor_aprobado, c.valor_aprobado_original) == (30, 20)


def test_rechazar_deja_los_datos_y_exige_observacion(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.oc_en_plataforma)
    m = proponer(oc, dir_db, s, valor_total=25)
    assert codigo(lambda: rechazar_mod(oc, dir_db, m, "  ")) == 422
    assert rechazar_mod(oc, dir_db, m).estado == "rechazada"
    oc.refresh(c)
    assert c.valor_total == 20
    assert acciones(oc, s.id)[-1] == "modificacion_rechazada"


def test_nueva_modificacion_reemplaza_la_pendiente(oc, dir_db):
    s, _ = compra(oc, dir_db, EstadoOC.aprobada)
    primera = proponer(oc, dir_db, s, valor_total=25)
    segunda = proponer(oc, dir_db, s, valor_total=26)
    oc.refresh(primera)
    assert (primera.estado, segunda.estado) == ("reemplazada", "pendiente")
    pendientes = oc.exec(select(ModificacionOC).where(ModificacionOC.estado == "pendiente")).all()
    assert [p.id for p in pendientes] == [segunda.id]


def test_indice_unico_impide_dos_pendientes(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.aprobada)
    for _ in range(2):
        oc.add(ModificacionOC(solicitud_id=s.id, cotizacion_id=c.id, cambios={}, motivo="x", autor_id=2, autor_nombre="C"))
    with pytest.raises(IntegrityError):
        oc.commit()
    oc.rollback()


def test_reglas_al_proponer(oc, dir_db):
    s, _ = compra(oc, dir_db, EstadoOC.aprobada)
    assert codigo(lambda: proponer(oc, dir_db, s, valor_total=20)) == 422          # nada cambió
    assert codigo(lambda: proponer(oc, dir_db, s, motivo="corto", valor_total=9)) == 422
    assert codigo(lambda: proponer(oc, dir_db, s, proveedor_nombre="")) == 422      # proveedor obligatorio
    assert codigo(lambda: proponer(oc, dir_db, s, user_id=DIRECTORA, valor_total=9)) == 403
    t = nueva(oc, EstadoOC.en_cotizacion)
    assert codigo(lambda: proponer(oc, dir_db, t, valor_total=9)) == 409


def test_en_cotizacion_lista_la_directora_decide_antes_de_aprobar(oc, dir_db):
    s = nueva(oc, EstadoOC.pendiente_aprobacion, auxiliar_id=2)
    c = CotizacionProveedor(solicitud_id=s.id, proveedor_nombre="Prov", valor_unitario=10, valor_total=20)
    oc.add(c)
    oc.commit()
    m = proponer(oc, dir_db, s, forma_pago="Contado")
    aprobar = lambda: cot.aprobar_cotizacion(c.id, cot.AprobarPayload(valor_aprobado=20), BackgroundTasks(),  # noqa: E731
                                             current_user=dir_db.get(User, DIRECTORA), db=dir_db, oc_db=oc)
    assert codigo(aprobar) == 409
    aceptar(oc, dir_db, m)
    oc.refresh(c)
    assert (c.forma_pago, c.aprobada, c.valor_aprobado) == ("Contado", None, None)
    aprobar()
    oc.refresh(s)
    assert s.estado == EstadoOC.aprobada


def test_el_lider_confirma_recepcion_con_modificacion_pendiente(oc, dir_db):
    s, _ = compra(oc, dir_db, EstadoOC.oc_en_plataforma)
    m = proponer(oc, dir_db, s, valor_total=25)
    documentos.marcar_entregada(s.id, BackgroundTasks(), current_user=dir_db.get(User, 3), db=dir_db, oc_db=oc)
    oc.refresh(s)
    assert s.estado == EstadoOC.cerrada
    assert aceptar(oc, dir_db, m).estado == "aceptada"  # se decide igual después de cerrada


def test_cancelar_descarta_la_modificacion_pendiente(oc, dir_db):
    s, _ = compra(oc, dir_db, EstadoOC.oc_enviada)
    m = proponer(oc, dir_db, s, valor_total=25)
    cancelar(oc, dir_db, s, DIRECTORA)
    oc.refresh(m)
    assert m.estado == "descartada"
    assert codigo(lambda: aceptar(oc, dir_db, m)) == 409


def test_panel_lista_pendientes_solo_a_quien_aprueba(oc, dir_db):
    s, _ = compra(oc, dir_db, EstadoOC.aprobada)
    proponer(oc, dir_db, s, valor_total=25)
    filas = mod.listar_pendientes(current_user=dir_db.get(User, DIRECTORA), db=dir_db, oc_db=oc)
    assert [(f.solicitud.consecutivo_os, list(f.cambios)) for f in filas] == [(s.consecutivo_os, ["valor_total"])]
    assert codigo(lambda: mod.listar_pendientes(current_user=dir_db.get(User, 2), db=dir_db, oc_db=oc)) == 403


def test_eliminar_borra_tambien_las_modificaciones(oc, dir_db, fin):
    s, _ = compra(oc, dir_db, EstadoOC.aprobada)
    proponer(oc, dir_db, s, valor_total=25)
    eliminar(oc, dir_db, fin, s)
    assert oc.exec(select(ModificacionOC)).all() == []


def test_historial_sin_cambio_de_etapa_no_repite_avisos(oc):
    s = nueva(oc, EstadoOC.oc_en_plataforma)
    with patch("app.services.oc_push.avisar_cambio_estado") as aviso:
        historial_svc.registrar_cambio_estado(oc, s.id, "oc_en_plataforma", EstadoOC.oc_en_plataforma)
        aviso.assert_not_called()
        historial_svc.registrar_cambio_estado(oc, s.id, "oc_enviada", EstadoOC.oc_en_plataforma)
        aviso.assert_called_once()


def test_financiero_ve_la_cancelada_tras_enviar_pero_sin_facturas_nuevas(oc, dir_db, fin):
    enviada, _ = compra(oc, dir_db, EstadoOC.oc_enviada, fecha_envio_oc=datetime.now(timezone.utc))
    temprana, _ = compra(oc, dir_db, EstadoOC.aprobada)
    for s in (enviada, temprana):
        cancelar(oc, dir_db, s, DIRECTORA)
    assert fin_facturas._visible_en_lista_financiero(enviada)
    assert not fin_facturas._visible_en_lista_financiero(temprana)
    ids = [s.id for s in oc.exec(select(SolicitudOC).where(fin_facturas._COND_CANCELADA_TRAS_ENVIAR)).all()]
    assert ids == [enviada.id]
    borrador = lambda: fin_facturas.crear_factura_borrador(  # noqa: E731
        enviada.id, current_user=dir_db.get(User, 1), oc_db=oc, fin_db=fin)
    assert codigo(borrador) == 409


def test_null_borra_campos_opcionales_pero_no_los_obligatorios(oc, dir_db):
    s, c = compra(oc, dir_db, EstadoOC.aprobada)
    c.valor_iva = 3
    oc.add(c)
    oc.commit()
    m = proponer(oc, dir_db, s, valor_iva=None)
    assert m.cambios == {"valor_iva": {"antes": 3.0, "despues": None}}
    assert codigo(lambda: proponer(oc, dir_db, s, valor_total=None)) == 422
