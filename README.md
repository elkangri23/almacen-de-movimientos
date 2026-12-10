# Almacén de movimientos

Demo de inventario para comparar un CRUD tradicional con un registro de eventos. El stock CRUD se puede sobrescribir; el stock de eventos se reconstruye sumando entradas, restando consumos y aplicando ajustes compensatorios. Los movimientos ya guardados no se editan ni se borran desde la aplicación.

## Ejecutar

Requiere Python 3.10 o posterior. No necesita dependencias externas.

```powershell
python app.py
```

Abre <http://127.0.0.1:8000>. La base SQLite se crea en `data/inventory.db` al iniciar. Para cambiar el puerto o la ubicación de la base:

```powershell
$env:INVENTORY_PORT = "8080"
$env:INVENTORY_DB = "C:\datos\almacen.db"
python app.py
```

## Usar la demo

1. Crea un artículo con su código y nombre. Los códigos no pueden repetirse aunque cambien las mayúsculas o las tildes.
2. Edita directamente la cifra de la columna CRUD y sal del campo para sobrescribir el stock de referencia.
3. Registra entradas o consumos para actualizar el registro de eventos.
4. Si el recuento físico difiere, indica el stock real en **Ajustar stock**. Se añade un evento `ADJUSTMENT` con la diferencia y el motivo.
5. Pulsa **Reconstruir proyección** para volver a calcular el stock desde todos los eventos guardados.

En un almacén vacío, **Cargar ejemplo** crea tres artículos y varios movimientos para explorar la comparación desde el primer momento. Solo aparece mientras el catálogo está vacío; SQLite guarda el escenario completo en una sola transacción. Para cargar un catálogo, descarga **Plantilla CSV**, rellena `codigo` y `articulo` y, si hace falta, `ubicacion`, `stock_crud`, `stock_eventos` y `stock_minimo`. **Importar CSV** valida todo el archivo antes de guardarlo; si una fila es inválida o un código ya existe, no importa ninguna. El stock inicial de eventos se registra como una entrada de apertura.

El resumen muestra cuántos artículos tienen diferente stock entre la cifra CRUD y la reconstruida desde eventos. Cada artículo puede tener ubicación y stock mínimo, editables en la tabla; el mínimo `0` desactiva el aviso. Se marca para reposición cuando el stock de eventos es inferior al mínimo. La acción **Reponer** prepara una entrada por la diferencia hasta ese mínimo; revisa el movimiento y guárdalo desde el formulario. En el inventario puedes buscar por nombre, código o ubicación y filtrar diferencias o stock bajo; la búsqueda ignora mayúsculas y tildes.

El consumo o ajuste que deje el stock de eventos por debajo de cero se rechaza. La interfaz envía la versión que vio al registrar una entrada o consumo; si otra operación cambió el stock, pide actualizar antes de reintentar. Cada envío mantiene una clave UUID mientras se reintenta, de modo que repetir la misma operación no duplica el evento. Reutilizar la clave con otros datos da un conflicto.

## API

La interfaz usa la misma API JSON que se puede consultar directamente:

