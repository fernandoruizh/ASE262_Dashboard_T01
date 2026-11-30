# conexion_sheets.py
from datetime import datetime
import json
import urllib.request
import gspread

SHEET_ID = "1TLANq5RmItipHnce-RuvY88tU0t_i1Yng-QWe9-7wwo"
NOMBRE_HOJA = "Respuestas de formulario 1"
APPS_SCRIPT_WEBHOOK_URL = "https://script.google.com/macros/s/AKfycbwCg0kp_--tPvjcO3176aU_VnphxQP7qA67-A3FcY-Ck1B1SHrVpZ8pSSJF21TznfzEOw/exec"


def _obtener_hoja():
    cliente = gspread.service_account(filename="credenciales.json")
    archivo = cliente.open_by_key(SHEET_ID)
    try:
        return archivo.worksheet(NOMBRE_HOJA)
    except Exception:
        return archivo.sheet1


def obtener_datos():
    hoja = _obtener_hoja()
    return hoja.get_all_records()


def actualizar_estado_sheet(num_fila, nuevo_estado):
    """Actualiza ESTADO (S), FECHA Y HORA DE RESPUESTA (T) y dispara el correo en Apps Script."""
    hoja = _obtener_hoja()
    encabezados = [str(h).strip().lower() for h in hoja.row_values(1)]

    col_estado = 19
    for idx, h in enumerate(encabezados, start=1):
        if h == "estado":
            col_estado = idx
            break

    col_fecha = 20
    for idx, h in enumerate(encabezados, start=1):
        if "fecha" in h and ("estado" in h or "respuesta" in h):
            col_fecha = idx
            break

    decision = nuevo_estado.strip().upper()
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    hoja.update_cell(int(num_fila), col_estado, decision)
    hoja.update_cell(int(num_fila), col_fecha, f"{decision} - {ahora}")

    # Avisar al instante a Google Apps Script para que envíe el correo al colaborador
    if APPS_SCRIPT_WEBHOOK_URL.startswith("http"):
        try:
            payload = json.dumps({"fila": int(num_fila), "estado": decision}).encode("utf-8")
            req = urllib.request.Request(
                APPS_SCRIPT_WEBHOOK_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            urllib.request.urlopen(req, timeout=10)
        except Exception as e:
            print("Aviso webhook Apps Script:", e)