from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
from pathlib import Path

import yaml

logger = logging.getLogger("lumina")


class _PluginRegistryProxy:
    """为插件注册的所有 Tool 自动打上 `plugin_name` 标签，以便支持插件级原子启停与卸载。"""

    def __init__(self, registry, plugin_name: str, enabled: bool = True):
        self._registry = registry
        self._plugin_name = plugin_name
        self._enabled = enabled

    def add(self, tool) -> None:
        tool.plugin_name = self._plugin_name
        tool.enabled = self._enabled
        self._registry.add(tool)

    def __getattr__(self, item):
        return getattr(self._registry, item)


class PluginManager:
    """加载插件目录下的插件：每个插件一个子目录，含 manifest.yaml + main.py。"""

    def __init__(self, plugin_dirs: list[str], state_path: str | None = None):
        self.dirs = [Path(d) for d in plugin_dirs]
        for d in self.dirs:
            d.mkdir(parents=True, exist_ok=True)
        self._state_path = Path(state_path) if state_path else None
        self._disabled: set[str] = self._load_disabled()
        self.plugins: dict[str, dict] = {}
        self._registry = None
        self._scheduler = None

    def _load_disabled(self) -> set[str]:
        if self._state_path and self._state_path.exists():
            try:
                raw = json.loads(self._state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return set(raw.get("disabled") or [])
            except Exception:  # noqa: BLE001
                pass
        return set()

    def _save_disabled(self) -> None:
        if not self._state_path:
            return
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"disabled": sorted(self._disabled)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self._state_path)

    def load(self, registry, context: dict | None = None) -> list[dict]:
        context = context or {}
        self._registry = registry
        self._scheduler = context.get("scheduler")
        if self._state_path is None and context.get("data_dir"):
            self._state_path = Path(context["data_dir"]) / "plugins_state.json"
            self._disabled = self._load_disabled()

        for base in self.dirs:
            for sub in sorted(base.iterdir()):
                if not sub.is_dir():
                    continue
                manifest_file = sub / "manifest.yaml"
                main_file = sub / "main.py"
                if not main_file.exists():
                    continue
                try:
                    manifest = {}
                    if manifest_file.exists():
                        manifest = yaml.safe_load(manifest_file.read_text(encoding="utf-8")) or {}
                    name = manifest.get("name") or sub.name

                    spec = importlib.util.spec_from_file_location(
                        f"lumina_plugin_{name}", main_file
                    )
                    mod = importlib.util.module_from_spec(spec)
                    sys.modules[f"lumina_plugin_{name}"] = mod
                    spec.loader.exec_module(mod)
                    cls = getattr(mod, "Plugin", None)
                    if cls is None:
                        logger.warning("plugin %s 无 Plugin 类", name)
                        continue
                    is_enabled = name not in self._disabled
                    instance = cls()
                    proxy = _PluginRegistryProxy(registry, name, enabled=is_enabled)
                    instance.register(proxy, context)
                    self.plugins[name] = {
                        "manifest": manifest,
                        "instance": instance,
                        "dir": sub,
                        "running": is_enabled,
                    }
                    logger.info("plugin %s loaded (running=%s)", name, is_enabled)
                except Exception as e:  # noqa: BLE001
                    logger.warning("plugin %s load failed: %s", sub.name, e)
        return self.list_plugins()

    def list_plugins(self) -> list[dict]:
        return [
            {
                "name": name,
                "version": p["manifest"].get("version", ""),
                "description": p["manifest"].get("description", ""),
                "running": p.get("running", False),
            }
            for name, p in self.plugins.items()
        ]

    def sync_jobs(self) -> None:
        """在 scheduler.start() 之后同步已停用插件的持久化定时任务状态（防止重启复活）。"""
        for name in list(self._disabled):
            self._toggle_plugin_jobs(name, resume=False)

    def _toggle_plugin_jobs(self, name: str, resume: bool) -> None:
        if self._scheduler is None or not hasattr(self._scheduler, "scheduler"):
            return
        sched = self._scheduler.scheduler
        if not getattr(sched, "running", False):
            return
        for job in sched.get_jobs():
            mod_name = getattr(job.func, "__module__", "") or ""
            if mod_name == f"lumina_plugin_{name}" or job.id.startswith(f"{name}-"):
                try:
                    if resume:
                        sched.resume_job(job.id)
                    else:
                        sched.pause_job(job.id)
                except Exception:  # noqa: BLE001
                    pass

    async def start(self, name: str) -> dict:
        p = self.plugins.get(name)
        if not p:
            return {"error": f"插件 {name} 不存在"}
        start_fn = getattr(p["instance"], "start", None)
        if start_fn:
            await start_fn()
        if self._registry is not None:
            self._registry.set_plugin_enabled(name, True)
        self._toggle_plugin_jobs(name, resume=True)
        self._disabled.discard(name)
        self._save_disabled()
        p["running"] = True
        return {"started": True, "name": name}

    async def stop(self, name: str) -> dict:
        p = self.plugins.get(name)
        if not p:
            return {"error": f"插件 {name} 不存在"}
        stop_fn = getattr(p["instance"], "stop", None)
        if stop_fn:
            await stop_fn()
        if self._registry is not None:
            self._registry.set_plugin_enabled(name, False)
        self._toggle_plugin_jobs(name, resume=False)
        self._disabled.add(name)
        self._save_disabled()
        p["running"] = False
        return {"stopped": True, "name": name}
