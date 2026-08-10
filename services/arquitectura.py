"""Arquitectura Abastecimiento: Mermaid desde TRANSICIONES del workflow."""

from __future__ import annotations

from services.workflow import LABEL_ESTADO, TRANSICIONES

FLUJO_FELIZ = (
    "El solicitante crea un requerimiento en borrador y lo envía a aprobación. "
    "El aprobador autoriza (o rechaza / devuelve). Compras cotiza, selecciona "
    "proveedor y emite la OC; luego marca recepción y cierra el requerimiento. "
    "Cada transición queda registrada en el historial de eventos."
)

CAPAS = [
    {
        "id": "ref",
        "nombre": "Referencia",
        "descripcion": "Usuarios y proveedores",
        "tablas": [
            ("usuarios", "Roles operativos"),
            ("proveedores", "Catálogo de proveedores"),
        ],
    },
    {
        "id": "plata",
        "nombre": "Trabajo",
        "descripcion": "Flujo de compra",
        "tablas": [
            ("requerimientos", "Cabecera del requerimiento"),
            ("items", "Líneas del requerimiento"),
            ("cotizaciones", "Ofertas de proveedores"),
            ("ocs", "Órdenes de compra"),
        ],
    },
    {
        "id": "platino",
        "nombre": "Auditoría",
        "descripcion": "Bitácora de estados",
        "tablas": [("eventos", "Transiciones del workflow")],
    },
]


def _node_id(estado: str) -> str:
    return "n_" + "".join(ch if ch.isalnum() else "_" for ch in estado)


def mermaid_flujo() -> str:
    """Genera el diagrama exclusivamente desde TRANSICIONES + LABEL_ESTADO."""
    lines = [
        "flowchart TB",
        "  classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1a2332",
        "  classDef ko fill:#FFEBEE,stroke:#C62828,color:#1a2332",
        "  classDef work fill:#E3F2FD,stroke:#1565C0,color:#1a2332",
    ]
    declarados: set[str] = set()
    terminales_ok = {"finalizado"}
    terminales_ko = {"rechazado", "anulado"}

    def ensure(estado: str) -> str:
        nid = _node_id(estado)
        if nid not in declarados:
            label = LABEL_ESTADO.get(estado, estado).replace('"', "'")
            if estado in terminales_ok:
                cls = "ok"
            elif estado in terminales_ko:
                cls = "ko"
            else:
                cls = "work"
            lines.append(f'  {nid}["{label}"]:::{cls}')
            declarados.add(nid)
        return nid

    for origen, destinos in TRANSICIONES.items():
        oid = ensure(origen)
        for destino in sorted(destinos):
            did = ensure(destino)
            lines.append(f"  {oid} --> {did}")

    # Declarar terminales huérfanos (sin salidas ni entradas en el mapa)
    for estado in LABEL_ESTADO:
        if estado not in TRANSICIONES and estado in terminales_ko | terminales_ok:
            # Puede ser destino; ensure al recorrer destinos ya lo crea.
            # Si nunca aparece como origen ni destino, lo declaramos.
            aparece = any(estado in d for d in TRANSICIONES.values())
            if not aparece:
                ensure(estado)

    return "\n".join(lines)


def mermaid_capas() -> str:
    lines = ["flowchart LR"]
    prev = None
    for capa in CAPAS:
        cid = _node_id(capa["id"])
        tablas = "<br/>".join(t[0] for t in capa["tablas"])
        label = f"{capa['nombre']}<br/>{tablas}".replace('"', "'")
        lines.append(f'  {cid}["{label}"]')
        if prev:
            lines.append(f"  {prev} --> {cid}")
        prev = cid
    return "\n".join(lines)


def contexto_vista() -> dict:
    return {
        "titulo": "Arquitectura — Abastecimiento",
        "subtitulo": "Flujo de estados del requerimiento y capas SQLite",
        "flujo_feliz": FLUJO_FELIZ,
        "mermaid_flujo": mermaid_flujo(),
        "mermaid_capas": mermaid_capas(),
        "capas": CAPAS,
        "transiciones": [
            {
                "origen": LABEL_ESTADO.get(o, o),
                "destino": LABEL_ESTADO.get(d, d),
            }
            for o, dests in TRANSICIONES.items()
            for d in sorted(dests)
        ],
    }
