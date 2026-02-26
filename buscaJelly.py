# librerias importadas
#import telegram
import os
import telebot
import sys
import random
import shutil
import string
import json
import logging
import requests
import threading
import tkinter as tk
from tkinter import scrolledtext, messagebox, Menu, ttk, simpledialog, filedialog
from unidecode import unidecode
from datetime import datetime
from jellyfin_apiclient_python import JellyfinClient
from xml.etree import ElementTree
import pystray
from PIL import Image, ImageDraw
import subprocess
import traceback
import re
import socket
import mimetypes
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from imdb import Cinemagoer
    ia = Cinemagoer()
except ImportError:
    print("Advertencia: No se pudo importar cinemagoer. La funcionalidad IMDB no estará disponible.")
    ia = None

try:
    from deep_translator import GoogleTranslator
except ImportError:
    GoogleTranslator = None
    
import analiza_formato
import utils_renombrado
import platform
import time
import subprocess
import threading

try:
    import speedtest
except ImportError:
    speedtest = None

try:
    import psutil
except ImportError:
    psutil = None
    print("Advertencia: psutil no instalado. Comandos de sistema limitados.")

# Cargar configuracion
if getattr(sys, 'frozen', False):
    script_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    script_dir = os.path.dirname(os.path.abspath(__file__))

config_path = os.path.join(script_dir, 'buscaJelly.cfg')

# Cargar configuración o usar valores por defecto si falla
try:
    with open(config_path, 'r') as f:
        config = json.load(f)
except Exception as e:
    messagebox.showerror("Error", f"No se pudo cargar el fichero de configuración:\n{e}")
    sys.exit(1)

# Constantes de configuracion
max_lineas = config['options']['max_lines_response']

# Parametros de Telegram
telegram_bot_id = config['telegram']['bot_token']
fichero_log = config['telegram']['log_file']
fichero_error_log = config['telegram'].get('error_log_file', 'buscajelly.log')

# Parametros del servidor de Jellyfin
jelly_server_act = config['jellyfin']['active_server_index']
jelly_server1 = config['jellyfin']['server1']['url']
Jelly_TOKEN1 = config['jellyfin']['server1']['token']
jelly_server2 = config['jellyfin']['server2']['url']
Jelly_TOKEN2 = config['jellyfin']['server2']['token']

if jelly_server_act == 1:
    jelly_server = jelly_server1
    Jelly_TOKEN = Jelly_TOKEN1
else:
    jelly_server = jelly_server2
    Jelly_TOKEN = Jelly_TOKEN2

default_media = config['jellyfin']['default_media_type']

# Parametros del servidor de PLEX
# Parametros del servidor de PLEX
PLEX_TOKEN = config['plex']['token']
PLEX_Server = config['plex']['server_url']

# Parametros del Servidor de Streaming Local
# Se intenta leer de config, si no existe se usan defaults
# Parametros del Servidor de Streaming Local
# Se intenta leer de config, si no existe se usan defaults
streaming_config = config.get('streaming', {})
if not streaming_config:
    config['streaming'] = {}
    streaming_config = config['streaming']

STREAMING_PORT = int(streaming_config.get('port', 1232))
STREAMING_HOST = streaming_config.get('host', '0.0.0.0')
STREAMING_EXTERNAL_URL = streaming_config.get('external_url', '')

def reload_global_config():
    """Recarga variables globales desde el fichero de config"""
    global config, STREAMING_PORT, STREAMING_HOST, STREAMING_EXTERNAL_URL
    global jelly_server1, Jelly_TOKEN1, jelly_server2, Jelly_TOKEN2
    global jelly_server_act, jelly_server, Jelly_TOKEN, default_media
    global PLEX_TOKEN, PLEX_Server, extensiones_validas
    
    try:
        with open(config_path, 'r') as f:
            config = json.load(f)
            
        # Streaming
        s_conf = config.get('streaming', {})
        STREAMING_PORT = int(s_conf.get('port', 1232))
        STREAMING_HOST = s_conf.get('host', '0.0.0.0')
        STREAMING_EXTERNAL_URL = s_conf.get('external_url', '')
        
        # Jellyfin
        jelly_server1 = config['jellyfin']['server1']['url']
        Jelly_TOKEN1 = config['jellyfin']['server1']['token']
        jelly_server2 = config['jellyfin']['server2']['url']
        Jelly_TOKEN2 = config['jellyfin']['server2']['token']
        
        jelly_server_act = config['jellyfin']['active_server_index']
        if jelly_server_act == 1:
            jelly_server = jelly_server1
            Jelly_TOKEN = Jelly_TOKEN1
        else:
            jelly_server = jelly_server2
            Jelly_TOKEN = Jelly_TOKEN2
            
        default_media = config['jellyfin']['default_media_type']
        
        # Plex
        PLEX_TOKEN = config['plex']['token']
        PLEX_Server = config['plex']['server_url']
        
        # Files
        extensiones_validas = tuple(config['files']['valid_extensions'])
        
        print("Configuración recargada correctamente.")
    except Exception as e:
        print(f"Error recargando configuración: {e}")

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

CURRENT_IP = get_local_ip()

def get_ffmpeg_path():
    """Busca ffmpeg en el path o carpeta actual"""
    # 1. Check local dir
    local_path = os.path.join(script_dir, "ffmpeg.exe")
    if os.path.exists(local_path):
        return local_path
    
    # 2. Check PATH
    path_ffmpeg = shutil.which("ffmpeg")
    if path_ffmpeg:
        return path_ffmpeg
        
    return None

FFMPEG_PATH = get_ffmpeg_path()
if FFMPEG_PATH:
    print(f"FFmpeg detectado en: {FFMPEG_PATH}")
else:
    print("FFmpeg NO detectado. La transcodificación no estará disponible.")

# --- CLASE SERVIDOR STREAMING ---
class StreamingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Parsear URL
        parsed_path = urllib.parse.urlparse(self.path)
        query_params = urllib.parse.parse_qs(parsed_path.query)
        
        # Ruta archivo en parametro 'file'
        file_path = None
        if 'file' in query_params:
            file_path = query_params['file'][0]
            
        if not file_path or not os.path.exists(file_path):
             self.send_error(404, "Archivo no encontrado o no especificado")
             return

        # Modo Transcoding
        transcode_mode = query_params.get('transcode', [None])[0]
        is_transcode_request = transcode_mode in ['1', 'audio', 'video']
        
        if is_transcode_request and FFMPEG_PATH:
            self.send_response(200)
            self.send_header("Content-type", "video/mp4")
            self.end_headers()
            
            # Base command
            cmd = [FFMPEG_PATH, '-i', file_path]
            
            # Video configuration
            if transcode_mode == 'video':
                # Full Transcoding (Video=H264, Audio=AAC) - CPU Intensive!
                # Preset 'superfast' for speed/quality balance logging
                cmd.extend(['-c:v', 'libx264', '-preset', 'superfast', '-crf', '28'])
            else:
                # Audio Only (Video=Copy, Audio=AAC)
                cmd.extend(['-c:v', 'copy'])
                
            # Common Audio and Format settings
            cmd.extend([
                '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
                '-f', 'mp4',
                '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
                'pipe:1'
            ])
            
            error_log_path = os.path.join(script_dir, "ffmpeg_debug.log")
            ferr = None
            try:
                # print("Iniciando Transcoding:", " ".join(cmd))
                ferr = open(error_log_path, "w")
                process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=ferr, bufsize=10**6)
                shutil.copyfileobj(process.stdout, self.wfile)
                process.terminate()
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass
            except Exception as e:
                print(f"Error transcoding: {e}")
            finally:
                if 'ferr' in locals() and ferr: ferr.close()
                if 'process' in locals() and process:
                     process.kill()
            return

        # Modo Streaming (Raw Video Bytes)
        # Se activa si hay parametro 'stream=1' O si el User-Agent parece un reproductor conocido (VLC, etc)
        # O si hay header 'Range' (indicativo de streaming)
        is_streaming_request = 'stream' in query_params or self.headers.get("Range")
        
        # Si NO es streaming explicito, servimos un HTML Player wrapper
        # Si NO es streaming explicito, servimos un HTML Player wrapper
        if not is_streaming_request:
             self.send_response(200)
             self.send_header("Content-type", "text/html; charset=utf-8")
             self.end_headers()
             
             encoded_path = urllib.parse.quote(file_path)
             filename_disp = os.path.basename(file_path)
             
             # Detectar modo activo
             mode = query_params.get('mode', ['normal'])[0]
             
             if mode == 'transcode' and FFMPEG_PATH:
                 # Modo Compatible (Audio Only)
                 video_src = f"/?file={encoded_path}&transcode=audio"
                 mode_btn_url = f"/?file={encoded_path}&mode=normal"
                 mode_btn_text = "✅ MODO COMPATIBLE (AUDIO) ACTIVADO"
                 mode_btn_style = "background: #27ae60;" # Verde
                 warning_text = "Si quieres volver al modo original, pulsa el botón verde."
             elif mode == 'fulltranscode' and FFMPEG_PATH:
                 # Modo Full Transcode (Video + Audio)
                 video_src = f"/?file={encoded_path}&transcode=video"
                 mode_btn_url = f"/?file={encoded_path}&mode=normal"
                 mode_btn_text = "✅ MODO COMPATIBLE (FULL) ACTIVADO"
                 mode_btn_style = "background: #c0392b;" # Rojo oscuro
                 warning_text = "Usando transcodificación completa. Puede consumir mucha CPU."
             else:
                 # Modo Normal
                 video_src = f"/?file={encoded_path}&stream=1"
                 mode_btn_url = f"/?file={encoded_path}&mode=transcode"
                 mode_btn_text = "🔥 ACTIVAR MODO COMPATIBLE (AUDIO)"
                 mode_btn_style = "background: #e67e22;" # Naranja
                 warning_text = "Si no se oye el audio, activa el MODO COMPATIBLE."

             # Botones adicionales
             transcode_btns_html = ""
             if FFMPEG_PATH:
                 # Boton Audio (Naranja/Verde)
                 transcode_btns_html += f'<a href="{mode_btn_url}" class="btn" style="{mode_btn_style}">{mode_btn_text}</a>'
                 # Boton Full (Rojo) - Solo mostrar si no estamos ya en full
                 if mode != 'fulltranscode':
                     full_url = f"/?file={encoded_path}&mode=fulltranscode"
                     transcode_btns_html += f'<br><a href="{full_url}" class="btn" style="background: #e74c3c; font-size: 0.9em;">🆘 ACTIVAR COMPATIBILIDAD TOTAL (VIDEO+AUDIO)</a>'
             
             # Descargar siempre disponible
             download_url = f"/?file={encoded_path}&stream=1"
             
             html = f"""
             <!DOCTYPE html>
             <html>
             <head>
                <title>{filename_disp}</title>
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <style>
                    body {{ font-family: sans-serif; background: #1a1a1a; color: #fff; text-align: center; padding: 20px; }}
                    video {{ max-width: 100%; height: auto; box-shadow: 0 0 20px rgba(0,0,0,0.5); background: #000; }}
                    .container {{ margin: 0 auto; max-width: 1200px; }}
                    .btn {{ display: inline-block; padding: 10px 20px; margin: 10px; background: #4da6ff; color: white; text-decoration: none; border-radius: 5px; font-weight: bold; }}
                </style>
             </head>
             <body>
                 <div class="container">
                     <h3>{filename_disp}</h3>
                     <video controls autoplay playsinline width="100%">
                        <source src="{video_src}" type="video/mp4">
                        Tu navegador no soporta la etiqueta video.
                     </video>
                     <br>
                     <a href="{download_url}" class="btn" download>⬇️ Descargar Video</a>
                     <a href="{download_url}" class="btn" download>⬇️ Descargar Video</a>
                     <br>
                     {transcode_btns_html}
                     <p style="font-size: 0.9em; color: #aaa;">{warning_text}</p>
                 </div>
             </body>
             </html>
             """
             self.wfile.write(html.encode("utf-8"))
             return

        # Prepare headers for Streaming
        try:
            file_size = os.path.getsize(file_path)
            content_type, _ = mimetypes.guess_type(file_path)
            if not content_type:
                content_type = "application/octet-stream"

            range_header = self.headers.get("Range")
            
            if range_header:
                match = re.search(r"bytes=(\d+)-(\d*)", range_header)
                if match:
                    start = int(match.group(1))
                    end_str = match.group(2)
                    if end_str:
                        end = int(end_str)
                    else:
                        end = file_size - 1
                    
                    if start >= file_size:
                        self.send_error(416, "Requested Range Not Satisfiable")
                        return
                    
                    chunk_length = end - start + 1
                    
                    self.send_response(206)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                    self.send_header("Content-Length", str(chunk_length))
                    self.send_header("Accept-Ranges", "bytes")
                    self.end_headers()
                    
                    with open(file_path, "rb") as f:
                        f.seek(start)
                        remaining = chunk_length
                        buffer_size = 64 * 1024 
                        while remaining > 0:
                            read_size = min(buffer_size, remaining)
                            data = f.read(read_size)
                            if not data:
                                break
                            self.wfile.write(data)
                            remaining -= len(data)
                    return
            
            # Sin Range
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(file_size))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            
            with open(file_path, "rb") as f:
                shutil.copyfileobj(f, self.wfile)
                
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            print(f"Error streaming {file_path}: {e}")

