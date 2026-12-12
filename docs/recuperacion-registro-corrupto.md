# Recuperación cuando no hay una copia íntegra

## Qué consigue este procedimiento

Este procedimiento permite volver a operar con cantidades verificadas cuando el registro de movimientos no se puede reproducir y no hay una copia íntegra anterior. **No reconstruye ni repara el historial antiguo.** Conserva ese archivo como evidencia y crea una base nueva cuyo primer saldo procede de un recuento físico aprobado.

La línea temporal cambia: los UUID, versiones e identificadores de artículo nuevos empiezan en la base recuperada. El archivo antiguo conserva el historial previo para consulta forense. Si una obligación legal o contractual exige una cadena única de auditoría, no hagas el cambio sin aprobación de quien sea responsable de esos registros.

El procedimiento requiere una persona responsable del almacén, una persona que cuente o verifique y un identificador de incidente. No inventes cantidades ni deduzcas el recuento a partir de una proyección o un historial que ya se sabe incoherente.

## 1. Detener y preservar

1. Detén `app.py` y confirma que no quedan procesos usando la base.
2. No registres más operaciones en la base dañada.
3. Copia el archivo SQLite original y los auxiliares `-wal`, `-shm` y `-journal` que existan a una carpeta de cuarentena. No los renombres por separado ni sobrescribas una copia previa.
4. Conserva el original sin cambios. Calcula y guarda SHA-256 de cada archivo copiado junto con la fecha UTC, el equipo y el identificador de incidente.

Ejemplo PowerShell para crear una copia de resguardo byte a byte con los archivos auxiliares:

```powershell
$sourceDb = "C:\datos\almacen.db"
$incident = "INC-2026-001"
$quarantine = "C:\cuarentena\$incident"
New-Item -ItemType Directory -Path $quarantine
Copy-Item -LiteralPath $sourceDb -Destination $quarantine
foreach ($suffix in @("-wal", "-shm", "-journal")) {
    $sidecar = "$sourceDb$suffix"
    if (Test-Path -LiteralPath $sidecar) {
        Copy-Item -LiteralPath $sidecar -Destination $quarantine
    }
}
Get-ChildItem -LiteralPath $quarantine -File | Get-FileHash -Algorithm SHA256
```

Si `INVENTORY_DB` apunta a otra ruta, usa esa ruta como `$sourceDb`. Una copia de archivos preserva lo encontrado, pero no certifica que SQLite o los movimientos sean válidos.

## 2. Diagnosticar sin tocar la base original

Si SQLite puede leer la copia de cuarentena, solicita un informe de auditoría sobre esa copia. El archivo configurado como destino debe ser una ruta diferente de la copia fuente:

```powershell
$env:INVENTORY_DB = "$env:TEMP\almacen-auditoria-vacia.db"
python restore_backup.py --check "$quarantine\almacen.db" --report "$quarantine\auditoria.json"
```

El comando no cambia la base de cuarentena ni el destino; el informe identifica artículos, discrepancias de proyección, secuencias de versión, saldos negativos y semánticas de eventos inválidas. El código de salida `1` indica que la auditoría no quedó consistente. Si la comprobación de integridad SQLite falla y no se obtiene informe, conserva igualmente los archivos y usa solo la información que puedas verificar en fuentes independientes.

La opción `--allow-inconsistent` solo sirve para conservar una copia incoherente en una operación forense expresamente aprobada. No repara el registro y no es una base segura para reanudar las operaciones.

## 3. Hacer y aprobar el recuento físico

Prepara un manifiesto de recuperación firmado y una hoja CSV con **una fila por cada artículo que se vaya a reabrir**, incluidos los artículos cuyo recuento real sea cero. Usa el catálogo confiable más reciente para verificar código, nombre, ubicación e identificador anterior. Revisa duplicados y códigos que solo difieran en mayúsculas o tildes.

El manifiesto debe registrar al menos:

