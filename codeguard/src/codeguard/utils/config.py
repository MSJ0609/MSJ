"""Configuration loader — reads config.yaml with env-var interpolation."""

import os
import re
from pathlib import Path
from typing import Any, Optional

import yaml


def _interpolate_env(value: Any) -> Any:
    """Recursively interpolate $VAR and ${VAR} patterns in strings."""
    if isinstance(value, str):
        pattern = r"\$\{?(\w+)\}?"
        matches = re.findall(pattern, value)
        result = value
        for var_name in matches:
            env_val = os.environ.get(var_name, "")
            result = result.replace(f"${var_name}", env_val)
            result = result.replace(f"${{{var_name}}}", env_val)
        return result
    if isinstance(value, dict):
        return {k: _interpolate_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate_env(item) for item in value]
    return value


class Config:
    """Application configuration backed by a YAML file."""

    _instance: Optional["Config"] = None
    _data: dict[str, Any] = {}

    def __init__(self, config_path: Optional[str] = None):
        if config_path is None:
            config_path = self._default_path()
        self._path = Path(config_path)
        self._data = {}
        self.load()

    @staticmethod
    def _default_path() -> str:
        # Look for config.yaml in current directory and project root
        candidates = [
            Path.cwd() / "config.yaml",
            Path(__file__).resolve().parent.parent.parent.parent.parent / "config.yaml",
        ]
        for p in candidates:
            if p.exists():
                return str(p)
        return str(candidates[0])

    def load(self) -> None:
        if self._path.exists():
            with open(self._path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
            self._data = _interpolate_env(raw)

    @property
    def path(self) -> Path:
        return self._path

    def get(self, key: str, default: Any = None) -> Any:
        """Get a nested config value using dot notation, e.g. 'api.model'."""
        keys = key.split(".")
        node: Any = self._data
        for k in keys:
            if isinstance(node, dict):
                node = node.get(k)
                if node is None:
                    return default
            else:
                return default
        return node

    @property
    def data(self) -> dict[str, Any]:
        return self._data


# Global config instance (lazy init)
_config: Optional[Config] = None


def get_config(config_path: Optional[str] = None) -> Config:
    global _config
    if _config is None:
        _config = Config(config_path)
    return _config