def run_streaming_server():
    try:
        server_address = (STREAMING_HOST, STREAMING_PORT)
        httpd = ThreadingHTTPServer(server_address, StreamingHandler)
        print(f"--- SERVIDOR STREAMING INICIADO en puerto {STREAMING_PORT} ---")
        httpd.serve_forever()
    except Exception as e:
        log_app_error(e, context="Streaming Server Start")

def get_streaming_links(path):
    if not path: return {}
    # Codificar el path para URL
    encoded_path = urllib.parse.quote(path)
    
    links = {}
    # Local Link
    links['local'] = f"http://{CURRENT_IP}:{STREAMING_PORT}/?file={encoded_path}"
    
    # External Link
    if STREAMING_EXTERNAL_URL:
        # Asegurar que external url no termine en slash
        base_ext = STREAMING_EXTERNAL_URL.rstrip('/')
        links['external'] = f"{base_ext}/?file={encoded_path}"
        
    return links


# Parametros de los archivos a analizar
# ruta_base = config['files']['base_search_path'] # Ya no se usa globalmente, se gestiona en crear_archivo
extensiones_validas = tuple(config['files']['valid_extensions'])

# Nombres de archivos definidos en la configuracion
def resolve_path(filename):
    if os.path.isabs(filename):
        return filename
    return os.path.join(script_dir, filename)

users_filename = resolve_path(config['files']['users_file'])
results_txt_filename = resolve_path(config['files']['results_txt'])
results_xlsx_filename = resolve_path(config['files']['results_xlsx'])
search_jelly_tmp_filename = resolve_path(config['files']['search_jelly_tmp'])
search_local_tmp_filename = resolve_path(config['files']['search_local_tmp'])
excel_script_cmd = config['files']['excel_script']

# Inicio del bot de telegram - buscajelly
bot = telebot.TeleBot(telegram_bot_id)

# Definición de comandos por Rol
com_user = [
    telebot.types.BotCommand("bj", "🔎 Buscar en Jellyfin"),
    telebot.types.BotCommand("bp", "🔎 Buscar en Plex"),
    telebot.types.BotCommand("ba", "📂 Buscar Local"),
    telebot.types.BotCommand("latest", "🆕 Recién añadido"),
    telebot.types.BotCommand("ayuda", "❓ Ayuda"),
    telebot.types.BotCommand("start", "🟢 Inicio")
]

com_admin = [
    # Búsqueda
    telebot.types.BotCommand("bj", "🔎 Buscar en Jellyfin"),
    telebot.types.BotCommand("bp", "🔎 Buscar en Plex"),
    telebot.types.BotCommand("ba", "📂 Buscar Local"),
    
    # Gestión Servidor
    telebot.types.BotCommand("sysinfo", "🖥️ Estado CPU/RAM"),
    telebot.types.BotCommand("playing", "🎬 Qué se está viendo"),
    telebot.types.BotCommand("latest", "🆕 Recién añadido"),
    telebot.types.BotCommand("scan", "🔄 Escanear Bibliotecas"),
    
    # Utilidades y Red
    telebot.types.BotCommand("ip", "🌐 Mi IP Pública"),
    telebot.types.BotCommand("disk", "💾 Espacio en Discos"),
    telebot.types.BotCommand("speedtest", "🚀 Test Velocidad"),
    telebot.types.BotCommand("active", "📡 Streaming Local Activo"),
    
    # Mantenimiento
    telebot.types.BotCommand("kill", "🔪 Matar FFmpeg"),
    telebot.types.BotCommand("log", "📜 Ver Logs"),
    telebot.types.BotCommand("reboot", "🔄 Reiniciar Bot"),
    telebot.types.BotCommand("alta", "➕ Alta Usuario"),
    telebot.types.BotCommand("baja", "➖ Baja Usuario"),
    telebot.types.BotCommand("lista", "👥 Listar Usuarios"),
    telebot.types.BotCommand("ayuda", "❓ Ayuda Completa")
]

# Configuración del Menú de Comandos en Telegram
def establecer_menu_comandos():
    try:
        # Por defecto, establece el menú de usuario básico para todos
        bot.set_my_commands(com_user)
        print("Menú de comandos (User Default) establecido correctamente en Telegram.")
    except Exception as e:
        print(f"No se pudo establecer el menú de comandos: {e}")

def actualizar_menu_usuario(message):
    """Actualiza el menú del usuario específico según su rol"""
    try:
        user_name = message.from_user.username
        role = obtener_rol_usuario(user_name)
        
        if role == "Admin":
            # Si es admin, le ponemos el menú completo solo a él
            bot.set_my_commands(com_admin, scope=telebot.types.BotCommandScopeChat(message.chat.id))
        else:
            # Si es usuario normal, nos aseguramos que tenga el menú básico
            # (Aunque sea el default, forzarlo asegura que se actualice si antes era admin)
            bot.set_my_commands(com_user, scope=telebot.types.BotCommandScopeChat(message.chat.id))
            
    except Exception as e:
        print(f"Error actualizando menú usuario: {e}")

# Llamamos a la función para configurar el menú al arrancar
establecer_menu_comandos()

# ID Local para la GUI
LOCAL_GUI_ID = -9999

# Clases Mock para simular mensajes de Telegram desde la GUI
class MockUser:
    def __init__(self, username):
        self.username = username

class MockChat:
    def __init__(self, id):
        self.id = id

class MockMessage:
    def __init__(self, text, user="GUI_Admin"):
        self.text = text
        self.from_user = MockUser(user)
        self.chat = MockChat(LOCAL_GUI_ID)
        self.date = datetime.now().timestamp()
        
# Monkey Patch para capturar respuestas enviadas en el log
original_send_message = bot.send_message
def logged_send_message(chat_id, text, *args, **kwargs):
    try:
        prefix = "--> GUI RESPUESTA" if chat_id == LOCAL_GUI_ID else f"--> RESPUESTA a {chat_id}"
        print(f"{prefix}: {text}")
    except Exception:
        print(f"--> RESPUESTA a {chat_id}: [Contenido no imprimible]")
        
    if chat_id == LOCAL_GUI_ID:
        return # No enviar a Telegram real
        
    return original_send_message(chat_id, text, *args, **kwargs)

bot.send_message = logged_send_message

original_send_photo = bot.send_photo
def logged_send_photo(chat_id, photo, *args, **kwargs):
    print(f"--> {'GUI ' if chat_id == LOCAL_GUI_ID else ''}RESPUESTA: [Imagen enviada]")
    if chat_id == LOCAL_GUI_ID: return
    return original_send_photo(chat_id, photo, *args, **kwargs)
bot.send_photo = logged_send_photo

original_send_document = bot.send_document
def logged_send_document(chat_id, document, *args, **kwargs):
    print(f"--> {'GUI ' if chat_id == LOCAL_GUI_ID else ''}RESPUESTA: [Documento enviado]")
    if chat_id == LOCAL_GUI_ID: return
    return original_send_document(chat_id, document, *args, **kwargs)
bot.send_document = logged_send_document

# Configura el registro
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

# Variables de control de flujo
is_running = True  # Variable para controlar si el programa está en ejecución
show_image = True 


# Funcion para validar el usuario de Telegram y obtener su rol
def validar_usuario(usuario_actual):
    
    try:
        with open(users_filename, 'r') as f:
            lines = f.read().splitlines()
        
        for line in lines:
            parts = line.split(',')
            stored_user = parts[0].strip()
            # Si no hay rol, asumimos User por defecto para compatibilidad, 
            # pero el admin debería editarlo.
            # role = parts[1].strip() if len(parts) > 1 else "User"
            
            if usuario_actual == stored_user:
                return 1
                
        return 0
    except FileNotFoundError:
        print(f"Advertencia: No se encuentra el archivo de usuarios {users_filename}")
        try:
            with open(users_filename, 'w') as f:
                f.write("")
        except:
            pass
        return 0

def obtener_rol_usuario(usuario_actual):
    try:
        with open(users_filename, 'r') as f:
            lines = f.read().splitlines()
        for line in lines:
            parts = line.split(',')
            stored_user = parts[0].strip()
            if usuario_actual == stored_user:
                if len(parts) > 1:
                    return parts[1].strip()
                return "User" # Default si no tiene rol especificado
    except:
        pass
    return None

# funcion para generar un string aleatorio de n caracteres
def gen_rnd_str(n):
    # Define los caracteres permitidos
    characters = string.ascii_letters + string.digits

    # Genera la cadena aleatoria
    random_string = ''.join(random.choice(characters) for i in range(n))

    # Devuelve la cadena aleatoria
    return random_string

# Funcion para escribir el el fichero de LOG de una llamada
def escribir_log(comando,mensaje):
    # El print escribirá en la GUI gracias a la redirección de stdout
    print(datetime.fromtimestamp(mensaje.date).strftime('%d/%m/%Y - %H:%M:%S'),mensaje.from_user.username,comando)
    try:
        with open(fichero_log, "a") as f:
            f.write(str(datetime.fromtimestamp(mensaje.date).strftime('%d/%m/%Y - %H:%M:%S'))+" | "+str(mensaje.from_user.username)+" | "+comando+"\n")
    except Exception as e:
        print(f"Error escribiendo log fichero: {e}")
        
    return validar_usuario(mensaje.from_user.username)

# Funcion para registrar errores en el log de errores robusto
def log_app_error(exception, context="General", user="System", extra_data=None):
    """
    Registra un error detallado en el fichero de log de errores y en la consola.
    """
    timestamp = datetime.now().strftime('%d/%m/%Y - %H:%M:%S')
    error_msg = str(exception)
    tb_str = traceback.format_exc()
    
    log_entry = (
        f"--------------------------------------------------\n"
        f"FECHA: {timestamp}\n"
        f"USUARIO: {user}\n"
        f"CONTEXTO: {context}\n"
        f"ERROR: {error_msg}\n"
        f"DATOS: {extra_data}\n"
        f"TRACEBACK:\n{tb_str}\n"
        f"--------------------------------------------------\n"
    )
    
    # Escribir en fichero
    try:
        with open(fichero_error_log, "a", encoding="utf-8") as f:
            f.write(log_entry)
    except Exception as e:
        print(f"CRITICO: No se pudo escribir en el log de errores: {e}")
        
    # Mostrar en consola de la GUI
    print(f"ERROR ({context}): {error_msg}. Ver log para detalles.")

# Decorador para manejo seguro de comandos del bot
def safe_execution(func):
    def wrapper(message, *args, **kwargs):
        try:
            return func(message, *args, **kwargs)
        except Exception as e:
            user = message.from_user.username if message.from_user else "Unknown"
            log_app_error(e, context=f"Comando {func.__name__}", user=user, extra_data=f"Mensaje: {message.text}")
            try:
                bot.reply_to(message, "Se ha producido un error interno. Ha sido registrado y el sistema se ha recuperado.")
            except:
                pass
    return wrapper

# Decorador para restringir acceso solo a Admin
def admin_required(func):
    def wrapper(message, *args, **kwargs):
        user_name = message.from_user.username
        role = obtener_rol_usuario(user_name)
        
        if role == "Admin":
            return func(message, *args, **kwargs)
        else:
             try:
                bot.reply_to(message, "⛔ Acceso denegado. Este comando requiere privilegios de Administrador.")
             except:
                pass
    return wrapper

# Funcion para escribir el el fichero de LOG el arranque del set
def escribir_log1():
    try:
        with open(fichero_log, "a") as f:
            f.write(str(datetime.now().strftime('%d/%m/%Y - %H:%M:%S'))+" | Arrancando el servidor de busqueda ... \n")
    except Exception as e:
        log_app_error(e, context="escribir_log1")
    return 1

# Verificar el estado del servidor de PLEX
def Plex_status():
    global PLEX_TOKEN
    global PLEX_Server
    url = f"{PLEX_Server}/status?X-Plex-Token={PLEX_TOKEN}"
    #print(url)
    try:
        response = requests.get(url)
        if response.status_code == 200:
            return "El servidor PLEX OK."
        else:
            return "Error en el servidor PLEX"
    except Exception as e:
        return f"Excepción PLEX: {e}"

