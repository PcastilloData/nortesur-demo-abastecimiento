"""Reglas de transición y ownership por fase."""

from __future__ import annotations

from typing import Iterable

import db

ESTADOS = [
    "borrador",
    "en_aprobacion",
    "en_cotizacion",
    "en_compra",
    "en_recepcion",
    "finalizado",
    "rechazado",
    "anulado",
]

LABEL_ESTADO = {
    "borrador": "Borrador",
    "en_aprobacion": "En aprobación",
    "en_cotizacion": "En cotización",
    "en_compra": "En compra",
    "en_recepcion": "En recepción",
    "finalizado": "Finalizado",
    "rechazado": "Rechazado",
    "anulado": "Anulado",
}

# estado_origen -> set de destinos permitidos
TRANSICIONES: dict[str, set[str]] = {
    "borrador": {"en_aprobacion", "anulado"},
    "en_aprobacion": {"en_cotizacion", "rechazado", "borrador"},
    "en_cotizacion": {"en_compra", "anulado"},
    "en_compra": {"en_recepcion"},
    "en_recepcion": {"finalizado"},
}

TERMINALES = {"finalizado", "rechazado", "anulado"}

# Quién “posee” el requerimiento en cada estado (para bandeja)
OWNER_POR_ESTADO = {
    "borrador": "solicitante",
    "en_aprobacion": "aprobador",
    "en_cotizacion": "compras",
    "en_compra": "compras",
    "en_recepcion": "compras",
    "finalizado": "compras",
    "rechazado": "solicitante",
    "anulado": "solicitante",
}

# Acciones de UI: (destino, etiqueta, roles permitidos)
ACCIONES: dict[str, list[tuple[str, str, set[str]]]] = {
    "borrador": [
        ("en_aprobacion", "Enviar a aprobación", {"solicitante", "admin"}),
        ("anulado", "Anular", {"solicitante", "admin"}),
    ],
    "en_aprobacion": [
        ("en_cotizacion", "Aprobar", {"aprobador", "admin"}),
        ("rechazado", "Rechazar", {"aprobador", "admin"}),
        ("borrador", "Devolver a borrador", {"aprobador", "admin"}),
    ],
    "en_cotizacion": [
        ("anulado", "Anular", {"compras", "admin"}),
        # en_compra se hace vía seleccionar cotización
    ],
    "en_compra": [
        ("en_recepcion", "Marcar en recepción", {"compras", "admin"}),
    ],
    "en_recepcion": [
        ("finalizado", "Cerrar / Finalizar", {"compras", "admin"}),
    ],
}


class TransitionError(Exception):
    """Transición inválida o sin permiso."""


def owner_rol_para_estado(estado: str) -> str:
    return OWNER_POR_ESTADO.get(estado, "solicitante")


def puede_transicionar(de_estado: str, a_estado: str) -> bool:
    return a_estado in TRANSICIONES.get(de_estado, set())


def estados_bandeja(rol: str) -> list[str] | None:
    """Estados que el rol ve en bandeja. None = todos (admin)."""
    if rol == "admin":
        return None
    if rol == "solicitante":
        return ["borrador", "rechazado", "anulado"]
    if rol == "aprobador":
        return ["en_aprobacion"]
    if rol == "compras":
        return ["en_cotizacion", "en_compra", "en_recepcion"]
    return []


def acciones_disponibles(estado: str, rol: str) -> list[tuple[str, str]]:
    result = []
    for destino, label, roles in ACCIONES.get(estado, []):
        if rol in roles:
            result.append((destino, label))
    return result


def registrar_evento(
    req_id: int,
    actor: str,
    de_estado: str | None,
    a_estado: str,
    nota: str = "",
) -> None:
    db.execute(
        """
        INSERT INTO eventos (req_id, actor, de_estado, a_estado, nota)
        VALUES (?, ?, ?, ?, ?)
        """,
        (req_id, actor, de_estado, a_estado, nota),
    )


