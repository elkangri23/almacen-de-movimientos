# Estado del proyecto

Almacén de movimientos es una aplicación web local de inventario en Python 3.10+, SQLite y JavaScript/CSS sin dependencias externas. Este documento resume las capacidades disponibles y el trabajo que falta para evolucionar el prototipo.

## Hecho

- **Catálogo e inventario:** alta y edición de artículos, código único sin distinguir mayúsculas ni tildes, ubicación, stock CRUD de referencia, mínimo de stock y archivado/restauración.
- **Registro de movimientos:** entradas, consumos y ajustes inmutables; control de stock no negativo, versiones por artículo e idempotencia para evitar duplicados en reintentos. Cada evento conserva una instantánea del código, nombre y ubicación.
- **Conciliación:** comparación del stock CRUD con el stock derivado del historial, filtros y ordenaciones de catálogo, indicadores de stock bajo y herramientas de reposición.
- **Importación y exportación:** plantillas, vistas previas y operaciones CSV atómicas para catálogo, recuentos, ubicaciones, mínimos y stock CRUD; exportaciones filtradas de inventario, historial, diferencias y ubicaciones.
- **Proyección y auditoría:** reconstrucción de stock desde eventos, comprobación de versiones, saldos y semántica de movimientos, y exportación de incidencias. La reconstrucción se bloquea cuando el propio registro no se puede reproducir con seguridad.
- **Historial:** filtros por artículo, tipo, dirección, texto y fechas UTC; paginación, detalle de evento, enlaces directos y vistas compartibles, navegación atrás/adelante y con flechas del teclado.
- **Copias de seguridad:** descarga SQLite con comprobación de integridad; el nombre incluye el prefijo SHA-256 y la respuesta incluye el hash completo en `X-Checksum-SHA256`.
- **Experiencia de uso:** filtros persistentes, actualización manual y al regresar a la pestaña tras 30 segundos, atajos de teclado, foco visible y respeto de la preferencia de movimiento reducido.
- **Seguridad y robustez HTTP:** límites de cuerpo, validación de `Host`, CSP y cabeceras de seguridad, redacción de parámetros de consulta en logs y validación de la configuración de inicio.

## Pendiente

- **Pruebas automatizadas:** el repositorio todavía no tiene una suite de regresión. Hace falta cubrir reglas de dominio, API, migraciones SQLite, importaciones, idempotencia, concurrencia y navegación de la interfaz con una base aislada de pruebas.
- **Restauración de copias:** la descarga está verificada, pero la restauración sigue siendo manual: detener el servidor y sustituir el archivo SQLite configurado. No hay asistente de validación/restauración en la aplicación.
- **Despliegue de producción:** el servidor actual usa `ThreadingHTTPServer` y está pensado para el prototipo local. Antes de exponerlo se necesita decidir autenticación/autorización, HTTPS, servidor de despliegue y operación de copias.
- **Soporte IPv6:** `INVENTORY_HOST` acepta nombres de host e IPv4; direcciones IPv6 se rechazan al iniciar.
- **Reparación de registros corruptos:** los eventos son inmutables desde la aplicación. Si la auditoría encuentra eventos incoherentes, la reparación requiere intervención manual y no se resuelve reconstruyendo la proyección.

## Fuera del alcance actual

El prototipo modela un único almacén, cantidades enteras y un catálogo pequeño. No incluye autenticación, múltiples almacenes, borrado de artículos, contabilidad ni mensajería distribuida. Incorporar esas capacidades requiere definir sus reglas y alcance antes de implementarlas.

## Referencias

- [Guía de uso y API](../README.md)
- [Comparación entre CRUD y registro de eventos](comparacion.md)
