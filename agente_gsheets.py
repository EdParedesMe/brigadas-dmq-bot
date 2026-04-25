import gspread
from google.oauth2.service_account import Credentials
import re
import os
import json
from datetime import datetime
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from difflib import SequenceMatcher

# ==================== CONFIGURACIÓN ====================
TOKEN = "8332143077:AAERkwkWH-_blCtCw67_n5sFzmQcYCQd8PA"
SPREADSHEET_ID = "1Z4BallxCYKMYduYW8qAkkXLNLO2LYDIRIZnhGAScZhk"
SHEET_NAME = "Hoja 1"

# Leer credenciales desde variable de entorno
CREDENTIALS_JSON = os.environ.get("GOOGLE_CREDENTIALS")
if not CREDENTIALS_JSON:
    # Fallback: leer desde archivo local (para pruebas en PC)
    try:
        with open("credentials.json", "r") as f:
            CREDENTIALS_JSON = f.read()
    except:
        print("❌ ERROR: No encontré GOOGLE_CREDENTIALS ni credentials.json")
        exit(1)
# ========================================================

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive'
]

sesiones = {}

def conectar_sheets():
    creds_dict = json.loads(CREDENTIALS_JSON)
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    client = gspread.authorize(creds)
    spreadsheet = client.open_by_key(SPREADSHEET_ID)
    return spreadsheet.worksheet(SHEET_NAME)

def obtener_datos():
    try:
        sheet = conectar_sheets()
        return sheet.get_all_records()
    except Exception as e:
        print(f"Error conectando: {e}")
        return []

def obtener_ids_existentes():
    datos = obtener_datos()
    if not datos:
        return []
    return [str(fila.get('ID', '')).strip() for fila in datos if fila.get('ID')]

def siguiente_numero():
    datos = obtener_datos()
    if not datos:
        return 1
    try:
        numeros = [int(fila.get('No.', 0)) for fila in datos if str(fila.get('No.', '')).isdigit()]
        return max(numeros) + 1 if numeros else 1
    except:
        return len(datos) + 1

def guardar_fila(datos, id_final):
    sheet = conectar_sheets()
    num = siguiente_numero()
    
    desc_obra = datos.get('intervencion', '')
    if datos.get('lugar'):
        desc_obra += f" - {datos['lugar']}" if desc_obra else datos['lugar']
    
    nueva_fila = [
        num,
        limpiar_campo(id_final),
        limpiar_campo(datos.get('fecha', datetime.now().strftime("%d/%m/%Y"))),
        'PARQUE',
        limpiar_campo(datos.get('intervencion', '')),
        limpiar_campo(desc_obra),
        limpiar_campo(datos.get('actividad', '')),
        limpiar_campo(datos.get('direccion', '')),
        limpiar_campo(datos.get('adm', '')),
        limpiar_campo(datos.get('parroquia', '')),
        limpiar_campo(datos.get('barrio', '')),
        limpiar_campo(datos.get('fecha_inicio', '')),
        '',
        limpiar_campo(datos.get('maquinaria', '')),
        limpiar_campo(datos.get('logistica', '')),
        limpiar_campo(datos.get('insumos', '')),
        datos.get('personal', 0),
        0,
        0,
        '',
        1,
        datos.get('avance', 0)
    ]
    
    sheet.append_row(nueva_fila)
    return num

def similar(a, b):
    if not a or not b: return 0
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()

def limpiar(texto):
    if not texto: return ""
    texto = texto.replace('\r', '\n').strip()
    lineas = []
    for linea in texto.split('\n'):
        linea = linea.strip()
        linea = re.sub(r'^[:\.\-\s]+', '', linea)
        lineas.append(linea)
    return '\n'.join(lineas)

def limpiar_campo(valor):
    if not valor or not isinstance(valor, str):
        return valor
    valor = valor.strip()
    valor = re.sub(r'^[:\.\-\s,;]+', '', valor)
    valor = re.sub(r'\s+', ' ', valor)
    return valor.strip()

