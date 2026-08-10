"""Demo Abastecimiento — NorteSur SpA.

Flujo: requerimiento → aprobación → cotización → OC → recepción → cierre.
Arranque: python app.py  (puerto 5003)
"""

from __future__ import annotations

from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import db
from services import arquitectura as arq_svc
from services import workflow
from services.workflow import TransitionError

app = Flask(__name__)
app.secret_key = "nortesur-abastecimiento-demo-2026"


# ---------------------------------------------------------------------------
# Auth / sesión
# ---------------------------------------------------------------------------

def get_current_user():
    username = session.get("username")
    if not username:
        return None
    return db.query_one("SELECT * FROM usuarios WHERE username = ?", (username,))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            return redirect(url_for("login"))
        g.user = user
        return view(*args, **kwargs)

    return wrapped


@app.context_processor
def inject_globals():
    return {
        "current_user": get_current_user(),
        "label_estado": workflow.LABEL_ESTADO,
        "empresa": "NorteSur SpA",
    }


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    usuarios = db.query_all("SELECT * FROM usuarios ORDER BY id")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        user = db.query_one("SELECT * FROM usuarios WHERE username = ?", (username,))
        if not user:
            flash("Usuario no válido.", "error")
            return render_template("login.html", usuarios=usuarios)
        session["username"] = user["username"]
        flash(f"Sesión iniciada como {user['nombre']}.", "ok")
        return redirect(url_for("bandeja"))
    return render_template("login.html", usuarios=usuarios)


@app.route("/logout")
def logout():
    session.clear()
    flash("Sesión cerrada.", "ok")
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Bandeja
# ---------------------------------------------------------------------------

@app.route("/")
@login_required
def bandeja():
    rol = g.user["rol"]
    estados = workflow.estados_bandeja(rol)
    if estados is None:
        reqs = db.query_all(
            """
            SELECT r.*, u.nombre AS creador_nombre
            FROM requerimientos r
            JOIN usuarios u ON u.username = r.creado_por
            WHERE r.estado NOT IN ('finalizado')
            ORDER BY r.updated_at DESC
            """
        )
        titulo = "Bandeja general"
    elif not estados:
        reqs = []
        titulo = "Bandeja"
    else:
        placeholders = ",".join("?" * len(estados))
        sql = f"""
            SELECT r.*, u.nombre AS creador_nombre
            FROM requerimientos r
            JOIN usuarios u ON u.username = r.creado_por
            WHERE r.estado IN ({placeholders})
            ORDER BY r.updated_at DESC
        """
        reqs = db.query_all(sql, tuple(estados))
        titulo = f"Bandeja — {g.user['nombre']}"
    return render_template("bandeja.html", reqs=reqs, titulo=titulo)


# ---------------------------------------------------------------------------
# Requerimientos
# ---------------------------------------------------------------------------

@app.route("/requerimientos")
@login_required
def requerimientos_list():
    estado = request.args.get("estado", "").strip()
    if estado:
        reqs = db.query_all(
            """
            SELECT r.*, u.nombre AS creador_nombre
            FROM requerimientos r
            JOIN usuarios u ON u.username = r.creado_por
            WHERE r.estado = ?
            ORDER BY r.id DESC
            """,
            (estado,),
        )
    else:
        reqs = db.query_all(
            """
            SELECT r.*, u.nombre AS creador_nombre
            FROM requerimientos r
            JOIN usuarios u ON u.username = r.creado_por
            ORDER BY r.id DESC
            """
        )
    return render_template(
        "requerimientos_list.html",
        reqs=reqs,
        filtro_estado=estado,
        estados=workflow.ESTADOS,
    )


