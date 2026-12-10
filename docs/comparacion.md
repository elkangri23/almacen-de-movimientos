# Comparación: CRUD y registro de eventos

La aplicación mantiene dos stocks separados para el mismo artículo. El propósito no es sincronizarlos: cada modelo responde a una pregunta distinta.

## Qué guarda cada modelo

| Modelo | Dato que se modifica | Qué permite consultar | Qué se pierde |
| --- | --- | --- | --- |
| CRUD de referencia | `items.crud_stock`, un entero sobrescrito | El stock actual | Cuándo cambió, por qué cambió y quién lo cambió |
| Registro de eventos | Hechos inmutables en `stock_events` | El stock actual, cada movimiento y su motivo | Consultar el stock cuesta reproducir eventos si no hay proyección |

La tabla `stock_projection` es una vista de lectura mantenida en la misma transacción que cada evento. No es el registro histórico: se puede borrar y calcular de nuevo desde `stock_events`.

## Reglas del prototipo

- `RECEIPT` suma la cantidad positiva.
- `CONSUMPTION` resta la cantidad positiva.
- `ADJUSTMENT` aplica una cantidad firmada. La interfaz la calcula a partir del stock contado físicamente y registra el motivo.
- Una transacción no puede dejar el stock negativo.
- Cada artículo tiene una versión creciente. El cliente puede enviar `expected_version`; una versión antigua se rechaza para que el cliente relea el estado.
- La versión aparece en el historial y aumenta una vez por cada evento del artículo.
- `version` ordena los eventos de un artículo; `schema_version` identifica cómo interpretar el formato guardado. Los eventos actuales usan el esquema `1`.
- Cada evento conserva una instantánea del código, nombre y ubicación vigentes al registrarlo. Las consultas y exportaciones del historial usan esos datos, aunque el catálogo cambie después. En una base anterior, la migración inicializa las instantáneas de eventos existentes con los datos actuales del artículo, ya que el formato previo no guardaba etiquetas históricas.
- `event_id` es una clave de idempotencia. Repetir la misma solicitud devuelve el evento existente; reutilizar la clave con otros datos produce un conflicto.
- El orden canónico de reproducción es el identificador creciente del evento, asignado dentro de la transacción SQLite.

## Diferencia al consultar

Una consulta del stock actual es directa en ambos modelos: se lee `crud_stock` o `stock_projection`. La diferencia aparece cuando se pregunta **cómo se llegó a ese valor**. El CRUD no conserva esa respuesta; el registro de eventos permite listar movimientos por artículo y reconstruir cada saldo acumulado.

La tabla de inventario muestra `CRUD − eventos` por artículo. Un valor positivo indica que el CRUD muestra más unidades; uno negativo indica que la proyección de eventos muestra más.

La ubicación y el mínimo de stock son metadatos del artículo y no cambian ninguno de los dos stocks. La ubicación se muestra en el catálogo, se puede buscar y se incluye en el CSV. El aviso de reposición se calcula sobre la proyección de eventos: se activa cuando el mínimo es mayor que cero y las unidades disponibles están por debajo de ese valor. La acción de reposición prepara una entrada hasta el mínimo, que el usuario puede revisar antes de guardarla.

El código y el nombre del artículo se pueden editar en el catálogo. El cambio actualiza los datos del artículo, pero no emite un movimiento de stock; los eventos anteriores conservan el código y el nombre que tenían al registrarse.

La importación CSV crea el catálogo en una única transacción. El stock CRUD importado queda como referencia mutable; el stock de eventos se inicia con un evento `RECEIPT` por artículo cuando es mayor que cero. Una fila inválida o un código duplicado cancela el lote completo.

Archivar un artículo no borra el catálogo ni los eventos. Los artículos archivados se excluyen del catálogo activo y de nuevos movimientos, pero siguen disponibles en el historial y se pueden restaurar.

La proyección evita reproducir todo el historial en cada lectura. Si se pierde o se daña, `POST /api/projection/rebuild` la regenera. Para un inventario pequeño, SQLite y una única transacción mantienen el ejercicio simple y consistente.

La tarjeta **Proyección** compara el stock y la última versión guardados con los valores obtenidos al sumar el registro. También comprueba que las versiones sigan el orden del historial y no tengan huecos. `GET /api/projection/status` permite hacer esa auditoría sin modificar datos. La interfaz permite reconstruir cuando la diferencia está en la proyección; si detecta un problema en la secuencia inmutable, lo señala y aclara que reconstruir la proyección no puede modificar esos eventos.

El historial de la interfaz muestra el saldo anterior y posterior a cada evento y permite cargar páginas anteriores. La API calcula esos saldos desde el registro completo de eventos, incluso al filtrar por artículo o tipo; los movimientos ocultos siguen contando en el saldo. No depende de la proyección, así la secuencia sigue siendo correcta aunque la auditoría detecte una proyección desincronizada.

## Event sourcing y outbox

Event sourcing usa el registro de eventos como fuente de verdad del estado del dominio. La proyección de stock se deriva de esos hechos y se puede reconstruir.

El patrón outbox resuelve otro problema: guardar de forma transaccional un mensaje que más tarde debe publicarse en un broker o enviarse a otro servicio. Un proceso separado lee el outbox, reintenta la entrega y marca los mensajes enviados. El outbox no sustituye al registro de dominio ni permite reconstruir por sí solo el estado del almacén.

Se pueden combinar: una misma transacción puede guardar el evento de dominio y el mensaje pendiente en el outbox; un publicador los entrega después. Esta demo no usa broker ni outbox: `stock_events` es el registro local del dominio.

## Cuándo no usar este diseño

Para un catálogo sencillo donde solo importa el valor actual, el CRUD tiene menos piezas y probablemente sea la opción adecuada. Event sourcing añade retención, versionado, evolución del formato de eventos, reconstrucciones y tratamiento de errores. Compensa cuando el historial completo es un requisito del dominio, se necesita explicar cada saldo o se quieren producir nuevas vistas a partir de hechos pasados.

Este prototipo no implementa autenticación, permisos, retención legal, conversión entre varios formatos de evento ni procesamiento asíncrono. `schema_version` identifica el formato actual (`1`), pero todavía no hay upcasters. Triggers de SQLite rechazan `UPDATE` y `DELETE` en el registro; alguien con acceso directo al archivo todavía puede quitar esos triggers o alterar el esquema.