| Método | Ruta | Uso |
| --- | --- | --- |
| `GET` | `/api/health` | Estado del servidor |
| `GET` | `/api/projection/status` | Comparar las existencias proyectadas con la reproducción de eventos |
| `GET` | `/api/items` | Artículos y stocks CRUD/proyectado |
| `GET` | `/api/items/export.csv` | Exportar la comparación; admite `q`, `differences_only=true` y `low_stock=true` |
| `GET` | `/api/items/template.csv` | Descargar plantilla CSV para importar artículos |
| `POST` | `/api/items/import.csv` | Importar hasta 500 artículos desde un cuerpo CSV UTF-8 (máx. 1 MB), de forma atómica |
| `POST` | `/api/items` | Crear artículo: `{"sku":"CAFE-01","name":"Café","location":"A-01","minimum_stock":5}` |
| `POST` | `/api/demo/seed` | Crear un escenario de ejemplo; solo funciona con el catálogo vacío |
| `GET` | `/api/events` | Página de 50 eventos; admite `item_id`, `type`, `q`, `from`, `to`, `limit` (máx. 100) y `before_id`; devuelve cursor, total global y coincidencias filtradas |
| `GET` | `/api/events/{event_id}` | Consultar un evento por UUID, incluidos los saldos anterior y posterior |
| `GET` | `/api/events/export.csv` | Exportar el historial, opcionalmente filtrado con `item_id`, `type`, `q`, `from` y `to` |
| `POST` | `/api/items/{id}/movements` | Entrada o consumo con `type`, `quantity` y `reason` |
| `POST` | `/api/items/{id}/corrections` | Ajuste con `target_stock` y `reason` |
| `PATCH` | `/api/crud/items/{id}/stock` | Sobrescribir el stock CRUD con `stock` |
| `PATCH` | `/api/items/{id}/minimum-stock` | Actualizar el mínimo con `minimum_stock` |
| `PATCH` | `/api/items/{id}/location` | Actualizar la ubicación con `location` |
| `POST` | `/api/projection/rebuild` | Reconstruir todos los stocks; opcional `item_id` |

Ejemplo de entrada o consumo:

```json
{"type":"CONSUMPTION","quantity":2,"reason":"Uso en preparación","event_id":"079941f8-8938-4599-a9a2-42f384048d38","expected_version":3}
```

Ejemplo de corrección: `{"target_stock": 8, "reason":"Recuento físico", "event_id":"079941f8-8938-4599-a9a2-42f384048d38"}`.

Los tipos de evento son `RECEIPT`, `CONSUMPTION` y `ADJUSTMENT`. El ajuste guarda una cantidad firmada y el objetivo indicado, para que los reintentos de una corrección también sean idempotentes. Una operación nueva responde `201`; repetirla con la misma clave y datos responde `200` con el evento original. El servidor normaliza el UUID, así que las diferencias entre mayúsculas y minúsculas no crean claves distintas. `version` es la secuencia del artículo y aumenta con cada evento; `schema_version` identifica el formato del evento y actualmente vale `1`. `event_id` puede ser un UUID generado por el cliente; si se omite, el servidor genera uno.

El parámetro `q` busca texto en el código, nombre, ubicación actual, motivo, tipo e identificador UUID del evento, ignorando mayúsculas y tildes; admite hasta 120 caracteres. Desde el historial puedes abrir el detalle de cada movimiento o copiar su UUID. `from` y `to` aceptan fechas inclusivas con formato `AAAA-MM-DD` en UTC.

En el CSV, `cantidad` conserva el valor del evento y `variacion_stock` indica el cambio firmado que se aplica al saldo (el consumo es negativo). `saldo_anterior` y `saldo_posterior` muestran el resultado de reproducir cada evento. La exportación incluye todos los eventos, aunque el historial de pantalla se cargue por páginas.

En la comparación de existencias, `diferencia_crud_menos_eventos` es `stock_crud - stock_eventos`; un valor positivo significa que el CRUD muestra más unidades.

## Estructura

- `app.py`: servidor HTTP, API, reglas de dominio y persistencia SQLite.
- `static/`: interfaz web sin compilación ni dependencias JavaScript.
- `data/`: base local creada al arrancar (ignorada por Git).

La proyección actual se actualiza en la misma transacción que el evento. Su reconstrucción lee el registro ordenado y reemplaza la proyección conservando la versión más alta guardada. Triggers de SQLite impiden actualizar o borrar eventos. Si la auditoría encuentra versiones fuera de secuencia, bloquea la reconstrucción como solución completa: el registro inmutable requiere reparación manual y no se modifica desde la interfaz. La tabla CRUD usa una columna independiente y no genera eventos, para que la comparación muestre claramente lo que se pierde al sobrescribir el valor.

La comparación de consultas, garantías y costes está en [`docs/comparacion.md`](docs/comparacion.md).

## Alcance del prototipo

Un almacén, cantidades enteras, catálogo pequeño y persistencia local. No incluye autenticación, múltiples almacenes, borrado de artículos, contabilidad ni mensajería distribuida.
