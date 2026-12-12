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

El puerto configurado en `INVENTORY_PORT` debe ser un entero entre `1` y `65535`; el servidor valida esta opción al arrancar. `INVENTORY_DB` debe indicar una ruta de archivo SQLite; los valores vacíos y las rutas a directorios existentes se rechazan al iniciar. `INVENTORY_HOST` admite nombres de host y direcciones IPv4 o IPv6; usa `::1` para enlazar al loopback IPv6. El servidor se enlaza por defecto a `127.0.0.1` y valida `Host` con la dirección configurada; en loopback también acepta `localhost`, `127.0.0.1` y `::1`. `0.0.0.0` y `::` aceptan nombres arbitrarios y avisan que no hay autenticación configurada.

Usa **Copia de seguridad SQLite** para descargar una copia completa del catálogo y el historial; el servidor comprueba su integridad antes de enviarla. El nombre del archivo incluye los primeros 12 caracteres de su SHA-256 y la respuesta incluye el valor completo en `X-Checksum-SHA256`. En PowerShell, comprueba el archivo con `Get-FileHash .\almacen-copia-*.sqlite -Algorithm SHA256`; los primeros 12 caracteres de `Hash` deben coincidir con el sufijo del nombre. Para restaurarla, detén el servidor y usa el comando fuera de línea documentado a continuación. Primero valida la copia con `--check`; la restauración exige escribir `RESTAURAR`, preserva la base actual en un archivo con marca de tiempo y luego sustituye la base configurada. Si ya existe un resguardo con ese nombre, conserva ambos y añade un número al nuevo archivo.

También puedes crear copias mientras la aplicación está abierta, desde una tarea programada o desde la consola. El comando usa la API de backup de SQLite, valida la integridad y SHA-256 y no sobrescribe archivos existentes. Programa esta orden con el Programador de tareas de Windows o el planificador del sistema que uses; guarda la carpeta en otro disco o ubicación protegida.

```powershell
python backup_database.py --output-dir "C:\copias\almacen"
```

```powershell
python restore_backup.py --check "C:\copias\almacen\almacen-copia-20261212-120000-abcdef012345.sqlite"
python restore_backup.py --check "C:\copias\almacen\almacen-copia-20261212-120000-abcdef012345.sqlite" --report "C:\copias\informe-auditoria.json"
python restore_backup.py "C:\copias\almacen\almacen-copia-20261212-120000-abcdef012345.sqlite"
python restore_backup.py --allow-inconsistent "C:\copias\almacen\almacen-copia-20261212-120000-abcdef012345.sqlite"
```

`--check` no modifica la base actual; valida integridad y esquema, migra una copia temporal y muestra el número de artículos, movimientos e incidencias de auditoría. Con `--report`, guarda atómicamente un informe JSON con el hash y los detalles por artículo; se niega a sobrescribir un archivo existente. La restauración requiere el servidor detenido; si la auditoría encuentra incidencias, las informa y conserva los eventos para revisarlos tras iniciar la aplicación.

Si solo está desfasada la proyección y el historial se puede reproducir, la herramienta la reconstruye en el archivo temporal sin cambiar los movimientos. Si los propios eventos son incoherentes, `--check` termina con error y la restauración normal se bloquea. Para conservar una copia así con fines de investigación, se puede usar `--allow-inconsistent`; requiere escribir `RESTAURAR` y después `RESTAURAR HISTORIAL INCOHERENTE`. No operes con los artículos afectados hasta resolver la auditoría. Si hay una copia anterior íntegra, restáurala sin esta opción.

Antes de depender del procedimiento, puedes ensayar una restauración en una base separada. Primero crea una copia; luego apunta `INVENTORY_DB` a un archivo temporal y ejecuta la restauración y su verificación. Esto no sustituye la base normal configurada en el equipo:

```powershell
$env:INVENTORY_DB = "$env:TEMP\almacen-restauracion-prueba.db"
python restore_backup.py "C:\copias\almacen\almacen-copia-<fecha>-<sha256>.sqlite"
$env:INVENTORY_DB = "$env:TEMP\almacen-restauracion-verificador.db"
python restore_backup.py --check "$env:TEMP\almacen-restauracion-prueba.db"
```

El segundo comando comprueba la base restaurada, incluida su auditoría. Mantén el archivo de ensayo hasta confirmar la auditoría; después puedes retirarlo manualmente.

