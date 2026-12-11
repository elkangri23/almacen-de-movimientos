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

Usa **Copia de seguridad SQLite** para descargar una copia completa del catálogo y el historial; el servidor comprueba su integridad antes de enviarla. Para restaurarla, detén el servidor y sustituye el archivo configurado en `INVENTORY_DB` (por defecto `data/inventory.db`) por la copia.

## Usar la demo

1. Crea un artículo con su código y nombre. Los códigos no pueden repetirse aunque cambien las mayúsculas o las tildes. Si el diálogo tiene datos sin guardar, el navegador avisa antes de cerrar.
2. Edita directamente la cifra de la columna CRUD y sal del campo para sobrescribir el stock de referencia. Se avisa antes de cerrar si quedan cambios de ubicación, stock CRUD o mínimo sin guardar.
3. Registra entradas o consumos para actualizar el registro de eventos. El selector muestra primero el código SKU para localizar artículos al teclearlo, además del nombre y el stock de eventos actual; el formulario previsualiza el saldo resultante antes de guardar y avisa si intentas cerrar la página con un movimiento o ajuste pendiente.
4. Si el recuento físico difiere, indica el stock real en **Ajustar stock**. Se añade un evento `ADJUSTMENT` con la diferencia y el motivo.
5. Pulsa **Reconstruir proyección** para volver a calcular el stock desde todos los eventos guardados.

En un almacén vacío, **Cargar ejemplo** crea tres artículos y varios movimientos para explorar la comparación desde el primer momento. Solo aparece mientras el catálogo está vacío; SQLite guarda el escenario completo en una sola transacción. Para cargar un catálogo, descarga **Plantilla CSV**, rellena `codigo` y `articulo` y, si hace falta, `ubicacion`, `stock_crud`, `stock_eventos` y `stock_minimo`. **Importar CSV** valida el archivo y muestra el resumen y las primeras filas antes de pedir confirmación; si una fila es inválida o un código ya existe, no modifica el catálogo. Tras crear o importar artículos, la vista vuelve al catálogo activo sin filtros para mostrarlos. El stock inicial de eventos se registra como una entrada de apertura.

El resumen compara el total de unidades activas según eventos y CRUD, muestra cuántos artículos tienen diferente stock entre ambos y cuántos están bajo el mínimo. La tarjeta **Stock bajo** muestra también las unidades totales que harían falta para alcanzar los mínimos configurados, sumadas sin perder precisión. Los totales se compactan para mostrarlos y conservan sus cifras exactas para el lector de pantalla y la ayuda emergente. La tarjeta **Artículos** vuelve al catálogo activo completo, limpia búsqueda y filtros y conserva el orden. Las tarjetas **Diferencias** y **Stock bajo** activan los filtros correspondientes y llevan al inventario. El botón **Limpiar filtros**, junto a los controles del inventario, restablece la búsqueda y los filtros, incluidas las vistas archivadas, sin cambiar el orden seleccionado. Pulsa `/` fuera de campos editables y diálogos para enfocar la búsqueda de artículos. Cada artículo puede tener ubicación y stock mínimo, editables en la tabla; el mínimo `0` desactiva el aviso. Se marca para reposición cuando el stock de eventos es inferior al mínimo. La acción **Reponer** prepara una entrada por la diferencia hasta ese mínimo; revisa el movimiento y guárdalo desde el formulario. El botón **±** de cada fila selecciona el artículo y enfoca cantidad en el formulario de movimientos; usa el selector para elegir entrada o consumo. Al seleccionar un artículo en el formulario de movimiento o de ajuste, se muestra el stock actual de eventos y, si existe, su mínimo configurado; en **Ajustar stock**, el formulario explica además que debes introducir el recuento físico para calcular la diferencia. Archivar un artículo pide confirmación; puedes restaurarlo después y su historial se conserva. En la vista archivada se muestra la fecha UTC de archivo y se pueden ordenar los registros por los más recientes. La exportación de comparación incluye esa fecha en la columna `archivado_en_utc`. También puedes ordenar por la fecha UTC del último movimiento; los artículos sin movimientos aparecen al final. Al restaurarlo, la vista vuelve al catálogo activo sin filtros para mostrarlo. Los artículos archivados no admiten nuevas operaciones. En el inventario puedes buscar por nombre, código o ubicación; ordenar por nombre, código, ubicación, stock de eventos ascendente o descendente, stock bajo por mayor déficit, diferencia entre stocks, último movimiento o fecha de archivo; y filtrar diferencias o stock bajo. La búsqueda ignora mayúsculas y tildes. El catálogo conserva sus filtros y orden, y el historial recuerda artículo, tipo, dirección, búsqueda, fechas y tamaño de página en el navegador.

