# sniper-a1

Reintenta la creación de `vps-laboratorio` — **VM.Standard.A1.Flex, 2 OCPU / 12 GB, Ubuntu 24.04 ARM64** — en Oracle Cloud `us-phoenix-1` mientras la región no tenga capacidad A1.

Este repositorio solo existe para el reintento. La infraestructura real (VCN, subred, reglas, Terraform) vive en el proyecto local.

## Cómo funciona

- GitHub Actions ejecuta `scripts/sniper.py` cada **15 minutos**.
- Cada ejecución hace **una sola** llamada `launch_instance`, sin reintentos internos del SDK.
- Rota `AD-1 → AD-2 → AD-3` según el número de ejecución.
- Si ya existe `vps-laboratorio`, no lanza otra instancia.
- Si OCI responde `Out of host capacity`, el job termina en verde y espera el siguiente ciclo.
- Si OCI responde `429 Too many requests`, termina y espera.
- Si crea la instancia, espera `RUNNING`, publica las IPs en el resumen del job y deja `instance.json` como artefacto.

## Secretos del repositorio

| Nombre | Contenido |
|---|---|
| `OCI_USER_OCID` | OCID del usuario `sniper-ci` |
| `OCI_FINGERPRINT` | Huella de la API key de ese usuario |
| `OCI_TENANCY_OCID` | OCID de la tenancy |
| `OCI_API_KEY_B64` | PEM privado en base64 (una sola línea) |
| `OCI_KEY_PASSPHRASE` | Passphrase del PEM |

## Permisos del usuario `sniper-ci`

- `manage instances` en la tenancy (necesario para lanzar; también permite terminar).
- `use volume-family` para el volumen de arranque.
- `use virtual-network-family` para conectar la VNIC a la subred existente.
- No puede modificar la VCN ni las reglas de seguridad.

`use instance-family` **no** alcanza para lanzar: OCI devuelve `404 NotAuthorizedOrNotFound`. Ya se probó.

Al terminar el objetivo, borrar el usuario `sniper-ci`, su grupo y su política deja la tenancy limpia.

## Seguridad

- La clave privada solo vive en GitHub Secrets; nunca se escribe en el repositorio.
- Los secretos no se exponen a forks ni a pull requests externos.
- Si el repositorio es público, el código y los OCIDs son visibles, pero no las credenciales.
- Al terminar el objetivo, se puede desactivar el workflow y borrar el repositorio.

## Después de crear la instancia

En el PC, desde `infra/`:

```powershell
terraform import oci_core_instance.vps_laboratorio <OCID>
terraform plan
```

Luego validar SSH, cloud-init y Always Free según `HANDOFF.md`.
