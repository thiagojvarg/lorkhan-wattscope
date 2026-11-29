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
- **Sin credenciales de usuario**: no se envían credenciales de Wattpad.
- **Cookies**: la librería HTTP puede mantener cookies técnicas durante la vida
  del proceso/sesión. La aplicación no las persiste en disco.
- **Validación de URL**: solo HTTPS, hosts permitidos, sin credenciales en URL,
  y rechazo de hosts no públicos/locales.
- **Redirecciones**: se siguen manualmente hasta un máximo acotado; cada salto
  se vuelve a validar.
- **Tamaño máximo**: HTML e imágenes tienen límites de bytes para evitar
  descargas excesivas.

## Cierre seguro de UI

`StatsWindow.closeEvent` no bloquea con una espera fija. Si hay un
`QueryThread` activo, ignora el cierre, deshabilita controles y marca
`_closing`. Cuando el hilo emite `finished`, `_query_finished` limpia la
referencia y cierra la ventana.

## Pruebas

Las pruebas automatizadas usan `pytest`:

- `tests/test_processor.py`: extracción `__remixContext`, fallback `ld+json`,
  `userInteractionCount` como objeto/lista/valor simple, y errores.
- `tests/test_wattpad_client.py`: validación de URL, redirecciones permitidas,
  rechazo de hosts no permitidos, límites de tamaño y errores HTTP/HTML.
- `tests/test_ui.py`: cierre seguro con hilo activo (Qt offscreen).

Ejecución local:

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest
```