El orden **Ubicación A–Z** agrupa el catálogo por estantería y deja las ubicaciones vacías al final; la exportación CSV respeta el mismo orden.

El filtro **Ubicación** muestra por estantería el número de artículos y sus unidades según eventos; permite limitar el catálogo a una ubicación concreta o mostrar los artículos **Sin ubicación** para completar esos datos. Se combina con la búsqueda y el resto de filtros; la selección se conserva en este navegador y también se aplica a la exportación de comparación CSV.

El filtro **Sin movimientos** muestra cuántos artículos de la vista actual nunca han tenido eventos, permite localizarlos y se combina con búsqueda, diferencias, stock bajo o archivados. También se aplica al CSV de comparación.

Los selectores de movimiento y ajuste muestran código, nombre, ubicación si existe y stocks de eventos y CRUD; marcan los artículos que están por debajo del mínimo.

Las vistas previas de movimientos y ajustes muestran la diferencia prevista entre CRUD y eventos; estas operaciones registran cambios en el historial sin modificar el stock CRUD.

La tabla agrupa los miles en stocks y diferencias para facilitar la lectura; los campos editables conservan valores numéricos directos.

La tarjeta **Diferencias** muestra el total de unidades por conciliar, sumando la magnitud de cada diferencia entre CRUD y eventos. La celda **Eventos** muestra la fecha del último movimiento; su ayuda y texto accesible incluyen la hora UTC completa o indican que aún no hay movimientos. La exportación **Comparación CSV** incluye `tiene_movimientos`, `ultimo_movimiento_utc` y `unidades_por_reponer`; esta última se calcula hasta el stock mínimo y vale `0` si no hay mínimo, ya se alcanzó o el artículo está archivado. Las exportaciones de datos incluyen la fecha y hora UTC en el nombre del archivo para distinguir las descargas sucesivas; **Plantilla CSV** conserva un nombre fijo.

Cuando hay artículos bajo el mínimo, **Lista de reposición CSV** muestra cuántos artículos y unidades incluirá y descarga todos los artículos activos bajo su mínimo, independientemente de los filtros del catálogo. Los ordena por déficit descendente e incluye `item_id` estable, ubicación y unidades por reponer. La casilla **Ver archivados** indica cuántos artículos hay y aparece después de archivar el primero.

**Ver resumen por ubicación** abre una tabla de existencias activas por estantería, con totales CRUD, eventos y stock mínimo, diferencia neta, artículos por conciliar y unidades por reponer. Ordena la tabla alfabéticamente, por cantidad de artículos, stock CRUD, de eventos o mínimo, reposición pendiente o diferencias; la selección se guarda en este navegador y se aplica a la descarga CSV. Pulsa una ubicación para filtrar el catálogo; pulsa los recuentos de diferencias o stock bajo para abrir esa estantería con el filtro correspondiente. **Resumen de ubicaciones CSV** incluye una fila final de total activo, compara ubicaciones sin distinguir mayúsculas ni tildes y deja los artículos sin ubicación al final.

