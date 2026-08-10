"""Acceso a SQLite y seed inicial para la demo de Abastecimiento."""

from __future__ import annotations

import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "abastecimiento.sqlite3"


def get_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                nombre TEXT NOT NULL,
                rol TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS proveedores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rut TEXT NOT NULL UNIQUE,
                nombre TEXT NOT NULL,
                activo INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS requerimientos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT NOT NULL UNIQUE,
                titulo TEXT NOT NULL,
                descripcion TEXT NOT NULL DEFAULT '',
                centro_costo TEXT NOT NULL,
                creado_por TEXT NOT NULL,
                estado TEXT NOT NULL,
                monto_estimado REAL NOT NULL DEFAULT 0,
                owner_rol TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id INTEGER NOT NULL,
                descripcion TEXT NOT NULL,
                cantidad REAL NOT NULL,
                unidad TEXT NOT NULL,
                precio_ref REAL NOT NULL DEFAULT 0,
                FOREIGN KEY (req_id) REFERENCES requerimientos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS cotizaciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id INTEGER NOT NULL,
                proveedor_id INTEGER NOT NULL,
                monto_total REAL NOT NULL,
                plazo_dias INTEGER NOT NULL,
                seleccionada INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (req_id) REFERENCES requerimientos(id) ON DELETE CASCADE,
                FOREIGN KEY (proveedor_id) REFERENCES proveedores(id)
            );

            CREATE TABLE IF NOT EXISTS ocs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id INTEGER NOT NULL UNIQUE,
                cotizacion_id INTEGER NOT NULL,
                numero_oc TEXT NOT NULL UNIQUE,
                monto REAL NOT NULL,
                fecha_emision TEXT NOT NULL,
                FOREIGN KEY (req_id) REFERENCES requerimientos(id) ON DELETE CASCADE,
                FOREIGN KEY (cotizacion_id) REFERENCES cotizaciones(id)
            );

            CREATE TABLE IF NOT EXISTS eventos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id INTEGER NOT NULL,
                actor TEXT NOT NULL,
                de_estado TEXT,
                a_estado TEXT NOT NULL,
                nota TEXT NOT NULL DEFAULT '',
                ts TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (req_id) REFERENCES requerimientos(id) ON DELETE CASCADE
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
        if count == 0:
            seed(conn)