# Verificar el estado del servidor de Jellyfin con la API: https://ofd-jellyfin.duckdns.org/health
def Jellyfin_status():
    url = f"{jelly_server}/health"
    #print(url)
    try:
        response = requests.get(url)
        if response.status_code == 200:
            return "El servidor Jellyfin OK."
        else:
            return "Error en el servidor Jellyfin"
    except Exception as e:
        return f"Excepción Jellyfin: {e}"
        
# Funcion de busqueda en Jellyfin que devuelve un JSON con los registros encontrados
def Jelly_bus(cad_buscada, media_type="Movie"):
    global jelly_server
    global Jelly_TOKEN
    # Usamos el endpoint /Items que es mas moderno y permite filtar y pedir campos extra como Path
    # Añadimos MediaStreams y MediaSources para obtener codec, resolucion, etc.
    # Añadimos ProviderIds para obtener ID de IMDB si existe
    url = f"{jelly_server}/Items?searchTerm={cad_buscada}&Recursive=true&IncludeItemTypes={media_type}&Fields=Path,Overview,ProductionYear,MediaStreams,MediaSources,ProviderIds&api_key={Jelly_TOKEN}"
    try:
        response = requests.get(url)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"Error Jellyfin busqueda: {response.status_code}")
            return {"Items": []}
    except Exception as e:
        print(f"Error conexión Jellyfin: {e}")
        return {"Items": []}

# Funcion que devuelve los resultados de archivos en una ruta formateados


# cambiar el servidor de Jellyfin
@bot.message_handler(commands=['server', 'js'])
@safe_execution
def cambia_server(message):
    global jelly_server_act,jelly_server,Jelly_TOKEN,jelly_server1,Jelly_TOKEN1,jelly_server2,Jelly_TOKEN2
    """
    Comando /js o /server: Cambia el servidor de Jellyfin.
    """
    if escribir_log("/Server",message)==0:
        return

    if jelly_server_act==1:
        jelly_server_act=2
        jelly_server=jelly_server2
        Jelly_TOKEN=Jelly_TOKEN2
    else:    
        jelly_server_act=1
        jelly_server=jelly_server1
        Jelly_TOKEN=Jelly_TOKEN1
    bot.send_message(message.chat.id, jelly_server)    

# Genera los ficheros de resultados de la busqueda
@bot.message_handler(commands=['crear', 'crea'])
@safe_execution
@admin_required
def crear_archivo(message):
    """
    Comando /crear: Genera el archivo de resultados.
    """
    if escribir_log("/crear",message)==0:
        return
        
    bot.send_message(message.chat.id, "Generando el archivo de resultados ...")
    
    # Obtener lista de rutas
    rutas = config['files'].get('search_paths', [])
    # Compatibilidad hacia atras
    if not rutas and 'base_search_path' in config['files']:
        rutas = [config['files']['base_search_path']]
    
    if not rutas:
        bot.send_message(message.chat.id, "Error: No hay rutas de búsqueda definidas en la configuración.")
        return

    try:
        # Abrir archivo en modo escritura (sobrescribe)
        with open(results_txt_filename, "w", encoding="utf-8") as f:
            total_archivos = 0
            for base_dir in rutas:
                bot.send_message(message.chat.id, f"Escaneando: {base_dir}")
                if not os.path.exists(base_dir):
                    bot.send_message(message.chat.id, f"Advertencia: La ruta {base_dir} no existe.")
                    continue
                    
                # Recorre el directorio y subdirectorios
                for root_dir, dirs, files in os.walk(base_dir):
                    for file in files:
                        if file.lower().endswith(extensiones_validas):
                            # Escribe la ruta completa del archivo en el archivo de texto
                            try:
                                full_path = os.path.join(root_dir, file)
                                f.write(full_path + "\n")
                                total_archivos += 1
                            except Exception as e:
                                print(f"Error escribiendo archivo {file}: {e}")
                                
        bot.send_message(message.chat.id, f"Archivo generado correctamente. {total_archivos} archivos encontrados.")
        bot.send_message(message.chat.id, "Utilice /subir para obtener los ficheros")
        
        # Opcional: Ejecutar script excel si está configurado
        if excel_script_cmd:
            try:
                os.system(excel_script_cmd)
            except:
                pass
                
    except Exception as e:
         bot.send_message(message.chat.id, f"Error generando archivo: {e}")
         print(f"Error create: {e}")

# Sube los archivos creados con /crea
@bot.message_handler(commands=['subir', 'sube'])
@safe_execution
@admin_required
def subir_archivo(message):
    """
    Comando /subir: Sube el archivo de resultados a Telegram.
    """
    if escribir_log("/subir",message)==0:
        return
        
    bot.send_message(message.chat.id, "Subiendo archivo de resultados. Por favor, espere ...")
    try:
        if os.path.exists(results_txt_filename):
            bot.send_document(message.chat.id, open(results_txt_filename, "rb"))
        else:
             bot.send_message(message.chat.id, "No existe el fichero txt. Ejecute /crear primero.")
             
        if os.path.exists(results_xlsx_filename):
            bot.send_document(message.chat.id, open(results_xlsx_filename, "rb"))    
            
        bot.send_message(message.chat.id, "Proceso finalizado.")
    except Exception as e:
        bot.send_message(message.chat.id, f"Error al subir archivo: {e}")

# Funciones helper para IMDB
def custom_search_imdb_id(query):
    # Intentamos buscar usando requests y regex directo contra imdb para saltarnos el bloqueo del scraper de imdbpy
    try:
        # User-Agent de navegador real
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8' # Preferimos español
        }
        # URL de busqueda de titulos
        url = f"https://www.imdb.com/find/?q={requests.utils.quote(query)}&s=tt"
        r = requests.get(url, headers=headers, timeout=10)
        
        if r.status_code == 200:
            # Buscamos el primer link a un titulo
            # Patron: /title/tt1234567/
            match = re.search(r'/title/(tt\d+)/', r.text)
            if match:
                return match.group(1)
    except Exception as e:
        print(f"Error custom search: {e}")
    return None

def get_imdb_info_str(query, year_hint=None, known_id=None):
    if not ia: return ""
    
    imdb_id = None
    
    # Si ya conocemos el ID (ej: ProviderIds de Jellyfin), lo usamos directo
    if known_id:
        imdb_id = known_id
    else:
        # Busqueda custom
        full_query = f"{query} {year_hint}" if year_hint else query
        imdb_id = custom_search_imdb_id(full_query)
        
        if not imdb_id and year_hint:
             # Segundo intento solo con titulo
             imdb_id = custom_search_imdb_id(query)
    
    if imdb_id:
        try:
            clean_id = str(imdb_id).replace('tt', '')
            # Obtenemos info main, plot y cover url
            movie = ia.get_movie(clean_id, info=['main', 'plot'])
            
            title = movie.get('title')
            year = movie.get('year')
            rating = movie.get('rating')
            plot = movie.get('plot')
            cover_url = movie.get('cover url') # Poster full size (o full-size cover url)
            
            summary = ""
            
            summary = ""
            if plot and isinstance(plot, list):
                summary = plot[0].split('::')[0]
                if len(summary) > 200: summary = summary[:200] + "..."
                
                # Traducir si es posible
                if GoogleTranslator:
                    try:
                        summary = GoogleTranslator(source='auto', target='es').translate(summary)
                    except Exception as e:
                        print(f"Error traduccion: {e}")

            url = f"https://www.imdb.com/title/tt{clean_id}/"
            
            info = ""
            # Si se pide sumario, lo metemos al principio o devolvemos estructura?
            # El helper se usa para añadir info al final normalmente.
            # Pero en local search queremos insertarlo ANTES de calidad.
            # Vamos a devolver un dict o string? String es mas facil para compatilibidad rapida.
            # Mejor devolvemos bloques separados en un dict si queremos flexibilidad,
            # o simplemente todo el bloque md formateado.
            
            # Formato unificado helper:
            # *Result name* (ya puesto fuera)
            # *Sumario:* ...
            # ...
            # 🎥 *IMDb:* ...
            
            # Vamos a cambiar el helper para devolver un objeto con los datos, es mas limpio.
            return {
                'found': True,
                'title': title,
                'year': year,
                'rating': rating,
                'summary': summary,
                'url': url,
                'imdb_id': clean_id,
                'cover_url': cover_url
            }

        except Exception as e:
            print(f"Error recuperando detalles IMDB para {imdb_id}: {e}")
            return {'found': False, 'error': str(e)}
            
    return {'found': False}

# Alta de usuarios 
@bot.message_handler(commands=['alta'])
@safe_execution
@admin_required
def añadir_usuario(message):
    try:
        parametros = message.text.split(maxsplit=1)
        if len(parametros) < 2:
            bot.reply_to(message, "Especifica el usuario. Ejemplo: /alta NuevoUsuario")
            return
        
        sname = parametros[1]
        
        # Validar si el que ejecuta es Admin (o GUI)
        # (Ya validado por el decorador @admin_required)

        # Verificar si usuario loguea
        if escribir_log("/alta ... "+ sname,message)==0:
            return
            
        # Comprobar si ya existe
        try:
            with open(users_filename, 'r') as f:
                existing = f.read().splitlines()
            for line in existing:
                if line.split(',')[0].strip() == sname:
                     bot.reply_to(message, "El usuario ya existe.")
                     return
        except:
            pass

        with open(users_filename, 'a') as f:
            # Por defecto se crea como 'User' (Usuario convencional)
            f.write(sname + ',User\n')
            
        bot.reply_to(message, f"Usuario {sname} añadido como 'User'.")
            
    except Exception as e:
        print(f"Error en alta usuario: {e}")
        bot.reply_to(message, f"Error al añadir usuario: {e}")

# Baja de usuarios
@bot.message_handler(commands=['baja'])
@safe_execution
@admin_required
def baja_usuario(message):
    try:
        parametros = message.text.split(maxsplit=1)
        if len(parametros) < 2:
            bot.reply_to(message, "Especifica el usuario a eliminar. Ejemplo: /baja UsuarioX")
            return
        
        target_user = parametros[1].strip()
        
        # Evitar auto-borrado
        if target_user == message.from_user.username:
            bot.reply_to(message, "⚠️ No puedes darte de baja a ti mismo.")
            return

        if escribir_log("/baja ... "+ target_user, message)==0:
            return
            
        # Leer todos, filtrar y reescribir
        lines_to_keep = []
        found = False
        
        try:
            with open(users_filename, 'r') as f:
                lines = f.read().splitlines()
                
            for line in lines:
                parts = line.split(',')
                stored_user = parts[0].strip()
                
                if stored_user.lower() == target_user.lower():
                    found = True
                else:
                    lines_to_keep.append(line)
            
            if found:
                with open(users_filename, 'w') as f:
                    for line in lines_to_keep:
                        f.write(line + '\n')
                bot.reply_to(message, f"Usuario '{target_user}' eliminado correctamente.")
            else:
                bot.reply_to(message, f"No se encontró el usuario '{target_user}'.")
                
        except Exception as e:
            bot.reply_to(message, f"Error accediendo al fichero de usuarios: {e}")

    except Exception as e:
        print(f"Error en baja usuario: {e}")
        bot.reply_to(message, f"Error al eliminar usuario: {e}")

# Listar usuarios registrados
@bot.message_handler(commands=['lista'])
@safe_execution
@admin_required
def listar_usuarios(message):
    try:
        if escribir_log("/lista", message) == 0:
            return

        if not os.path.exists(users_filename):
            bot.reply_to(message, "No se encuentra el archivo de usuarios.")
            return

        with open(users_filename, 'r') as f:
            lines = f.read().splitlines()

        msg = "👥 **Usuarios Registrados:**\n\n"
        for line in lines:
            if ',' in line:
                parts = line.split(',')
                user = parts[0].strip()
                role = parts[1].strip() if len(parts) > 1 else "User"
                
                icon = "👤"
                if role == "Admin": icon = "🛡️"
                
                msg += f"{icon} {user} ({role})\n"
            else:
                if line.strip():
                    msg += f"👤 {line.strip()} (User)\n"

        bot.send_message(message.chat.id, msg, parse_mode='Markdown')

    except Exception as e:
        bot.reply_to(message, f"Error al listar usuarios: {e}")