**Hoja de recuento CSV** descarga hasta 10.000 artículos activos por ubicación y código y respeta la búsqueda y el filtro de ubicación seleccionados. Incluye stock de eventos, versión y mínimo de referencia, además de columnas para el recuento físico y observaciones. Para catálogos más grandes, descarga hojas por estantería o búsqueda. **Importar recuento CSV** muestra una vista previa del ajuste y si el recuento alcanza el mínimo configurado, y registra en una sola transacción los ajustes necesarios; las filas sin recuento se omiten, los cambios ya registrados no se duplican y se rechaza el lote si cambió el stock, el código o la ubicación desde que se descargó la hoja. Las importaciones CSV rechazan bytes que no formen UTF-8 válido, evitando procesar silenciosamente texto alterado.

**Actualizar datos** vuelve a consultar inventario, proyección e historial conservando los filtros actuales; muestra la hora local de la última actualización o un error si no se pudo completar. Úsalo para ver cambios guardados desde otra sesión.

Cuando hay diferencias entre el stock CRUD y el de eventos, **Lista de conciliación CSV** muestra cuántos artículos y unidades incluirá y descarga esas discrepancias de artículos activos, ordenadas por magnitud descendente.

Al cargar páginas anteriores del historial, se anuncia cuántos movimientos se añadieron; **Volver a los más recientes** vuelve a cargar la primera página con los filtros activos y devuelve el foco al título.

El historial ofrece periodos rápidos UTC de hoy, 7, 30 y 90 días; la selección y las fechas personalizadas se conservan en este navegador.

En las búsquedas del inventario y del historial, **Escape** borra el texto sin cambiar los demás filtros activos.

**Importar CSV** puede abrirse con el teclado; al cerrar la vista previa o terminar el proceso, el foco vuelve al control de importación.

Si hay artículos activos pero el historial está vacío, el botón **Registrar movimiento** lleva al formulario y enfoca el selector del artículo.

Los formularios de movimiento y ajuste tienen un botón **Limpiar** para descartar el borrador y seleccionar otro artículo. Mientras se guarda una operación, los controles se bloquean para proteger los datos enviados.

Los motivos de movimientos y ajustes, y los campos de código, nombre y ubicación, muestran cuántos caracteres se han usado de su límite.

Al cerrar el diálogo de artículo con cambios sin guardar, se pide confirmación; mientras se guarda, el diálogo no se cierra.

En ubicación, stock CRUD y stock mínimo, pulsa **Escape** antes de salir del campo para descartar la edición y volver al último valor guardado.

Pulsa el código SKU en la tabla para copiarlo al portapapeles.

El consumo o ajuste que deje el stock de eventos por debajo de cero se rechaza. La vista previa avisa si un movimiento o ajuste deja el saldo bajo el mínimo, pero permite guardarlo. La interfaz envía la versión que vio al registrar una entrada o consumo; si otra operación cambió el stock, actualiza automáticamente y pide revisar el saldo previsto antes de reintentar. Cada envío mantiene una clave UUID mientras se reintenta, de modo que repetir la misma operación no duplica el evento. Reutilizar la clave con otros datos da un conflicto.

Las cantidades de stock usan enteros seguros de JavaScript: de `0` a `9007199254740991`. Los movimientos admiten cantidades firmadas dentro de ese rango y no pueden superar el máximo acumulado.

## API

La interfaz usa la misma API JSON que se puede consultar directamente. Si otra petición mantiene SQLite ocupado, el servidor responde `503` con una indicación para reintentar cuando termine la operación.

