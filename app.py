from datetime import timedelta, datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import plotly.express as px
from conexion_sheets import obtener_datos, actualizar_estado_sheet
from analisis import (
    contar_solicitudes_por_estado,
    agrupar_dias_por_departamento,
    contar_solicitudes_por_departamento,
    promedio_dias_por_estado,
    contar_vacaciones_prolongadas,
    agrupar_solicitudes_por_estado
)
from graficos import (
    grafico_dias_departamento,
    grafico_solicitudes_estado,
    grafico_solicitudes_departamento,
    grafico_promedio_dias_estado,
    grafico_vacaciones_prolongadas
)

app = Flask(__name__)
app.secret_key = "prosip_vacaciones_vallegrande_secret"

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=30)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

CORREOS_ADMINISTRADOR = [
    "fernando.ruiz@vallegrande.edu.pe",
    "dayana.arata@vallegrande.edu.pe",
    "patrick.garcia.v@vallegrande.edu.pe"
]

CORREOS_JEFE = [
    "fernando.ruiz@vallegrande.edu.pe",
    "dayana.arata@vallegrande.edu.pe",
    "patrick.garcia.v@vallegrande.edu.pe"
]

CLAVE_RESPALDO_GESTION = "admin2026"


# ==========================================================
# FUNCIONES AUXILIARES DE CÁLCULO Y NORMALIZACIÓN
# ==========================================================
def calcular_dias(fecha_ini_str, fecha_fin_str):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            f1 = datetime.strptime(str(fecha_ini_str).strip(), fmt)
            f2 = datetime.strptime(str(fecha_fin_str).strip(), fmt)
            return max((f2 - f1).days + 1, 0)
        except ValueError:
            continue
    return 0


def generar_id_solicitud(fila, indice):
    correo = obtener_correo_fila(fila)
    fecha_ini = str(fila.get("Fecha inicio - 1ra Alternativa", "")).strip()
    return f"{indice}_{correo}_{fecha_ini}"


def aplicar_estados_dashboard(datos_sheets):
    datos_actualizados = []

    for idx, fila in enumerate(datos_sheets):
        fila_copia = dict(fila)
        # Fila 1 son encabezados en Google Sheets; los registros empiezan en la fila 2
        fila_copia["_num_fila_sheet"] = idx + 2
        fila_copia["_id_solicitud"] = generar_id_solicitud(fila_copia, idx)
        fila_copia["ESTADO"] = (fila_copia.get("ESTADO") or "PENDIENTE").strip().upper()

        # Normalizar Nombres y Apellidos a Title Case y eliminar espacios duplicados
        nombres = " ".join(str(fila_copia.get("NOMBRES", "")).split()).title()
        apellido = " ".join(str(fila_copia.get("APELLIDO PATERNO", "")).split()).title()
        fila_copia["_nombre_completo"] = f"{nombres} {apellido}".strip()

        # Calcular días totales y bandera de alerta (>= 10 días)
        dias = calcular_dias(
            fila_copia.get("Fecha inicio - 1ra Alternativa", ""),
            fila_copia.get("Fecha final - 1ra Alternativa", "")
        )
        fila_copia["_dias_totales"] = dias
        fila_copia["_es_prolongada"] = dias >= 10

        datos_actualizados.append(fila_copia)

    return datos_actualizados


def grafico_tendencia_mensual(datos):
    meses_nombres = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
    conteo = [0] * 12

    for f in datos:
        fecha_str = str(f.get("Fecha inicio - 1ra Alternativa", "")).strip()
        for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
            try:
                dt = datetime.strptime(fecha_str, fmt)
                conteo[dt.month - 1] += 1
                break
            except ValueError:
                continue

    fig = px.area(
        x=meses_nombres,
        y=conteo,
        markers=True,
        title="<b>5. Tendencia de Solicitudes por Mes</b>"
    )
    fig.update_traces(
        line=dict(color="#3B82F6", width=3),
        fillcolor="rgba(59, 130, 246, 0.15)",
        marker=dict(size=7, color="#60A5FA"),
        hovertemplate="<b>%{x}</b><br>Solicitudes: %{y}<extra></extra>"
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#ffffff"),
        xaxis=dict(title="", showgrid=False),
        yaxis=dict(title="N° de Solicitudes", gridcolor="rgba(255,255,255,0.1)", dtick=1),
        margin=dict(t=50, b=30, l=40, r=20)
    )
    return fig


