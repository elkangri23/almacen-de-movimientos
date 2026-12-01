# Almacén de movimientos

## De qué va

Un inventario pequeño donde el stock no se cambia editando una cifra directamente. Se registran entradas, consumos y correcciones; el estado actual se obtiene reconstruyendo esos movimientos.

La demo servirá para estudiar *event sourcing* con un dominio fácil de entender y para compararlo con una tabla CRUD tradicional.

## Objetivo

Construir un almacén cuyo historial de eventos permita reconstruir el stock actual, consultar cómo se llegó a él y corregir errores sin borrar lo ocurrido.

## Qué queremos aprender

- Representar hechos del dominio como eventos inmutables.
- Aplicar eventos en orden para reconstruir el estado (*replay*).
- Crear proyecciones de lectura separadas del registro de escritura.
- Corregir mediante eventos compensatorios en vez de reescribir el historial.
- Entender versionado, orden e idempotencia al registrar movimientos.
- Comparar las consultas y complejidad con un CRUD tradicional.
- Distinguir *event sourcing* del patrón *outbox*, aunque puedan combinarse.

## Concepto que probaremos

Cada movimiento queda registrado con tipo, artículo, cantidad, fecha y motivo. El stock actual se deriva sumando entradas y restando salidas. Una corrección crea un evento adicional que explica el ajuste; no desaparece el movimiento original. La vista del inventario es una proyección reconstruible.

## Cómo la desarrollaríamos

1. **Versión de referencia CRUD.** Implementar un inventario mínimo con stock editable y anotar qué historial se pierde.
2. **Registro de eventos.** Definir eventos de entrada, consumo y ajuste y guardarlos de forma append-only.
3. **Proyección de stock.** Calcular el estado actual reproduciendo los movimientos y mostrar su historial.
4. **Correcciones y reconstrucción.** Añadir ajustes compensatorios y una acción para regenerar la proyección desde cero.
5. **Casos límite.** Probar movimientos duplicados, orden, artículos inexistentes y stock negativo.
6. **Comparación.** Documentar qué consultas son sencillas o difíciles en ambos modelos y cuándo no convendría usar event sourcing.

## Alcance inicial

- Un almacén, pocos artículos y tres tipos de movimiento.
- Listado de movimientos con fecha y motivo.
- Vista de stock actual e historial por artículo.
- Proyección que se pueda reconstruir desde el registro.

## Tecnologías candidatas

Una API sencilla y una base de datos relacional bastan. El foco es el modelo y las garantías, no una plataforma de eventos externa. Se puede añadir una interfaz web mínima para comparar la vista actual y el historial.

## Terminado cuando

Se puede reconstruir el stock únicamente desde los eventos guardados, las correcciones mantienen visible el historial y la demo permite comparar este modelo con el CRUD de referencia.

## Fuera del primer prototipo

Contabilidad, múltiples almacenes complejos, particionado, CQRS distribuido y un bus de eventos externo. Se mantendrá como una aplicación de aprendizaje pequeña.