@app.route("/requerimientos/nuevo", methods=["GET", "POST"])
@login_required
def requerimiento_nuevo():
    if g.user["rol"] not in {"solicitante", "admin"}:
        flash("Solo solicitantes pueden crear requerimientos.", "error")
        return redirect(url_for("requerimientos_list"))

    if request.method == "POST":
        titulo = request.form.get("titulo", "").strip()
        descripcion = request.form.get("descripcion", "").strip()
        centro_costo = request.form.get("centro_costo", "").strip()
        if not titulo or not centro_costo:
            flash("Título y centro de costo son obligatorios.", "error")
            return render_template("requerimiento_form.html", req=None, items=[])

        descs = request.form.getlist("item_desc")
        cants = request.form.getlist("item_cant")
        unidades = request.form.getlist("item_unidad")
        precios = request.form.getlist("item_precio")
        items = []
        for d, c, u, p in zip(descs, cants, unidades, precios):
            d = d.strip()
            if not d:
                continue
            try:
                cant = float(c or 0)
                precio = float(p or 0)
            except ValueError:
                flash("Cantidad y precio deben ser numéricos.", "error")
                return render_template("requerimiento_form.html", req=None, items=[])
            items.append(
                {
                    "descripcion": d,
                    "cantidad": cant,
                    "unidad": (u or "unidad").strip(),
                    "precio_ref": precio,
                }
            )
        if not items:
            flash("Agrega al menos un ítem.", "error")
            return render_template("requerimiento_form.html", req=None, items=[])

        codigo = workflow.siguiente_codigo()
        monto = workflow.calcular_monto_items(items)
        req_id = db.execute(
            """
            INSERT INTO requerimientos
                (codigo, titulo, descripcion, centro_costo, creado_por, estado, monto_estimado, owner_rol)
            VALUES (?, ?, ?, ?, ?, 'borrador', ?, 'solicitante')
            """,
            (
                codigo,
                titulo,
                descripcion,
                centro_costo,
                g.user["username"],
                monto,
            ),
        )
        for it in items:
            db.execute(
                """
                INSERT INTO items (req_id, descripcion, cantidad, unidad, precio_ref)
                VALUES (?, ?, ?, ?, ?)
                """,
                (req_id, it["descripcion"], it["cantidad"], it["unidad"], it["precio_ref"]),
            )
        workflow.registrar_evento(
            req_id, g.user["username"], None, "borrador", "Creación del requerimiento"
        )
        flash(f"Requerimiento {codigo} creado.", "ok")
        return redirect(url_for("requerimiento_detalle", req_id=req_id))

    return render_template("requerimiento_form.html", req=None, items=[])


@app.route("/requerimientos/<int:req_id>/editar", methods=["GET", "POST"])
@login_required
def requerimiento_editar(req_id: int):
    req = db.query_one("SELECT * FROM requerimientos WHERE id = ?", (req_id,))
    if not req:
        flash("Requerimiento no encontrado.", "error")
        return redirect(url_for("requerimientos_list"))
    if req["estado"] != "borrador":
        flash("Solo se pueden editar requerimientos en borrador.", "error")
        return redirect(url_for("requerimiento_detalle", req_id=req_id))
    if g.user["rol"] not in {"solicitante", "admin"} and g.user["username"] != req["creado_por"]:
        flash("No tienes permiso para editar este requerimiento.", "error")
        return redirect(url_for("requerimiento_detalle", req_id=req_id))

    items = db.query_all("SELECT * FROM items WHERE req_id = ? ORDER BY id", (req_id,))

    if request.method == "POST":
        titulo = request.form.get("titulo", "").strip()
        descripcion = request.form.get("descripcion", "").strip()
        centro_costo = request.form.get("centro_costo", "").strip()
        if not titulo or not centro_costo:
            flash("Título y centro de costo son obligatorios.", "error")
            return render_template("requerimiento_form.html", req=req, items=items)

        descs = request.form.getlist("item_desc")
        cants = request.form.getlist("item_cant")
        unidades = request.form.getlist("item_unidad")
        precios = request.form.getlist("item_precio")
        nuevos = []
        for d, c, u, p in zip(descs, cants, unidades, precios):
            d = d.strip()
            if not d:
                continue
            try:
                cant = float(c or 0)
                precio = float(p or 0)
            except ValueError:
                flash("Cantidad y precio deben ser numéricos.", "error")
                return render_template("requerimiento_form.html", req=req, items=items)
            nuevos.append(
                {
                    "descripcion": d,
                    "cantidad": cant,
                    "unidad": (u or "unidad").strip(),
                    "precio_ref": precio,
                }
            )
        if not nuevos:
            flash("Agrega al menos un ítem.", "error")
            return render_template("requerimiento_form.html", req=req, items=items)

        monto = workflow.calcular_monto_items(nuevos)
        db.execute(
            """
            UPDATE requerimientos
            SET titulo=?, descripcion=?, centro_costo=?, monto_estimado=?,
                updated_at=datetime('now','localtime')
            WHERE id=?
            """,
            (titulo, descripcion, centro_costo, monto, req_id),
        )
        db.execute("DELETE FROM items WHERE req_id = ?", (req_id,))
        for it in nuevos:
            db.execute(
                """
                INSERT INTO items (req_id, descripcion, cantidad, unidad, precio_ref)
                VALUES (?, ?, ?, ?, ?)
                """,
                (req_id, it["descripcion"], it["cantidad"], it["unidad"], it["precio_ref"]),
            )
        flash("Requerimiento actualizado.", "ok")
        return redirect(url_for("requerimiento_detalle", req_id=req_id))

    return render_template("requerimiento_form.html", req=req, items=items)