def extraer_campo(texto, etiquetas, multilinea=False):
    texto = limpiar(texto)
    for etiqueta in etiquetas:
        if multilinea:
            patron = rf'{re.escape(etiqueta)}\s*:?\s*(.*?)(?=(?:[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ\s]{{2,}}[:\.]|\Z))'
            match = re.search(patron, texto, re.IGNORECASE | re.DOTALL)
        else:
            patron = rf'{re.escape(etiqueta)}\s*:?\s*([^\n]+)'
            match = re.search(patron, texto, re.IGNORECASE)
        if match:
            valor = match.group(1).strip()
            valor = re.sub(r'\s+', ' ', valor)
            return limpiar_campo(valor)
    return None

def extraer_datos(texto):
    datos = {}
    texto = limpiar(texto)
    
    datos['fecha'] = extraer_campo(texto, ['FECHA'])
    datos['responsable'] = extraer_campo(texto, ['RESPONSABLE'])
    
    lugar = extraer_campo(texto, ['LUGAR'])
    if not lugar:
        match = re.search(r'(?:^|\n)(Parque\s+[^\n]+)', texto, re.IGNORECASE)
        lugar = match.group(1).strip() if match else None
    datos['lugar'] = limpiar_campo(lugar)
    
    id_valor = extraer_campo(texto, ['ID', 'ID.', 'NÚMERO DE PREDIO', 'NUMERO DE PREDIO'])
    if id_valor:
        if len(id_valor) > 20:
            num = re.search(r'\b(\d{4,10})\b', id_valor)
            datos['id'] = num.group(1) if num else limpiar_campo(id_valor[:50])
        else:
            datos['id'] = limpiar_campo(id_valor)
    else:
        datos['id'] = None
    
    act = extraer_campo(texto, ['ACTIVIDAD EJECUTADA'], multilinea=True)
    if act:
        act = re.sub(r'^\s*:\s*', '', act, flags=re.MULTILINE)
        act = re.sub(r'(PRIMER GRUPO|SEGUNDO GRUPO|GRUPO \w+)[\s:]*', '', act, flags=re.IGNORECASE)
        datos['actividad'] = limpiar_campo(act.strip())
    else:
        datos['actividad'] = None
    
    datos['direccion'] = extraer_campo(texto, ['DIRECCIÓN', 'DIRECCION'])
    
    adm = extraer_campo(texto, ['ADM', 'ADMINISTRACIÓN ZONAL', 'ADMINISTRACION ZONAL'])
    if not adm:
        zonas = ["ELOY ALFARO", "LA DELICIA", "LOS CHILLOS", "EUGENIO ESPEJO", "MANUELA SAENZ", "QUITUMBE", "TUMBACO"]
        for zona in zonas:
            if zona in texto.upper():
                adm = zona.title()
                break
    datos['adm'] = limpiar_campo(adm)
    
    datos['parroquia'] = extraer_campo(texto, ['PARROQUIA'])
    datos['barrio'] = extraer_campo(texto, ['BARRIO'])
    
    maq = extraer_campo(texto, ['MAQUINARIA UTILIZADA', 'MAQUINARIA'], multilinea=True)
    datos['maquinaria'] = limpiar_campo(maq) if maq else None
    
    datos['logistica'] = extraer_campo(texto, ['LOGÍSTICA', 'LOGISTICA'])
    
    ins = extraer_campo(texto, ['INSUMOS'], multilinea=True)
    datos['insumos'] = limpiar_campo(ins) if ins else None
    
    personal = extraer_campo(texto, ['N° DE PERSONAL', 'N DE PERSONAL', 'No DE PERSONAL', 'NÚMERO DE PERSONAL'])
    datos['personal'] = int(re.search(r'(\d+)', personal).group(1)) if personal and re.search(r'(\d+)', personal) else None
    
    avance = extraer_campo(texto, ['AVANCE'])
    datos['avance'] = float(re.search(r'(\d+(?:\.\d+)?)', avance.replace(',', '.')).group(1)) if avance and re.search(r'(\d+(?:\.\d+)?)', avance) else None
    
    datos['fecha_inicio'] = extraer_campo(texto, ['FECHA DE INICIO', 'FECHA INICIO'])
    
    tipo_match = re.search(r'(MANTENIMIENTO DE\s+[^\n]+DMQ)', texto, re.IGNORECASE)
    datos['intervencion'] = limpiar_campo(tipo_match.group(1).strip()) if tipo_match else "MANTENIMIENTO DE INFRAESTRUCTURA EN EL ESPACIO PÚBLICO DMQ"
    
    return datos

