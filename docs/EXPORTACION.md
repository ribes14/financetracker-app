# Formato de la exportación

**Settings → Export everything** descarga `financetracker-export-<fecha>.zip`, con todo lo que guarda la app y en formatos que se abren sin ella. Solo con la base propia (`STORAGE=sqlite`). Con Notion, los datos están en Notion.

| Archivo | Contenido |
|---|---|
| `README.txt` | Resumen de este documento, en inglés |
| `data.json` | Todas las tablas, tal como están en la base. **Es el que hay que usar para reconstruir los datos** |
| `csv/<tabla>.csv` | Las mismas filas, preparadas para una hoja de cálculo |
| `rules.json` | El archivo antiguo de reglas, si existe. Las reglas que cuentan están en las tablas `rules`, `people` y `settings` |

**Incluye** movimientos y transferencias (también los archivados), categorías, cuentas, operaciones de bolsa, historial, reglas aprendidas, formatos de banco, respuestas por persona, ajustes, importaciones y todas las líneas de los extractos.

**No incluye** la contraseña, la clave de inicio de sesión (`secret_key`), el token de Notion, los extractos sin importar ni las revisiones a medias.

> Tiene nombres, IBAN y textos del banco, también de otras personas. Guárdalo en un sitio privado.

**No es una copia de seguridad:** la app no puede volver a leerlo. Para eso está **Download a backup** ([README](../README.md#export-and-backups)).

## `data.json`

```json
{
  "format": "financetracker-export",
  "version": 1,
  "exported_at": "2026-12-25T10:15:00Z",
  "schema": 4,
  "tables": {
    "accounts": [{"id": "a1", "name": "Revolut", "opening_balance_minor": 10000}],
    "movements": [{"id": "m1", "kind": "expense", "date": "2026-01-02", "amount_minor": 1234, "from_account_id": "a1"}]
  },
  "balances": {"a1": 8766}
}
```

_Ejemplo inventado y recortado: cada fila lleva todas sus columnas._

- `version` es la de este formato. `schema`, la de la base: qué tablas y columnas hay está en [`migrations/`](../src/backend/ft/migrations), y qué significan, en [`DATABASE.md`](DATABASE.md).
- `*_minor`: céntimos, como número entero. `1234` son 12,34.
- `*_e8`: cienmillonésimas (participaciones y precios). `150000000` son 1,5.
- `date` y `time` son los del banco. Las columnas `*_at` van en UTC.
- `balances` es el saldo de cada cuenta en céntimos, para comprobar lo reconstruido.

## `csv/`

Un archivo por tabla, con UTF-8, comas y cabecera. Cambia respecto a `data.json`:

- Los importes llevan decimales y punto, y la columna pierde el final: `amount_minor` pasa a `amount`, y `shares_e8`, a `shares`.
- Junto al identificador de cada cuenta, categoría y activo hay una columna con su nombre: `from_account_id` y `from_account`.
- `accounts.csv` incluye el saldo (`balance`).
- Un hueco puede ser un valor vacío o que no existe. Si importa la diferencia, está en `data.json`.

Los textos salen exactamente como los dio el banco. Si alguno empieza por `=`, `+`, `-` o `@`, una hoja de cálculo podría tomarlo por una fórmula: al importar, marca esas columnas como texto.

## Reconstruir movimientos y saldos

Con `csv/movements.csv` y `csv/accounts.csv`:

1. Descarta las filas con `deleted_at`: están archivadas y no cuentan.
2. Cada movimiento resta `amount` de `from_account` y lo suma a `to_account`. Un gasto solo tiene origen, un ingreso solo destino, y una transferencia, los dos.
3. Saldo = `opening_balance` + entradas − salidas. Debe coincidir con `balance`.

Una devolución es un gasto con importe negativo en la categoría de la compra. `subtype` la distingue: `refund` si es de una tienda, `payback` si te paga otra persona.

[`test_export.py`](../src/backend/tests/test_export.py) hace esta cuenta usando solo los CSV, y monta otra base idéntica a partir de `data.json`.
