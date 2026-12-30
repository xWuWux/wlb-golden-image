"""Kontrakt jednostek systemd PostgreSQL i setupu klastra (#271/#406).

Blokery z review #406, które ten plik zamraża jako regresje:

* ``Requires=wlb-postgres-setup.service`` w drop-inie klastra — ``systemctl restart`` setupu
  zatrzymywał PostgreSQL (stop propaguje się przez ``Requires=``). Setup ma biec jako
  ``ExecStartPre`` (fail-closed), a nie jako wymagana jednostka.
* ``After=postgresql@...`` w path-unitcie — cykl ``paths.target -> path -> postgresql@ -> network.target
  -> wpa_supplicant -> basic.target -> paths.target`` usuwał path-unit z transakcji bootu, więc
  provisioning nie startował i ``.pgpass`` nie powstawał (run 46877046720). Kolejność ma zapewniać
  usługa, która nadal wymaga PostgreSQL.
* ``createcluster.conf`` bez ``add_include_dir = 'conf.d'`` — ``conf.d/50-wlb.conf`` był cicho
  ignorowany, bo rola nadpisywała domyślną konfigurację postgresql-common.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "ansible/roles/postgres/templates"
TASKS = ROOT / "ansible/roles/postgres/tasks/main.yml"
SETUP = ROOT / "ansible/roles/postgres/files/wlb-postgres-setup"

ENV = Environment(undefined=StrictUndefined, autoescape=False)  # noqa: S701 - config systemd, nie HTML
ENV.filters["dirname"] = lambda path: str(Path(path).parent)  # filtr Ansible używany w szablonach
VARS = {
    "wlb_pg_version": 16,
    "wlb_pg_data_dir": "/workspace/pgdata",
    "wlb_pg_memory_max": "1G",
    "wlb_pg_account_prefix": "jupyter-",
    "wlb_pg_role_connection_limit": 5,
    "wlb_pg_statement_timeout": "30min",
    "wlb_pg_idle_in_transaction_timeout": "10min",
    "wlb_pg_temp_file_limit": "2GB",
    "wlb_pg_work_mem": "16MB",
}


def render(name: str) -> str:
    return ENV.from_string((TEMPLATES / name).read_text()).render(**VARS)


def test_dropin_klastra_nie_wymaga_setupu_przez_requires():
    """Restart setupu nie może zatrzymywać PostgreSQL (#406 P1.2)."""
    unit = render("60-wlb.conf.j2")

    assert "Requires=wlb-postgres-setup.service" not in unit
    assert "Wants=wlb-postgres-setup.service" not in unit
    # Kolejność nadal jest wymuszona, a setup biegnie przed KAŻDYM startem klastra.
    assert "After=wlb-postgres-setup.service" in unit
    assert "ExecStartPre=/usr/local/sbin/wlb-postgres-setup" in unit
    # Fail-closed: bez setupu (np. brak stagingu) PG nie wstaje na pustym /var/lib.
    assert "ExecStartPre=-" not in unit


def test_path_unit_nie_tworzy_cyklu_z_postgresql():
    """Path-unit startuje w paths.target; After=postgresql@ tworzył cykl i usuwał jednostkę (#406)."""
    unit = render("wlb-postgres-provision.path.j2")
    unit_section = unit.split("[Path]", 1)[0]
    # Komentarze mogą opisywać cykl — sprawdzamy wyłącznie dyrektywy.
    directives = [
        line.strip() for line in unit_section.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]

    assert not any("postgresql@" in line for line in directives)
    assert not any(line.startswith(("After=", "Requires=", "Wants=")) for line in directives)
    # PathExistsGlob jest poziom-triggerowany: istniejące katalogi kont wyzwalają usługę w pętli,
    # aż systemd ubije path-unit przez start-limit-hit i przestanie łapać NOWE konta (run 47087756017).
    # Boot-time provisioning istniejących kont zapewnia enabled wlb-postgres-provision.service.
    assert "PathExistsGlob=" not in unit
    assert "PathChanged=/workspace" in unit
    assert "Unit=wlb-postgres-provision.service" in unit


def test_usluga_provisioningu_nadal_wymaga_dzialajacego_postgresql():
    """Kolejność przeniesiona z path-unitu do usługi: tu SQL musi działać (#406)."""
    unit = render("wlb-postgres-provision.service.j2")

    assert "After=postgresql@16-main.service" in unit
    assert "Requires=postgresql@16-main.service" in unit
    assert "ConditionPathExists=/workspace/pgdata/PG_VERSION" in unit


def test_usluga_provisioningu_przekazuje_limity_z_group_vars():
    """Limity roli i prefiks konta idą z ansible/group_vars/all.yml, nie tylko z domyślnych wartości w skrypcie."""
    group_vars = yaml.safe_load((ROOT / "ansible/group_vars/all.yml").read_text(encoding="utf-8"))
    rendered = ENV.from_string((TEMPLATES / "wlb-postgres-provision.service.j2").read_text()).render(**group_vars)

    expected = {
        "WLB_PG_ACCOUNT_PREFIX": group_vars["wlb_pg_account_prefix"],
        "WLB_PG_CONN_LIMIT": group_vars["wlb_pg_role_connection_limit"],
        "WLB_PG_STATEMENT_TIMEOUT": group_vars["wlb_pg_statement_timeout"],
        "WLB_PG_IDLE_TIMEOUT": group_vars["wlb_pg_idle_in_transaction_timeout"],
        "WLB_PG_TEMP_FILE_LIMIT": group_vars["wlb_pg_temp_file_limit"],
        "WLB_PG_WORK_MEM": group_vars["wlb_pg_work_mem"],
    }
    for env_name, value in expected.items():
        assert f'Environment="{env_name}={value}"' in rendered


def test_createcluster_conf_zachowuje_include_dir():
    """Rola nie może zgubić domyślnego ``add_include_dir`` z postgresql-common (#406 P1.1)."""
    tasks = yaml.safe_load(TASKS.read_text())
    createcluster = next(
        task["ansible.builtin.copy"]["content"]
        for task in tasks
        if task.get("ansible.builtin.copy", {}).get("dest") == "/etc/postgresql-common/createcluster.conf"
    )

    assert "create_main_cluster = false" in createcluster
    assert "add_include_dir = 'conf.d'" in createcluster


def test_setup_seeduje_konfiguracje_przed_adopcja_i_gwarantuje_include_dir():
    """Adopcja istniejącego datadir wymaga configu w PGDATA (move_conffile), a conf.d — wpisu."""
    script = SETUP.read_text()

    # Kolejność: seed przed pg_createcluster w gałęzi adopcji.
    adoption = script.split('if [[ -f "$PGDATA/PG_VERSION" ]]', 1)[1]
    assert adoption.index("seed_adoption_config") < adoption.index('pg_createcluster "$PGVER" main')
    assert "include_dir = 'conf.d'" in script
    assert "ensure_include_dir" in script
    # Bezpiecznik: nie podłączaj klastra wskazującego na inne dane.
    assert "data_directory" in script and "nie ruszam obcych danych" in script