# Busqueda por nombre en Jellyfin
@bot.message_handler(commands=['bj','j'])
@safe_execution
def buscaj(message):
    # Obtiene el término de búsqueda del mensaje del usuario
    try:
        parametros = message.text.split(maxsplit=1)
        if len(parametros) < 2:
            bot.send_message(message.chat.id, "Debes especificar qué buscar. Ejemplo: /j Batman")
            return
        sname = parametros[1]
    except Exception:
        return
        
    if escribir_log("/bj ... "+ sname,message)==0:
        return
    global show_image 
    global default_media
    global jelly_server
    global Jelly_TOKEN
    bot.send_message(message.chat.id, "Buscando ... " + parametros[1])
    
    # Pasamos el default_media para filtrar desde la API
    movies = Jelly_bus(sname, default_media)

    indices = []
    #names = []
    #anos = []
    #ids = []
    #types = []
    url = []
    dln = []
    FileName = []
    images = []
    FilePath = []
    
    results = []
    results_txt = []

    # Itera sobre cada elemento en la lista. Ahora la clave es "Items"
    i=0
    if isinstance(movies, dict) and 'Items' in movies:
        for item in movies['Items']:
            # Extraemos datos directamente del item
            indices.append(i)
            
            # Datos Basicos
            name = item.get('Name', 'Sin Nombre')
            year = item.get('ProductionYear', '')
            overview = item.get('Overview', '')
            path = item.get('Path', 'Ruta no disponible')
            item_id = item['Id']
            
            # Imagenes
            item_id = item['Id']
            
            # Imagenes (Inicialmente URL de Jellyfin, luego se sobreescribe si hay IMDB)
            current_image = f"{jelly_server}/Items/{item_id}/Images/Primary?api_key={Jelly_TOKEN}"
            # images.append(...) lo haremos al final del bucle
            
            # Detalles Tecnicos (buscamos en MediaSources -> MediaStreams)
            resolution = "Desc."
            codec = "Desc."
            container = "Desc."
            
            if 'MediaSources' in item and len(item['MediaSources']) > 0:
                source = item['MediaSources'][0]
                container = source.get('Container', 'Desc.')
                
                if 'MediaStreams' in source:
                    for stream in source['MediaStreams']:
                        if stream.get('Type') == 'Video':
                            # Intentar sacar resolucion usando Ancho primero (mas fiable por bandas negras)
                            width = stream.get('Width', 0)
                            height = stream.get('Height', 0)
                            
                            if width > 3000: resolution = "4K"
                            elif width > 1800: resolution = "1080p"
                            elif width > 1200: resolution = "720p"
                            elif height > 0:
                                # Fallback a altura con margenes relajados
                                if height >= 2100: resolution = "4K"
                                elif height >= 800: resolution = "1080p"
                                elif height >= 500: resolution = "720p"
                                else: resolution = "SD"
                            else:
                                resolution = "SD"
                            
                            codec = stream.get('Codec', 'Desc.').upper()
                            break # Solo el primer stream de video

            # Construccion del mensaje Markdown
            res_md = f"*{i+1} - {name} ({year})*\n"
            if overview:
                # Limitar overview si es muy largo
                overview_short = (overview[:200] + '...') if len(overview) > 200 else overview
                res_md += f"*Sumario:* {overview_short}\n\n"
            
            res_md += f"*Calidad:* {resolution}\n"
            res_md += f"*Codec:* {codec}\n"
            res_md += f"*Container:* {container}\n"
            
            # URLs de stream y descarga
            url_s = f"{jelly_server}/Videos/{item_id}/stream?static=true&api_key={Jelly_TOKEN}"
            url_d = f"{jelly_server}/Items/{item_id}/Download?api_key={Jelly_TOKEN}"
            url.append(url_s)
            dln.append(url_d)
            
            res_md += f"[▶️ Reproducir]({url_s})\n"
            res_md += f"[⬇️ Descargar]({url_d})\n"
            
            # Link Streaming Local
            stream_links = get_streaming_links(path)
            links_md = []
            if 'local' in stream_links:
                 links_md.append(f"[🎬 Local]({stream_links['local']})")
            if 'external' in stream_links:
                 links_md.append(f"[🌐 Externo]({stream_links['external']})")
                 
            if links_md:
                res_md += " | ".join(links_md) + "\n"
            
            res_md += f"Path: `{path}`\n"
            
            # IMDB Info (usamos providerIds si existe)
            imdb_id_known = None
            if 'ProviderIds' in item and 'Imdb' in item['ProviderIds']:
                 imdb_id_known = item['ProviderIds']['Imdb']
            
            # Llamada al helper
            search_name = name
            # Si el nombre tiene año entre parentesis, lo quitamos para buscar mejor si no tenemos ID
            search_name = re.sub(r'\(\d{4}\)', '', search_name).strip()
            
            imdb_data = get_imdb_info_str(search_name, year, known_id=imdb_id_known)
            
            if imdb_data.get('found'):
                # Añadir imdb info al final del mensaje
                url_imdb = imdb_data['url']
                title_imdb = imdb_data['title']
                year_imdb = imdb_data['year']
                rating = imdb_data['rating']
                
                info = f"\n🎥 *IMDb:* [{title_imdb} ({year_imdb})]({url_imdb})"
                if rating:
                    info += f" ⭐ {rating}"
                res_md += info
                
                # Usar imagen IMDB si existe
                if imdb_data.get('cover_url'):
                    current_image = imdb_data['cover_url']
            else:
                res_md += "\n🎥 *IMDb:* No encontrado"
            
            images.append(current_image)
            results.append(res_md)
            
            # Formato Texto Plano para el archivo .txt
            res_plain = (f"{i+1} - {name} ({year})\n"
                         f"Res: {resolution} | Codec: {codec} | Container: {container}\n"
                         f"Stream: {url_s}\nDescarga: {url_d}\nPath: {path}\n")
            results_txt.append(res_plain)
            
            i=i+1
            
    num_resultados=len(results)
    # Envía los resultados al usuario
    if num_resultados > max_lineas: 
        bot.send_message(message.chat.id, "El número de resultados ("+str(num_resultados)+") es mayor que el máximo que es "+str(max_lineas)+", El siguente archivo contiene los resultados de la búsqueda ...")
        open(search_jelly_tmp_filename, "w").write("")
        for line in results_txt:
            open(search_jelly_tmp_filename, "a").write(line + '\n') 
        bot.send_document(message.chat.id, open(search_jelly_tmp_filename, "rb"))
    else:
        for i in indices:
            if show_image:
                try:
                    #print(images[i])
                    bot.send_photo(message.chat.id, images[i])
                except Exception as e:
                    print(f"Sin Imagen primaria: {images[i]}")
                    bot.send_message(message.chat.id, "Sin imagen disponible")
            bot.send_message(message.chat.id, results[i], parse_mode='Markdown')
    bot.send_message(message.chat.id, "Fin de la búsqueda en Jellyfin")    

# Busqueda por nombre en PLEX
@bot.message_handler(commands=['bp','p'])    
@safe_execution
def buscar_plex(message):
    try:
        parametros = message.text.split(maxsplit=1)
        if len(parametros) < 2:
            bot.send_message(message.chat.id, "Debes especificar qué buscar.")
            return
        query = parametros[1]
    except:
        return

    if escribir_log("/bp "+ query,message)==0:
        return
    mens1=f"Buscando {query} en plex"    
    bot.send_message(message.chat.id, mens1)            
    global PLEX_TOKEN
    global PLEX_Server
    # Construye la URL de búsqueda
    url = f"{PLEX_Server}/hubs/search?limit=999&query={query}&X-Plex-Token={PLEX_TOKEN}"
    try:
        response = requests.get(url)
        j=0
        # Comprueba que la solicitud fue exitosa
        texto1='Vacio'
        texto2=''
        if response.status_code == 200:
            # Parsea la respuesta XML
            root = ElementTree.fromstring(response.content)
            # Busca todos los elementos 'Part' y obtén su ID
            for video in root.iter('Video'):
                if video.get('type') == 'movie':
                    j=j+1
                    texto1=f'*{j} - '
                    texto1=f"{texto1}{video.get('title')} ({video.get('librarySectionTitle')}*)\n"
                    texto1=f"{texto1}*Sumario:* {video.get('summary')}\n\n"
                    i=0
                    for media in video.iter('Media'):
                        texto1=f"{texto1}*Calidad:* {media.get('videoResolution')}\n"
                        texto1=f"{texto1}*Codec :* {media.get('videoCodec')}\n"
                        container = media.get('container', 'mkv')
                        texto1=f"{texto1}*Container :* {container}\n"
                        texto1=f"{texto1}*Archivos:*\n" 
                        for part in media.iter('Part'):
                            i=i+1
                            part_id = part.get('id')
                            filename = os.path.basename(part.get('file'))
                            
                            # URLs
                            url_stream = f"{PLEX_Server}/library/parts/{part_id}/file.{container}?X-Plex-Token={PLEX_TOKEN}"
                            url_download = f"{PLEX_Server}/library/parts/{part_id}?download=1&X-Plex-Token={PLEX_TOKEN}"
                            
                            texto1=f"{texto1} {j}.{i} - {filename}\n"
                            texto1=f"{texto1} [▶️ Reproducir]({url_stream})\n"
                            texto1=f"{texto1} [⬇️ Descargar]({url_download})\n"
                            full_path = part.get('file')
                            
                            # Link Streaming Local
                            stream_links = get_streaming_links(full_path)
                            links_md = []
                            if 'local' in stream_links:
                                links_md.append(f"[🎬 Local]({stream_links['local']})")
                            if 'external' in stream_links:
                                links_md.append(f"[🌐 Externo]({stream_links['external']})")
                                
                            if links_md:
                                texto1 += " " + " | ".join(links_md) + "\n"
                                
                            texto1=f"{texto1} Path: `{full_path}`\n"
                    
                    # IMDB para Plex
                    # Plex a veces tiene guid con imdb, pero el scrapeo directo por titulo+año es fiable
                    title_clean = video.get('title')
                    year_clean = video.get('year')
                    
                    imdb_data = get_imdb_info_str(title_clean, year_clean)
                    
                    image_to_send = None
                    
                    if imdb_data.get('found'):
                        info = f"\n🎥 *IMDb:* [{imdb_data['title']} ({imdb_data['year']})]({imdb_data['url']})"
                        if imdb_data.get('rating'):
                            info += f" ⭐ {imdb_data['rating']}"
                        texto1 += info
                        # Usar imagen IMDB
                        image_to_send = imdb_data.get('cover_url')
                    else:
                        texto1 += "\n🎥 *IMDb:* No encontrado"
                        # Fallback imagen Plex
                        thumb = video.get('thumb')
                        if thumb:
                             image_to_send = f"{PLEX_Server}{thumb}?X-Plex-Token={PLEX_TOKEN}"

                    if image_to_send:
                         try:
                             bot.send_photo(message.chat.id, image_to_send)
                         except Exception as e:
                             print(f"Error enviando foto Plex/IMDB: {e}")
                    
                    bot.send_message(message.chat.id,texto1 +"\n",parse_mode='Markdown')       
        else:
            bot.send_message(message.chat.id,f"Error: {response.status_code}\n") 
            print(f"Error: {response.status_code}")    
    except Exception as e:
        bot.send_message(message.chat.id, f"Error en Plex: {e}")
        print(f"Error Plex: {e}")

    bot.send_message(message.chat.id, "Fin de la búsqueda en Plex")        

def buscar_archivo_core(message, nombre_buscado):
    """
    Núcleo de la lógica de búsqueda de archivos para ser reutilizado.
    """
    bot.send_message(message.chat.id, "Buscando ... " + nombre_buscado)
    
    # Lista de resultados
    resultados = []
    
    try:
        with open(results_txt_filename, "r", encoding="utf-8") as f:
            lineas = f.readlines()
            
        for linea in lineas:
            if unidecode(nombre_buscado.lower()) in unidecode(linea.lower()):
                resultados.append(linea.strip())
                
    except FileNotFoundError:
        bot.send_message(message.chat.id, "No se encuentra el archivo de resultados. Ejecute /crear primero.")
        return

    num_resultados = len(resultados)
    
    if num_resultados == 0:
        bot.send_message(message.chat.id, "No se encontraron coincidencias.")
    elif num_resultados > max_lineas:
        bot.send_message(message.chat.id, f"Se encontraron {num_resultados} coincidencias. Mostrando las primeras {max_lineas}...")
        # Mostrar solo los primeros X
        for i in range(max_lineas):
            procesar_resultado_local(message, resultados[i], i+1)
        bot.send_message(message.chat.id, "Refine la búsqueda para ver más resultados.")
    else:
        for i, res in enumerate(resultados):
            procesar_resultado_local(message, res, i+1)
        bot.send_message(message.chat.id, "Fin de la búsqueda")

