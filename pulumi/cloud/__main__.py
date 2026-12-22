"""Etap 6c (#497): program Pulumi wdrażający golden image WLB.

Jeden program, zachowanie zależne od stacka (`ci/cloud_stack.py:STACKS`):

- `aws-emu` — konfiguracja docelowej chmury AWS na emulatorze (moto; LocalStack z tokenem przez ten
  sam endpoint): rejestracja obrazu, sieć, reguły zapory wyprowadzone z `lab.env`, instancja z
  user-data. Dowód poprawności konfiguracji za $0 — emulator NIE bootuje qcow2.
- `libvirt` — realny boot qcow2 na własnym KVM (pula libvirt + `virt-install` przez
  `pulumi_command`; bridge `terraform-provider-libvirt` świadomie pominięty w spike'u, #497 pkt 1).

Wejście z `ci/cloud-6c.sh` przez zmienne środowiskowe (WLB_CLOUD_*); user-data jest już
zwalidowany kontraktem (`ci/cloud_stack.py render`).
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import pulumi

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "ci"))
import cloud_stack as cs  # noqa: E402 — moduł kontraktu z ci/, wspólny z testami etapu 4

STACK = cs.validate_stack(pulumi.get_stack())
RUN_ID = os.environ.get("WLB_CLOUD_RUN_ID", "wlb-6c-local")
USER_DATA = Path(os.environ["WLB_CLOUD_USER_DATA"]).read_text(encoding="utf-8")
LAB = cs.labenv_values(USER_DATA)
IMAGE = os.environ.get("WLB_CLOUD_IMAGE", "")
TAGS = {"Name": RUN_ID, "wlb:stage": "6c", "wlb:issue": "497", "wlb:image": Path(IMAGE).name or "brak"}


def sha256(text: str | None) -> str | None:
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else None


def egress_rules(value: str) -> list[tuple[str, int]]:
    """`EGRESS_ALLOW="10.20.0.10:3128 10.30.0.5:5432"` -> [(CIDR, port)] dla reguł wyjścia."""
    rules = []
    for item in value.split():
        address, _, port = item.rpartition(":")
        rules.append((address if "/" in address else f"{address}/32", int(port)))
    return rules


def aws_emu() -> None:
    import pulumi_aws as aws

    endpoint = os.environ.get("WLB_CLOUD_AWS_ENDPOINT", "http://127.0.0.1:5000")
    cs.refuse_production(endpoint)
    provider = aws.Provider(
        "emu",
        region="eu-central-1",
        # atrapy wymagane przez SDK; emulator ich nie sprawdza, realne creds nigdy nie trafiają do 6c
        access_key="test",
        secret_key="test",  # noqa: S106  # nosec B106
        skip_credentials_validation=True,
        skip_requesting_account_id=True,
        skip_metadata_api_check=True,
        s3_use_path_style=True,
        endpoints=[aws.ProviderEndpointArgs(ec2=endpoint, sts=endpoint, iam=endpoint, s3=endpoint)],
    )
    opts = pulumi.ResourceOptions(provider=provider)

    vpc = aws.ec2.Vpc("lab", cidr_block="10.60.0.0/16", tags=TAGS, opts=opts)
    subnet = aws.ec2.Subnet("lab", vpc_id=vpc.id, cidr_block="10.60.1.0/24", tags=TAGS, opts=opts)

    # Zapora chmury = ta sama polityka co nftables w obrazie (lab.env), obrona w głębi.
    ingress = [
        aws.ec2.SecurityGroupIngressArgs(protocol="tcp", from_port=22, to_port=22, cidr_blocks=[LAB["ADMIN_SSH_CIDR"]]),
        *[
            aws.ec2.SecurityGroupIngressArgs(
                protocol="tcp", from_port=port, to_port=port, cidr_blocks=[LAB["HUB_ALLOWED_CIDR"]]
            )
            for port in (80, 443)
        ],
    ]
    egress = [
        aws.ec2.SecurityGroupEgressArgs(protocol="tcp", from_port=port, to_port=port, cidr_blocks=[cidr])
        for cidr, port in egress_rules(LAB.get("EGRESS_ALLOW", ""))
    ]
    group = aws.ec2.SecurityGroup(
        "lab",
        vpc_id=vpc.id,
        ingress=ingress,
        egress=egress,
        tags=TAGS,
        opts=opts,
        description="WLB 6c: SSH z sieci admina, hub z portalu, wyjscie tylko EGRESS_ALLOW",
    )

    # Rejestracja obrazu: wolumen -> snapshot -> AMI. Na prawdziwym AWS snapshot pochodzi z importu
    # qcow2 (S3 + ImportSnapshot); emulator modeluje tylko metadane, bez danych dysku.
    root_gb = int(os.environ.get("WLB_CLOUD_ROOT_GB", "40"))
    volume = aws.ebs.Volume("obraz", availability_zone=subnet.availability_zone, size=root_gb, tags=TAGS, opts=opts)
    snapshot = aws.ebs.Snapshot("obraz", volume_id=volume.id, tags=TAGS, opts=opts)
    ami = aws.ec2.Ami(
        "obraz",
        name=RUN_ID,
        virtualization_type="hvm",
        root_device_name="/dev/xvda",
        ena_support=True,
        ebs_block_devices=[aws.ec2.AmiEbsBlockDeviceArgs(device_name="/dev/xvda", snapshot_id=snapshot.id)],
        tags=TAGS,
        opts=opts,
    )

    instance = aws.ec2.Instance(
        "lab",
        ami=ami.id,
        instance_type=os.environ.get("WLB_CLOUD_INSTANCE_TYPE", "t3.xlarge"),
        subnet_id=subnet.id,
        vpc_security_group_ids=[group.id],
        user_data=USER_DATA,
        user_data_replace_on_change=True,
        metadata_options=aws.ec2.InstanceMetadataOptionsArgs(http_tokens="required"),  # tylko IMDSv2
        # dysk roboczy /workspace jako drugi wolumen — jak w produkcji (system jednorazowy z obrazu)
        ebs_block_devices=[aws.ec2.InstanceEbsBlockDeviceArgs(device_name="/dev/sdb", volume_size=20)],
        tags=TAGS,
        opts=opts,
    )
    pulumi.export("instance_id", instance.id)
    pulumi.export("ami_id", ami.id)
    pulumi.export("security_group_id", group.id)
    pulumi.export("user_data_sha256", sha256(USER_DATA))
    pulumi.export("user_data_roundtrip_sha256", instance.user_data.apply(sha256))
    pulumi.export("ingress_ssh_cidr", LAB["ADMIN_SSH_CIDR"])


def libvirt() -> None:
    from pulumi_command import local

    uri = os.environ.get("WLB_CLOUD_LIBVIRT_URI", "qemu:///system")
    pool = os.environ.get("WLB_CLOUD_LIBVIRT_POOL", "wlb-ci")
    cs.refuse_production(uri, pool)
    environment = {
        "WLB_CLOUD_RUN_ID": RUN_ID,
        "WLB_CLOUD_IMAGE": IMAGE,
        "WLB_CLOUD_SEED": os.environ["WLB_CLOUD_SEED"],
        "WLB_CLOUD_LIBVIRT_URI": uri,
        "WLB_CLOUD_LIBVIRT_POOL": pool,
        "WLB_CLOUD_LIBVIRT_POOL_DIR": os.environ.get("WLB_CLOUD_LIBVIRT_POOL_DIR", "/var/lib/libvirt/images/wlb-ci"),
        "WLB_CLOUD_LIBVIRT_NETWORK": os.environ.get("WLB_CLOUD_LIBVIRT_NETWORK", "default"),
        "WLB_CLOUD_VM_MEMORY": os.environ.get("WLB_CLOUD_VM_MEMORY", "8192"),
        "WLB_CLOUD_VM_CPUS": os.environ.get("WLB_CLOUD_VM_CPUS", "4"),
    }
    domain = local.Command(
        "domena",
        create=f"bash {HERE / 'libvirt-up.sh'}",
        delete=f"bash {HERE / 'libvirt-down.sh'}",
        environment=environment,
        # nowy obraz albo inny user-data = nowa domena (replace), nie cicha zmiana działającej VM
        triggers=[IMAGE, sha256(USER_DATA)],
    )
    pulumi.export("domain", RUN_ID)
    pulumi.export("libvirt_uri", uri)
    pulumi.export("create_log", domain.stdout)
    pulumi.export("user_data_sha256", sha256(USER_DATA))


{"aws-emu": aws_emu, "libvirt": libvirt}[STACK]()
