"""Автосохранение работы в «Редакторе плана».

Рядом с настройками проекта (``<корень>/plan_session/``) лежат два файла:

* ``session.plan.json`` — снимок плана в обычном формате ``plan_io``
  (объекты, слои с флагами, подложка);
* ``session.json`` — метаданные: путь к «настоящему» файлу плана (если его
  уже сохраняли), путь к исходному скану, признак «есть несохранённые
  изменения» и время.

Редактор пишет снимок после каждой правки, а при следующем открытии
предлагает продолжить с того места, где остановились.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

SESSION_VERSION = 1


def default_dir() -> str:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, "plan_session")


class PlanSession:
    def __init__(self, directory: str | None = None):
        self.directory = directory or default_dir()

    @property
    def plan_file(self) -> str:
        return os.path.join(self.directory, "session.plan.json")

    @property
    def meta_file(self) -> str:
        return os.path.join(self.directory, "session.json")

    def write(self, save_plan_fn, *, plan_path, source_image, dirty: bool,
              floor: int, objects: int) -> None:
        """save_plan_fn(path) — записывает снимок плана в указанный файл."""
        os.makedirs(self.directory, exist_ok=True)
        save_plan_fn(self.plan_file)
        meta = {
            "version": SESSION_VERSION,
            "plan_path": plan_path,
            "source_image": source_image,
            "dirty": bool(dirty),
            "floor": floor,
            "objects": objects,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
        }
        tmp = self.meta_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.meta_file)  # метаданные — последними: они «коммит»

    def read_meta(self) -> dict | None:
        """Метаданные последней сессии или None, если её нет / она битая."""
        try:
            with open(self.meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict) or meta.get("version") != SESSION_VERSION:
            return None
        if not os.path.exists(self.plan_file):
            return None
        return meta

    def clear(self) -> None:
        for path in (self.meta_file, self.plan_file):
            try:
                os.remove(path)
            except OSError:
                pass
