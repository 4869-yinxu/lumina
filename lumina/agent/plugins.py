from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

import yaml

logger = logging.getLogger("lumina")


class PluginManager:
    """加载插件目录下的插件：每个插件一个子目录，含 manifest.yaml + main.py。

    main.py 里定义一个 Plugin 类，含 register(registry, context)（可注册工具，
    context 里带 client/provider/scheduler 等运行时依赖），
    可选 async start() / async stop()。

    支持多个插件目录：内置插件（随项目分发）在前，用户插件（data/plugins）在后，
    同名时后者覆盖前者。
    """

    def __init__(self, plugin_dirs: list[str]):
        self.dirs = [Path(d) for d in plugin_dirs]
        for d in self.dirs:
            d.mkdir(parents=True, exist_ok=True)
        self.plugins: dict[str, dict] = {}

    def load(self, registry, context: dict | None = None) -> list[dict]:
        context = context or {}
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
                    # 注册进 sys.modules：定时任务的 callable 需要能被 pickle 反序列化时
                    # import 到（APScheduler 的 SQLAlchemyJobStore 会按模块名重建）。
                    sys.modules[f"lumina_plugin_{name}"] = mod
                    spec.loader.exec_module(mod)
                    cls = getattr(mod, "Plugin", None)
                    if cls is None:
                        logger.warning("plugin %s 无 Plugin 类", name)
                        continue
                    instance = cls()
                    instance.register(registry, context)
                    self.plugins[name] = {
                        "manifest": manifest, "instance": instance, "dir": sub,
                        "running": False,
                    }
                    logger.info("plugin %s loaded", name)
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

    async def start(self, name: str) -> dict:
        p = self.plugins.get(name)
        if not p:
            return {"error": f"插件 {name} 不存在"}
        start = getattr(p["instance"], "start", None)
        if start:
            await start()
        p["running"] = True
        return {"started": True, "name": name}

    async def stop(self, name: str) -> dict:
        p = self.plugins.get(name)
        if not p:
            return {"error": f"插件 {name} 不存在"}
        stop = getattr(p["instance"], "stop", None)
        if stop:
            await stop()
        p["running"] = False
        return {"stopped": True, "name": name}