# ==========================================================
# DECORADOR DE SEGURIDAD POR ROL
# ==========================================================
def requiere_rol(*roles_permitidos):
    def decorador(f):
        @wraps(f)
        def funcion_protegida(*args, **kwargs):
            usuario = session.get("usuario")
            rol = session.get("rol")
            if not usuario or rol not in roles_permitidos:
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return funcion_protegida
    return decorador


def obtener_documento_fila(fila):
    for clave, valor in fila.items():
        clave_limpia = str(clave).strip().lower()
        if "dni" in clave_limpia or "carnet" in clave_limpia or "extranjer" in clave_limpia:
            val_str = str(valor).strip()
            if val_str.endswith(".0"):
                val_str = val_str[:-2]
            if val_str:
                return val_str
    return ""


def obtener_correo_fila(fila):
    for clave, valor in fila.items():
        if "correo" in str(clave).strip().lower():
            return str(valor).strip().lower()
    return ""


def documentos_coinciden(doc_ingresado, doc_registrado):
    if not doc_ingresado or not doc_registrado:
        return False
    ing = doc_ingresado.strip().upper()
    reg = doc_registrado.strip().upper()
    return ing == reg or ing.lstrip("0") == reg.lstrip("0")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "usuario" in session and request.method == "GET":
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        doc_ingresado = request.form.get("clave", "").strip()
        rol_elegido = request.form.get("rol_elegido", "COLABORADOR").strip().upper()

        if rol_elegido not in ["COLABORADOR", "JEFE", "ADMINISTRADOR"]:
            rol_elegido = "COLABORADOR"

        if not correo.endswith("@vallegrande.edu.pe"):
            return render_template(
                "dashboard.html", usuario=None, rol=None,
                error="Acceso denegado: Solo se permiten correos @vallegrande.edu.pe"
            )

        datos = obtener_datos()
        filas_usuario = [f for f in datos if obtener_correo_fila(f) == correo]
        docs_registrados = [
            obtener_documento_fila(f) for f in filas_usuario if obtener_documento_fila(f)
        ]
        es_doc_valido = any(documentos_coinciden(doc_ingresado, d) for d in docs_registrados)

        if rol_elegido == "ADMINISTRADOR":
            if correo not in CORREOS_ADMINISTRADOR:
                return render_template(
                    "dashboard.html", usuario=None, rol=None,
                    error="Tu correo no tiene permisos de Administrador. Elige Colaborador."
                )
            if not es_doc_valido and doc_ingresado != CLAVE_RESPALDO_GESTION:
                return render_template(
                    "dashboard.html", usuario=None, rol=None,
                    error="DNI o Carnet de Extranjería incorrecto."
                )

        elif rol_elegido == "JEFE":
            if correo not in CORREOS_JEFE:
                return render_template(
                    "dashboard.html", usuario=None, rol=None,
                    error="Tu correo no tiene permisos de Jefe. Elige Colaborador."
                )
            if not es_doc_valido and doc_ingresado != CLAVE_RESPALDO_GESTION:
                return render_template(
                    "dashboard.html", usuario=None, rol=None,
                    error="DNI o Carnet de Extranjería incorrecto."
                )

        else:
            if not filas_usuario:
                return render_template(
                    "dashboard.html", usuario=None, rol=None,
                    error="Este correo aún no tiene solicitudes registradas."
                )
            if not es_doc_valido:
                return render_template(
                    "dashboard.html", usuario=None, rol=None,
                    error="Contraseña incorrecta. Ingresa tu N.° de DNI o Carnet de Extranjería."
                )

        session.clear()
        session.permanent = True
        session["usuario"] = correo
        session["rol"] = rol_elegido

    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("dashboard"))


