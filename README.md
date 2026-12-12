# Almacén de movimientos

Aplicación web local para llevar el catálogo de un almacén y entender de dónde sale cada cifra de stock. Mantiene una referencia CRUD editable junto a un historial inmutable de entradas, consumos y ajustes; permite compararlos, conciliar recuentos físicos y trabajar con hojas CSV.

## Índice

- [Propósito y alcance](#propósito-y-alcance)
- [Funcionalidad](#funcionalidad)
- [Stack y decisiones de diseño](#stack-y-decisiones-de-diseño)
- [Instalación](#instalación)
- [Arranque y configuración](#arranque-y-configuración)
- [Comprobar el funcionamiento](#comprobar-el-funcionamiento)
- [Copias de seguridad y restauración](#copias-de-seguridad-y-restauración)
- [Guía detallada de uso](#guía-detallada-de-uso)
- [API](#api)
- [Arquitectura y datos](#arquitectura-y-datos)
- [Seguridad y límites conocidos](#seguridad-y-límites-conocidos)

## Propósito y alcance

El proyecto sirve para gestionar un almacén pequeño desde un solo equipo o una red local de confianza. Su objetivo principal es comparar dos formas de representar existencias:

- **Stock CRUD:** cifra actual que se puede sobrescribir. Es útil como referencia, pero no conserva quién la cambió, cuándo ni por qué.
- **Stock de eventos:** saldo derivado de movimientos registrados. Permite reconstruir la existencia y consultar el motivo y la secuencia de cada cambio.

La aplicación mantiene ambas cifras separadas para que las diferencias sean visibles. No sincroniza una con la otra de forma automática.

El alcance actual es **un almacén, cantidades enteras, catálogo pequeño y persistencia SQLite local**. Incluye catálogo, ubicaciones, mínimos, entradas, consumos, ajustes físicos, historial, conciliación, importación/exportación CSV y recuperación de copias.

No incluye autenticación ni permisos, múltiples almacenes, borrado de artículos o eventos, contabilidad ni mensajería distribuida. El servidor escucha en loopback por defecto; no debe exponerse a Internet ni a una red no confiable sin diseñar autenticación, HTTPS y despliegue apropiado.

## Funcionalidad

- **Catálogo:** alta y edición de código, nombre, ubicación, mínimo y stock CRUD; archivado reversible; SKU único sin distinguir mayúsculas ni tildes.
- **Movimientos:** registrar entradas, consumos y ajustes por recuento; vista previa del saldo; no se permiten saldos negativos; el historial guarda instantáneas de las etiquetas del artículo.
- **Comparación y reposición:** diferencias por artículo y totales, stock bajo, artículos sin mínimo, sin movimientos o con stock cero; filtros por ubicación y listas de reposición.
- **CSV:** plantilla de catálogo (con motivo opcional para el stock de apertura), previsualizaciones antes de importar y hojas de trabajo para recuentos, mínimos, ubicaciones y stock CRUD; exportación de inventario, historial, auditoría y resúmenes.
- **Historial:** búsqueda y filtros por artículo, tipo, dirección, texto y fechas UTC; paginación, detalle con saldo anterior/posterior, UUID, enlaces compartibles y navegación entre eventos.
- **Integridad:** auditoría de la proyección, exportación de incidencias y reconstrucción del stock derivado cuando el registro de eventos es reproducible.
- **Copias:** descarga desde la interfaz, creación verificada por comando mientras el servidor funciona, validación y restauración fuera de línea con preservación de la base previa.
- **Uso accesible:** navegación por teclado, foco visible, avisos de cambios sin guardar, actualización manual y al volver a una pestaña inactiva.

## Stack y decisiones de diseño

| Parte | Tecnología |
| --- | --- |
| Servidor y reglas de negocio | Python 3.10 o posterior, biblioteca estándar, `http.server` con `ThreadingHTTPServer` |
| Persistencia | SQLite, módulo `sqlite3` incluido con Python |
| Interfaz | HTML, CSS y JavaScript nativos, servidos desde `static/`; no requiere Node ni compilación |
| Pruebas | `unittest` de la biblioteca estándar; Selenium y Chrome son opcionales para el recorrido de navegador |

Decisiones principales:

1. El stock de eventos es el historial; `stock_projection` es una proyección reconstruible para leer el saldo actual con rapidez.
2. El stock CRUD permanece independiente. Cambiarlo no crea eventos; registrar movimientos no lo sobrescribe.
3. Los eventos se guardan dentro de una transacción SQLite junto con la actualización de la proyección. Triggers impiden editar o borrar eventos desde la base normal.
4. Cada evento tiene versión por artículo, UUID idempotente y snapshots de código, nombre y ubicación. Reintentar una misma operación no duplica el movimiento.
5. Se usan enteros seguros para JavaScript y se rechazan cantidades fuera de rango o saldos negativos.
6. Importaciones CSV se validan y previsualizan antes de confirmar; los lotes se aplican de forma atómica y comprueban que los datos de referencia no hayan cambiado.
7. Los artículos se archivan en vez de borrarse para conservar vínculos e historial.
8. La aplicación prioriza una instalación local sin servicios externos ni dependencias de ejecución. Esto simplifica el uso, pero no pretende ser una plataforma multiusuario de producción.

Para más contexto sobre CRUD, event sourcing, proyecciones y sus garantías, consulta [la comparación de modelos](docs/comparacion.md).

## Instalación

### Requisitos

- Python 3.10 o posterior.
- Git para clonar el repositorio.
- Un navegador moderno.
- No se necesitan paquetes externos para arrancar la aplicación.

### Clonar el proyecto

```powershell
git clone https://github.com/elkangri23/almacen-de-movimientos.git
cd almacen-de-movimientos
python --version
```

La base local se crea automáticamente al arrancar. Si quieres aislar la instalación de otras herramientas Python, puedes crear un entorno virtual (opcional):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

En Linux o macOS:

```sh
python3 -m venv .venv
. .venv/bin/activate
```

No ejecutes `pip install` para el servidor: no hay dependencias de producción. Selenium solo se instala si se desea ejecutar la prueba opcional del navegador.

## Arranque y configuración

Desde la carpeta del proyecto, ejecuta:

```powershell
python app.py
```

Abre <http://127.0.0.1:8000>. Detén el servidor con `Ctrl+C`. La base predeterminada es `data/inventory.db`; el directorio se crea al iniciar y está excluido de Git.

Se pueden definir estas variables de entorno antes del arranque:

| Variable | Predeterminado | Descripción |
| --- | --- | --- |
| `INVENTORY_HOST` | `127.0.0.1` | Dirección de escucha. Para IPv6 local usa `::1`. |
| `INVENTORY_PORT` | `8000` | Puerto entero entre `1` y `65535`. |
| `INVENTORY_DB` | `data/inventory.db` | Ruta del archivo SQLite. No puede estar vacía ni apuntar a un directorio. |

Ejemplo PowerShell:

```powershell
$env:INVENTORY_HOST = "127.0.0.1"
$env:INVENTORY_PORT = "8080"
$env:INVENTORY_DB = "C:\datos\almacen.db"
python app.py
```

Ejemplo Linux/macOS:

```sh
INVENTORY_HOST=127.0.0.1 INVENTORY_PORT=8080 INVENTORY_DB="$HOME/almacen.db" python3 app.py
```

El servidor comprueba `Host`, limita el tamaño de las peticiones y envía CSP y cabeceras de seguridad. Las direcciones comodín `0.0.0.0` y `::` aceptan conexiones de red y muestran un aviso: la aplicación no tiene autenticación. Úsalas solo después de resolver el acceso a la red.

## Comprobar el funcionamiento

### Pruebas automatizadas

Las pruebas estándar crean sus bases en directorios temporales; no modifican el almacén local:

```powershell
python -m unittest discover -s tests -v
```

La suite comprueba rutas HTTP, recursos estáticos, importación CSV, migraciones SQLite, restauración, informes de auditoría, concurrencia, idempotencia, versiones y reglas de stock.

La prueba opcional en navegador recorre alta y entrada desde la interfaz, filtros de ubicación, diferencias, mínimos y saldos, filtros del historial por tipo/dirección/periodo, y los atajos `/`, Escape y flechas para enfocar búsquedas, borrar consultas y navegar por el detalle. Requiere Google Chrome, Selenium y un ChromeDriver compatible:

```powershell
python -m pip install -r requirements-browser.txt
python -m unittest discover -s browser_tests -v
```

Si el controlador no está en `PATH`, define `SELENIUM_CHROMEDRIVER` con su ruta. La dependencia Selenium es solo de desarrollo y no se necesita para ejecutar el servidor.

### Prueba manual rápida sin tocar la base habitual

Arranca una instancia aislada en otra base para familiarizarte con el flujo sin mezclar datos reales:

```powershell
$env:INVENTORY_DB = "$env:TEMP\almacen-prueba-manual.db"
python app.py
```

En la interfaz, crea un artículo, registra una entrada, consulta su historial y verifica que el saldo de eventos aumentó. Registra un consumo y comprueba el nuevo saldo; registra después un ajuste indicando el recuento físico. Detén la instancia con `Ctrl+C`. Para volver a la base normal, cierra esa consola y abre otra sin `INVENTORY_DB` definido, o elimina la variable con `Remove-Item Env:INVENTORY_DB` antes de iniciar.

## Copias de seguridad y restauración

### Crear copias

La interfaz ofrece **Copia de seguridad SQLite**. El servidor genera una copia coherente con la API de backup de SQLite, comprueba su integridad antes de enviarla y devuelve el SHA-256 completo en la cabecera `X-Checksum-SHA256`. El nombre del archivo incluye los primeros 12 caracteres del hash.

También se puede crear una copia desde consola mientras el servidor sigue funcionando:

```powershell
python backup_database.py --output-dir "C:\copias\almacen"
```

El comando crea el directorio si hace falta, guarda un archivo con nombre único, verifica su integridad SQLite y calcula SHA-256. No sobrescribe copias previas. Programa el mismo comando en el Programador de tareas de Windows o en el planificador del sistema operativo y guarda las copias en otra unidad o ubicación protegida.

Para comprobar una descarga manual en PowerShell, compara el sufijo del archivo con el hash calculado:

```powershell
Get-FileHash "C:\copias\almacen\almacen-copia-*.sqlite" -Algorithm SHA256
```

Los primeros 12 caracteres de `Hash` deben coincidir con el sufijo del nombre. Para una revisión más completa antes de restaurar, usa el validador descrito abajo.

### Validar y restaurar

La restauración se hace fuera de línea. Detén el servidor y ejecuta los comandos desde la carpeta del proyecto. `--check` valida la integridad y el esquema, prepara migraciones en una copia temporal y audita el historial sin modificar la base configurada:

```powershell
$backup = "C:\copias\almacen\almacen-copia-20261212-120000-abcdef012345.sqlite"
python restore_backup.py --check $backup
python restore_backup.py --check $backup --report "C:\copias\informe-auditoria.json"
```

El informe JSON guarda el hash y las incidencias encontradas y no sobrescribe un archivo existente. Si la copia es válida, restaura con:

```powershell
python restore_backup.py $backup
```

La herramienta pide escribir `RESTAURAR`, preserva la base anterior y sus archivos auxiliares, y sustituye la base configurada en `INVENTORY_DB` (o `data/inventory.db`). Si ya hay un resguardo con ese nombre, el nuevo recibe un número en el sufijo. Mantén el servidor detenido durante todo el procedimiento y reinícialo al terminar.

Si solo está desfasada la proyección y los eventos son coherentes, se reconstruye en el archivo temporal. Si los propios eventos son incoherentes, la restauración normal se bloquea. `--allow-inconsistent` requiere una segunda confirmación y solo sirve para preservar una copia de investigación; no es una reparación ni permite seguir operando con seguridad. Si no existe copia íntegra, revisa la auditoría y acuerda un recuento físico y un procedimiento trazable antes de modificar eventos.

### Simulacro en una base separada

Antes de depender de una copia, se puede ensayar la restauración sin tocar el almacén habitual. Usa un archivo distinto para el destino del simulacro y otro para validar el resultado:

```powershell
$env:INVENTORY_DB = "$env:TEMP\almacen-restauracion-prueba.db"
python restore_backup.py "C:\copias\almacen\almacen-copia-20261212-120000-abcdef012345.sqlite"
$env:INVENTORY_DB = "$env:TEMP\almacen-restauracion-verificador.db"
python restore_backup.py --check "$env:TEMP\almacen-restauracion-prueba.db"
```

La segunda orden valida la base restaurada, incluida su auditoría. Conserva el archivo del simulacro hasta confirmar el resultado; después puedes retirarlo manualmente.

## Guía detallada de uso

1. Crea un artículo con su código y nombre. Los códigos no pueden repetirse aunque cambien las mayúsculas o las tildes. Si el diálogo tiene datos sin guardar, el navegador avisa antes de cerrar.
2. Edita directamente la cifra de la columna CRUD y sal del campo para sobrescribir el stock de referencia. Se avisa antes de cerrar si quedan cambios de ubicación, stock CRUD o mínimo sin guardar.
3. Registra entradas o consumos para actualizar el registro de eventos. El selector muestra primero el código SKU para localizar artículos al teclearlo, además del nombre y el stock de eventos actual; el formulario previsualiza el saldo resultante antes de guardar y avisa si intentas cerrar la página con un movimiento o ajuste pendiente.
4. Si el recuento físico difiere, indica el stock real en **Ajustar stock**. Se añade un evento `ADJUSTMENT` con la diferencia y el motivo.
5. Pulsa **Reconstruir proyección** para volver a calcular el stock desde todos los eventos guardados.

### Preparar el catálogo y cargar datos

En un almacén vacío, **Cargar ejemplo** crea tres artículos y varios movimientos para explorar la comparación desde el primer momento. Solo aparece mientras el catálogo está vacío; SQLite guarda el escenario completo en una sola transacción. Para cargar un catálogo, descarga **Plantilla CSV**, rellena `codigo` y `articulo` y, si hace falta, `ubicacion`, `stock_crud`, `stock_eventos`, `stock_minimo` y `motivo_stock_inicial`. Este último campo opcional define el motivo de la entrada de apertura cuando el stock de eventos inicial es mayor que cero; si se omite, se usa un motivo predeterminado. **Importar CSV** valida el archivo y muestra el resumen y las primeras filas antes de pedir confirmación; si una fila es inválida o un código ya existe, no modifica el catálogo. Tras crear o importar artículos, la vista vuelve al catálogo activo sin filtros para mostrarlos. El stock inicial de eventos se registra como una entrada de apertura.

### Panel, catálogo y filtros

El resumen compara el total de unidades activas según eventos y CRUD, muestra cuántos artículos tienen diferente stock entre ambos y cuántos están bajo el mínimo. La tarjeta **Stock bajo** muestra también las unidades totales que harían falta para alcanzar los mínimos configurados, sumadas sin perder precisión. Los totales se compactan para mostrarlos y conservan sus cifras exactas para el lector de pantalla y la ayuda emergente. La tarjeta **Artículos** vuelve al catálogo activo completo, limpia búsqueda y filtros y conserva el orden. Las tarjetas **Diferencias** y **Stock bajo** activan los filtros correspondientes y llevan al inventario. El botón **Limpiar filtros**, junto a los controles del inventario, restablece la búsqueda y los filtros, incluidas las vistas archivadas, sin cambiar el orden seleccionado. Pulsa `/` fuera de campos editables y diálogos para enfocar la búsqueda del inventario o la del historial cuando esa sección esté visible. El foco del teclado se marca de forma visible y la interfaz respeta la preferencia del sistema para reducir el movimiento. Cada artículo puede tener ubicación y stock mínimo, editables en la tabla; el mínimo `0` desactiva el aviso. Se marca para reposición cuando el stock de eventos es inferior al mínimo. La acción **Reponer** prepara una entrada por la diferencia hasta ese mínimo; revisa el movimiento y guárdalo desde el formulario. El botón **±** de cada fila selecciona el artículo y enfoca cantidad en el formulario de movimientos; usa el selector para elegir entrada o consumo. Al seleccionar un artículo en el formulario de movimiento o de ajuste, se muestra el stock actual de eventos y, si existe, su mínimo configurado; en **Ajustar stock**, el formulario explica además que debes introducir el recuento físico para calcular la diferencia. Archivar un artículo pide confirmación; puedes restaurarlo después y su historial se conserva. En la vista archivada se muestra la fecha UTC de archivo y se pueden ordenar los registros por los más recientes. La exportación de comparación incluye esa fecha en la columna `archivado_en_utc`. También puedes ordenar por la fecha UTC del último movimiento; los artículos sin movimientos aparecen al final. Al restaurarlo, la vista vuelve al catálogo activo sin filtros para mostrarlo. Los artículos archivados no admiten nuevas operaciones. En el inventario puedes buscar por nombre, código o ubicación; ordenar por nombre, código, ubicación, stock CRUD, stock de eventos y stock mínimo ascendente o descendente, stock bajo por mayor déficit, CRUD por encima de eventos, eventos por encima de CRUD, mayor diferencia absoluta, último movimiento o fecha de archivo; y filtrar diferencias, stock bajo, artículos sin mínimo configurado, sin stock de eventos o con stock CRUD en cero. El selector **Sentido de diferencia** limita el catálogo a los artículos cuyo stock CRUD supera al de eventos o viceversa, y ese criterio también se aplica a las exportaciones CSV y hojas de trabajo. La búsqueda ignora mayúsculas y tildes. El catálogo conserva sus filtros y orden, y el historial recuerda artículo, tipo, dirección, búsqueda, fechas y tamaño de página en el navegador.

### Ubicaciones y resúmenes

El orden **Ubicación A–Z** agrupa el catálogo por estantería y deja las ubicaciones vacías al final; la exportación CSV respeta el mismo orden.

El filtro **Ubicación** muestra por estantería el número de artículos y sus unidades según eventos; permite limitar el catálogo a una ubicación concreta o mostrar los artículos **Sin ubicación** para completar esos datos. Se combina con la búsqueda y el resto de filtros; la selección se conserva en este navegador y también se aplica a la exportación de comparación CSV. **Copiar enlace de esta vista** genera una URL que restaura la búsqueda, ubicación, filtros, orden y vista de archivados al abrirla y lleva directamente al inventario; los parámetros `inv_*` de la URL tienen prioridad sobre la vista guardada localmente.

El filtro **Sin movimientos** muestra cuántos artículos de la vista actual nunca han tenido eventos, permite localizarlos y se combina con búsqueda, diferencias, stock bajo, stock cero o archivados. También se aplica al CSV de comparación.

El filtro **Sin stock** muestra y exporta artículos cuyo saldo de eventos es cero; se puede combinar con ubicación, búsqueda y los demás filtros, y se aplica también a la hoja de recuento.

**Lista de stock cero CSV** descarga todos los artículos activos con saldo de eventos cero, ordenados por ubicación y código e incluyendo su stock CRUD, mínimo y fecha del último movimiento.

**Lista de stock CRUD cero CSV** descarga todos los artículos activos cuya referencia CRUD es cero, ordenados por ubicación y código e incluyendo el stock de eventos para compararlos.

**Lista sin mínimo CSV** descarga los artículos activos sin stock mínimo configurado, con sus stocks CRUD y de eventos y la fecha del último movimiento.

El filtro **Sin mínimo** localiza los artículos con `stock_minimo = 0`, para revisar los que no generan alertas de reposición; también se aplica a la comparación CSV y a la hoja de recuento.

### Movimientos, validaciones y accesibilidad

Los selectores de movimiento y ajuste muestran código, nombre, ubicación si existe y stocks de eventos y CRUD; marcan los artículos que están por debajo del mínimo.

Las vistas previas de movimientos y ajustes muestran la diferencia prevista entre CRUD y eventos; estas operaciones registran cambios en el historial sin modificar el stock CRUD.

La tabla agrupa los miles en stocks y diferencias para facilitar la lectura; los campos editables conservan valores numéricos directos.

La tarjeta **Diferencias** muestra el total de unidades por conciliar, sumando la magnitud de cada diferencia entre CRUD y eventos. La celda **Eventos** muestra la fecha del último movimiento; su ayuda y texto accesible incluyen la hora UTC completa o indican que aún no hay movimientos. La exportación **Comparación CSV** incluye `tiene_movimientos`, `ultimo_movimiento_utc` y `unidades_por_reponer`; esta última se calcula hasta el stock mínimo y vale `0` si no hay mínimo, ya se alcanzó o el artículo está archivado. Las exportaciones de datos incluyen la fecha y hora UTC en el nombre del archivo para distinguir las descargas sucesivas; **Plantilla CSV** conserva un nombre fijo.

Cuando hay artículos bajo el mínimo, **Lista de reposición CSV** muestra cuántos artículos y unidades incluirá y descarga todos los artículos activos bajo su mínimo, independientemente de los filtros del catálogo. Los ordena por déficit descendente e incluye `item_id` estable, ubicación y unidades por reponer. La casilla **Ver archivados** indica cuántos artículos hay y aparece después de archivar el primero.

**Ver resumen por ubicación** abre una tabla de existencias activas por estantería, con totales CRUD, eventos y stock mínimo, artículos con stock CRUD cero o stock de eventos cero, y artículos sin mínimo configurado, diferencia neta, artículos por conciliar y unidades por reponer. Ordena la tabla alfabéticamente, por cantidad de artículos, stocks CRUD y eventos, artículos con CRUD o eventos en cero, mínimo, artículos sin mínimo, reposición pendiente o diferencias; la selección se guarda en este navegador y se aplica a la descarga CSV. Pulsa una ubicación para filtrar el catálogo; pulsa los recuentos de diferencias, stock bajo, stock cero, CRUD cero o artículos sin mínimo para abrir esa estantería con el filtro correspondiente. **Resumen de ubicaciones CSV** incluye una fila final de total activo, compara ubicaciones sin distinguir mayúsculas ni tildes y deja los artículos sin ubicación al final.

### Recuentos y operaciones CSV por lotes

**Hoja de recuento CSV** descarga hasta 10.000 artículos activos por ubicación y código y respeta la búsqueda, la ubicación y los filtros de diferencias, stock bajo, sin mínimo, stock cero y artículos sin movimientos seleccionados. Incluye stock de eventos, versión y mínimo de referencia, además de columnas para el recuento físico y observaciones. Para catálogos más grandes, combina los filtros o descarga hojas por estantería. **Importar recuento CSV** muestra una vista previa del ajuste, el total de unidades por reponer y cuántos artículos de los recuentos nuevos quedarían bajo su mínimo; después registra en una sola transacción los ajustes necesarios. Las filas sin recuento se omiten, los cambios ya registrados no se duplican y se rechaza el lote si cambió el stock, el código o la ubicación desde que se descargó la hoja. Las importaciones CSV rechazan bytes que no formen UTF-8 válido, evitando procesar silenciosamente texto alterado.

**Hoja de mínimos CSV** descarga hasta 10.000 artículos activos y respeta búsqueda, ubicación y filtros seleccionados de diferencias, stock bajo, sin mínimo, stock cero y sin movimientos. Conserva el mínimo descargado como referencia; rellena `stock_minimo_nuevo` y deja en blanco las filas que no quieras modificar. **Importar mínimos CSV** previsualiza los cambios y los aplica juntos en una sola transacción. Las filas vacías se omiten; si cambió el artículo, el código, la ubicación o el mínimo desde que se descargó la hoja, se rechaza el lote completo.

**Hoja de ubicaciones CSV** descarga hasta 10.000 artículos activos y respeta búsqueda, ubicación y filtros seleccionados de diferencias, stock bajo, sin mínimo, stock cero y sin movimientos. Rellena `ubicacion_nueva` para mover artículos; las celdas vacías se omiten. Para quitar una ubicación, marca `limpiar_ubicacion` como `true`. La vista previa muestra el cambio y la importación actualiza todas las filas válidas en una transacción; si cambió el código o la ubicación desde que se descargó la hoja, se rechaza el lote completo.

**Hoja de stock CRUD CSV** permite sobrescribir por lote el stock de referencia, respetando búsqueda, ubicación y filtros seleccionados de diferencias, stock bajo, sin mínimo, stock cero y sin movimientos. Rellena `stock_crud_nuevo`; las filas sin valor se omiten. La vista previa compara el valor actual con el nuevo y la importación atómica comprueba también código y ubicación. Estos cambios actualizan la referencia CRUD y no generan movimientos ni alteran el stock de eventos.

### Actualización, conflictos e integridad

**Actualizar datos** vuelve a consultar inventario, proyección e historial conservando los filtros actuales; muestra la hora local de la última actualización o un error si no se pudo completar. Úsalo para ver cambios guardados desde otra sesión. Al regresar a la pestaña tras 30 segundos o más en segundo plano, se actualizan automáticamente si no hay diálogos, ediciones, operaciones pendientes ni otra actualización en curso.

Si la auditoría de la proyección detecta incidencias, el aviso permite abrir el detalle del primer movimiento con saldo negativo, versión incorrecta o datos incoherentes, y descargar el informe CSV completo con versiones, saldos e identificadores para revisar.

Cuando hay diferencias entre el stock CRUD y el de eventos, **Lista de conciliación CSV** muestra cuántos artículos y unidades incluirá y descarga esas discrepancias de artículos activos, ordenadas por magnitud descendente.

Las herramientas CSV también ofrecen listas separadas para artículos donde CRUD supera eventos y donde eventos supera CRUD, para revisar cada sentido de la diferencia por separado.

### Historial y búsqueda de movimientos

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
| `POST` | `/api/items/import.csv` | Importar hasta 500 artículos y 10.000 filas desde CSV UTF-8 (con o sin BOM, separado por coma o punto y coma; normaliza encabezados y devuelve `ignored_columns` para columnas desconocidas; máx. 1 MB), de forma atómica; `motivo_stock_inicial` opcional (máx. 240 caracteres) personaliza el motivo de la entrada inicial |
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

## Arquitectura y datos

El servidor sirve la interfaz estática y una API JSON/CSV desde el mismo origen. Las peticiones de lectura usan SQLite; las escrituras relevantes se ejecutan en transacciones. Si SQLite está ocupado, la API responde `503` con `Retry-After`; la interfaz reintenta una vez consultas GET y evita repetir escrituras automáticamente.

### Modelo de datos

- `items`: catálogo, metadatos, stock CRUD, mínimo y fecha de archivo.
- `stock_events`: registro inmutable de entradas, consumos y ajustes, con UUID, versión, motivo, fecha UTC y snapshots del artículo.
- `stock_projection`: saldo y versión actuales reconstruidos desde el registro. Se actualiza en la misma transacción que cada evento.

El orden canónico para reproducir los movimientos es el identificador creciente asignado por SQLite. `RECEIPT` suma, `CONSUMPTION` resta y `ADJUSTMENT` aplica la diferencia firmada hasta un stock contado. Las versiones crecen por artículo; el `schema_version` actual es `1`. El UUID sirve como clave idempotente.

Al iniciar, la aplicación aplica las migraciones necesarias de forma aditiva. En una base antigua que no guardaba snapshots, inicializa las etiquetas históricas con los datos actuales del artículo; a partir de entonces, cada movimiento conserva sus propias etiquetas.

Una reconstrucción de proyección corrige una proyección desfasada si los eventos siguen siendo coherentes. No modifica ni arregla eventos inválidos. Si el historial es incoherente, la interfaz muestra la auditoría y bloquea la reconstrucción insegura; se debe recuperar una copia íntegra o acordar una reparación trazable basada en un recuento físico.

### Estructura del repositorio

- `app.py`: servidor HTTP, API, validaciones, dominio, migraciones y persistencia.
- `static/`: interfaz HTML, JavaScript y hojas de estilo.
- `backup_database.py`: crear y verificar una copia SQLite sin detener el servidor.
- `restore_backup.py`: validar, auditar y restaurar copias fuera de línea.
- `tests/`: pruebas automáticas sin base de datos persistente.
- `browser_tests/`: recorrido opcional con Selenium.
- `docs/comparacion.md`: decisiones y diferencias entre CRUD y registro de eventos.
- `docs/estado-proyecto.md`: estado, límites conocidos y cobertura.

## Seguridad y límites conocidos

La configuración predeterminada enlaza solo a loopback, pero no hay usuarios, contraseñas ni permisos. No publiques el servidor en Internet ni lo uses como servicio multiusuario sin diseñar previamente autenticación, HTTPS, despliegue y operación de copias. SQLite y el servidor integrado son adecuados para el prototipo local, no sustituyen una plataforma de producción.

Los triggers protegen la inmutabilidad frente a escrituras normales a través de la aplicación; una persona con acceso al archivo SQLite puede alterar directamente datos o esquema. Protege el archivo y las copias con los permisos del sistema operativo.

Si no existe una copia íntegra y el registro de eventos está dañado, la recuperación requiere revisar la auditoría, contar físicamente y definir cómo registrar una corrección con trazabilidad. El software no borra ni reescribe eventos de manera automática.

Las cantidades son enteros (`0` a `9007199254740991` para saldos y mínimos). El prototipo asume un catálogo pequeño y un solo almacén. La cobertura opcional de navegador no incluye todos los filtros avanzados y caminos de teclado.

Si el historial no puede reconstruirse y no existe una copia íntegra, sigue el [procedimiento para preservar el registro y abrir una nueva línea temporal desde un recuento físico](docs/recuperacion-registro-corrupto.md). No edites ni borres eventos manualmente.

## Documentación relacionada

- [Comparación de CRUD y registro de eventos](docs/comparacion.md)
- [Recuperación sin copia íntegra](docs/recuperacion-registro-corrupto.md)
- [Estado del proyecto y pendientes](docs/estado-proyecto.md)