El servidor aplica una CSP que limita scripts, estilos, fuentes y conexiones al mismo origen y bloquea iframes y workers; también envía cabeceras que impiden que otros sitios incrusten la aplicación y desactivan permisos de cámara, micrófono y geolocalización.

## Verificar cambios

Ejecuta la suite con la biblioteca estándar de Python; sus bases se crean en directorios temporales y no modifican el almacén local:

```powershell
python -m unittest discover -s tests -v
```

Para probar el flujo completo en Chrome (alta de artículo, entrada y detalle del historial), instala la dependencia de desarrollo y ejecuta la suite opcional. Requiere Google Chrome y un ChromeDriver compatible disponible en `PATH`; puedes indicar otra ruta con `SELENIUM_CHROMEDRIVER`. No añade dependencias al servidor:

```powershell
python -m pip install -r requirements-browser.txt
python -m unittest discover -s browser_tests -v
```

## Usar la demo

1. Crea un artículo con su código y nombre. Los códigos no pueden repetirse aunque cambien las mayúsculas o las tildes. Si el diálogo tiene datos sin guardar, el navegador avisa antes de cerrar.
2. Edita directamente la cifra de la columna CRUD y sal del campo para sobrescribir el stock de referencia. Se avisa antes de cerrar si quedan cambios de ubicación, stock CRUD o mínimo sin guardar.
3. Registra entradas o consumos para actualizar el registro de eventos. El selector muestra primero el código SKU para localizar artículos al teclearlo, además del nombre y el stock de eventos actual; el formulario previsualiza el saldo resultante antes de guardar y avisa si intentas cerrar la página con un movimiento o ajuste pendiente.
4. Si el recuento físico difiere, indica el stock real en **Ajustar stock**. Se añade un evento `ADJUSTMENT` con la diferencia y el motivo.
5. Pulsa **Reconstruir proyección** para volver a calcular el stock desde todos los eventos guardados.

En un almacén vacío, **Cargar ejemplo** crea tres artículos y varios movimientos para explorar la comparación desde el primer momento. Solo aparece mientras el catálogo está vacío; SQLite guarda el escenario completo en una sola transacción. Para cargar un catálogo, descarga **Plantilla CSV**, rellena `codigo` y `articulo` y, si hace falta, `ubicacion`, `stock_crud`, `stock_eventos` y `stock_minimo`. **Importar CSV** valida el archivo y muestra el resumen y las primeras filas antes de pedir confirmación; si una fila es inválida o un código ya existe, no modifica el catálogo. Tras crear o importar artículos, la vista vuelve al catálogo activo sin filtros para mostrarlos. El stock inicial de eventos se registra como una entrada de apertura.

El resumen compara el total de unidades activas según eventos y CRUD, muestra cuántos artículos tienen diferente stock entre ambos y cuántos están bajo el mínimo. La tarjeta **Stock bajo** muestra también las unidades totales que harían falta para alcanzar los mínimos configurados, sumadas sin perder precisión. Los totales se compactan para mostrarlos y conservan sus cifras exactas para el lector de pantalla y la ayuda emergente. La tarjeta **Artículos** vuelve al catálogo activo completo, limpia búsqueda y filtros y conserva el orden. Las tarjetas **Diferencias** y **Stock bajo** activan los filtros correspondientes y llevan al inventario. El botón **Limpiar filtros**, junto a los controles del inventario, restablece la búsqueda y los filtros, incluidas las vistas archivadas, sin cambiar el orden seleccionado. Pulsa `/` fuera de campos editables y diálogos para enfocar la búsqueda del inventario o la del historial cuando esa sección esté visible. El foco del teclado se marca de forma visible y la interfaz respeta la preferencia del sistema para reducir el movimiento. Cada artículo puede tener ubicación y stock mínimo, editables en la tabla; el mínimo `0` desactiva el aviso. Se marca para reposición cuando el stock de eventos es inferior al mínimo. La acción **Reponer** prepara una entrada por la diferencia hasta ese mínimo; revisa el movimiento y guárdalo desde el formulario. El botón **±** de cada fila selecciona el artículo y enfoca cantidad en el formulario de movimientos; usa el selector para elegir entrada o consumo. Al seleccionar un artículo en el formulario de movimiento o de ajuste, se muestra el stock actual de eventos y, si existe, su mínimo configurado; en **Ajustar stock**, el formulario explica además que debes introducir el recuento físico para calcular la diferencia. Archivar un artículo pide confirmación; puedes restaurarlo después y su historial se conserva. En la vista archivada se muestra la fecha UTC de archivo y se pueden ordenar los registros por los más recientes. La exportación de comparación incluye esa fecha en la columna `archivado_en_utc`. También puedes ordenar por la fecha UTC del último movimiento; los artículos sin movimientos aparecen al final. Al restaurarlo, la vista vuelve al catálogo activo sin filtros para mostrarlo. Los artículos archivados no admiten nuevas operaciones. En el inventario puedes buscar por nombre, código o ubicación; ordenar por nombre, código, ubicación, stock CRUD, stock de eventos y stock mínimo ascendente o descendente, stock bajo por mayor déficit, CRUD por encima de eventos, eventos por encima de CRUD, mayor diferencia absoluta, último movimiento o fecha de archivo; y filtrar diferencias, stock bajo, artículos sin mínimo configurado, sin stock de eventos o con stock CRUD en cero. El selector **Sentido de diferencia** limita el catálogo a los artículos cuyo stock CRUD supera al de eventos o viceversa, y ese criterio también se aplica a las exportaciones CSV y hojas de trabajo. La búsqueda ignora mayúsculas y tildes. El catálogo conserva sus filtros y orden, y el historial recuerda artículo, tipo, dirección, búsqueda, fechas y tamaño de página en el navegador.