# ==========================================================
# RUTA EXCLUSIVA PARA QUE EL JEFE CAMBIE EL ESTADO SIN RECARGAR
# ==========================================================
@app.route("/cambiar_estado", methods=["POST"])
@requiere_rol("JEFE")
def cambiar_estado():
    num_fila = request.form.get("num_fila", "").strip()
    nuevo_estado = request.form.get("nuevo_estado", "").strip().upper()

    if num_fila and nuevo_estado in ["ACEPTADO", "DENEGADO", "PENDIENTE"]:
        try:
            actualizar_estado_sheet(int(num_fila), nuevo_estado)
            datos_actualizados = aplicar_estados_dashboard(obtener_datos())
            return jsonify({
                "ok": True,
                "nuevo_estado": nuevo_estado,
                "aprobadas": contar_solicitudes_por_estado(datos_actualizados, "ACEPTADO"),
                "pendientes": contar_solicitudes_por_estado(datos_actualizados, "PENDIENTE"),
                "denegadas": contar_solicitudes_por_estado(datos_actualizados, "DENEGADO")
            })
        except Exception as e:
            print("Error al actualizar Google Sheets:", repr(e))
            return jsonify({"ok": False, "error": str(e)}), 500

    return jsonify({"ok": False, "error": "Parámetros inválidos"}), 400


@app.route("/")
def dashboard():
    usuario = session.get("usuario")
    rol = session.get("rol")

    if not usuario:
        return render_template("dashboard.html", usuario=None, rol=None, error=None)

    datos_raw = obtener_datos()
    datos = aplicar_estados_dashboard(datos_raw)

    if rol in ["ADMINISTRADOR", "JEFE"]:
        datos_filtrados = datos
    else:
        datos_filtrados = [f for f in datos if obtener_correo_fila(f) == usuario]

    total_solicitudes = len(datos_filtrados)
    total_aprobadas   = contar_solicitudes_por_estado(datos_filtrados, "ACEPTADO")
    total_pendientes  = contar_solicitudes_por_estado(datos_filtrados, "PENDIENTE")
    total_denegadas   = contar_solicitudes_por_estado(datos_filtrados, "DENEGADO")
    total_prolongadas = contar_vacaciones_prolongadas(datos_filtrados, dias_limite=10)

    grafico1 = grafico_dias_departamento(datos_filtrados).to_html(full_html=False, include_plotlyjs=False)
    grafico2 = grafico_solicitudes_estado(datos_filtrados).to_html(full_html=False, include_plotlyjs=False)
    grafico3 = grafico_solicitudes_departamento(datos_filtrados).to_html(full_html=False, include_plotlyjs=False)
    grafico4 = grafico_promedio_dias_estado(datos_filtrados).to_html(full_html=False, include_plotlyjs=False)
    grafico5 = grafico_vacaciones_prolongadas(datos_filtrados).to_html(full_html=False, include_plotlyjs=False)
    grafico6 = grafico_tendencia_mensual(datos_filtrados).to_html(full_html=False, include_plotlyjs=False)

    return render_template(
        "dashboard.html",
        usuario=usuario,
        rol=rol,
        mis_solicitudes=datos_filtrados,
        total_solicitudes=total_solicitudes,
        total_aprobadas=total_aprobadas,
        total_pendientes=total_pendientes,
        total_denegadas=total_denegadas,
        total_prolongadas=total_prolongadas,
        grafico1=grafico1,
        grafico2=grafico2,
        grafico3=grafico3,
        grafico4=grafico4,
        grafico5=grafico5,
        grafico6=grafico6
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)