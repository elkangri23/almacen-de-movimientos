# Estado del proyecto

Almacén de movimientos es una aplicación web local de inventario en Python 3.10+, SQLite y JavaScript/CSS sin dependencias externas. Este documento resume las capacidades disponibles y el trabajo que falta para evolucionar el prototipo.

## Hecho

- **Catálogo e inventario:** alta y edición de artículos, código único sin distinguir mayúsculas ni tildes, ubicación, stock CRUD de referencia, mínimo de stock y archivado/restauración.
- **Registro de movimientos:** entradas, consumos y ajustes inmutables; control de stock no negativo, versiones por artículo e idempotencia para evitar duplicados en reintentos. Cada evento conserva una instantánea del código, nombre y ubicación.
- **Conciliación:** comparación del stock CRUD con el stock derivado del historial, filtros y ordenaciones de catálogo, indicadores de stock bajo y herramientas de reposición.
- **Importación y exportación:** plantillas, vistas previas y operaciones CSV atómicas para catálogo, recuentos, ubicaciones, mínimos y stock CRUD; exportaciones filtradas de inventario, historial, diferencias y ubicaciones.
- **Proyección y auditoría:** reconstrucción de stock desde eventos, comprobación de versiones, saldos y semántica de movimientos, y exportación de incidencias. La reconstrucción se bloquea cuando el propio registro no se puede reproducir con seguridad.
- **Historial:** filtros por artículo, tipo, dirección, texto y fechas UTC; paginación, detalle de evento, enlaces directos y vistas compartibles, navegación atrás/adelante y con flechas del teclado.
- **Copias de seguridad:** descarga desde la interfaz y creación por comando o tarea programada con verificación de integridad SQLite y SHA-256; los nombres son únicos y no se sobrescriben.
- **Restauración de copias:** comando offline con verificación previa (--check), informe JSON opcional, revisión de integridad y esquema, migración en una copia temporal, reconstrucción segura de proyección cuando el registro es válido, confirmación escrita y preservación de la base anterior. Los nombres de resguardo se reservan sin sobrescribir archivos previos. Los historiales incoherentes se bloquean por defecto; un modo explícito permite preservarlos para investigación con doble confirmación.
- **Experiencia de uso:** filtros persistentes, actualización manual y al regresar a la pestaña tras 30 segundos, atajos de teclado, foco visible y respeto de la preferencia de movimiento reducido.
- **Seguridad y robustez HTTP:** límites de cuerpo, validación de `Host`, CSP y cabeceras de seguridad, redacción de parámetros de consulta en logs y validación de la configuración de inicio.

## Estado de preparación local

- **Uso local:** no quedan bloqueos funcionales conocidos para operar un almacén local. La guía incluye crear copias mientras el servidor funciona, validarlas, restaurarlas y ensayar la recuperación en una base separada.
- **Cobertura automatizada:** hay dieciocho pruebas aisladas de API HTTP, importación CSV, migraciones, restauración, concurrencia e invariantes. El recorrido opcional de navegador cubre filtros de ubicación, diferencia, stock bajo/cero y sin movimientos, filtros de tipo/dirección/fecha del historial, atajos `/`, Escape y flechas del detalle. Quedan controles y combinaciones adicionales sin automatizar.
- **Registro corrupto sin copia íntegra:** el [procedimiento de recuperación](recuperacion-registro-corrupto.md) conserva la base antigua como evidencia, requiere manifiesto y recuento físico verificado y crea una base nueva con saldos de apertura trazables. No reescribe el historial antiguo ni permite recuperar hechos que no consten en fuentes fiables.

## Fuera del alcance actual

El servidor usa `ThreadingHTTPServer` y se limita por defecto a loopback. Exponerlo en red requiere definir autenticación, HTTPS, servidor de despliegue y operación de copias; no forma parte del uso local actual.

El prototipo modela un único almacén, cantidades enteras y un catálogo pequeño. No incluye autenticación, múltiples almacenes, borrado de artículos, contabilidad ni mensajería distribuida. Incorporar esas capacidades requiere definir sus reglas y alcance antes de implementarlas.

## Referencias

- [Guía de uso y API](../README.md)
- [Comparación entre CRUD y registro de eventos](comparacion.md)
