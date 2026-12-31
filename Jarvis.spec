# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules
from pathlib import Path
import sys

import webview  # pywebview: solo sus DLL de WebView2 (AURA 3D)

sys.path.insert(0, SPECPATH)
import jarvis_livianas  # lo que openwakeword y MediaPipe traen y Jarvis no usa

_WEBVIEW = Path(webview.__file__).resolve().parent / 'lib'


a = Analysis(
    ['jarvis_app.py'],
    pathex=[],
    # onnxruntime-directml trae DirectML.dll (voz a texto en la GPU, jarvis_stt_gpu).
    binaries=collect_dynamic_libs('onnxruntime') + collect_dynamic_libs('mediapipe'),
    # collect_data_files('openwakeword') incluye los modelos de «Hey Jarvis»
    # (descargados con openwakeword.utils.download_models; ver README).
    datas=[('assets/icon.ico', 'assets'), ('init_db.sql', '.'),
           # Sensores de temperatura (LibreHardwareMonitor, MPL 2.0) y sus dependencias.
           ('vendor/LibreHardwareMonitor', 'vendor/LibreHardwareMonitor'),
           ('vendor/PresentMon', 'vendor/PresentMon'),
           ('vendor/adb', 'vendor/adb'),
           # Fuentes del inicio (Space Grotesk, Inter, JetBrains Mono; OFL).
           ('vendor/fonts', 'vendor/fonts')]
    + collect_data_files('openwakeword') + collect_data_files('pythonnet')
    + collect_data_files('clr_loader') + collect_data_files('mediapipe')
    # Documentos (jarvis_documentos): las plantillas XML de python-docx.
    + collect_data_files('docx')
    # Correo y calendario (jarvis_correo): los documentos de las APIs de Google, sin bajarlos al usarlas.
    + collect_data_files('googleapiclient')
    # Extensión «Jarvis para Brave» (se carga desde _internal/brave_extension; config.js lo escribe Jarvis).
    + [('brave_extension/manifest.json', 'brave_extension'), ('brave_extension/background.js', 'brave_extension'),
       ('brave_extension/saltar.js', 'brave_extension')]
    # Las muestras de «Tema de inicio» en Ajustes (jarvis_ui_ajustes).
    + [(str(f), 'temas_inicio') for f in Path('temas_inicio').glob('*.png')]
    # AURA 3D (jarvis_aura3d): la página three.js de la habitación (three.js local, MIT) y los DLL de WebView2
    # que trae pywebview (solo esos: el resto de pywebview no se usa).
    + [(str(f), 'aura3d') for f in Path('aura3d').glob('*') if f.suffix in ('.html', '.js', '.json')]
    + [(str(f), 'aura3d/vendor') for f in Path('aura3d/vendor').glob('*')]
    + [(str(_WEBVIEW / 'Microsoft.Web.WebView2.Core.dll'), 'webview2'),
       (str(_WEBVIEW / 'runtimes' / 'win-x64' / 'native' / 'WebView2Loader.dll'), 'webview2')],
    hiddenimports=['mss.windows', 'av', 'dxcam', 'pyaudiowpatch', 'pystray._win32', 'pystray._util.win32',
                   'winrt.windows.media.control', 'winrt.windows.storage.streams', 'winrt.windows.foundation',
                   # Interfaces COM de UI Automation ya generadas (clic en pantalla).
                   'uiautomation', *collect_submodules('comtypes.gen'),
                   'pythonnet', 'clr', 'clr_loader', *collect_submodules('clr_loader'),
                   'jarvis_stt_gpu', 'tokenizers',
                   # Tele (jarvis_tv): se importan dentro de funciones.
                   *collect_submodules('androidtvremote2'), *collect_submodules('zeroconf'),
                   # Gestos (jarvis_gestos): MediaPipe y OpenCV se importan dentro de funciones.
                   'cv2', *collect_submodules('mediapipe'),
                   # Documentos: se importan dentro de funciones.
                   'pypdf', 'docx', 'lxml.etree', 'lxml._elementpath',
                   # Correo y calendario: se importan dentro de funciones.
                   'googleapiclient.discovery', 'google_auth_oauthlib.flow', 'google.oauth2.credentials', 'msal'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[*jarvis_livianas.VACIOS, *jarvis_livianas.SOBRAN],
    noarchive=False,
    optimize=0,
)
# De las ~600 APIs de Google que trae el paquete (100 MB), solo se usan estas dos (jarvis_correo).
_GOOGLE = {'gmail.v1.json', 'calendar.v3.json'}
a.datas = [d for d in a.datas if 'discovery_cache' not in Path(d[0]).parts or not d[0].endswith('.json')
           or Path(d[0]).name in _GOOGLE]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Jarvis',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Jarvis',
)
