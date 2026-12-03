"""Borrador vacío = "Sin factura", y validación de compras sin orden registrada. Correr: python tests/test_financiero_facturas.py"""
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import Session, SQLModel, create_engine

from app.models.financiero import EstadoFactura, FacturaProveedor, ValidacionFactura
from app.models.oc import CotizacionProveedor, EstadoOC, OrdenCompra, SolicitudOC
from app.routers.financiero.facturas import _ejecutar_validacion, _estado_factura_visible, _referencia_validacion


def test_borrador_vacio_y_validacion_sin_orden() -> None:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(
        engine, tables=[m.__table__ for m in (SolicitudOC, CotizacionProveedor, OrdenCompra, FacturaProveedor, ValidacionFactura)]
    )
    with Session(engine) as db:
        sid = uuid.uuid4()
        sol = SolicitudOC.model_construct(id=sid, estado=EstadoOC.cerrada)
        cot = CotizacionProveedor(solicitud_id=sid, proveedor_nombre="X", valor_unitario=1000, valor_total=1000, valor_aprobado=1000, aprobada=True)
        db.add(cot)
        factura = FacturaProveedor(solicitud_id=sid, cotizacion_id=cot.id)
        db.add(factura)
        db.commit()

        assert _estado_factura_visible(None) is None
        assert _estado_factura_visible(factura) is None

        factura.numero_factura, factura.valor_factura, factura.fecha_factura = "FE-1", 1000, date(2026, 12, 3)
        assert _estado_factura_visible(factura) == EstadoFactura.pendiente

        orden, ref = _referencia_validacion(sol, db)
        assert orden is None and ref is not None and ref.id == cot.id
        _ejecutar_validacion(factura, orden, ref, db)
        assert factura.estado == EstadoFactura.validada

        sol_aprobada = SolicitudOC.model_construct(id=sid, estado=EstadoOC.aprobada)
        assert _referencia_validacion(sol_aprobada, db) == (None, None)


if __name__ == "__main__":
    test_borrador_vacio_y_validacion_sin_orden()
    print("OK")
