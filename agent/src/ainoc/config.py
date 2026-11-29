"""Settings, read from environment variables (and agent/.env when present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _find_repo_root() -> Path:
    """AINOC_REPO_ROOT, else the nearest parent directory holding inventory/lab.yaml."""
    if env := os.environ.get("AINOC_REPO_ROOT"):
        return Path(env).resolve()
    for start in (Path.cwd(), Path(__file__).resolve().parent):
        for candidate in (start, *start.parents):
            if (candidate / "inventory" / "lab.yaml").is_file():
                return candidate
    raise RuntimeError("Cannot find the repo root (inventory/lab.yaml). Set AINOC_REPO_ROOT.")


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines; real environment variables win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    repo_root: Path
    inventory_path: Path
    lab_configs_dir: Path
    scenarios_path: Path
    syslog_dir: Path
    audit_log: Path
    results_dir: Path

    zabbix_url: str
    zabbix_user: str
    zabbix_password: str
    webhook_url: str

    netops_user: str
    netops_password: str
    netadmin_user: str
    netadmin_password: str

    model: str
    effort: str
    max_iterations: int

    slack_bot_token: str
    slack_app_token: str
    slack_channel: str
    correlation_window: float

    @property
    def slack_enabled(self) -> bool:
        return bool(self.slack_bot_token and self.slack_app_token and self.slack_channel)


def load_settings() -> Settings:
    root = _find_repo_root()
    _load_dotenv(root / "agent" / ".env")
    env = os.environ.get

    def path(name: str, default: Path) -> Path:
        return Path(env(name) or default)

    return Settings(
        repo_root=root,
        inventory_path=path("AINOC_INVENTORY", root / "inventory" / "lab.yaml"),
        lab_configs_dir=path("AINOC_LAB_CONFIGS", root / "lab" / "configs"),
        scenarios_path=path("AINOC_SCENARIOS", root / "faults" / "scenarios.yaml"),
        syslog_dir=path("AINOC_SYSLOG_DIR", root / "monitoring" / "data" / "syslog"),
        audit_log=path("AINOC_AUDIT_LOG", root / "agent" / "logs" / "audit.jsonl"),
        results_dir=path("AINOC_RESULTS_DIR", root / "results"),
        zabbix_url=env("ZABBIX_URL", "http://localhost:8080/api_jsonrpc.php"),
        zabbix_user=env("ZABBIX_USER", "Admin"),
        zabbix_password=env("ZABBIX_PASSWORD", "zabbix"),
        webhook_url=env("AINOC_WEBHOOK_URL", "http://172.20.30.110:8000/alert"),
        netops_user=env("NETOPS_USER", "netops"),
        netops_password=env("NETOPS_PASSWORD", "netops-lab"),
        netadmin_user=env("NETADMIN_USER", "netadmin"),
        netadmin_password=env("NETADMIN_PASSWORD", "netadmin-lab"),
        model=env("AINOC_MODEL", "claude-opus-5-5"),
        effort=env("AINOC_EFFORT", "high"),
        max_iterations=int(env("AINOC_MAX_ITERATIONS", "30")),
        slack_bot_token=env("SLACK_BOT_TOKEN", ""),
        slack_app_token=env("SLACK_APP_TOKEN", ""),
        slack_channel=env("SLACK_CHANNEL", ""),
        correlation_window=float(env("AINOC_CORRELATION_WINDOW", "45")),
    )
