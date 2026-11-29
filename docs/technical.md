# Documentación técnica

## Alcance

Lorkhan WattScope es una aplicación de escritorio local (Python + PySide6) que
consulta la página pública de una historia de Wattpad y muestra estadísticas
básicas. No tiene backend propio, base de datos ni autenticación.

## Arquitectura

- `main.py`: punto de entrada.
- `wattscope/wattpad_client.py`: capa HTTP. Normaliza IDs, valida URLs,
  controla redirecciones, aplica límites de tamaño y descarga HTML/portadas.
- `wattscope/processor.py`: parsea el HTML. Extrae `window.__remixContext` y,
  como respaldo, metadatos `application/ld+json`. Convierte a `StoryStats`.
- `wattscope/ui.py`: interfaz PySide6. Ejecuta consultas en `QThread` y
  actualiza widgets por señales en el hilo principal.
- `wattscope/theme.py`: tokens visuales y QSS (Lorkhan Editorial Tech).

## Flujo de consulta

1. El usuario ingresa un ID o URL.
2. `ui.QueryThread` llama a `query_story`.
3. `wattpad_client.fetch_story_page` valida el destino y descarga HTML.
4. `processor.process_response` extrae estadísticas; campos ausentes quedan en
   `None`.
5. Si hay portada, `fetch_image` la descarga con las mismas validaciones de
   seguridad de red (host permitido, redirecciones y tamaño máximo).
6. La UI muestra resultados o un error controlado.

## Seguridad y red

- **Conexión directa**: el cliente se conecta a `wattpad.com`/hosts permitidos
  de Wattpad. No hay servidor intermediario propio.
- **Sin credenciales de usuario**: no se envían credenciales de Wattpad. En
  Requests, se usa un `auth` explícito no-op para evitar que la librería tome
  credenciales implícitas desde `.netrc` o entorno.
- **Cookies**: la librería HTTP puede mantener cookies técnicas durante la vida
  del proceso/sesión. La aplicación no las persiste en disco.
- **Validación de URL**: solo HTTPS, hosts permitidos, sin credenciales en URL,
  y rechazo de hosts no públicos/locales.
- **Redirecciones**: se siguen manualmente hasta un máximo acotado; cada salto
  se vuelve a validar.
- **Tamaño máximo**: HTML e imágenes tienen límites de bytes para evitar
  descargas excesivas.
- **Compresión anunciada**: el cliente envía `Accept-Encoding: gzip, deflate`
  (no anuncia brotli) y solo procesa codificaciones que implementa.
- **Descompresión controlada**: el body se lee como bytes crudos y se
  descomprime una sola vez con límite de salida, evitando doble descompresión
  en Requests y limitando la expansión descomprimida (gzip/deflate). Se exige
  integridad al final del stream (`decompressor.eof == True`) y se rechazan
  respuestas comprimidas truncadas o inválidas.
- **Proxies**: la app no configura proxies propios. Si Requests se usa con una
  `Session` proporcionada, se respetan sus ajustes de proxy/trust_env; el
  cliente no inyecta credenciales propias. Las pruebas cubren este comportamiento
  sin realizar conexiones reales.

## Cierre seguro de UI

`StatsWindow.closeEvent` no bloquea con una espera fija. Si hay un
`QueryThread` activo, ignora el cierre, deshabilita controles y marca
`_closing`. Cuando el hilo emite `finished`, `_query_finished` limpia la
referencia y cierra la ventana.

## Pruebas

Las pruebas automatizadas usan `pytest`:

- `tests/test_processor.py`: extracción `__remixContext`, fallback `ld+json`,
  `userInteractionCount` como objeto/lista/valor simple o escalar legacy, y
  reconocimiento estricto de `ReadAction`, `ViewAction` y `WatchAction`
  (rechazando tipos desconocidos sin fallback).
- `tests/test_wattpad_client.py`: validación de URL, redirecciones, hosts no
  permitidos, límites de tamaño, errores HTTP/HTML, gzip/deflate
  válidos-inválidos-truncados-expansión excesiva en ambos transportes,
  `Accept-Encoding` solo con codificaciones soportadas, y comportamiento sin
  credenciales implícitas. Incluye pruebas con Requests real usando adaptadores
  simulados (sin red), además de pruebas con Requests simulado/ausente y
  fallback urllib.
- `tests/test_ui.py`: cierre seguro con hilo activo (Qt offscreen). Se omite
  solo si PySide6 no está disponible; el resto de la suite sigue ejecutándose.
- `tests/conftest.py`: aislamiento global de pruebas; bloquea sockets reales y
  DNS real (`socket.getaddrinfo`) usando mapeos simulados de IP pública para
  hosts permitidos.

Ejecución local:

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest
```

Validación útil de auditoría:

```bash
python3 -m compileall main.py wattscope tests
python3 -m pytest -q                           # con Requests instalado
python3 -m pytest -q                           # con Requests ausente (simulado)
python3 -m pytest -q                           # con PySide6 ausente (simulado)
```