El orden **Ubicación A–Z** agrupa el catálogo por estantería y deja las ubicaciones vacías al final; la exportación CSV respeta el mismo orden.

El filtro **Ubicación** muestra por estantería el número de artículos y sus unidades según eventos; permite limitar el catálogo a una ubicación concreta o mostrar los artículos **Sin ubicación** para completar esos datos. Se combina con la búsqueda y el resto de filtros; la selección se conserva en este navegador y también se aplica a la exportación de comparación CSV. **Copiar enlace de esta vista** genera una URL que restaura la búsqueda, ubicación, filtros, orden y vista de archivados al abrirla y lleva directamente al inventario; los parámetros `inv_*` de la URL tienen prioridad sobre la vista guardada localmente.

El filtro **Sin movimientos** muestra cuántos artículos de la vista actual nunca han tenido eventos, permite localizarlos y se combina con búsqueda, diferencias, stock bajo, stock cero o archivados. También se aplica al CSV de comparación.

El filtro **Sin stock** muestra y exporta artículos cuyo saldo de eventos es cero; se puede combinar con ubicación, búsqueda y los demás filtros, y se aplica también a la hoja de recuento.

**Lista de stock cero CSV** descarga todos los artículos activos con saldo de eventos cero, ordenados por ubicación y código e incluyendo su stock CRUD, mínimo y fecha del último movimiento.

**Lista de stock CRUD cero CSV** descarga todos los artículos activos cuya referencia CRUD es cero, ordenados por ubicación y código e incluyendo el stock de eventos para compararlos.

**Lista sin mínimo CSV** descarga los artículos activos sin stock mínimo configurado, con sus stocks CRUD y de eventos y la fecha del último movimiento.

El filtro **Sin mínimo** localiza los artículos con `stock_minimo = 0`, para revisar los que no generan alertas de reposición; también se aplica a la comparación CSV y a la hoja de recuento.

Los selectores de movimiento y ajuste muestran código, nombre, ubicación si existe y stocks de eventos y CRUD; marcan los artículos que están por debajo del mínimo.

Las vistas previas de movimientos y ajustes muestran la diferencia prevista entre CRUD y eventos; estas operaciones registran cambios en el historial sin modificar el stock CRUD.

La tabla agrupa los miles en stocks y diferencias para facilitar la lectura; los campos editables conservan valores numéricos directos.

La tarjeta **Diferencias** muestra el total de unidades por conciliar, sumando la magnitud de cada diferencia entre CRUD y eventos. La celda **Eventos** muestra la fecha del último movimiento; su ayuda y texto accesible incluyen la hora UTC completa o indican que aún no hay movimientos. La exportación **Comparación CSV** incluye `tiene_movimientos`, `ultimo_movimiento_utc` y `unidades_por_reponer`; esta última se calcula hasta el stock mínimo y vale `0` si no hay mínimo, ya se alcanzó o el artículo está archivado. Las exportaciones de datos incluyen la fecha y hora UTC en el nombre del archivo para distinguir las descargas sucesivas; **Plantilla CSV** conserva un nombre fijo.

