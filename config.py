"""读取长桥凭据。优先级: 环境变量 > 项目 config.yaml"""
import os
from pathlib import Path
from typing import Dict

CONFIG_PATH = Path(__file__).parent / "config.yaml"


def _parse_yaml_section(path: Path, section: str = "LONG_PORT") -> Dict[str, str]:
    if not path.exists():
        return {}
    data: Dict[str, str] = {}
    in_section = False
    for raw in path.read_text(errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw.startswith((" ", "\t")) and stripped.endswith(":"):
            in_section = stripped[:-1] == section
            continue
        if in_section and ":" in stripped:
            key, value = stripped.split(":", 1)
            data[key.strip()] = value.strip().strip("'\"")
    return data


def load_longport_config() -> Dict[str, str]:
    env = {
        "APP_KEY": os.environ.get("LONGPORT_APP_KEY", ""),
        "APP_SECRET": os.environ.get("LONGPORT_APP_SECRET", ""),
        "ACCESS_TOKEN": os.environ.get("LONGPORT_ACCESS_TOKEN", ""),
    }
    if env["APP_KEY"] and env["APP_SECRET"] and env["ACCESS_TOKEN"]:
        return env
    return _parse_yaml_section(CONFIG_PATH)


def create_longport_config():
    from longport.openapi import Config
    lp = load_longport_config()
    return Config(
        app_key=lp["APP_KEY"],
        app_secret=lp["APP_SECRET"],
        access_token=lp["ACCESS_TOKEN"],
    )