- identificador de incidente y SHA-256 de los archivos puestos en cuarentena;
- fecha y hora UTC del recuento, persona que contó y persona que verificó;
- identificador anterior del artículo, SKU, nombre y ubicación;
- cantidad física observada, observaciones y evidencia de diferencias o productos no identificados;
- aceptación de que la nueva base empieza una línea temporal de movimientos distinta.

No uses los campos `stock_eventos` o `stock_crud` de la base dañada como cantidad física. Registra el conteo real y haz que una segunda persona compruebe tanto las filas como los totales antes de importar.

Usa una plantilla con estas columnas:

```csv
codigo,articulo,ubicacion,stock_crud,stock_eventos,stock_minimo,motivo_stock_inicial
CAFE-01,Café en grano,A-01,12,12,5,"INC-2026-001; recuento 2026-12-12T10:30Z; cuenta Ana; verifica Luis"
TAZA-01,Taza cerámica,B-03,0,0,4,"INC-2026-001; recuento 2026-12-12T10:35Z; cuenta Ana; verifica Luis"
```

Sustituye los ejemplos por valores observados y aprobados. `stock_crud` y `stock_eventos` deben empezar con la misma cantidad física para que la comparación arranque conciliada. Conserva los mínimos solo si su fuente es confiable; si se desconocen, acuerda configurarlos después. `motivo_stock_inicial` acepta hasta 240 caracteres y se guarda como motivo de la entrada de apertura cuando el saldo es mayor que cero. Los recuentos cero no crean un evento porque un evento de cantidad cero no es válido; su evidencia queda en el manifiesto firmado y en el CSV archivado.

El importador admite un máximo de 500 artículos por lote y 1 MB por archivo. Para un catálogo mayor, divide el CSV en lotes de hasta 500 filas, guarda cada original y resultado de vista previa y no repitas SKU entre lotes.

## 4. Crear una base nueva

Elige una ruta nueva que no sea la base original ni la carpeta de cuarentena. Inicia la aplicación contra esa ruta:

```powershell
$env:INVENTORY_DB = "C:\datos\almacen-recuperado-INC-2026-001.db"
python app.py
```

En la interfaz, usa **Herramientas CSV → Plantilla CSV** si necesitas una plantilla limpia, prepara el archivo aprobado y usa **Importar CSV**. Revisa el resumen y las filas de muestra; confirma solo si los totales coinciden con el manifiesto. En lotes separados, espera la confirmación de cada lote y verifica sus cifras antes de continuar. No cargues el catálogo de ejemplo.

La importación crea un evento `RECEIPT` de apertura por cada artículo con cantidad positiva. Cada evento recibe como motivo `motivo_stock_inicial` y un snapshot del artículo. El CSV conserva también las filas con cero, que no producen evento.

## 5. Verificar y reanudar

Antes de volver a operar:

1. Compara los artículos y totales importados con el manifiesto y los CSV aprobados; explica y firma cualquier diferencia.
2. Confirma que la tarjeta **Proyección** indique **Al día** y que el catálogo nuevo no tenga alertas inesperadas.
3. Descarga una copia con `python backup_database.py --output-dir "C:\copias\almacen"` y compruébala con `python restore_backup.py --check <copia.sqlite>` usando una ruta `INVENTORY_DB` distinta.
4. Detén el servidor y documenta la ruta de la base nueva en el acceso directo o tarea que se usará para iniciarlo habitualmente. Verifica que la próxima ejecución abre esa ruta y no la base antigua.
5. Mantén el archivo original, auxiliares, informe de auditoría, manifiesto firmado, CSV importados y SHA-256 en cuarentena con permisos de solo lectura y la retención acordada.

No borres la base anterior al terminar. El archivo recuperado es una nueva línea temporal operativa, no una continuación matemática del registro incoherente. El historial anterior solo se consulta desde el conjunto preservado y el informe de incidente.