def buscar_id_historial(lugar, parroquia, barrio):
    datos = obtener_datos()
    if not datos:
        return None, 0
    
    mejor_id, mejor_score = None, 0
    for fila in datos:
        score = 0
        lugar_hist = str(fila.get('DESCRIPCIÓN DE LA OBRA', ''))
        parroquia_hist = str(fila.get('PARROQUIA', ''))
        barrio_hist = str(fila.get('BARRIO/SECTOR', ''))
        
        if lugar and lugar_hist:
            score += similar(lugar, lugar_hist) * 0.5
        if parroquia and parroquia_hist:
            score += similar(parroquia, parroquia_hist) * 0.3
        if barrio and barrio_hist:
            score += similar(barrio, barrio_hist) * 0.2
        
        if score > mejor_score and score > 0.6:
            mejor_score, mejor_id = score, fila.get('ID')
    
    return mejor_id, mejor_score

def validar_id(id_nuevo, lugar=None, parroquia=None, barrio=None):
    ids_existentes = obtener_ids_existentes()
    
    if not id_nuevo or str(id_nuevo).strip() == "":
        sugerido, score = buscar_id_historial(lugar, parroquia, barrio)
        if sugerido:
            return sugerido, f"🤔 *No encontré ID.*\n\nSugerencia del historial:\n• ID: `{sugerido}`\n• Similitud: {score:.0%}\n\n¿Es correcto?\nResponde: *SI* o *NO*", "sugerido"
        return None, "🚨 *SIN ID*\n\nNo hay ID en el mensaje ni en el historial.\nEnvía el ID manualmente:\n`ID: 1234`", "falta"
    
    id_nuevo = str(id_nuevo).strip()
    if id_nuevo in ids_existentes:
        return id_nuevo, f"✅ *ID EXISTENTE*\n\n`{id_nuevo}` ya está en el sistema.", "ok"
    return id_nuevo, f"⚠️ *ID NUEVO*\n\n`{id_nuevo}` no existe.\n\n¿Guardar?\n• Lugar: {lugar or 'N/A'}\n• Parroquia: {parroquia or 'N/A'}\n\nResponde *SI* o *NO*", "nuevo"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👷‍♂️ *Asistente Brigadas DMQ*\n\n"
        "Reenvíame los reportes de WhatsApp.\n"
        "Yo extraigo todo y lleno Google Sheets.\n\n"
        "Si falta el ID, busco en el historial.\n\n"
        "/ayuda - Ver ejemplo\n/ultimos - Ver últimos registros\n/cancelar - Cancelar operación",
        parse_mode='Markdown'
    )

async def ayuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📋 *Pega el mensaje tal cual llega:*\n\n"
        "```\n"
        "MANTENIMIENTO DE INFRAESTRUCTURA...\n"
        "FECHA: Lunes 20 de Abril 2026\n"
        "RESPONSABLE: José Chillagana\n"
        "LUGAR: Parque la Moya\n"
        "ID.: 3621\n"
        "ACTIVIDAD EJECUTADA:\n"
        ": Preparación de limpieza...\n"
        "DIRECCIÓN: Ca Doctor...\n"
        "ADM: Los Chillos\n"
        "PARROQUIA: Conocoto\n"
        "BARRIO: Armenia 2\n"
        "MAQUINARIA UTILIZADA: Moto compresor\n"
        "LOGÍSTICA: Camioneta\n"
        "INSUMOS: Tinte, pintura...\n"
        "N° DE PERSONAL: 4\n"
        "AVANCE: 100 %\n"
        "FECHA DE INICIO: 20/04/2026\n"
        "```",
        parse_mode='Markdown'
    )

async def ultimos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = obtener_datos()
    if not datos:
        await update.message.reply_text("📭 Vacío.")
        return
    
    ultimos = datos[-5:] if len(datos) > 5 else datos
    msg = "📋 *ÚLTIMOS:*\n\n"
    for fila in ultimos:
        msg += f"• `{fila.get('ID', 'N/A')}` | {str(fila.get('DESCRIPCIÓN DE LA OBRA', ''))[:25]}... | {fila.get('PARROQUIA', 'N/A')}\n"
    await update.message.reply_text(msg, parse_mode='Markdown')

