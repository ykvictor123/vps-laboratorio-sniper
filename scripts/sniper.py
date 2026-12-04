#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Un unico intento de lanzamiento para vps-laboratorio (VM.Standard.A1.Flex).

Pensado para GitHub Actions:
  - Una sola llamada a la API por ejecucion.
  - Sin reintentos internos del SDK (NoneRetryStrategy).
  - Rota AD y tamano segun el numero de ejecucion:
    2 OCPU/12 GB en AD-1, AD-2, AD-3 y luego 1 OCPU/6 GB en AD-1, AD-2, AD-3.
  - Si ya existe la instancia, no lanza otra y avisa al workflow.
"""

import base64
import json
import os
import sys

import oci

TENANCY = os.environ["OCI_TENANCY_OCID"]
# Si la VCN esta en un compartimento hijo, definir OCI_COMPARTMENT_OCID.
COMPARTMENT = os.environ.get("OCI_COMPARTMENT_OCID", TENANCY)
REGION = os.environ.get("OCI_REGION", "us-phoenix-1")
SUBNET = os.environ["OCI_SUBNET_OCID"]
IMAGE = os.environ["OCI_IMAGE_OCID"]
ADS = [a.strip() for a in os.environ["OCI_ADS"].split(",") if a.strip()]
NAME = os.environ.get("INSTANCE_NAME", "vps-laboratorio")
# Planes a probar, en este orden. En Always Free la memoria se fija en 6 GB/OCPU,
# asi que 1:8 se redondearia a 1:6.
SHAPES = [
    tuple(float(v) for v in item.split(":"))
    for item in os.environ.get("OCI_SHAPES", "2:12,1:6").split(",") if item.strip()
]
OCPUS = float(os.environ.get("OCPUS", "2"))
MEMORY = float(os.environ.get("MEMORY_GB", "12"))


def summary(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%s=%s\n" % (name, value))


def fail(message, code=1):
    print(message)
    summary("**Error:** " + message)
    return code


def write_key():
    raw = base64.b64decode(os.environ["OCI_API_KEY_B64"]).decode("utf-8")
    base = os.environ.get("RUNNER_TEMP") or os.environ.get("TEMP") or "/tmp"
    path = os.path.join(base, "oci_api_key.pem")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(raw)
    os.chmod(path, 0o600)
    return path


def main():
    cfg = {
        "user": os.environ["OCI_USER_OCID"],
        "fingerprint": os.environ["OCI_FINGERPRINT"],
        "tenancy": TENANCY,
        "region": REGION,
        "key_file": write_key(),
    }
    passphrase = os.environ.get("OCI_KEY_PASSPHRASE")
    if passphrase:
        cfg["pass_phrase"] = passphrase

    with open("infra/ssh_key.pub", encoding="utf-8") as fh:
        ssh_key = fh.read().strip()
    with open("infra/cloud-init.yaml", "rb") as fh:
        user_data = base64.b64encode(fh.read()).decode("ascii")

    # Sin reintentos: un 500 "Out of host capacity" debe volver de inmediato.
    compute = oci.core.ComputeClient(cfg, retry_strategy=oci.retry.NoneRetryStrategy())

    try:
        instances = compute.list_instances(
            compartment_id=COMPARTMENT, display_name=NAME
        ).data
    except oci.exceptions.ServiceError as exc:
        return fail("No pude listar instancias: %s %s" % (exc.status, exc.message))

    alive = [
        i for i in instances
        if i.lifecycle_state not in ("TERMINATED", "TERMINATING")
    ]
    if alive:
        inst = alive[0]
        print("INSTANCE_EXISTS %s estado=%s" % (inst.id, inst.lifecycle_state))
        summary(
            "Ya existe `%s`: `%s` en estado **%s**. No se lanza otra."
            % (NAME, inst.id, inst.lifecycle_state)
        )
        # Evita que el workflow siga encadenando ejecuciones infinitamente.
        output("exists", "true")
        return 0

    run_number = int(os.environ.get("GITHUB_RUN_NUMBER", "0"))
    # Ciclo: primero las combinaciones grandes en los 3 AD, luego las pequenas.
    slot = run_number % (len(ADS) * len(SHAPES))
    ad = ADS[slot % len(ADS)]
    selected_ocpus, selected_memory = SHAPES[slot // len(ADS)]

    details = oci.core.models.LaunchInstanceDetails(
        availability_domain=ad,
        compartment_id=COMPARTMENT,
        display_name=NAME,
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=selected_ocpus, memory_in_gbs=selected_memory
        ),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            source_type="image", image_id=IMAGE
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=SUBNET,
            display_name=NAME,
            hostname_label=NAME,
            assign_public_ip=True,
        ),
        metadata={"ssh_authorized_keys": ssh_key, "user_data": user_data},
    )

    print("INTENTO ad=%s ocpus=%s mem=%s run=%s"
          % (ad, selected_ocpus, selected_memory, run_number))
    try:
        instance = compute.launch_instance(details).data
    except oci.exceptions.ServiceError as exc:
        text = "%s %s: %s" % (exc.status, exc.code, exc.message)
        low = text.lower()
        if "out of host capacity" in low or "outofhostcapacity" in low:
            print("SIN_CAPACIDAD %s" % ad)
            summary("Sin capacidad en `%s` con %s OCPU / %s GB (run %s). Siguiente ciclo."
                    % (ad, selected_ocpus, selected_memory, run_number))
            return 0
        if exc.status == 429 or "toomanyrequests" in low:
            print("RATE_LIMITED %s" % ad)
            summary("Rate limit (429) en `%s`. Siguiente ciclo." % ad)
            return 0
        if "limitexceeded" in low or "quota" in low:
            return fail("Limite de cuota: " + text)
        return fail("Fallo el lanzamiento: " + text)

    # OCI puede redondear la memoria en Always Free; guardamos lo que se creo.
    shape_cfg = instance.shape_config
    actual_ocpus = float(getattr(shape_cfg, "ocpus", selected_ocpus))
    actual_memory = float(getattr(shape_cfg, "memory_in_gbs", selected_memory))
    print("ACEPTADA %s estado=%s forma=%s OCPU / %s GB"
          % (instance.id, instance.lifecycle_state, actual_ocpus, actual_memory))
    summary(
        "**Instancia creada:** `%s` en `%s`. Esperando estado RUNNING..."
        % (instance.id, ad)
    )

    try:
        oci.wait_until(
            compute,
            compute.get_instance,
            instance.id,
            "lifecycle_state",
            "RUNNING",
            max_interval_seconds=10,
            max_wait_seconds=420,
        )
    except oci.exceptions.MaximumWaitTimeExceeded:
        summary(
            "La instancia `%s` no llego a RUNNING en 7 minutos. Revisar la consola."
            % instance.id
        )
        return 0

    vnet = oci.core.VirtualNetworkClient(cfg)
    attachments = compute.list_vnic_attachments(
        compartment_id=TENANCY, instance_id=instance.id
    ).data
    public_ip = None
    private_ip = None
    for att in attachments:
        vnic = vnet.get_vnic(att.vnic_id).data
        public_ip = vnic.public_ip or public_ip
        private_ip = vnic.private_ip or private_ip

    result = {
        "instance_id": instance.id,
        "availability_domain": ad,
        "shape": "VM.Standard.A1.Flex",
        "ocpus": actual_ocpus,
        "memory_gb": actual_memory,
        "public_ip": public_ip,
        "private_ip": private_ip,
        "state": "RUNNING",
    }
    with open("instance.json", "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)

    print("LISTA " + json.dumps(result, ensure_ascii=False))
    output("created", "true")
    output("instance_id", instance.id)
    output("public_ip", public_ip or "")
    output("shape", "%s OCPU / %s GB" % (actual_ocpus, actual_memory))
    summary(
        "\n".join(
            [
                "### Instancia creada",
                "",
                "- **OCID:** `%s`" % instance.id,
                "- **AD:** `%s`" % ad,
                "- **Forma:** `VM.Standard.A1.Flex` con %s OCPU / %s GB" % (actual_ocpus, actual_memory),
                "- **IP publica:** `%s`" % public_ip,
                "- **IP privada:** `%s`" % private_ip,
                "",
                "Importar a Terraform desde el PC:",
                "",
                "```powershell",
                "terraform import oci_core_instance.vps_laboratorio %s" % instance.id,
                "```",
            ]
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