def transicionar(
    req_id: int,
    a_estado: str,
    actor: str,
    rol: str,
    nota: str = "",
) -> None:
    req = db.query_one("SELECT * FROM requerimientos WHERE id = ?", (req_id,))
    if not req:
        raise TransitionError("Requerimiento no encontrado.")

    de_estado = req["estado"]
    if not puede_transicionar(de_estado, a_estado):
        raise TransitionError(
            f"No se permite pasar de «{LABEL_ESTADO.get(de_estado, de_estado)}» "
            f"a «{LABEL_ESTADO.get(a_estado, a_estado)}»."
        )

    permitidos = {
        dest: roles
        for dest, _label, roles in ACCIONES.get(de_estado, [])
    }
    # Selección de cotización (en_cotizacion → en_compra) la hace compras
    if de_estado == "en_cotizacion" and a_estado == "en_compra":
        permitidos["en_compra"] = {"compras", "admin"}

    roles_ok = permitidos.get(a_estado)
    if roles_ok is None or rol not in roles_ok:
        raise TransitionError("Tu rol no puede ejecutar esta acción.")

    owner = owner_rol_para_estado(a_estado)
    db.execute(
        """
        UPDATE requerimientos
        SET estado = ?, owner_rol = ?, updated_at = datetime('now','localtime')
        WHERE id = ?
        """,
        (a_estado, owner, req_id),
    )
    registrar_evento(req_id, actor, de_estado, a_estado, nota or "")


def siguiente_codigo() -> str:
    row = db.query_one(
        "SELECT codigo FROM requerimientos ORDER BY id DESC LIMIT 1"
    )
    if not row:
        return "REQ-2026-001"
    try:
        n = int(row["codigo"].split("-")[-1]) + 1
    except (ValueError, IndexError):
        n = 1
    return f"REQ-2026-{n:03d}"


def siguiente_numero_oc() -> str:
    row = db.query_one("SELECT numero_oc FROM ocs ORDER BY id DESC LIMIT 1")
    if not row:
        return "OC-2026-0001"
    try:
        n = int(row["numero_oc"].split("-")[-1]) + 1
    except (ValueError, IndexError):
        n = 1
    return f"OC-2026-{n:04d}"


def seleccionar_cotizacion_y_emitir_oc(
    req_id: int,
    cotizacion_id: int,
    actor: str,
    rol: str,
) -> None:
    if rol not in {"compras", "admin"}:
        raise TransitionError("Solo compras puede emitir la OC.")

    req = db.query_one("SELECT * FROM requerimientos WHERE id = ?", (req_id,))
    if not req:
        raise TransitionError("Requerimiento no encontrado.")
    if req["estado"] != "en_cotizacion":
        raise TransitionError("Solo se puede emitir OC en estado En cotización.")

    cot = db.query_one(
        "SELECT * FROM cotizaciones WHERE id = ? AND req_id = ?",
        (cotizacion_id, req_id),
    )
    if not cot:
        raise TransitionError("Cotización no válida para este requerimiento.")

    db.execute(
        "UPDATE cotizaciones SET seleccionada = 0 WHERE req_id = ?",
        (req_id,),
    )
    db.execute(
        "UPDATE cotizaciones SET seleccionada = 1 WHERE id = ?",
        (cotizacion_id,),
    )

    existente = db.query_one("SELECT id FROM ocs WHERE req_id = ?", (req_id,))
    if existente:
        raise TransitionError("Ya existe una OC para este requerimiento.")

    numero = siguiente_numero_oc()
    db.execute(
        """
        INSERT INTO ocs (req_id, cotizacion_id, numero_oc, monto, fecha_emision)
        VALUES (?, ?, ?, ?, date('now','localtime'))
        """,
        (req_id, cotizacion_id, numero, cot["monto_total"]),
    )
    transicionar(
        req_id,
        "en_compra",
        actor,
        rol,
        nota=f"Cotización seleccionada; OC {numero} emitida",
    )


def agregar_cotizacion(
    req_id: int,
    proveedor_id: int,
    monto_total: float,
    plazo_dias: int,
    rol: str,
) -> None:
    if rol not in {"compras", "admin"}:
        raise TransitionError("Solo compras puede registrar cotizaciones.")
    req = db.query_one("SELECT * FROM requerimientos WHERE id = ?", (req_id,))
    if not req or req["estado"] != "en_cotizacion":
        raise TransitionError("Las cotizaciones solo se agregan en En cotización.")
    prov = db.query_one(
        "SELECT * FROM proveedores WHERE id = ? AND activo = 1",
        (proveedor_id,),
    )
    if not prov:
        raise TransitionError("Proveedor inactivo o inexistente.")
    db.execute(
        """
        INSERT INTO cotizaciones (req_id, proveedor_id, monto_total, plazo_dias)
        VALUES (?, ?, ?, ?)
        """,
        (req_id, proveedor_id, monto_total, plazo_dias),
    )


def calcular_monto_items(items: Iterable[dict]) -> float:
    total = 0.0
    for it in items:
        total += float(it.get("cantidad", 0)) * float(it.get("precio_ref", 0))
    return round(total, 0)
