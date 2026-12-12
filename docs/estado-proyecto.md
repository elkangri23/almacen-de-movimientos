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
- **Restauración de copias:** comando offline con verificación previa (--check), informe JSON opcional, revisión de integridad y esquema, migración en una copia temporal, reconstrucción segura de proyección cuando el registro es válido, confirmación escrita y preservación de la base anterior. Los nombres de resguardo se reservan sin sobrescribir archivos previos. Los historiales incoherentes se bloquean por defecto; un modo explícito permite preservarlos para investigación con doble confirmación.
- **Experiencia de uso:** filtros persistentes, actualización manual y al regresar a la pestaña tras 30 segundos, atajos de teclado, foco visible y respeto de la preferencia de movimiento reducido.
- **Seguridad y robustez HTTP:** límites de cuerpo, validación de `Host`, CSP y cabeceras de seguridad, redacción de parámetros de consulta en logs y validación de la configuración de inicio.

## Pendiente

- **Pruebas automatizadas:** hay dieciocho pruebas aisladas de API HTTP (incluidos IPv6 y recursos estáticos), importación CSV, migración SQLite, restauración con resguardo e informes de auditoría, concurrencia, idempotencia, versiones, stock negativo y reconstrucción de proyección. Una prueba opcional con Selenium recorre Chrome al crear un artículo, registrar una entrada, abrir/cerrar el detalle y filtrar/restablecer la búsqueda con Escape; faltan filtros avanzados y otros recorridos de teclado.
- **Despliegue de producción:** el servidor actual usa `ThreadingHTTPServer` y está pensado para el prototipo local. Antes de exponerlo se necesita decidir autenticación/autorización, HTTPS, servidor de despliegue y operación de copias.
- **Reparación de registros corruptos:** los eventos son inmutables desde la aplicación. Para volver a operar, se recomienda restaurar una copia íntegra anterior. Sin una copia fiable, hay que revisar el informe y obtener un recuento físico confirmado antes de definir una reparación que conserve trazabilidad; no se corrigen ni borran eventos automáticamente.

## Fuera del alcance actual

El prototipo modela un único almacén, cantidades enteras y un catálogo pequeño. No incluye autenticación, múltiples almacenes, borrado de artículos, contabilidad ni mensajería distribuida. Incorporar esas capacidades requiere definir sus reglas y alcance antes de implementarlas.

## Referencias

- [Guía de uso y API](../README.md)
- [Comparación entre CRUD y registro de eventos](comparacion.md)