def seed(conn: sqlite3.Connection) -> None:
    """Carga datos ficticios de NorteSur SpA."""
    usuarios = [
        ("admin", "Administrador NorteSur", "admin"),
        ("ana.solicitante", "Ana Solicitante", "solicitante"),
        ("bruno.aprobador", "Bruno Aprobador", "aprobador"),
        ("carla.compras", "Carla Compras", "compras"),
    ]
    conn.executemany(
        "INSERT INTO usuarios (username, nombre, rol) VALUES (?, ?, ?)",
        usuarios,
    )

    proveedores = [
        ("76.111.111-1", "Suministros Andes Ltda.", 1),
        ("76.222.222-2", "Logística Pacífico SpA", 1),
        ("76.333.333-3", "Equipos del Sur S.A.", 1),
        ("76.444.444-4", "Insumos Centro Chile", 0),
    ]
    conn.executemany(
        "INSERT INTO proveedores (rut, nombre, activo) VALUES (?, ?, ?)",
        proveedores,
    )

    # REQ-2026-001 — en_aprobacion
    conn.execute(
        """
        INSERT INTO requerimientos
            (codigo, titulo, descripcion, centro_costo, creado_por, estado, monto_estimado, owner_rol)
        VALUES
            ('REQ-2026-001', 'Materiales de oficina Q1',
             'Reposición de insumos administrativos para sede central.',
             'CC-ADMIN', 'ana.solicitante', 'en_aprobacion', 450000, 'aprobador')
        """
    )
    req1 = conn.execute("SELECT id FROM requerimientos WHERE codigo='REQ-2026-001'").fetchone()["id"]
    conn.executemany(
        "INSERT INTO items (req_id, descripcion, cantidad, unidad, precio_ref) VALUES (?, ?, ?, ?, ?)",
        [
            (req1, "Resmas papel A4", 50, "resma", 4500),
            (req1, "Tóner impresora laser", 8, "unidad", 28000),
        ],
    )
    conn.execute(
        """
        INSERT INTO eventos (req_id, actor, de_estado, a_estado, nota)
        VALUES (?, 'ana.solicitante', NULL, 'borrador', 'Creación del requerimiento')
        """,
        (req1,),
    )
    conn.execute(
        """
        INSERT INTO eventos (req_id, actor, de_estado, a_estado, nota)
        VALUES (?, 'ana.solicitante', 'borrador', 'en_aprobacion', 'Enviado a aprobación')
        """,
        (req1,),
    )

    # REQ-2026-002 — en_cotizacion (con cotizaciones)
    conn.execute(
        """
        INSERT INTO requerimientos
            (codigo, titulo, descripcion, centro_costo, creado_por, estado, monto_estimado, owner_rol)
        VALUES
            ('REQ-2026-002', 'EPPs obra Norte',
             'Elementos de protección personal para faena Norte.',
             'CC-OBRA-01', 'ana.solicitante', 'en_cotizacion', 1200000, 'compras')
        """
    )
    req2 = conn.execute("SELECT id FROM requerimientos WHERE codigo='REQ-2026-002'").fetchone()["id"]
    conn.executemany(
        "INSERT INTO items (req_id, descripcion, cantidad, unidad, precio_ref) VALUES (?, ?, ?, ?, ?)",
        [
            (req2, "Cascos de seguridad", 40, "unidad", 8500),
            (req2, "Guantes anticorte", 80, "par", 3200),
            (req2, "Lentes de protección", 40, "unidad", 4500),
        ],
    )
    conn.executemany(
        """
        INSERT INTO cotizaciones (req_id, proveedor_id, monto_total, plazo_dias, seleccionada)
        VALUES (?, ?, ?, ?, 0)
        """,
        [
            (req2, 1, 1150000, 7),
            (req2, 2, 1085000, 10),
            (req2, 3, 1220000, 5),
        ],
    )
    for de_est, a_est, actor, nota in [
        (None, "borrador", "ana.solicitante", "Creación del requerimiento"),
        ("borrador", "en_aprobacion", "ana.solicitante", "Enviado a aprobación"),
        ("en_aprobacion", "en_cotizacion", "bruno.aprobador", "Aprobado para cotizar"),
    ]:
        conn.execute(
            """
            INSERT INTO eventos (req_id, actor, de_estado, a_estado, nota)
            VALUES (?, ?, ?, ?, ?)
            """,
            (req2, actor, de_est, a_est, nota),
        )

    # REQ-2026-003 — en_compra (con cotización seleccionada y OC)
    conn.execute(
        """
        INSERT INTO requerimientos
            (codigo, titulo, descripcion, centro_costo, creado_por, estado, monto_estimado, owner_rol)
        VALUES
            ('REQ-2026-003', 'Estanterías bodega',
             'Estanterías metálicas para reordenamiento de bodega logística.',
             'CC-LOGISTICA', 'ana.solicitante', 'en_compra', 890000, 'compras')
        """
    )
    req3 = conn.execute("SELECT id FROM requerimientos WHERE codigo='REQ-2026-003'").fetchone()["id"]
    conn.executemany(
        "INSERT INTO items (req_id, descripcion, cantidad, unidad, precio_ref) VALUES (?, ?, ?, ?, ?)",
        [
            (req3, "Estantería 5 niveles 2m", 6, "unidad", 125000),
            (req3, "Kit anclaje piso", 6, "kit", 18000),
        ],
    )
    conn.execute(
        """
        INSERT INTO cotizaciones (req_id, proveedor_id, monto_total, plazo_dias, seleccionada)
        VALUES (?, 2, 875000, 14, 1)
        """,
        (req3,),
    )
    cot_sel = conn.execute(
        "SELECT id FROM cotizaciones WHERE req_id=? AND seleccionada=1", (req3,)
    ).fetchone()["id"]
    conn.execute(
        """
        INSERT INTO cotizaciones (req_id, proveedor_id, monto_total, plazo_dias, seleccionada)
        VALUES (?, 1, 920000, 10, 0)
        """,
        (req3,),
    )
    conn.execute(
        """
        INSERT INTO ocs (req_id, cotizacion_id, numero_oc, monto, fecha_emision)
        VALUES (?, ?, 'OC-2026-0042', 875000, date('now','localtime'))
        """,
        (req3, cot_sel),
    )
    for de_est, a_est, actor, nota in [
        (None, "borrador", "ana.solicitante", "Creación del requerimiento"),
        ("borrador", "en_aprobacion", "ana.solicitante", "Enviado a aprobación"),
        ("en_aprobacion", "en_cotizacion", "bruno.aprobador", "Aprobado"),
        ("en_cotizacion", "en_compra", "carla.compras", "Cotización seleccionada; OC emitida"),
    ]:
        conn.execute(
            """
            INSERT INTO eventos (req_id, actor, de_estado, a_estado, nota)
            VALUES (?, ?, ?, ?, ?)
            """,
            (req3, actor, de_est, a_est, nota),
        )

    conn.commit()


def query_all(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with get_connection() as conn:
        return list(conn.execute(sql, params).fetchall())


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    with get_connection() as conn:
        return conn.execute(sql, params).fetchone()


def execute(sql: str, params: tuple = ()) -> int:
    with get_connection() as conn:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid or 0