Cuando hay artículos bajo el mínimo, **Lista de reposición CSV** muestra cuántos artículos y unidades incluirá y descarga todos los artículos activos bajo su mínimo, independientemente de los filtros del catálogo. Los ordena por déficit descendente e incluye `item_id` estable, ubicación y unidades por reponer. La casilla **Ver archivados** indica cuántos artículos hay y aparece después de archivar el primero.

**Ver resumen por ubicación** abre una tabla de existencias activas por estantería, con totales CRUD, eventos y stock mínimo, artículos con stock CRUD cero o stock de eventos cero, y artículos sin mínimo configurado, diferencia neta, artículos por conciliar y unidades por reponer. Ordena la tabla alfabéticamente, por cantidad de artículos, stocks CRUD y eventos, artículos con CRUD o eventos en cero, mínimo, artículos sin mínimo, reposición pendiente o diferencias; la selección se guarda en este navegador y se aplica a la descarga CSV. Pulsa una ubicación para filtrar el catálogo; pulsa los recuentos de diferencias, stock bajo, stock cero, CRUD cero o artículos sin mínimo para abrir esa estantería con el filtro correspondiente. **Resumen de ubicaciones CSV** incluye una fila final de total activo, compara ubicaciones sin distinguir mayúsculas ni tildes y deja los artículos sin ubicación al final.

**Hoja de recuento CSV** descarga hasta 10.000 artículos activos por ubicación y código y respeta la búsqueda, la ubicación y los filtros de diferencias, stock bajo, sin mínimo, stock cero y artículos sin movimientos seleccionados. Incluye stock de eventos, versión y mínimo de referencia, además de columnas para el recuento físico y observaciones. Para catálogos más grandes, combina los filtros o descarga hojas por estantería. **Importar recuento CSV** muestra una vista previa del ajuste, el total de unidades por reponer y cuántos artículos de los recuentos nuevos quedarían bajo su mínimo; después registra en una sola transacción los ajustes necesarios. Las filas sin recuento se omiten, los cambios ya registrados no se duplican y se rechaza el lote si cambió el stock, el código o la ubicación desde que se descargó la hoja. Las importaciones CSV rechazan bytes que no formen UTF-8 válido, evitando procesar silenciosamente texto alterado.

**Hoja de mínimos CSV** descarga hasta 10.000 artículos activos y respeta búsqueda, ubicación y filtros seleccionados de diferencias, stock bajo, sin mínimo, stock cero y sin movimientos. Conserva el mínimo descargado como referencia; rellena `stock_minimo_nuevo` y deja en blanco las filas que no quieras modificar. **Importar mínimos CSV** previsualiza los cambios y los aplica juntos en una sola transacción. Las filas vacías se omiten; si cambió el artículo, el código, la ubicación o el mínimo desde que se descargó la hoja, se rechaza el lote completo.

**Hoja de ubicaciones CSV** descarga hasta 10.000 artículos activos y respeta búsqueda, ubicación y filtros seleccionados de diferencias, stock bajo, sin mínimo, stock cero y sin movimientos. Rellena `ubicacion_nueva` para mover artículos; las celdas vacías se omiten. Para quitar una ubicación, marca `limpiar_ubicacion` como `true`. La vista previa muestra el cambio y la importación actualiza todas las filas válidas en una transacción; si cambió el código o la ubicación desde que se descargó la hoja, se rechaza el lote completo.

**Hoja de stock CRUD CSV** permite sobrescribir por lote el stock de referencia, respetando búsqueda, ubicación y filtros seleccionados de diferencias, stock bajo, sin mínimo, stock cero y sin movimientos. Rellena `stock_crud_nuevo`; las filas sin valor se omiten. La vista previa compara el valor actual con el nuevo y la importación atómica comprueba también código y ubicación. Estos cambios actualizan la referencia CRUD y no generan movimientos ni alteran el stock de eventos.

**Actualizar datos** vuelve a consultar inventario, proyección e historial conservando los filtros actuales; muestra la hora local de la última actualización o un error si no se pudo completar. Úsalo para ver cambios guardados desde otra sesión. Al regresar a la pestaña tras 30 segundos o más en segundo plano, se actualizan automáticamente si no hay diálogos, ediciones, operaciones pendientes ni otra actualización en curso.

