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
- `event_id` es una clave de idempotencia. Repetir la misma solicitud devuelve el evento existente; reutilizar la clave con otros datos produce un conflicto.
- El orden canónico de reproducción es el identificador creciente del evento, asignado dentro de la transacción SQLite.

## Diferencia al consultar

Una consulta del stock actual es directa en ambos modelos: se lee `crud_stock` o `stock_projection`. La diferencia aparece cuando se pregunta **cómo se llegó a ese valor**. El CRUD no conserva esa respuesta; el registro de eventos permite listar movimientos por artículo y reconstruir cada saldo acumulado.

La proyección evita reproducir todo el historial en cada lectura. Si se pierde o se daña, `POST /api/projection/rebuild` la regenera. Para un inventario pequeño, SQLite y una única transacción mantienen el ejercicio simple y consistente.

La tarjeta **Proyección** compara el stock y la versión guardados con los valores obtenidos al sumar el registro. `GET /api/projection/status` permite hacer esa auditoría sin modificar datos; si detecta diferencias, la acción de reconstrucción repara la proyección desde el historial.

El historial de la interfaz muestra el saldo que quedó tras cada evento y permite cargar páginas anteriores. La API parte del saldo proyectado actual y revierte los movimientos posteriores al cursor; así ofrece el saldo posterior incluso en páginas antiguas. Si se filtra por artículo, la secuencia refleja cómo fue cambiando ese artículo.

## Cuándo no usar este diseño

Para un catálogo sencillo donde solo importa el valor actual, el CRUD tiene menos piezas y probablemente sea la opción adecuada. Event sourcing añade retención, versionado, evolución del formato de eventos, reconstrucciones y tratamiento de errores. Compensa cuando el historial completo es un requisito del dominio, se necesita explicar cada saldo o se quieren producir nuevas vistas a partir de hechos pasados.

Este prototipo no implementa autenticación, permisos, retención legal, eventos versionados ni procesamiento asíncrono. Triggers de SQLite rechazan `UPDATE` y `DELETE` en el registro; alguien con acceso directo al archivo todavía puede quitar esos triggers o alterar el esquema.