# Busqueda por nombre de archivo
@bot.message_handler(commands=['ba', 'a'])
@safe_execution
def buscar_archivo(message):
    """
    Comando /buscar <cadena>: Busca la cadena de caracteres en el archivo de resultados y muestra los resultados.
    """
    try:
        parametros = message.text.split(maxsplit=1)
        if len(parametros) < 2:
            bot.send_message(message.chat.id, "Uso incorrecto. Ejemplo: /ba Matrix")
            return
        nombre_buscado = parametros[1]
    except:
        return

    if escribir_log("/buscar ... " + nombre_buscado, message)==0:
        return

    buscar_archivo_core(message, nombre_buscado)
            
def procesar_resultado_local(message, ruta_completa, index):
    # Extraer nombre del archivo y extension
    filename = os.path.basename(ruta_completa)
    name_only, ext = os.path.splitext(filename)
    container = ext.replace('.', '').lower()
    
    # Variables de metadatos (intentar extraer del nombre del archivo)
    resolution = "Desc."
    codec = "Desc."
    
    # 1. Parsear nombre para sacar metadatos (Formato: [Info] [Info])
    # Buscar resolucion
    if '2160p' in name_only.lower() or '4k' in name_only.lower(): resolution = "4K"
    elif '1080p' in name_only: resolution = "1080p"
    elif '720p' in name_only: resolution = "720p"
    
    # Buscar codec (x264, x265, hevc, avc, divx, xvid)
    name_lower = name_only.lower()
    if 'x265' in name_lower or 'hevc' in name_lower: codec = "HEVC/x265"
    elif 'x264' in name_lower or 'avc' in name_lower: codec = "H264/x264"
    elif 'xvid' in name_lower: codec = "XViD"
    elif 'divx' in name_lower: codec = "DivX"
    
    # Preparar busqueda IMDB
    search_query = name_only
    year_hint = None
    
    # Estrategia Regex para sacar año del nombre de archivo
    match = re.search(r'^(.+?)\s*\(\s*(\d{4})', name_only)
    if match:
        search_query = match.group(1).strip()
        year_hint = int(match.group(2))
    else:
        # Fallback limpieza
        limpio = name_only.replace('.', ' ').replace('_', ' ')
        limpio = re.sub(r'\[.*?\]', '', limpio)
        limpio = re.sub(r'\(.*?\)', '', limpio)
        tags = ['1080p', '720p', 'dvdrip', 'bluray', 'x264', 'x265']
        for tag in tags:
             limpio = re.sub(r'\b' + re.escape(tag) + r'\b', '', limpio, flags=re.IGNORECASE)
        search_query = re.sub(r'\s+', ' ', limpio).strip()

    # Usar helper para obtener datos de IMDB
    imdb_data = get_imdb_info_str(search_query, year_hint)
    
    # Construir mensaje estilo Plex/Jellyfin
    # Titulo display (si tenemos año lo ponemos bonito)
    title_display = f"{search_query} ({year_hint})" if year_hint else search_query
    
    if imdb_data.get('found'):
        if imdb_data.get('title'):
             title_display = f"{imdb_data['title']} ({imdb_data.get('year', '')})"
    
    msg = f"*{index} - {title_display}*\n"
    
    # Sumario (solo si lo tenemos de IMDB, ya que fichero no tiene)
    if imdb_data.get('summary'):
        msg += f"*Sumario:* {imdb_data['summary']}\n\n"
        
    msg += f"*Calidad:* {resolution}\n"
    msg += f"*Codec:* {codec}\n"
    msg += f"*Container:* {container}\n"
    
    # En local no hay link stream/download, ponemos path
    # Link Streaming Local
    stream_links = get_streaming_links(ruta_completa)
    links_md = []
    if 'local' in stream_links:
            links_md.append(f"[🎬 Local]({stream_links['local']})")
    if 'external' in stream_links:
            links_md.append(f"[🌐 Externo]({stream_links['external']})")
            
    if links_md:
        msg += " | ".join(links_md) + "\n"
            
    msg += f"Path: `{ruta_completa}`"
    
    if imdb_data.get('found'):
        info = f"\n🎥 *IMDb:* [{imdb_data['title']}]({imdb_data['url']})"
        if imdb_data.get('rating'):
            info += f" ⭐ {imdb_data['rating']}"
        msg += info
    else:
        msg += "\n🎥 *IMDb:* No encontrado"
        
    msg += "\n➖➖➖➖➖➖➖➖➖➖"
    
    bot.send_message(message.chat.id, msg, parse_mode='Markdown')

@bot.message_handler(commands=['ayuda','help'])
@safe_execution
def ayuda(message):
    if escribir_log("/ayuda",message)==0:
        return
        
    role = obtener_rol_usuario(message.from_user.username)
    
    ayuda_user = '''
    🤖 **Comandos Disponibles (Usuario):**
    
    🎥 **Búsqueda:**
    - /bj o /j <texto> : Buscar en Jellyfin
    - /bp o /p <texto> : Buscar en Plex
    - /ba o /a <texto> : Buscar en Archivos Locales
    
    🆕 **Novedades:**
    - /recientes : Ver últimos añadidos
    
    ⚙️ **Opciones:**
    - /showimage : Activar/Desactivar carátulas
    - /js : Cambiar servidor Jellyfin activo
    - /media : Cambiar tipo búsqueda (Peli/Serie)
    '''

    ayuda_admin = '''
    🛡️ **Comandos de Administrador:**
    
    💻 **Sistema:**
    - /sysinfo : CPU, RAM, Disco
    - /ip : IP Pública
    - /active : Streaming local activo
    - /log : Ver logs
    - /disk : Espacio en discos
    
    🔧 **Mantenimiento:**
    - /scan : Escanear bibliotecas
    - /kill : Matar procesos FFmpeg
    - /speedtest : Test velocidad
    - /reboot : Reiniciar Bot
    - /stop : Parar Bot
    
    👥 **Usuarios:**
    - /playing : Sesiones activas
    - /alta <usuario> : Añadir usuario
    - /baja <usuario> : Eliminar usuario
    - /lista : Listar usuarios
    - /crear /subir : Gestión índice local
    '''
    
    msg = ayuda_user
    if role == "Admin":
        msg += ayuda_admin
        
    bot.send_message(message.chat.id, msg, parse_mode='Markdown')

# Inicio /start /inicio
@bot.message_handler(commands=['start', 'inicio'])
@safe_execution
def inicio(message):
    if escribir_log("/start",message)==0:
        return
        
    # Actualizar menú personalizado según rol
    actualizar_menu_usuario(message)
    
    status_plex=Plex_status()
    status_jellyfin=Jellyfin_status()
    
    role = obtener_rol_usuario(message.from_user.username)
    welcome = f"👋 Bienvenido **{message.from_user.username}** ({role})\n"
    
    mensaje_ayuda = welcome + status_plex + '\n' + status_jellyfin + "\nPulsa /ayuda para ver los comandos."

    bot.send_message(message.chat.id, mensaje_ayuda, parse_mode='Markdown')


    
# Esta funcion no funciona correctamente - problemas al cambiar de "Movie" a "Series"
@bot.message_handler(commands=['media','tipo'])
@safe_execution
def est_el_default_media(message):
    """
    Comando /media o tipo cambia la busqueda
    """
    if escribir_log("/Comando erroneo ... ",message)==0:
        return

    global default_media
    if escribir_log("/media ",message)==0:
        return
    parametros = message.text.split(maxsplit=1)
    if len(parametros)==1:
        bot.send_message(message.chat.id, "Tipo actual:"+default_media+".\nDebe ser Movie, Series o MusicVideo\n")
        return
    if parametros[1]=="Movie":    
        default_media="Movie"
        bot.send_message(message.chat.id, "Se ha cambiado el tipo a Movie ")
    else:
        if parametros[1]=="Series":
            default_media="Series"
            bot.send_message(message.chat.id, "Se ha cambiado el tipo a Series ")
        else:
            if parametros[1]=="MusicVideo":
                default_media="MusicVideo"
                bot.send_message(message.chat.id, "Se ha cambiado el tipo a MusicVideo ")
            else:    
                bot.send_message(message.chat.id, "Tipo actual:"+default_media+".\nDebe ser Movie, Series o MusicVideo\n")
    return


@bot.message_handler(commands=['showimage'])
@safe_execution
def show_img(message):
    if escribir_log("/showimage ",message)==0:
        return
    
    global show_image
    
    if show_image:
        show_image=False
        bot.send_message(message.chat.id, "Se ha realizado el cambio para que No se muestren las carátulas")
    else:
        show_image=True
        bot.send_message(message.chat.id, "Se ha realizado el cambio para que SI se muestren las carátulas")    
    return 

@bot.message_handler(commands=['stop','parar'])
@safe_execution
@admin_required
def detener_programa(message):
    if escribir_log("/stop",message)==0:
        return

    """
    Comando /stop: Detiene el programa.
    """
    #sys.exit() # Esto cerraría la GUI también

# ----------------- NUEVAS FUNCIONES DE GESTION Y SISTEMA -----------------

# 1. GESTIÓN DEL SERVIDOR
@bot.message_handler(commands=['sysinfo'])
@safe_execution
def sysinfo_cmd(message):
    """Muestra información del sistema: CPU, RAM y Disco."""
    if escribir_log("/sysinfo", message) == 0: return

    bot.send_message(message.chat.id, "Analizando sistema...")
    time.sleep(1) # Pequeña pausa para UI response
    
    try:
        # CPU
        cpu_usage = psutil.cpu_percent(interval=1)
        
        # RAM
        ram = psutil.virtual_memory()
        ram_gb_total = round(ram.total / (1024**3), 2)
        ram_gb_used = round(ram.used / (1024**3), 2)
        ram_percent = ram.percent
        
        # Disk (donde corre el script)
        disk_sys = psutil.disk_usage('.')
        disk_gb_total = round(disk_sys.total / (1024**3), 2)
        disk_gb_free = round(disk_sys.free / (1024**3), 2)
        disk_percent = disk_sys.percent
        
        msg = (f"🖥 *Estado del Servidor*\n\n"
               f"🧠 **CPU:** {cpu_usage}%\n"
               f"💾 **RAM:** {ram_percent}% ({ram_gb_used}/{ram_gb_total} GB)\n"
               f"💿 **Disco (Sistema):** {disk_percent}% Ocupado\n"
               f"   Libre: {disk_gb_free} GB / Total: {disk_gb_total} GB")
               
        bot.send_message(message.chat.id, msg, parse_mode='Markdown')
    except Exception as e:
        bot.send_message(message.chat.id, f"Error obteniendo info sistema: {e}")

@bot.message_handler(commands=['ip'])
@safe_execution
def public_ip_cmd(message):
    """Muestra la IP pública actual."""
    if escribir_log("/ip", message) == 0: return
    
    try:
        ip = requests.get('https://api.ipify.org', timeout=10).text
        bot.send_message(message.chat.id, f"🌐 **IP Pública:** `{ip}`", parse_mode='Markdown')
    except Exception as e:
        bot.send_message(message.chat.id, f"Error obteniendo IP: {e}")

@bot.message_handler(commands=['log'])
@safe_execution
@admin_required
def log_cmd(message):
    """Envía las últimas líneas del log."""
    if escribir_log("/log", message) == 0: return
    
    # Intentar leer buscajelly.log primero, o ffmpeg_debug.log si se pide
    lines_to_read = 40
    log_file = fichero_log # Default
    
    # Si usuario pide /log ffmpeg
    if "ffmpeg" in message.text.lower():
         log_file = os.path.join(script_dir, "ffmpeg_debug.log")
         if not os.path.exists(log_file):
             bot.send_message(message.chat.id, "No existe fichero log de ffmpeg")
             return

    try:
        with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
            # Leer todas y coger ultimas (esto puede ser ineficiente si el log es enorme, pero valido para bots pequeños)
            # Para logs gigantes deberiamos usar seek desde el final
            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            
            # Leer ultimos 10KB aprox
            read_size = min(10000, file_size)
            f.seek(file_size - read_size)
            content = f.read()
            
            lines = content.splitlines()
            last_lines = lines[-lines_to_read:]
            final_content = "\n".join(last_lines)
            
        if not final_content.strip():
            final_content = "Log vacío o muy corto."
            
        bot.send_message(message.chat.id, f"📜 **Últimas líneas de {os.path.basename(log_file)}:**\n\n```\n{final_content}\n```", parse_mode='Markdown')
            
    except Exception as e:
        bot.send_message(message.chat.id, f"Error leyendo log: {e}")