Si la auditoría de la proyección detecta incidencias, el aviso permite abrir el detalle del primer movimiento con saldo negativo, versión incorrecta o datos incoherentes, y descargar el informe CSV completo con versiones, saldos e identificadores para revisar.

Cuando hay diferencias entre el stock CRUD y el de eventos, **Lista de conciliación CSV** muestra cuántos artículos y unidades incluirá y descarga esas discrepancias de artículos activos, ordenadas por magnitud descendente.

Las herramientas CSV también ofrecen listas separadas para artículos donde CRUD supera eventos y donde eventos supera CRUD, para revisar cada sentido de la diferencia por separado.

Al cargar páginas anteriores del historial, se anuncia cuántos movimientos se añadieron; **Volver a los más recientes** vuelve a cargar la primera página con los filtros activos y devuelve el foco al título.

El historial ofrece periodos rápidos UTC de hoy, 7, 30 y 90 días; la selección y las fechas personalizadas se conservan en este navegador. **Copiar enlace** comparte los filtros de artículo, tipo, dirección, periodo, búsqueda y tamaño de página para abrir la misma consulta desde otro dispositivo; el enlace lleva directamente a la sección del historial.

En las búsquedas del inventario y del historial, **Escape** borra el texto sin cambiar los demás filtros activos.

**Importar CSV** puede abrirse con el teclado; al cerrar la vista previa o terminar el proceso, el foco vuelve al control de importación.

Si hay artículos activos pero el historial está vacío, el botón **Registrar movimiento** lleva al formulario y enfoca el selector del artículo.

Los formularios de movimiento y ajuste tienen un botón **Limpiar** para descartar el borrador y seleccionar otro artículo. Mientras se guarda una operación, los controles se bloquean para proteger los datos enviados.

Los motivos de movimientos y ajustes, y los campos de código, nombre y ubicación, muestran cuántos caracteres se han usado de su límite.

Al cerrar el diálogo de artículo con cambios sin guardar, se pide confirmación; mientras se guarda, el diálogo no se cierra. Si otra sesión cambió el código o nombre antes de guardar, se conserva el borrador y puedes cargar explícitamente los valores actuales tras confirmar que quieres sustituirlo.

En ubicación, stock CRUD y stock mínimo, pulsa **Escape** antes de salir del campo para descartar la edición y volver al último valor guardado. Cada guardado comprueba que ese valor siga siendo el mismo que cargó la página; si otra sesión lo cambió, se actualiza el catálogo y se muestra el valor vigente junto con **Revisar y reaplicar**, que pide confirmación antes de guardar tu valor sobre la versión actual.

Pulsa el código SKU en la tabla para copiarlo al portapapeles.

El consumo o ajuste que deje el stock de eventos por debajo de cero se rechaza. La vista previa avisa si un movimiento o ajuste deja el saldo bajo el mínimo, pero permite guardarlo. La interfaz envía la versión que vio al registrar una entrada o consumo; si otra operación cambió el stock, actualiza automáticamente y pide revisar el saldo previsto antes de reintentar. Cada envío mantiene una clave UUID mientras se reintenta, de modo que repetir la misma operación no duplica el evento. Reutilizar la clave con otros datos da un conflicto.

Las cantidades de stock usan enteros seguros de JavaScript: de `0` a `9007199254740991`. Los movimientos admiten cantidades firmadas dentro de ese rango y no pueden superar el máximo acumulado.

## API

La interfaz usa la misma API JSON que se puede consultar directamente. Si otra petición mantiene SQLite ocupado, el servidor responde `503` con `Retry-After: 1`; la interfaz repite una vez las consultas GET cuando el plazo indicado es de hasta cinco segundos y deja las operaciones de escritura al usuario para evitar reenvíos accidentales.