| Método | Ruta | Uso |
| --- | --- | --- |
| `GET` | `/api/health` | Estado del servidor |
| `GET` | `/api/backup.sqlite` | Descargar una copia coherente e íntegra de la base SQLite completa |
| `GET` | `/api/projection/status` | Comparar las existencias proyectadas con la reproducción de eventos |
| `GET` | `/api/items` | Artículos activos; admite `include_archived=true` |
| `GET` | `/api/items/export.csv` | Exportar la comparación con `item_id` estable; admite `q`, `location` (ubicación exacta, sin distinguir mayúsculas ni tildes), `location_missing=true`, `differences_only=true`, `low_stock=true`, `no_movements=true`, `archived_only=true` y `sort` (`name`, `sku`, `location`, `low-stock`, `stock-asc`, `stock-desc`, `difference`, `activity` o `archived`) |
| `GET` | `/api/items/restock.csv` | Exportar `item_id` y datos de reposición de artículos activos bajo su mínimo, ordenados por mayor déficit |
| `GET` | `/api/items/differences.csv` | Exportar solo artículos activos con distinta cifra CRUD y eventos, ordenados por mayor diferencia absoluta |
| `GET` | `/api/items/count-sheet.csv` | Hoja de hasta 10.000 recuentos activos, ordenada por ubicación y código; admite `q`, `location` y `location_missing=true` |
| `POST` | `/api/items/count-sheet/preview` | Validar una hoja de recuento de hasta 10 MB y previsualizar los ajustes sin escribir eventos; informa también las unidades totales de ajuste |
| `POST` | `/api/items/count-sheet/import` | Registrar los ajustes físicos de una hoja validada en una sola transacción, con control de versión e idempotencia; devuelve el número de unidades ajustadas |
| `GET` | `/api/locations/export.csv` | Resumen CSV de artículos activos, agrupados por ubicación normalizada; admite `sort` (`location`, `items`, `crud`, `stock`, `minimum`, `restock` o `differences`) |
| `GET` | `/api/items/template.csv` | Descargar plantilla CSV para importar artículos |
| `POST` | `/api/items/import.csv/preview` | Validar hasta 500 artículos sin escribirlos; devuelve un resumen con totales exactos, columnas desconocidas y una muestra de hasta cinco filas |
| `POST` | `/api/items/import.csv` | Importar hasta 500 artículos desde CSV UTF-8 (con o sin BOM, separado por coma o punto y coma; normaliza encabezados y devuelve `ignored_columns` para columnas desconocidas; máx. 1 MB), de forma atómica |
| `POST` | `/api/items` | Crear artículo: `{"sku":"CAFE-01","name":"Café","location":"A-01","minimum_stock":5}` |
| `POST` | `/api/demo/seed` | Crear un escenario de ejemplo; solo funciona con el catálogo vacío |
| `GET` | `/api/events` | Página de 50 eventos por defecto; admite `item_id`, `type`, `direction=in|out`, `q`, `from`, `to`, `limit` (máx. 100) y `before_id`; devuelve cursor, total global y coincidencias filtradas. `in` incluye entradas y ajustes positivos; `out`, consumos y ajustes negativos. La interfaz permite elegir 25, 50 o 100 y muestra cuántos están cargados del total coincidente |
| `GET` | `/api/events/{event_id}` | Consultar un evento por UUID, incluidos los saldos anterior y posterior |
| `GET` | `/api/events/export.csv` | Exportar el historial, opcionalmente filtrado con `item_id`, `type`, `direction=in|out`, `q`, `from` y `to` |
| `POST` | `/api/items/{id}/movements` | Entrada o consumo con `type`, `quantity` y `reason` |
| `POST` | `/api/items/{id}/corrections` | Ajuste con `target_stock` y `reason` |
| `PATCH` | `/api/crud/items/{id}/stock` | Sobrescribir el stock CRUD con `stock` |
| `PATCH` | `/api/items/{id}/minimum-stock` | Actualizar el mínimo con `minimum_stock` |
| `PATCH` | `/api/items/{id}/location` | Actualizar la ubicación con `location` |
| `PATCH` | `/api/items/{id}/details` | Actualizar código y nombre con `sku` y `name`; rechaza códigos duplicados ignorando mayúsculas y tildes |
| `PATCH` | `/api/items/{id}/archive` | Archivar o restaurar con `archived` |
| `POST` | `/api/projection/rebuild` | Reconstruir todos los stocks; opcional `item_id` |

