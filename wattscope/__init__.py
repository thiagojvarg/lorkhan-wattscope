"""Lorkhan WattScope — aplicación local de escritorio para consultar estadísticas
de una historia de Wattpad a partir de su identificador.

Arquitectura (tres responsabilidades separadas):

- ``wattpad_client``: consulta HTTP directa a Wattpad (aislada para poder
  cambiar el método/endpoint sin tocar el resto).
- ``processor``: interpreta la respuesta y prepara los datos.
- ``ui``: interfaz PySide6 que recibe el ID y presenta los resultados.
"""

__version__ = "0.1.0"

# ID de ejemplo precargado en la interfaz:
# "La Nueva Era Pokémon — Libro I"
EXAMPLE_STORY_ID = "401131458"