| Método | Ruta | Uso |
| --- | --- | --- |
| `GET` | `/api/health` | Estado del servidor |
| `GET` | `/api/backup.sqlite` | Descargar una copia coherente e íntegra de la base SQLite completa; el nombre incluye el prefijo del SHA-256 y la respuesta incluye el valor completo en `X-Checksum-SHA256` |
| `GET` | `/api/projection/status` | Comparar las existencias proyectadas con la reproducción de eventos; detecta secuencias de versión, saldos negativos y movimientos incoherentes |
| `GET` | `/api/projection/export.csv` | Descargar el informe completo de auditoría con los primeros eventos problemáticos, sus datos y si se puede reconstruir la proyección |
| `GET` | `/api/items` | Artículos activos; admite `include_archived=true` |
| `GET` | `/api/items/export.csv` | Exportar la comparación con `item_id` estable; admite `q`, `location` (ubicación exacta, sin distinguir mayúsculas ni tildes), `location_missing=true`, `differences_only=true`, `low_stock=true`, `no_minimum=true`, `zero_stock=true`, `crud_zero=true`, `no_movements=true`, `difference_direction=crud-more|events-more`, `archived_only=true` y `sort` (`name`, `sku`, `location`, `low-stock`, `stock-asc`, `stock-desc`, `crud-asc`, `crud-desc`, `minimum-asc`, `minimum-desc`, `crud-excess`, `events-excess`, `difference`, `activity` o `archived`) |
| `GET` | `/api/items/restock.csv` | Exportar `item_id` y datos de reposición de artículos activos bajo su mínimo, ordenados por mayor déficit |
| `GET` | `/api/items/zero-stock.csv` | Exportar artículos activos cuyo stock de eventos es cero, ordenados por ubicación y código |
| `GET` | `/api/items/crud-zero.csv` | Exportar artículos activos cuyo stock CRUD es cero, ordenados por ubicación y código |
| `GET` | `/api/items/no-minimum.csv` | Exportar artículos activos cuyo stock mínimo es cero, ordenados por ubicación y código |
| `GET` | `/api/items/differences.csv` | Exportar solo artículos activos con distinta cifra CRUD y eventos, ordenados por mayor diferencia absoluta; admite `direction=crud-more` o `direction=events-more` |
| `GET` | `/api/items/count-sheet.csv` | Hoja de hasta 10.000 recuentos activos, ordenada por ubicación y código; admite `q`, `location`, `location_missing=true`, `differences_only=true`, `low_stock=true`, `no_minimum=true`, `zero_stock=true`, `crud_zero=true`, `no_movements=true` y `difference_direction=crud-more|events-more` |
| `GET` | `/api/items/minimum-stock-sheet.csv` | Hoja de hasta 10.000 mínimos activos, ordenada por ubicación y código; admite `q`, `location`, `location_missing=true`, `differences_only=true`, `low_stock=true`, `no_minimum=true`, `zero_stock=true`, `crud_zero=true`, `no_movements=true` y `difference_direction=crud-more|events-more` |
| `POST` | `/api/items/minimum-stock/preview` | Validar una hoja de mínimos de hasta 10 MB y 10.000 filas; previsualiza cambios y omisiones sin escribir |
| `POST` | `/api/items/minimum-stock/import` | Actualizar mínimos en una transacción con validación del código, ubicación y mínimo de referencia; omite filas en blanco y sin cambios |
| `GET` | `/api/items/location-sheet.csv` | Hoja de hasta 10.000 ubicaciones activas, ordenada por ubicación y código; admite `q`, `location`, `location_missing=true`, `differences_only=true`, `low_stock=true`, `no_minimum=true`, `zero_stock=true`, `crud_zero=true`, `no_movements=true` y `difference_direction=crud-more|events-more` |
| `POST` | `/api/items/location-sheet/preview` | Validar una hoja de ubicaciones de hasta 10 MB y 10.000 filas; previsualiza cambios y omisiones sin escribir |
| `POST` | `/api/items/location-sheet/import` | Actualizar ubicaciones en una transacción con validación del código y ubicación de referencia; permite limpiar ubicaciones con `limpiar_ubicacion=true` |
| `GET` | `/api/items/crud-stock-sheet.csv` | Hoja de hasta 10.000 stocks CRUD activos, ordenada por ubicación y código; admite `q`, `location`, `location_missing=true`, `differences_only=true`, `low_stock=true`, `no_minimum=true`, `zero_stock=true`, `crud_zero=true`, `no_movements=true` y `difference_direction=crud-more|events-more` |
| `POST` | `/api/items/crud-stock/preview` | Validar una hoja de stock CRUD de hasta 10 MB y 10.000 filas; previsualiza cambios y omisiones sin escribir |
| `POST` | `/api/items/crud-stock/import` | Sobrescribir stock CRUD en una transacción con validación del stock, código y ubicación de referencia; no genera eventos |
| `POST` | `/api/items/count-sheet/preview` | Validar una hoja de recuento de hasta 10 MB y 10.000 filas, y previsualizar los ajustes sin escribir eventos; informa también las unidades totales de ajuste |
| `POST` | `/api/items/count-sheet/import` | Registrar hasta 10.000 filas de recuento (máx. 10 MB) en una sola transacción, con control de versión e idempotencia; devuelve unidades ajustadas y totales de artículos que siguen bajo mínimo |
| `GET` | `/api/locations/export.csv` | Resumen CSV de artículos activos, agrupados por ubicación normalizada; incluye los recuentos de stock CRUD cero, stock de eventos cero y artículos sin mínimo, y admite `sort` (`location`, `items`, `crud`, `stock`, `zero-stock`, `crud-zero`, `minimum`, `no-minimum`, `restock` o `differences`) |
| `GET` | `/api/items/template.csv` | Descargar plantilla CSV para importar artículos |
| `POST` | `/api/items/import.csv/preview` | Validar hasta 500 artículos sin escribirlos; devuelve un resumen con totales exactos, columnas desconocidas y una muestra de hasta cinco filas |
| `POST` | `/api/items/import.csv` | Importar hasta 500 artículos y 10.000 filas desde CSV UTF-8 (con o sin BOM, separado por coma o punto y coma; normaliza encabezados y devuelve `ignored_columns` para columnas desconocidas; máx. 1 MB), de forma atómica |
| `POST` | `/api/items` | Crear artículo: `{"sku":"CAFE-01","name":"Café","location":"A-01","minimum_stock":5}` |
| `POST` | `/api/demo/seed` | Crear un escenario de ejemplo; solo funciona con el catálogo vacío |
| `GET` | `/api/events` | Página de 50 eventos por defecto; admite `item_id`, `type`, `direction=in|out`, `q`, `from`, `to`, `limit` (máx. 100) y `before_id`; devuelve cursor, total global y coincidencias filtradas. `in` incluye entradas y ajustes positivos; `out`, consumos y ajustes negativos. La interfaz permite elegir 25, 50 o 100 y muestra cuántos están cargados del total coincidente |
| `GET` | `/api/events/{event_id}` | Consultar un evento por UUID, incluidos los saldos anterior y posterior y los UUID de sus eventos vecinos del mismo artículo |
| `GET` | `/api/events/export.csv` | Exportar el historial, opcionalmente filtrado con `item_id`, `type`, `direction=in|out`, `q`, `from` y `to` |
| `POST` | `/api/items/{id}/movements` | Entrada o consumo con `type`, `quantity` y `reason` |
| `POST` | `/api/items/{id}/corrections` | Ajuste con `target_stock` y `reason` |
| `PATCH` | `/api/crud/items/{id}/stock` | Sobrescribir el stock CRUD con `stock`; acepta `expected_stock` para detectar cambios concurrentes |
| `PATCH` | `/api/items/{id}/minimum-stock` | Actualizar el mínimo con `minimum_stock`; acepta `expected_minimum_stock` para detectar cambios concurrentes |
| `PATCH` | `/api/items/{id}/location` | Actualizar la ubicación con `location`; acepta `expected_location` para detectar cambios concurrentes |
| `PATCH` | `/api/items/{id}/details` | Actualizar código y nombre con `sku` y `name`; acepta `expected_sku` y `expected_name` para detectar cambios concurrentes, y rechaza códigos duplicados ignorando mayúsculas y tildes |
| `PATCH` | `/api/items/{id}/archive` | Archivar o restaurar con `archived`; acepta `expected_archived` para detectar cambios concurrentes |
| `POST` | `/api/projection/rebuild` | Reconstruir todos los stocks; opcional `item_id`. Rechaza historiales con versiones fuera de secuencia, que requieren reparar el registro antes de recalcular |