# 2. ADMINISTRACIÓN JELLYFIN/PLEX
@bot.message_handler(commands=['scan', 'refresh'])
@safe_execution
@admin_required
def scan_cmd(message):
    """Fuerza escaneo de librerías."""
    if escribir_log("/scan", message) == 0: return

    bot.send_message(message.chat.id, "Iniciando escaneo de bibliotecas...")

    # Jellyfin
    try:
        url = f"{jelly_server}/Library/Refresh?api_key={Jelly_TOKEN}"
        r = requests.post(url)
        if r.status_code == 204:
            bot.send_message(message.chat.id, "✅ Jellyfin: Escaneo iniciado correctamente.")
        else:
            bot.send_message(message.chat.id, f"⚠️ Jellyfin: Respuesta inesperada {r.status_code}")
    except Exception as e:
        bot.send_message(message.chat.id, f"❌ Jellyfin Error: {e}")
        
    # Plex (Si está configurado)
    if PLEX_Server and PLEX_TOKEN:
        try:
            url_plex = f"{PLEX_Server}/library/sections/all/refresh?X-Plex-Token={PLEX_TOKEN}"
            r_plex = requests.get(url_plex)
            if r_plex.status_code == 200:
                bot.send_message(message.chat.id, "✅ Plex: Escaneo iniciado correctamente.")
            else:
                bot.send_message(message.chat.id, f"⚠️ Plex: Respuesta {r_plex.status_code}")
        except Exception as e:
            bot.send_message(message.chat.id, f"❌ Plex Error: {e}")

@bot.message_handler(commands=['playing', 'sesiones'])
@safe_execution
@admin_required
def sessions_cmd(message):
    """Muestra sesiones activas."""
    if escribir_log("/playing", message) == 0: return
    
    msg_final = ""
    found_any = False
    
    # Jellyfin
    try:
        url = f"{jelly_server}/Sessions?api_key={Jelly_TOKEN}"
        r = requests.get(url).json()
        active_count = 0
        msg = "🎬 **Jellyfin - Sesiones:**\n"
        for s in r:
            if 'NowPlayingItem' in s:
                active_count += 1
                found_any = True
                user = s.get('UserName', 'Unknown')
                title = s['NowPlayingItem'].get('Name', 'Unknown')
                client = s.get('Client', 'Unknown')
                
                # Transcoding Info
                transcode_info = ""
                if 'TranscodingInfo' in s:
                    transcode_info = "🔄 (Transcodificando)"
                else:
                    transcode_info = "▶️ (Direct Play)"
                    
                msg += f"👤 {user}: {title} [{client}] {transcode_info}\n"
        
        if active_count > 0:
            msg_final += msg + "\n"
    except Exception as e:
        msg_final += f"Error Jellyfin Sesiones: {e}\n"

    # Plex
    if PLEX_Server and PLEX_TOKEN:
        try:
             url_plex = f"{PLEX_Server}/status/sessions?X-Plex-Token={PLEX_TOKEN}"
             r_p = requests.get(url_plex)
             if r_p.status_code == 200:
                 try:
                     root = ElementTree.fromstring(r_p.content)
                     msg_p = "🎬 **Plex - Sesiones:**\n"
                     count_p = 0
                     # Video or Track inside MediaContainer
                     # Plex XML: <MediaContainer ...><Video ...><User title="..."/></Video></MediaContainer>
                     for video in root:
                         # Solo procesamos Video o Track
                         if video.tag == 'Video' or video.tag == 'Track':
                             count_p += 1
                             found_any = True
                             user_el = video.find('User')
                             user = user_el.get('title') if user_el is not None else 'Unknown'
                             title = video.get('title')
                             player_el = video.find('Player')
                             player = player_el.get('title') if player_el is not None else 'Unknown'
                             
                             transcode = video.find('TranscodeSession')
                             t_info = "🔄 (Transcodificando)" if transcode is not None else "▶️ (Direct Play)"
                             
                             msg_p += f"👤 {user}: {title} [{player}] {t_info}\n"
                     
                     if count_p > 0:
                         msg_final += msg_p
                 except Exception as ex:
                      msg_final += f"Error parsing Plex XML: {ex}"
        except Exception as e:
             msg_final += f"Error Plex Sesiones: {e}"
             
    if not found_any and not "Error" in msg_final:
        msg_final = "💤 No hay reproducciones activas en este momento."
        
    bot.send_message(message.chat.id, msg_final, parse_mode='Markdown')

@bot.message_handler(commands=['recientes', 'latest'])
@safe_execution
def recent_cmd(message):
    """Muestra últimos items añadidos."""
    if escribir_log("/recientes", message) == 0: return

    # Jellyfin (Items recientes globales)
    try:
        # SortDesc DateCreated, Limit 5
        url = f"{jelly_server}/Items?Limit=5&SortBy=DateCreated&SortOrder=Descending&Recursive=true&IncludeItemTypes=Movie,Episode&Fields=DateCreated,SeriesName&api_key={Jelly_TOKEN}"
        r = requests.get(url).json()
        
        msg = "🆕 **Recientemente añadido en Jellyfin:**\n\n"
        if 'Items' in r and len(r['Items']) > 0:
            for item in r['Items']:
                name = item.get('Name', 'Unknown')
                type_ = item.get('Type', '')
                date_str = item.get('DateCreated', '').split('T')[0]
                
                # Si es episodio, intentar mostrar serie
                if type_ == 'Episode':
                    series = item.get('SeriesName', '')
                    if series: name = f"{series} - {name}"
                    
                msg += f"• *{name}* ({type_}) [{date_str}]\n"
        else:
            msg += "No se encontraron items recientes.\n"
            
        bot.send_message(message.chat.id, msg, parse_mode='Markdown')
        
    except Exception as e:
        bot.send_message(message.chat.id, f"Error Jellyfin Recientes: {e}")

# 3. GESTIÓN DE ARCHIVOS
@bot.message_handler(commands=['disk', 'espacio'])
@safe_execution
def disk_space_cmd(message):
    """Muestra espacio ocupado por carpetas de búsqueda."""
    if escribir_log("/disk", message) == 0: return
    
    bot.send_message(message.chat.id, "Calculando espacio en discos...")
    
    # Recargar rutas
    rutas = config['files'].get('search_paths', [])
    if not rutas:
        bot.send_message(message.chat.id, "No hay rutas configuradas.")
        return
        
    msg = "📂 **Estado de Almacenamiento:**\n"
    
    # Evitar duplicados de unidades si varias carpetas estan en misma unidad
    drives_checked = set()
    
    for ruta in rutas:
        # Detectar unidad en windows (ej: D:\)
        drive = os.path.splitdrive(ruta)[0]
        if not drive: drive = ruta # fallback
        
        if drive in drives_checked: continue
        
        if os.path.exists(drive):
            try:
                usage = psutil.disk_usage(drive)
                total_gb = round(usage.total / (1024**3), 2)
                free_gb = round(usage.free / (1024**3), 2)
                percent = usage.percent
                
                # Barra de progreso visual
                bar_len = 10
                filled_len = int(bar_len * percent / 100)
                bar = '█' * filled_len + '░' * (bar_len - filled_len)
                
                msg += f"\n💾 **Unidad {drive}**\n"
                msg += f"   [{bar}] {percent}%\n"
                msg += f"   Libre: {free_gb} GB / Total: {total_gb} GB\n"
                msg += f"   (Ruta monitorizada: {ruta})\n"
                
                drives_checked.add(drive)
            except Exception as e:
                msg += f"\n⚠️ Error leyendo unidad de {ruta}: {e}\n"
        else:
            msg += f"\n⚠️ Ruta no accesible: {ruta}\n"
            
    bot.send_message(message.chat.id, msg, parse_mode='Markdown')

# 4. CONTROL DE TRANSCODIFICACIÓN Y STREAMING
@bot.message_handler(commands=['kill'])
@safe_execution
@admin_required
def kill_ffmpeg_cmd(message):
    """Mata procesos ffmpeg activos."""
    if escribir_log("/kill", message) == 0: return
    
    bot.send_message(message.chat.id, "Buscando procesos ffmpeg...")
    
    killed_count = 0
    try:
        for proc in psutil.process_iter(['pid', 'name']):
            try:
                # Comprobar nombre. En windows suele ser ffmpeg.exe
                if proc.info['name'] and 'ffmpeg' in proc.info['name'].lower():
                    proc.kill()
                    killed_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass
    except Exception as e:
        bot.send_message(message.chat.id, f"Error al intentar matar procesos: {e}")
        return
            
    if killed_count > 0:
        bot.send_message(message.chat.id, f"🔪 Se han eliminado **{killed_count}** procesos ffmpeg.")
        # Opcional: Escribir en log
        log_app_error(Exception(f"Killed {killed_count} ffmpeg processes"), context="Kill Command", user=message.from_user.username)
    else:
        bot.send_message(message.chat.id, "No se encontraron procesos ffmpeg activos.")

@bot.message_handler(commands=['active'])
@safe_execution
@admin_required
def active_streaming_cmd(message):
    """Muestra conexiones activas al puerto de streaming."""
    if escribir_log("/active", message) == 0: return
    
    active_conns = []
    try:
        # Check connections on STREAMING_PORT using psutil
        # net_connections requiere privilegios a veces, pero en windows suele ir bien para usuario actual
        connections = psutil.net_connections(kind='inet')
        for c in connections:
            if c.laddr.port == STREAMING_PORT and c.status == 'ESTABLISHED':
                ip = c.raddr.ip
                if ip not in active_conns:
                    active_conns.append(ip)
    except Exception as e:
        bot.send_message(message.chat.id, f"Error comprobando conexiones: {e}")
        return

    if active_conns:
        msg = f"📡 **Streaming Activo ({len(active_conns)} usuarios):**\n"
        for ip in active_conns:
            msg += f"- IP: {ip}\n"
    else:
        msg = f"💤 No hay usuarios conectados al streaming local (Puerto {STREAMING_PORT})."
        
    bot.send_message(message.chat.id, msg, parse_mode='Markdown')

# 5. UTILIDADES VARIAS
@bot.message_handler(commands=['speedtest'])
@safe_execution
def speedtest_cmd(message):
    """Test de velocidad de internet."""
    if escribir_log("/speedtest", message) == 0: return
    
    bot.send_message(message.chat.id, "🚀 Iniciando Speedtest... (Esto tarda unos 20-30 seg)")
    
    def run_test():
        try:
            # Opción A: Usar librería speedtest-cli si está importada
            if speedtest:
                st = speedtest.Speedtest()
                st.get_best_server()
                down = st.download() / 10**6 # Mbps
                up = st.upload() / 10**6 # Mbps
                ping = st.results.ping
                
                msg = (f"🚀 **Resultados Speedtest:**\n"
                       f"📥 Bajada: {down:.2f} Mbps\n"
                       f"📤 Subida: {up:.2f} Mbps\n"
                       f"📶 Ping: {ping:.1f} ms")
                bot.send_message(message.chat.id, msg, parse_mode='Markdown')
            else:
                # Opción B: CLI via subprocess
                # Intentar ejecutar 'speedtest-cli --simple'
                cmd = ["speedtest-cli", "--simple"]
                try:
                    output = subprocess.check_output(cmd, timeout=60).decode('utf-8')
                    bot.send_message(message.chat.id, f"🚀 **Resultados:**\n{output}", parse_mode='Markdown')
                    return
                except FileNotFoundError:
                    pass
                except Exception as e:
                     raise e
                     
                bot.send_message(message.chat.id, "⚠️ Error: No se encuentra 'speedtest-cli'. Instálalo (`pip install speedtest-cli`).")
                
        except Exception as e:
             bot.send_message(message.chat.id, f"⚠️ Error en Speedtest: {e}")

    threading.Thread(target=run_test, daemon=True).start()

@bot.message_handler(commands=['reboot'])
@safe_execution
@admin_required
def reboot_cmd(message):
    """Reinicia el script."""
    if escribir_log("/reboot", message) == 0: return

    bot.send_message(message.chat.id, "🔄 Reiniciando sistema... Hasta ahora!")
    print("REINICIANDO POR ORDEN DE TELEGRAM...")
    
    # Esperar un poco para que salga el mensaje
    time.sleep(2)
    
    # Reiniciar
    os.execl(sys.executable, sys.executable, *sys.argv)

# Resto de comandos ... erroneos (DEBE IR AL FINAL)
@bot.message_handler(func=lambda message: True)
@safe_execution
def default_message_handler(message):
    """
    Manejador por defecto.
    Si el mensaje empieza por '/', es un comando desconocido.
    Si no, se asume que es una búsqueda de archivo.
    """
    texto = message.text.strip()
    if texto.startswith('/'):
        if escribir_log("/Comando erroneo ... ", message)==0:
            return
        bot.reply_to(message, "Este comando no existe. Teclea /start para ver los comandos disponibles")
    else:
        # Asumir búsqueda de archivo
        if not texto: return
        try:
            if escribir_log(f"/autobusqueda {texto}", message)==0:
                return
            buscar_archivo_core(message, texto)
        except Exception as e:
            print(f"Error autobusqueda: {e}")

# ---------------- GUI ----------------

