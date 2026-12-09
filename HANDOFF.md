# Handoff: vps-laboratorio

Checklist para ejecutar en el PC **después** de que el sniper cree la instancia.

## 1. Confirmar la creación

- Revisa el issue `vps-laboratorio creada` (abierto automáticamente por el workflow).
- O el artefacto `instance` de la ejecución: contiene `instance.json` con OCID, AD e IPs.
- El workflow `sniper-a1` ya quedó desactivado. Si vuelves a necesitarlo, reactívalo en *Actions → Workflows*.

## 1b. Comprobar la forma creada

`instance.json` trae `ocpus` y `memory_gb` **reales**. El sniper solo intenta **2 OCPU / 12 GB**; no genera instancias de 1 / 6 GB porque agrandarlas después no está garantizado. Si por cualquier motivo apareciera otra forma, verifícala antes de seguir.

## 2. Primer SSH

```powershell
ssh ubuntu@<IP_PUBLICA> -i <ruta-a-tu-clave-privada>
```

Si la IP pública no responde, comprueba la lista de VNICs en la consola de OCI: el workflow asigna una IP efímera al crear la instancia. Para una IP fija, reserva una y asígnatela después.

## 3. Verificar cloud-init y endurecimiento

Dentro de la instancia:

```bash
sudo cloud-init status
uname -m                    # debe decir aarch64
nproc                       # 2
free -h                     # ~12 GB
sudo ufw status verbose     # 22/tcp allow, resto deny
sudo systemctl is-active fail2ban chrony
cat /var/log/vps-hw.txt
cat /var/log/ufw-status.txt
```

Si `cloud-init status` no es `status: done`, revisa `/var/log/cloud-init-output.log`.

## 4. Importar a Terraform

Desde `infra/` en el PC:

```powershell
terraform import oci_core_instance.vps_laboratorio <OCID>
terraform plan
```

Ajusta el estado hasta que `terraform plan` no proponga cambios. Revisa sobre todo `assign_public_ip`, `subnet_id`, `shape_config` y la imagen.

## 5. Verificar Always Free

- Consola OCI → *Compute → Instances*: la instancia debe mostrar la etiqueta **Always Free eligible**.
- Forma `VM.Standard.A1.Flex` con 2 OCPU / 12 GB.
- Comprueba que el total de A1 de la tenancy no supera 4 OCPU / 24 GB.
- Revisa que no aparezcan cargos en *Billing*.

## 6. Limpieza del usuario temporal

Cuando ya no necesites el sniper:

1. Borra el usuario `sniper-ci` en *Identity & Security → Users*.
2. Borra su grupo y su política.
3. Desactiva o elimina el workflow y, si ya no lo necesitas, el repositorio `vps-laboratorio-sniper`.

La clave privada de la API key debía existir solo en GitHub Secrets; al borrar el repo, desaparece con él.