Ejemplo de entrada o consumo:

```json
{"type":"CONSUMPTION","quantity":2,"reason":"Uso en preparación","event_id":"079941f8-8938-4599-a9a2-42f384048d38","expected_version":3}
```

Ejemplo de corrección: `{"target_stock": 8, "reason":"Recuento físico", "event_id":"079941f8-8938-4599-a9a2-42f384048d38"}`.

Los tipos de evento son `RECEIPT`, `CONSUMPTION` y `ADJUSTMENT`. El ajuste guarda una cantidad firmada y el objetivo indicado, para que los reintentos de una corrección también sean idempotentes. Una operación nueva responde `201`; repetirla con la misma clave y datos responde `200` con el evento original. El servidor normaliza el UUID, así que las diferencias entre mayúsculas y minúsculas no crean claves distintas. `version` es la secuencia del artículo y aumenta con cada evento; `schema_version` identifica el formato del evento y actualmente vale `1`. `event_id` puede ser un UUID generado por el cliente; si se omite, el servidor genera uno.

El código y el nombre del artículo se pueden corregir desde **Editar** en el catálogo. El botón **Historial** de cada fila abre los movimientos de ese artículo y conserva los demás filtros activos. El parámetro `q` del historial busca texto en el código, nombre y ubicación guardados al registrar el evento, además del motivo, tipo e identificador UUID; ignora mayúsculas y tildes y admite hasta 120 caracteres. Desde el historial puedes abrir el detalle de cada movimiento y copiar su UUID desde la lista o el propio detalle; puedes copiar un enlace directo desde la lista o el detalle; al abrirlo, la aplicación muestra ese movimiento. Desde el detalle puedes recorrer los movimientos más recientes y cargar páginas anteriores para seguir hacia los más antiguos; si abres un evento fuera de la lista cargada, también puedes recorrer los eventos vecinos de su artículo; la URL sigue el movimiento abierto para que puedas recargarlo o compartirlo. Atrás y Adelante recorren los eventos consultados; las flechas izquierda y derecha navegan entre movimientos; cerrar el diálogo vuelve al punto donde empezó la revisión. Las horas de la lista y el detalle se muestran en UTC. `from` y `to` aceptan fechas inclusivas con formato `AAAA-MM-DD` en UTC. La interfaz incluye accesos rápidos para hoy y los últimos 7 o 30 días, calculados en UTC. Cambiar después los datos del artículo no altera las etiquetas históricas. Al migrar una base anterior, los eventos existentes reciben como snapshot los datos actuales del catálogo, porque la base antigua no conservaba esos valores.