async def cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id in sesiones:
        del sesiones[user_id]
        await update.message.reply_text("❌ Operación cancelada.")
    else:
        await update.message.reply_text("ℹ️ No tienes operaciones pendientes.")

async def procesar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    texto = update.message.text
    
    if user_id in sesiones:
        estado = sesiones[user_id]
        txt = texto.strip().upper()
        
        if estado.get('esperando') == 'confirmar_sugerido':
            if txt == 'SI':
                num = guardar_fila(estado['datos'], estado['id_sugerido'])
                await update.message.reply_text(f"✅ Guardado. Fila {num}\n🆔 `{estado['id_sugerido']}` (historial)", parse_mode='Markdown')
                del sesiones[user_id]
            elif txt == 'NO':
                sesiones[user_id] = {'datos': estado['datos'], 'esperando': 'id_manual'}
                await update.message.reply_text("📝 Envía el ID manual:\n`ID: 1234`", parse_mode='Markdown')
            else:
                await update.message.reply_text("Responde *SI* o *NO*", parse_mode='Markdown')
            return
        
        if estado.get('esperando') == 'confirmar_nuevo':
            if txt == 'SI':
                num = guardar_fila(estado['datos'], estado['id_final'])
                await update.message.reply_text(f"✅ Nuevo guardado. Fila {num}\n🆔 `{estado['id_final']}`", parse_mode='Markdown')
                del sesiones[user_id]
            elif txt == 'NO':
                await update.message.reply_text("❌ Cancelado.")
                del sesiones[user_id]
            else:
                await update.message.reply_text("Responde *SI* o *NO*", parse_mode='Markdown')
            return
        
        if estado.get('esperando') == 'id_manual':
            m = re.search(r'(?:ID)?[:\.]?\s*(\d+)', texto, re.IGNORECASE)
            if m:
                num = guardar_fila(estado['datos'], m.group(1))
                await update.message.reply_text(f"✅ Guardado. Fila {num}\n🆔 `{m.group(1)}` (manual)", parse_mode='Markdown')
                del sesiones[user_id]
            else:
                await update.message.reply_text("❓ No entendí. Envía `ID: 1234`")
            return
    
    datos = extraer_datos(texto)
    
    if not any(datos.values()):
        await update.message.reply_text("❓ No entendí el formato. /ayuda", parse_mode='Markdown')
        return
    
    id_final, msg, tipo = validar_id(datos.get('id'), datos.get('lugar'), datos.get('parroquia'), datos.get('barrio'))
    
    if tipo == 'ok':
        num = guardar_fila(datos, id_final)
        await update.message.reply_text(
            f"✅ *REGISTRADO EN GOOGLE SHEETS*\n\n📄 Fila {num}\n🆔 `{id_final}`\n📍 {datos.get('lugar', 'N/A')}\n🏘️ {datos.get('parroquia', 'N/A')}\n👷 {datos.get('personal', 'N/A')} pers.\n📊 {datos.get('avance', 'N/A')}%",
            parse_mode='Markdown'
        )
    elif tipo == 'nuevo':
        sesiones[user_id] = {'datos': datos, 'id_final': id_final, 'esperando': 'confirmar_nuevo'}
        await update.message.reply_text(msg, parse_mode='Markdown')
    elif tipo == 'sugerido':
        sesiones[user_id] = {'datos': datos, 'id_sugerido': id_final, 'esperando': 'confirmar_sugerido'}
        await update.message.reply_text(msg, parse_mode='Markdown')
    elif tipo == 'falta':
        sesiones[user_id] = {'datos': datos, 'esperando': 'id_manual'}
        await update.message.reply_text(msg, parse_mode='Markdown')

def main():
    print("🤖 Brigadas DMQ + Google Sheets - Iniciando...")
    print("=" * 50)
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ayuda", ayuda))
    app.add_handler(CommandHandler("ultimos", ultimos))
    app.add_handler(CommandHandler("cancelar", cancelar))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, procesar))
    print("✅ Bot conectado a Google Sheets.")
    print("💡 Envía /start en Telegram para probar.")
    app.run_polling()

if __name__ == "__main__":
    main()