Ejemplo de entrada o consumo:

```json
{"type":"CONSUMPTION","quantity":2,"reason":"Uso en preparación","event_id":"079941f8-8938-4599-a9a2-42f384048d38","expected_version":3}
```

Ejemplo de corrección: `{"target_stock": 8, "reason":"Recuento físico", "event_id":"079941f8-8938-4599-a9a2-42f384048d38"}`.

Los tipos de evento son `RECEIPT`, `CONSUMPTION` y `ADJUSTMENT`. El ajuste guarda una cantidad firmada y el objetivo indicado, para que los reintentos de una corrección también sean idempotentes. Una operación nueva responde `201`; repetirla con la misma clave y datos responde `200` con el evento original. El servidor normaliza el UUID, así que las diferencias entre mayúsculas y minúsculas no crean claves distintas. `version` es la secuencia del artículo y aumenta con cada evento; `schema_version` identifica el formato del evento y actualmente vale `1`. `event_id` puede ser un UUID generado por el cliente; si se omite, el servidor genera uno.

El código y el nombre del artículo se pueden corregir desde **Editar** en el catálogo. El botón **Historial** de cada fila abre los movimientos de ese artículo y conserva los demás filtros activos. El parámetro `q` del historial busca texto en el código, nombre y ubicación guardados al registrar el evento, además del motivo, tipo e identificador UUID; ignora mayúsculas y tildes y admite hasta 120 caracteres. Desde el historial puedes abrir el detalle de cada movimiento o copiar su UUID; las horas de la lista y el detalle se muestran en UTC. `from` y `to` aceptan fechas inclusivas con formato `AAAA-MM-DD` en UTC. La interfaz incluye accesos rápidos para hoy y los últimos 7 o 30 días, calculados en UTC. Cambiar después los datos del artículo no altera las etiquetas históricas. Al migrar una base anterior, los eventos existentes reciben como snapshot los datos actuales del catálogo, porque la base antigua no conservaba esos valores.

En el CSV, `item_id` identifica de forma estable el artículo, mientras `codigo`, `articulo` y `ubicacion_registrada` son las etiquetas que tenía al registrarse el evento. `cantidad` conserva el valor del movimiento y `variacion_stock` indica el cambio firmado que se aplica al saldo (el consumo es negativo). `saldo_anterior` y `saldo_posterior` muestran el resultado de reproducir cada evento. La exportación incluye todos los eventos, aunque el historial de pantalla se cargue por páginas.

En la comparación de existencias, `diferencia_crud_menos_eventos` es `stock_crud - stock_eventos`; un valor positivo significa que el CRUD muestra más unidades.

## Estructura

- `app.py`: servidor HTTP, API, reglas de dominio y persistencia SQLite.
- `static/`: interfaz web sin compilación ni dependencias JavaScript.
- `data/`: base local creada al arrancar (ignorada por Git).

La proyección actual se actualiza en la misma transacción que el evento. Su reconstrucción lee el registro ordenado y reemplaza la proyección conservando la versión más alta guardada. Triggers de SQLite impiden actualizar o borrar eventos. Si la auditoría encuentra versiones fuera de secuencia, bloquea la reconstrucción como solución completa: el registro inmutable requiere reparación manual y no se modifica desde la interfaz. La tabla CRUD usa una columna independiente y no genera eventos, para que la comparación muestre claramente lo que se pierde al sobrescribir el valor.

La comparación de consultas, garantías y costes está en [`docs/comparacion.md`](docs/comparacion.md).

## Alcance del prototipo

Un almacén, cantidades enteras, catálogo pequeño y persistencia local. No incluye autenticación, múltiples almacenes, borrado de artículos, contabilidad ni mensajería distribuida.