En el CSV, `item_id` identifica de forma estable el artículo, mientras `codigo`, `articulo` y `ubicacion_registrada` son las etiquetas que tenía al registrarse el evento. `cantidad` conserva el valor del movimiento y `variacion_stock` indica el cambio firmado que se aplica al saldo (el consumo es negativo). `saldo_anterior` y `saldo_posterior` muestran el resultado de reproducir cada evento. La exportación incluye todos los eventos, aunque el historial de pantalla se cargue por páginas.

En la comparación de existencias, `diferencia_crud_menos_eventos` es `stock_crud - stock_eventos`; un valor positivo significa que el CRUD muestra más unidades.

## Estructura

- `app.py`: servidor HTTP, API, reglas de dominio y persistencia SQLite.
- `backup_database.py` y `restore_backup.py`: creación, validación y recuperación local de copias SQLite.
- `static/`: interfaz web sin compilación ni dependencias JavaScript.
- `data/`: base local creada al arrancar (ignorada por Git).

La proyección actual se actualiza en la misma transacción que el evento. Su reconstrucción lee el registro ordenado y reemplaza la proyección conservando la versión más alta guardada. Triggers de SQLite impiden actualizar o borrar eventos. La auditoría comprueba que el saldo nunca sea negativo, que cantidades y objetivos respeten el rango seguro y que coincidan con el tipo de evento; si el historial contiene datos que impiden reproducirlo con seguridad, se bloquea la reconstrucción. Las versiones fuera de secuencia y otros eventos incoherentes se informan aparte de las divergencias de proyección; el registro inmutable requiere reparación manual y reconstruir la proyección no corrige esos eventos. La tabla CRUD usa una columna independiente y no genera eventos, para que la comparación muestre claramente lo que se pierde al sobrescribir el valor.

La comparación de consultas, garantías y costes está en [`docs/comparacion.md`](docs/comparacion.md).

El resumen de lo implementado y las tareas pendientes está en [`docs/estado-proyecto.md`](docs/estado-proyecto.md).

## Alcance del prototipo

Un almacén, cantidades enteras, catálogo pequeño y persistencia local. No incluye autenticación, múltiples almacenes, borrado de artículos, contabilidad ni mensajería distribuida.