# ---------------- GUI ----------------
class SettingsWindow(tk.Toplevel):
    def __init__(self, parent, config_file):
        super().__init__(parent)
        self.title("Configuración General")
        self.geometry("600x500")
        self.config_file = config_file
        self.parent = parent
        
        # Cargar config actual fresca
        try:
            with open(self.config_file, 'r') as f:
                self.config = json.load(f)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo cargar la configuración: {e}")
            self.destroy()
            return

        self.entries = {}
        self.create_widgets()

    def create_widgets(self):
        notebook = ttk.Notebook(self)
        notebook.pack(fill='both', expand=True, padx=10, pady=10)

        # Tab Telegram
        self.create_tab(notebook, "Telegram", self.config['telegram'], ['telegram'])
        
        # Tab Jellyfin General
        jelly_gen = {k: v for k, v in self.config['jellyfin'].items() if not isinstance(v, dict)}
        self.create_tab(notebook, "Jellyfin General", jelly_gen, ['jellyfin'])
        
        # Tab Jellyfin Server 1
        self.create_tab(notebook, "Jellyfin Srv 1", self.config['jellyfin']['server1'], ['jellyfin', 'server1'], server_type='jellyfin')

        # Tab Jellyfin Server 2
        self.create_tab(notebook, "Jellyfin Srv 2", self.config['jellyfin']['server2'], ['jellyfin', 'server2'], server_type='jellyfin')

        # Tab Plex
        self.create_tab(notebook, "Plex", self.config['plex'], ['plex'], server_type='plex')

        # Tab Archivos (Custom)
        self.create_archivos_tab(notebook)
        
        # Tab Opciones
        self.create_tab(notebook, "Opciones", self.config['options'], ['options'])

        # Tab Streaming (Nuevo)
        # Asegurar que existe en config para que no falle
        if 'streaming' not in self.config:
            self.config['streaming'] = {'port': 1232, 'host': '0.0.0.0', 'external_url': ''}
            
        self.create_tab(notebook, "Streaming", self.config['streaming'], ['streaming'])

        # Botones
        btn_frame = tk.Frame(self)
        btn_frame.pack(fill='x', padx=10, pady=10)
        
        tk.Button(btn_frame, text="Guardar", command=self.save_config, bg="#dddddd").pack(side='right', padx=5)
        tk.Button(btn_frame, text="Cancelar", command=self.destroy).pack(side='right', padx=5)

    def create_tab(self, notebook, title, data_dict, path_prefix, server_type=None):
        frame = ttk.Frame(notebook)
        notebook.add(frame, text=title)
        
        # Scrollable frame concept simplified implies just using a frame for now (assuming fits 600x500)
        # For many options, a canvas would be better, but we'll stick to simple grid for now.
        content_frame = tk.Frame(frame)
        content_frame.pack(fill='both', expand=True, padx=10, pady=10)

        row = 0
        for key, value in data_dict.items():
            tk.Label(content_frame, text=key, font=("Arial", 9, "bold")).grid(row=row, column=0, sticky='w', pady=2)
            
            val_str = str(value)
            if isinstance(value, list):
                val_str = ", ".join(value)
            
            entry = tk.Entry(content_frame, width=50)
            entry.insert(0, val_str)
            entry.grid(row=row, column=1, sticky='ew', padx=5, pady=2)
            
            # Store refernce: key path -> entry widget
            # path_prefix is like ['telegram'] or ['jellyfin', 'server1']
            full_key = tuple(path_prefix + [key])
            self.entries[full_key] = (entry, type(value))
            
            row += 1
            
        if server_type:
            tk.Button(content_frame, text="Comprobar Conexión", 
                      command=lambda: self.check_server_status(server_type, path_prefix),
                      bg="#e0e0ff").grid(row=row+1, column=0, columnspan=2, pady=15)

    def create_archivos_tab(self, notebook):
        frame = ttk.Frame(notebook)
        notebook.add(frame, text="Directorios y Archivos")
        
        content_frame = tk.Frame(frame)
        content_frame.pack(fill='both', expand=True, padx=10, pady=10)
        
        # 1. Rutas de Búsqueda (Listbox)
        tk.Label(content_frame, text="Carpetas de Búsqueda Local:", font=("Arial", 10, "bold")).pack(anchor='w', pady=(0,5))
        
        list_frame = tk.Frame(content_frame)
        list_frame.pack(fill='both', expand=True)
        
        self.paths_listbox = tk.Listbox(list_frame, height=6)
        self.paths_listbox.pack(side='left', fill='both', expand=True)
        
        scrollbar = tk.Scrollbar(list_frame, orient="vertical", command=self.paths_listbox.yview)
        scrollbar.pack(side='right', fill='y')
        self.paths_listbox.config(yscrollcommand=scrollbar.set)
        
        # Cargar rutas actuales
        rutas = self.config['files'].get('search_paths', [])
        if not rutas and 'base_search_path' in self.config['files']:
            rutas = [self.config['files']['base_search_path']]
            
        for p in rutas:
            self.paths_listbox.insert(tk.END, p)
            
        btn_frame = tk.Frame(content_frame)
        btn_frame.pack(fill='x', pady=5)
        tk.Button(btn_frame, text="Añadir Carpeta...", command=self.add_search_path).pack(side='left', padx=2)
        tk.Button(btn_frame, text="Eliminar Seleccionada", command=self.remove_search_path).pack(side='left', padx=2)
        
        # 2. Otros ficheros de configuración (Generic inputs for the rest)
        tk.Label(content_frame, text="Otros Archivos y Extensiones:", font=("Arial", 10, "bold")).pack(anchor='w', pady=(15,5))
        
        files_dict = {k: v for k, v in self.config['files'].items() if k not in ['search_paths', 'base_search_path']}
        
        # Reusar logica similar a create_tab para estos campos
        grid_frame = tk.Frame(content_frame)
        grid_frame.pack(fill='x')
        
        row = 0
        path_prefix = ['files']
        for key, value in files_dict.items():
            tk.Label(grid_frame, text=key, font=("Arial", 9)).grid(row=row, column=0, sticky='w', pady=2)
            val_str = str(value)
            if isinstance(value, list):
                val_str = ", ".join(value)
            entry = tk.Entry(grid_frame, width=50)
            entry.insert(0, val_str)
            entry.grid(row=row, column=1, sticky='ew', padx=5, pady=2)
            
            full_key = tuple(path_prefix + [key])
            self.entries[full_key] = (entry, type(value))
            row += 1

    def add_search_path(self):
        path = filedialog.askdirectory(parent=self)
        if path:
            # Normalizar separadores
            path = path.replace('/', '\\')
            self.paths_listbox.insert(tk.END, path)

    def remove_search_path(self):
        sel = self.paths_listbox.curselection()
        if sel:
            self.paths_listbox.delete(sel)
    
    def check_server_status(self, server_type, path_prefix):
        try:
            full_url = ""
            if server_type == 'jellyfin':
                url_key = tuple(path_prefix + ['url'])
                if url_key not in self.entries:
                     messagebox.showerror("Error", "No se encuentra el campo 'url'")
                     return
                url = self.entries[url_key][0].get().strip()
                if not url:
                    messagebox.showwarning("Aviso", "La URL está vacía")
                    return
                full_url = f"{url}/health"
                
            elif server_type == 'plex':
                url_key = tuple(path_prefix + ['server_url'])
                token_key = tuple(path_prefix + ['token'])
                
                if url_key not in self.entries or token_key not in self.entries:
                     messagebox.showerror("Error", "No se encuentran los campos 'server_url' o 'token'")
                     return
                     
                url = self.entries[url_key][0].get().strip()
                token = self.entries[token_key][0].get().strip()
                
                if not url or not token:
                    messagebox.showwarning("Aviso", "URL o Token vacíos")
                    return
                    
                full_url = f"{url}/status?X-Plex-Token={token}"

            # Realizar petición con timeout corto
            response = requests.get(full_url, timeout=5)
            if response.status_code == 200:
                messagebox.showinfo("Estado del Servidor", f"✅ CONEXIÓN EXITOSA\nEl servidor respondió OK (200).")
            else:
                messagebox.showwarning("Estado del Servidor", f"⚠️ PROBLEMA DETECTADO\nCódigo de estado: {response.status_code}")
                
        except requests.exceptions.RequestException as e:
            messagebox.showerror("Error de Conexión", f"❌ NO SE PUDO CONECTAR\n{str(e)}")
        except Exception as e:
            messagebox.showerror("Error Interno", f"Error inesperado: {str(e)}")

    def save_config(self):
        for key_tuple, (entry, original_type) in self.entries.items():
            val = entry.get()
            
            # Type conversion
            if original_type == int:
                try:
                    val = int(val)
                except ValueError:
                    messagebox.showerror("Error de Formato", f"El campo {key_tuple[-1]} debe ser un número entero.")
                    return
            elif original_type == list:
                # Assuming comma separated strings
                val = [x.strip() for x in val.split(',') if x.strip()]
            
            # Update nested config
            target = self.config
            for k in key_tuple[:-1]:
                target = target[k]
            target[key_tuple[-1]] = val
        
        # Guardar lista de rutas de la Listbox
        if hasattr(self, 'paths_listbox'):
            paths = self.paths_listbox.get(0, tk.END)
            self.config['files']['search_paths'] = list(paths)
            # Eliminar la key antigua si existe para evitar confusion
            if 'base_search_path' in self.config['files']:
                 del self.config['files']['base_search_path']
            
        try:
            with open(self.config_file, 'w') as f:
                json.dump(self.config, f, indent=4)
            
            # Hot reload
            reload_global_config()
            
            messagebox.showinfo("Éxito", "Configuración guardada y recargada correctamente.")
            self.destroy()
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo guardar: {e}")

class JellyBotGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Busca JellyBot Server")
        self.root.geometry("900x600")
        
        # Menu
        menubar = Menu(self.root)
        self.root.config(menu=menubar)
        
        file_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Archivo", menu=file_menu)
        file_menu.add_command(label="Editar Configuración Manualmente", command=self.edit_config)
        file_menu.add_separator()
        file_menu.add_command(label="Salir", command=self.on_closing)
        
        # Menu Editar
        edit_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Editar", menu=edit_menu)
        edit_menu.add_command(label="Cortar (Ctrl+X)", command=self.edit_cut)
        edit_menu.add_command(label="Copiar (Ctrl+C)", command=self.edit_copy)
        edit_menu.add_command(label="Pegar (Ctrl+V)", command=self.edit_paste)
        edit_menu.add_separator()
        edit_menu.add_command(label="Seleccionar Todo (Ctrl+A)", command=self.select_all)
        
        # Opciones Menu (placeholder)
        config_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Configuración", menu=config_menu)
        config_menu.add_command(label="Configuración General (Formulario)", command=self.open_settings)
        config_menu.add_separator()
        config_menu.add_command(label="Ver Logs de Error", command=self.view_error_log)
        
        # Menu Utilidades
        utils_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Utilidades", menu=utils_menu)
        utils_menu.add_command(label="Crear Archivo Local", command=self.create_local_file)
        utils_menu.add_command(label="Ver Archivo Resultados", command=self.view_results_file)
        utils_menu.add_separator()
        utils_menu.add_command(label="Analizar Formato Nombres", command=self.check_format)
        utils_menu.add_command(label="Ver Lista Sin Formato", command=self.view_bad_format_list)
        utils_menu.add_separator()
        utils_menu.add_command(label="Generar Script Renombrado", command=self.generate_rename_script)
        utils_menu.add_command(label="Editar Script Renombrado", command=self.edit_rename_script)
        utils_menu.add_command(label="Ejecutar Renombrado", command=self.run_rename_script)
        
        # Menu Comandos
        cmd_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Comandos Bot", menu=cmd_menu)
        
        # Comandos sin parametros
        cmd_menu.add_command(label="Inicio (/start)", command=lambda: self.run_cmd(inicio, "/start"))
        cmd_menu.add_command(label="Ayuda (/ayuda)", command=lambda: self.run_cmd(ayuda, "/ayuda"))
        cmd_menu.add_separator()

        # Gestión Servidor
        cmd_menu.add_command(label="SysInfo (/sysinfo)", command=lambda: self.run_cmd(sysinfo_cmd, "/sysinfo"))
        cmd_menu.add_command(label="IP Pública (/ip)", command=lambda: self.run_cmd(public_ip_cmd, "/ip"))
        cmd_menu.add_command(label="Ver Log (/log)", command=lambda: self.run_cmd(log_cmd, "/log"))
        cmd_menu.add_command(label="Espacio Disco (/disk)", command=lambda: self.run_cmd(disk_space_cmd, "/disk"))
        cmd_menu.add_separator()

        # Jellyfin/Plex
        cmd_menu.add_command(label="Escanear (/scan)", command=lambda: self.run_cmd(scan_cmd, "/scan"))
        cmd_menu.add_command(label="Reproduciendo (/playing)", command=lambda: self.run_cmd(sessions_cmd, "/playing"))
        cmd_menu.add_command(label="Recientes (/latest)", command=lambda: self.run_cmd(recent_cmd, "/latest"))
        cmd_menu.add_separator()

        # Transcodificación/Red
        cmd_menu.add_command(label="Streaming Activo (/active)", command=lambda: self.run_cmd(active_streaming_cmd, "/active"))
        cmd_menu.add_command(label="Matar FFmpeg (/kill)", command=lambda: self.run_cmd(kill_ffmpeg_cmd, "/kill"))
        cmd_menu.add_command(label="Test Velocidad (/speedtest)", command=lambda: self.run_cmd(speedtest_cmd, "/speedtest"))
        cmd_menu.add_separator()

        # Gestión Archivos
        cmd_menu.add_command(label="Crear Archivos (/crear)", command=lambda: self.run_cmd(crear_archivo, "/crear"))
        cmd_menu.add_command(label="Subir Archivos (/subir)", command=lambda: self.run_cmd(subir_archivo, "/subir"))
        cmd_menu.add_command(label="Cambiar Server Jellyfin (/js)", command=lambda: self.run_cmd(cambia_server, "/js"))
        cmd_menu.add_command(label="Alternar Carátulas (/showimage)", command=lambda: self.run_cmd(show_img, "/showimage"))
        cmd_menu.add_separator()
        
        # Comandos con parametros
        cmd_menu.add_command(label="Buscar Jellyfin (/bj)", command=lambda: self.run_cmd(buscaj, "/bj", True))
        cmd_menu.add_command(label="Buscar Plex (/bp)", command=lambda: self.run_cmd(buscar_plex, "/bp", True))
        cmd_menu.add_command(label="Buscar Local (/ba)", command=lambda: self.run_cmd(buscar_archivo, "/ba", True))
        cmd_menu.add_separator()
        cmd_menu.add_command(label="Alta Usuario (/alta)", command=lambda: self.run_cmd(añadir_usuario, "/alta", True))
        cmd_menu.add_command(label="Listar Usuarios (/lista)", command=lambda: self.run_cmd(listar_usuarios, "/lista"))
        cmd_menu.add_command(label="Cambiar Media (/media)", command=lambda: self.run_cmd(est_el_default_media, "/media", True))
        cmd_menu.add_separator()
        
        # Reinicio
        cmd_menu.add_command(label="Reiniciar Bot (/reboot)", command=lambda: self.run_cmd(reboot_cmd, "/reboot"))

        # Log Window
        lbl = tk.Label(self.root, text="Consola de Logs (Solicitudes y Respuestas)", font=("Arial", 10, "bold"))
        lbl.pack(pady=5)
        
        self.log_area = scrolledtext.ScrolledText(self.root, state='disabled', font=("Consolas", 10))
        self.log_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        # Menu Contextual para Logs
        self.log_menu = Menu(self.root, tearoff=0)
        self.log_menu.add_command(label="Copiar", command=self.edit_copy)
        self.log_menu.add_command(label="Seleccionar Todo", command=self.select_all_log)
        self.log_area.bind("<Button-3>", self.show_log_menu)
        
        # Redirigir stdout
        sys.stdout = self
        
        # Bot status
        self.bot_running = True
        
        # Start Bot Thread
        self.bot_thread = threading.Thread(target=self.start_bot_thread)
        self.bot_thread.daemon = True
        self.bot_thread.start()
        
        # Start Streaming Server Thread
        self.stream_thread = threading.Thread(target=run_streaming_server)
        self.stream_thread.daemon = True
        self.stream_thread.start()

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        # Tray Icon setup
        self.tray_icon = None

    def create_tray_icon(self):
        # Create a simple icon image
        width = 64
        height = 64
        color1 = "blue"
        color2 = "white"
        image = Image.new('RGB', (width, height), color1)
        dc = ImageDraw.Draw(image)
        dc.ellipse((width // 4, height // 4, 3 * width // 4, 3 * height // 4), fill=color2)
        
        menu = (pystray.MenuItem('Mostrar', self.show_window), pystray.MenuItem('Salir', self.quit_app))
        self.tray_icon = pystray.Icon("name", image, "Busca JellyBot", menu)
        self.tray_icon.run()

    def hide_window(self):
        self.root.withdraw()
        if not self.tray_icon:
            threading.Thread(target=self.create_tray_icon, daemon=True).start()

    def show_window(self, icon, item):
        self.root.after(0, self.root.deiconify)
        icon.stop()
        self.tray_icon = None

    def quit_app(self, icon, item):
        icon.stop()
        self.root.after(0, self.on_closing_confirmed)

    def write(self, string):
        # Callback para sys.stdout
        if string:
            self.root.after(0, lambda: self.append_log(string))
            
    def flush(self):
        pass

    def append_log(self, text):
        self.log_area.config(state='normal')
        self.log_area.insert(tk.END, text)
        self.log_area.see(tk.END)
        self.log_area.config(state='disabled')
    
    def log(self, text):
        print(text)

    def run_cmd(self, func, cmd_name, request_param=False):
        param = ""
        if request_param:
            param = simpledialog.askstring("Parámetro Requerido", f"Introduce parámetros para {cmd_name}:")
            if param is None: # Cancelled
                return
            full_text = f"{cmd_name} {param}"
        else:
            full_text = cmd_name
            
        print(f"Ejecutando desde GUI: {full_text}")
        msg = MockMessage(full_text)
        
        # Ejecutar en hilo para no congelar la GUI si tarda (red, disco)
        threading.Thread(target=func, args=(msg,), daemon=True).start()

    def open_settings(self):
        SettingsWindow(self.root, config_path)
        
    def show_log_menu(self, event):
        self.log_area.focus_set()
        self.log_menu.tk_popup(event.x_root, event.y_root)

    def select_all_log(self):
        self.log_area.focus_set()
        self.log_area.tag_add('sel', '1.0', 'end')

    def view_error_log(self):
        try:
            if os.path.exists(fichero_error_log):
                subprocess.Popen(['notepad.exe', fichero_error_log])
            else:
                messagebox.showinfo("Info", "No existe fichero de log de errores aún.")
        except Exception as e:
            print(f"Error abriendo log: {e}")

    def edit_config(self):
        try:
            print(f"Abriendo configuración con Notepad: {config_path}")
            subprocess.Popen(['notepad.exe', config_path])
        except Exception as e:
            print(f"Error al abrir configuración: {e}")

    def create_local_file(self):
        # Ejecutar comando /crear usando run_cmd
        self.run_cmd(crear_archivo, "/crear")

    def view_results_file(self):
        txt_path = results_txt_filename
        if os.path.exists(txt_path):
            try:
                subprocess.Popen(['notepad.exe', txt_path])
            except Exception as e:
                print(f"Error abriendo notepad: {e}")
        else:
            messagebox.showwarning("Aviso", "No existe el archivo de resultados. Ejecuta 'Crear Archivo Local' primero.")

    def view_bad_format_list(self):
        txt_path = os.path.join(script_dir, 'resultados_pelis-sin formato.txt')
        if os.path.exists(txt_path):
            try:
                subprocess.Popen(['notepad.exe', txt_path])
            except Exception as e:
                print(f"Error abriendo notepad: {e}")
        else:
            messagebox.showwarning("Aviso", "No existe el archivo 'resultados_pelis-sin formato.txt'. Ejecuta 'Analizar Formato' primero.")

    def check_format(self):
        def _task():
            try:
                print("Iniciando análisis de formato...")
                # subprocess.run(['python', os.path.join(script_dir, 'analiza_formato.py')], check=True)
                analiza_formato.main(script_dir)
                print("Análisis finalizado.")
                messagebox.showinfo("Info", "Análisis completado. Revisa 'resultados_pelis-sin formato.txt'")
            except Exception as e:
                print(f"Error en análisis: {e}")
                messagebox.showerror("Error", f"Fallo al analizar: {e}")
        threading.Thread(target=_task, daemon=True).start()

    def generate_rename_script(self):
        def _task():
            try:
                print("Generando script de renombrado (puede tardar)...")
                # subprocess.run(['python', os.path.join(script_dir, 'utils_renombrado.py')], check=True)
                utils_renombrado.main(script_dir)
                print("Script generado.")
                messagebox.showinfo("Info", "Script generado 'renombrar_peliculas.bat'.")
            except Exception as e:
                print(f"Error generando script: {e}")
                messagebox.showerror("Error", f"Fallo al generar script: {e}")
        threading.Thread(target=_task, daemon=True).start()

    def edit_rename_script(self):
        bat_path = os.path.join(script_dir, 'renombrar_peliculas.bat')
        if os.path.exists(bat_path):
            try:
                subprocess.Popen(['notepad.exe', bat_path])
            except Exception as e:
                print(f"Error abriendo notepad: {e}")
        else:
            messagebox.showwarning("Aviso", "No existe el archivo 'renombrar_peliculas.bat'. Genéralo primero.")

    def run_rename_script(self):
        bat_path = os.path.join(script_dir, 'renombrar_peliculas.bat')
        if os.path.exists(bat_path):
            if messagebox.askyesno("Confirmar", "¿Estás seguro de ejecutar el renombrado masivo?"):
                def _task():
                    try:
                        print("Ejecutando renombrado...")
                        # Run bat file
                        subprocess.run([bat_path], shell=True, check=True)
                        print("Renombrado finalizado.")
                        messagebox.showinfo("Info", "Renombrado completado.")
                    except Exception as e:
                        print(f"Error ejecutando script: {e}")
                        messagebox.showerror("Error", f"Fallo al ejecutar script: {e}")
                threading.Thread(target=_task, daemon=True).start()
        else:
            messagebox.showwarning("Aviso", "No existe el archivo 'renombrar_peliculas.bat'.")

    def start_bot_thread(self):
        print("Iniciando servicio del Bot en segundo plano...")
        escribir_log1()
        while self.bot_running:
            try:
                # polling(non_stop=True) bloquea hasta error, asi que esta bien en loop
                bot.polling(non_stop=True, timeout=30)
            except Exception as e:
                log_app_error(e, context="Bot Polling Thread", user="System")
                print("Reiniciando polling en 5 segundos...")
                import time
                time.sleep(5)
        print("Servicio thread finalizado.")

    def handle_exception(self, exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        log_app_error(exc_value, context="Uncaught GUI Exception", user="System")

    def on_closing(self):
        # This is now triggered by the "Salir" menu item in the GUI
        if messagebox.askokcancel("Salir", "¿Desea detener el servidor y salir?"):
            self.on_closing_confirmed()

    def on_closing_confirmed(self):
        self.bot_running = False
        self.root.destroy()
        print("Cerrando aplicación...")
        # Forzar cierre de hilos demonio al salir main
        sys.exit(0)

    def select_all(self):
        try:
            widget = self.root.focus_get()
            if isinstance(widget, (tk.Entry, ttk.Entry)):
                widget.select_range(0, 'end')
                widget.icursor('end')
            elif isinstance(widget, (tk.Text, scrolledtext.ScrolledText)):
                widget.tag_add('sel', '1.0', 'end')
        except Exception as e:
            # Ignorar errores si el widget no soporta selección
            pass

    def edit_cut(self):
        try:
            widget = self.root.focus_get()
            if widget:
                widget.event_generate("<<Cut>>")
        except:
            pass

    def edit_copy(self):
        try:
            widget = self.root.focus_get()
            if widget:
                # Intentar evento estandar
                widget.event_generate("<<Copy>>")
                # Fozar clipboard si es necesario (fallback)
                try:
                    # En algunos casos event_generate no basta si el foco es confuso
                    # Intentamos obtener la selección manualmente si existe
                    text = widget.selection_get()
                    if text:
                        self.root.clipboard_clear()
                        self.root.clipboard_append(text)
                except:
                    pass
        except:
            pass

    def edit_paste(self):
        try:
            widget = self.root.focus_get()
            if widget:
                widget.event_generate("<<Paste>>")
        except:
            pass

if __name__ == "__main__":
    try:
        root = tk.Tk()
        app = JellyBotGUI(root)
        # Set global exception hook for GUI thread
        sys.excepthook = app.handle_exception
        root.mainloop()
    except Exception as e:
        # En caso de error crítico antes de cargar GUI
        with open("error_fatal.txt", "w") as f:
            f.write(f"Fatal Startup Error: {e}\n{traceback.format_exc()}")
        # Intenta loguear con el logger robusto si es posible
        try:
            log_app_error(e, context="Fatal Startup", user="System")
        except:
            pass
