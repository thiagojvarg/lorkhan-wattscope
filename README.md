# Lorkhan WattScope

Aplicación de escritorio para consultar las estadísticas de una historia de
Wattpad a partir de su identificador, conectándose directamente a la página
pública de Wattpad: sin APIs oficiales ni intermediarios propios.

**Autor:** Thiago Joel Velozo ([@thiagojvarg](https://github.com/thiagojvarg))

![Lorkhan WattScope con una consulta correcta](docs/screenshots/wattscope-consulta-correcta.png)

## 1. Objetivo

Herramienta local y de una sola tarea: consultar una historia y mostrar sus
datos tal como los publica Wattpad. La consulta se realiza directamente desde tu
equipo a Wattpad, sin credenciales de usuario, sin servidor propio y sin
almacenamiento propio. La librería HTTP usada puede mantener cookies técnicas
durante la sesión del proceso; con manejo claro de errores y nunca datos
inventados.

## 2. Única funcionalidad

1. Introducir el ID de una historia.
2. Pulsar el botón «Consultar».
3. Obtener los datos directamente desde Wattpad.
4. Mostrar los resultados en pantalla.

### Datos a mostrar

- Título de la historia.
- Portada.
- Nombre del autor.
- Lecturas.
- Votos.
- Comentarios.
- Cantidad de partes.
- Estado de publicación, si está disponible.

## 3. Interfaz

Ventana PySide6 con: campo para el ID, botón «Consultar», espacio para la
portada y los datos, e indicador de estado en la barra inferior (listo /
consultando / correcto / error). El ID ``401131458`` («La Nueva Era Pokémon —
Libro I») viene precargado.

El aspecto sigue la identidad **Lorkhan Editorial Tech** (skill
``lorkhan-editorial-tech``): tema oscuro sobrio, un único acento verde para la
acción principal, jerarquía tipográfica clara, espaciado en múltiplos de 4 px y
superficies diferenciadas por luminosidad en lugar de tarjetas apiladas. Todos
los tokens (color, tipografía, espaciado, radios) están centralizados en
``wattscope/theme.py``.

### Capturas de pantalla

**Ventana inicial** — campo con el ID de ejemplo precargado y botón «Consultar»:

![Lorkhan WattScope al iniciar](docs/screenshots/wattscope-inicial.png)

**Consulta correcta** — resultados del ID de ejemplo (estado «Consulta
correcta» en la barra inferior): título, portada real, autor, lecturas, votos,
comentarios, partes y estado de publicación:

![Lorkhan WattScope con una consulta correcta](docs/screenshots/wattscope-consulta-correcta.png)

**Estado de error** — consulta a un ID inexistente (estado «Error en la
consulta» con el mensaje en la zona de resultados; ningún dato inventado):

![Lorkhan WattScope mostrando un error controlado](docs/screenshots/wattscope-error.png)

## 4. Tecnologías

Python + PySide6 (interfaz Qt) + Requests (HTTP, opcional: si falta se usa
`urllib` de la librería estándar). La portada se decodifica con Qt, sin Pillow.
Sin base de datos, servidor, Docker ni servicios externos.

## 5. Arquitectura (código real)

```
Lorkhan WattScope/
├── wattscope/
│   ├── __init__.py         # Constantes compartidas (ID de ejemplo)
│   ├── wattpad_client.py   # Consulta HTTP aislada (único punto que habla con Wattpad)
│   ├── processor.py        # Interpretación de la respuesta -> StoryStats
│   ├── theme.py            # Tokens visuales + hoja de estilos QSS (identidad Lorkhan)
│   └── ui.py               # Interfaz PySide6 (no bloqueante: QThread + señales)
├── docs/
│   └── screenshots/        # Capturas de la interfaz (para este README)
├── .gitattributes          # Normalización de finales de línea y binarios
├── .gitignore              # Exclusiones de Git
├── LICENSE                 # Licencia MIT
├── main.py                 # Punto de entrada
├── README.md               # Este documento
└── requirements.txt        # Dependencias (PySide6; requests opcional)
```

- **Cliente Wattpad** (`wattpad_client`): descarga la página pública de la
  historia `https://www.wattpad.com/story/<ID>` y devuelve el texto HTML.
  Valida URLs, esquema HTTPS, hosts permitidos, redirecciones y tamaños
  máximos. Todo el conocimiento del endpoint vive aquí; si Wattpad cambia su
  método de consulta solo hay que modificar este módulo.
- **Procesamiento** (`processor`): extrae el JSON embebido de la página
  (`window.__remixContext`, con respaldo en los metadatos `ld+json`) y prepara
  un `StoryStats` con campos tipados. Los campos no disponibles quedan `None`
  y se muestran como «No disponible» — nunca se inventan datos.
- **Interfaz** (`ui`): recibe el ID, lanza la consulta en un `QThread`
  (la GUI nunca se bloquea) y presenta resultados o errores mediante señales
  Qt conectadas en el hilo principal.
- **Sistema visual** (`theme`): tokens de color, tipografía, espaciado y
  radios, más la generación del QSS. No hay valores de estilo dispersos en los
  widgets.

## 6. Requisitos cubiertos

- Errores de conexión, HTTP y respuestas inválidas capturados y mostrados.
- Consulta en segundo plano; la interfaz permanece responsive.
- Campos ausentes → «No disponible» (sin datos inventados).
- Sin credenciales de usuario: conexión directa a páginas públicas de Wattpad.
  La sesión HTTP puede mantener cookies técnicas durante la vida del proceso.
  El cliente evita credenciales implícitas de Requests (`.netrc`/entorno).
- Descargas de portada validadas: esquema/host permitidos, redirecciones
  controladas y tamaño máximo, con descompresión controlada y límite sobre el
  contenido descomprimido (gzip/deflate, sin anunciar brotli).
- Código modular y comentado, fácil de modificar.

## 7. Fuera del alcance inicial

Historial de consultas, gráficos, seguimiento automático, múltiples perfiles,
notificaciones, estadísticas comparativas y auto-actualización.

## 8. Criterio de finalización

Primera versión terminada cuando permite introducir un ID, consultar
directamente Wattpad y mostrar los datos disponibles con manejo básico de
errores. La separación cliente/procesamiento/UI permite añadir funciones
posteriores sin rehacer la aplicación.

## 9. Ejecución y desarrollo

### Instalación

Requisitos: **Python 3.10+** y PySide6 (la única dependencia obligatoria; el
cliente HTTP cae a `urllib` si `requests` no está instalado):

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

(En Debian/Ubuntu, si `pip` se queja de «externally-managed-environment», el
entorno virtual de arriba es la vía recomendada; para instalar a nivel de
sistema: `sudo apt install python3-venv python3-pip`.)

### Windows / macOS

```bash
pip install -r requirements.txt
python main.py
```

## 10. Pruebas y calidad

Las pruebas automatizadas cubren procesamiento, cliente HTTP y escenarios de
error. Para ejecutarlas:

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest
```

GitHub Actions ejecuta `compileall` y `pytest` en `.github/workflows/ci.yml`.
La documentación técnica complementaria está en `docs/technical.md`.

## 11. Privacidad y red

- La app se ejecuta localmente; no hay backend propio ni base de datos.
- Cada consulta hace una conexión directa a `wattpad.com` para obtener la
  página pública de la historia.
- La portada, si existe, se descarga desde hosts permitidos de Wattpad tras
  validar URL, redirecciones y tamaño.
- No se envían credenciales de usuario de Wattpad. El cliente desactiva el uso
  implícito de `.netrc`/credenciales de entorno por parte de Requests.
- La librería HTTP puede almacenar cookies técnicas durante la sesión del
  proceso; no se persisten en disco por la aplicación.
- Las respuestas comprimidas se descomprimen con límite sobre el contenido
  resultante para evitar expansiones excesivas. Se rechazan respuestas
  comprimidas truncadas/inválidas y solo se anuncian codificaciones soportadas
  (`Accept-Encoding: gzip, deflate`).