@app.route("/requerimientos/<int:req_id>")
@login_required
def requerimiento_detalle(req_id: int):
    req = db.query_one(
        """
        SELECT r.*, u.nombre AS creador_nombre
        FROM requerimientos r
        JOIN usuarios u ON u.username = r.creado_por
        WHERE r.id = ?
        """,
        (req_id,),
    )
    if not req:
        flash("Requerimiento no encontrado.", "error")
        return redirect(url_for("requerimientos_list"))

    items = db.query_all("SELECT * FROM items WHERE req_id = ? ORDER BY id", (req_id,))
    cotizaciones = db.query_all(
        """
        SELECT c.*, p.nombre AS proveedor_nombre, p.rut AS proveedor_rut
        FROM cotizaciones c
        JOIN proveedores p ON p.id = c.proveedor_id
        WHERE c.req_id = ?
        ORDER BY c.monto_total
        """,
        (req_id,),
    )
    oc = db.query_one("SELECT * FROM ocs WHERE req_id = ?", (req_id,))
    eventos = db.query_all(
        "SELECT * FROM eventos WHERE req_id = ? ORDER BY id DESC",
        (req_id,),
    )
    proveedores = db.query_all(
        "SELECT * FROM proveedores WHERE activo = 1 ORDER BY nombre"
    )
    acciones = workflow.acciones_disponibles(req["estado"], g.user["rol"])
    puede_cotizar = (
        req["estado"] == "en_cotizacion"
        and g.user["rol"] in {"compras", "admin"}
    )
    puede_seleccionar = puede_cotizar and len(cotizaciones) > 0

    return render_template(
        "requerimiento_detalle.html",
        req=req,
        items=items,
        cotizaciones=cotizaciones,
        oc=oc,
        eventos=eventos,
        proveedores=proveedores,
        acciones=acciones,
        puede_cotizar=puede_cotizar,
        puede_seleccionar=puede_seleccionar,
    )


@app.route("/requerimientos/<int:req_id>/transicion", methods=["POST"])
@login_required
def requerimiento_transicion(req_id: int):
    destino = request.form.get("destino", "").strip()
    nota = request.form.get("nota", "").strip()
    try:
        workflow.transicionar(
            req_id, destino, g.user["username"], g.user["rol"], nota=nota
        )
        flash(
            f"Estado actualizado a «{workflow.LABEL_ESTADO.get(destino, destino)}».",
            "ok",
        )
    except TransitionError as exc:
        flash(str(exc), "error")
    return redirect(url_for("requerimiento_detalle", req_id=req_id))


@app.route("/requerimientos/<int:req_id>/cotizaciones", methods=["POST"])
@login_required
def cotizacion_agregar(req_id: int):
    try:
        proveedor_id = int(request.form.get("proveedor_id", 0))
        monto_total = float(request.form.get("monto_total", 0))
        plazo_dias = int(request.form.get("plazo_dias", 0))
        if monto_total <= 0 or plazo_dias <= 0:
            raise TransitionError("Monto y plazo deben ser mayores a cero.")
        workflow.agregar_cotizacion(
            req_id, proveedor_id, monto_total, plazo_dias, g.user["rol"]
        )
        flash("Cotización registrada.", "ok")
    except (ValueError, TransitionError) as exc:
        flash(str(exc) if str(exc) else "Datos de cotización inválidos.", "error")
    return redirect(url_for("requerimiento_detalle", req_id=req_id))


