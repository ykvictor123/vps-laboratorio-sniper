# sniper-a1

Reintenta la creación de **`vps-laboratorio`** — `VM.Standard.A1.Flex` (2 OCPU / 12 GB o, como último recurso, 1 OCPU / 6 GB), Ubuntu 24.04 ARM64 — en Oracle Cloud `us-phoenix-1` mientras la región no tenga capacidad A1.

Este repositorio solo existe para el reintento. La infraestructura real (VCN, subred, reglas, Terraform) vive en el PC.

## Cómo funciona

- `GitHub Actions` ejecuta `scripts/sniper.py` **3 veces por ciclo**, una por dominio de disponibilidad y en ráfaga. OCI solo acepta ~3 `LaunchInstance` cada 5 minutos; pedir más seguido devuelve `429 TooManyRequests` y alarga la penalización. Si alguno crea la instancia, el ciclo se corta enseguida.
- Hay **dos vías de disparo**:
  - `schedule`: cron `2,17,32,47 * * * *` (cada 15 min). Es la red de seguridad; GitHub puede retrasar el disparo unos minutos.
  - `workflow_dispatch`: manual o encadenado. Si no se creó la instancia, la propia ejecución lanza la siguiente tras **~5 min** más 0-45 s de jitter (20 s si se usa el input `test=true`), que es lo que tarda OCI en reponer el cupo de lanzamientos.
- Las ejecuciones del `schedule` **también encadenan** la siguiente: si un run muere por un fallo de infraestructura de GitHub, el siguiente disparo programado revive la cadena. `concurrency` garantiza que nunca haya dos intentos simultáneos.
- El plan rota **2 OCPU / 12 GB en AD-1, AD-2 y AD-3**, y después **1 OCPU / 6 GB en AD-1, AD-2 y AD-3**. Repite el ciclo hasta que se cree la instancia.
- En Always Free la memoria se fija en 6 GB por OCPU: un 1 OCPU / 8 GB se redondearía a 1 / 6 GB, por eso se usa 6 GB.
- Si se crea con 1 / 6 GB, el `instance.json` y el issue indican la forma real; en `HANDOFF.md` está cómo verificarla y qué hacer si quieres 2 / 12 GB.
- El SDK de OCI se usa con `NoneRetryStrategy`: un `Out of host capacity` vuelve de inmediato y no agota reintentos internos.
- Si ya existe `vps-laboratorio`, no se lanza otra: se avisa al workflow y el sniper se desactiva.
- `Out of host capacity` es el resultado normal: la ejecución termina en verde y espera al siguiente ciclo.
- Un `429 TooManyRequests` corta el ciclo y deja enfriar 10 min en vez de insistir, porque insistir alarga la penalización de OCI.
- Un fallo duro (cuota, permisos, bug del script) ahora sí marca la ejecución en rojo y deja 15 min de enfriamiento.
- Si se crea la instancia: se espera a `RUNNING` (máx. 7 min), se publican IP/OCID en el resumen, se genera el artefacto `instance.json`, se abre un **issue** de aviso y se desactiva el workflow.

> **Importante:** un run en verde **no** significa que se creó la instancia. Para saberlo, mira el issue `vps-laboratorio creada`, el resumen del job o el artefacto `instance`.

## Secretos del repositorio

| Nombre | Contenido |
| --- | --- |
| `OCI_USER_OCID` | OCID del usuario `sniper-ci` |
| `OCI_FINGERPRINT` | Huella de la API key de ese usuario |
| `OCI_TENANCY_OCID` | OCID de la tenancy |
| `OCI_API_KEY_B64` | PEM privado en base64 (una sola línea) |
| `OCI_KEY_PASSPHRASE` | Passphrase del PEM |

Opcional: `OCI_COMPARTMENT_OCID` si la VCN/subred están en un compartimento hijo (por defecto se usa la tenancy).

## Permisos del usuario `sniper-ci`

- `manage instances` en la tenancy (necesario para lanzar; también permite terminar).
- `use volume-family` para el volumen de arranque.
- `use virtual-network-family` para conectar la VNIC a la subred existente.
- No puede modificar la VCN ni las reglas de seguridad.

`use instance-family` **no** alcanza para lanzar: OCI devuelve `404 NotAuthorizedOrNotFound`. Ya se probó.

## Seguridad

- La clave privada solo vive en GitHub Secrets; nunca se escribe en el repositorio.
- Los secretos no se exponen a forks ni a pull requests externos.
- El repositorio es público: código, OCIDs de subred/imagen y nombres son visibles; las credenciales no.
- `cloud-init` permite SSH desde cualquier IP (`22/tcp`), sin contraseña, con clave pública, `fail2ban` y `PermitRootLogin no`.
- Si prefieres restringir el acceso, cambia la regla de `ufw` en `infra/cloud-init.yaml` **antes** de crear la instancia.

## Después de crear la instancia

Abre [`HANDOFF.md`](HANDOFF.md): contiene SSH, verificación de `cloud-init`, `terraform import`, comprobación Always Free y limpieza de `sniper-ci`.

Una vez terminado el objetivo: desactiva/elimina el workflow y borra el usuario, su grupo y su política para dejar la tenancy limpia.