@app.route("/requerimientos/<int:req_id>/seleccionar-cotizacion", methods=["POST"])
@login_required
def cotizacion_seleccionar(req_id: int):
    try:
        cotizacion_id = int(request.form.get("cotizacion_id", 0))
        workflow.seleccionar_cotizacion_y_emitir_oc(
            req_id, cotizacion_id, g.user["username"], g.user["rol"]
        )
        flash("Cotización seleccionada y OC emitida.", "ok")
    except (ValueError, TransitionError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("requerimiento_detalle", req_id=req_id))


# ---------------------------------------------------------------------------
# Proveedores
# ---------------------------------------------------------------------------

@app.route("/proveedores")
@login_required
def proveedores_list():
    proveedores = db.query_all("SELECT * FROM proveedores ORDER BY nombre")
    return render_template("proveedores.html", proveedores=proveedores)


@app.route("/proveedores/nuevo", methods=["POST"])
@login_required
def proveedor_nuevo():
    if g.user["rol"] not in {"compras", "admin"}:
        flash("Solo compras puede crear proveedores.", "error")
        return redirect(url_for("proveedores_list"))
    rut = request.form.get("rut", "").strip()
    nombre = request.form.get("nombre", "").strip()
    if not rut or not nombre:
        flash("RUT y nombre son obligatorios.", "error")
        return redirect(url_for("proveedores_list"))
    existente = db.query_one("SELECT id FROM proveedores WHERE rut = ?", (rut,))
    if existente:
        flash("Ya existe un proveedor con ese RUT.", "error")
        return redirect(url_for("proveedores_list"))
    db.execute(
        "INSERT INTO proveedores (rut, nombre, activo) VALUES (?, ?, 1)",
        (rut, nombre),
    )
    flash("Proveedor creado.", "ok")
    return redirect(url_for("proveedores_list"))


@app.route("/proveedores/<int:prov_id>/toggle", methods=["POST"])
@login_required
def proveedor_toggle(prov_id: int):
    if g.user["rol"] not in {"compras", "admin"}:
        flash("Solo compras puede modificar proveedores.", "error")
        return redirect(url_for("proveedores_list"))
    prov = db.query_one("SELECT * FROM proveedores WHERE id = ?", (prov_id,))
    if not prov:
        flash("Proveedor no encontrado.", "error")
        return redirect(url_for("proveedores_list"))
    nuevo = 0 if prov["activo"] else 1
    db.execute("UPDATE proveedores SET activo = ? WHERE id = ?", (nuevo, prov_id))
    flash("Estado del proveedor actualizado.", "ok")
    return redirect(url_for("proveedores_list"))


# ---------------------------------------------------------------------------
# Historial
# ---------------------------------------------------------------------------

@app.route("/historial")
@login_required
def historial():
    req_id = request.args.get("req_id", type=int)
    if req_id:
        eventos = db.query_all(
            """
            SELECT e.*, r.codigo
            FROM eventos e
            JOIN requerimientos r ON r.id = e.req_id
            WHERE e.req_id = ?
            ORDER BY e.id DESC
            """,
            (req_id,),
        )
        req = db.query_one("SELECT * FROM requerimientos WHERE id = ?", (req_id,))
    else:
        eventos = db.query_all(
            """
            SELECT e.*, r.codigo
            FROM eventos e
            JOIN requerimientos r ON r.id = e.req_id
            ORDER BY e.id DESC
            LIMIT 100
            """
        )
        req = None
    return render_template("historial.html", eventos=eventos, req=req)


@app.route("/arquitectura")
def arquitectura():
    """Vista pública de arquitectura (sin login) para documentación del flujo."""
    return render_template("arquitectura.html", **arq_svc.contexto_vista())


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    db.init_db()
    app.run(host="127.0.0.1", port=5003, debug=True)
