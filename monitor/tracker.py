"""
Tracker — Sentinel logging, snapshot, rollback, and backup index.

Singleton: only one Tracker per process regardless of how many modules import it.

Log files (RotatingFileHandler — 100 KB max, 3 backups each):
  logs/framework.log  — NeuralSpine internal machinery
  logs/Project.log    — surgery-level events (snapshots, rollbacks, fixes)

Backup labeling:
  backups/index.json  maps filename → {label, note, ts}
  create_snapshot(file, label, note) auto-indexes each backup.
  label_backup(filename, label, note) lets you relabel any checkpoint.
"""

import os
import shutil
import logging
import json
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime


class Tracker:
    """Singleton sentinel — one instance per Python process."""

    _instance = None

    def __new__(cls):
        if cls._instance is not None:
            return cls._instance
        cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self.spine_gate = ".spine_gate"
        try:
            self.project_root = self._resolve_root()
            self.log_dir      = self.project_root / "logs"
            self.backup_dir   = self.project_root / "backups"
            self.log_dir.mkdir(parents=True, exist_ok=True)
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            self.audit_path      = self.log_dir / "mutations.jsonl"
            self._framework_file = self.log_dir / "framework.log"
            self._project_file   = self.log_dir / "Project.log"
            self._setup_loggers()
            self.framework_log.info(
                "TRACKER: Sentinel online — framework.log | Project.log | error_dna.json"
            )
        except Exception as e:
            print(f"CRITICAL: Tracker safety layer failed: {e}")

    def _resolve_root(self) -> Path:
        env_root = os.environ.get("FLOW_PROJECT_ROOT")
        if env_root and Path(env_root).exists():
            return Path(env_root).resolve()
        return Path(__file__).resolve().parent.parent

    def _make_rotating_handler(self, log_file: Path, fmt: str) -> RotatingFileHandler:
        h = RotatingFileHandler(
            log_file, maxBytes=100_000, backupCount=3,
            mode="a", encoding="utf-8",
        )
        h.setFormatter(logging.Formatter(fmt))
        return h

    def _setup_loggers(self):
        fmt_fw  = "%(asctime)s [FRAMEWORK] %(levelname)s  %(message)s"
        fmt_prj = "%(asctime)s [SURGERY]   %(message)s"

        self.framework_log = logging.getLogger("FRAMEWORK")
        self.framework_log.setLevel(logging.DEBUG)
        self.framework_log.propagate = False
        if not self.framework_log.handlers:
            self.framework_log.addHandler(
                self._make_rotating_handler(self._framework_file, fmt_fw)
            )
            # Console: only ERROR+ to avoid flooding the terminal
            sh = logging.StreamHandler()
            sh.setLevel(logging.ERROR)
            sh.setFormatter(logging.Formatter(fmt_fw))
            self.framework_log.addHandler(sh)

        self.project_log = logging.getLogger("NEURAL_SPINE")
        self.project_log.setLevel(logging.INFO)
        self.project_log.propagate = False
        if not self.project_log.handlers:
            self.project_log.addHandler(
                self._make_rotating_handler(self._project_file, fmt_prj)
            )

    # ── Backup index ──────────────────────────────────────────────────────────

    @property
    def _index_path(self) -> Path:
        return self.backup_dir / "index.json"

    def _read_index(self) -> dict:
        try:
            return (json.loads(self._index_path.read_text(encoding="utf-8"))
                    if self._index_path.exists() else {})
        except Exception:
            return {}

    def _write_index(self, index: dict):
        try:
            self._index_path.write_text(json.dumps(index, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _index_backup(self, filename: str, label: str, note: str = ""):
        index = self._read_index()
        index[filename] = {"label": label, "note": note, "ts": datetime.now().isoformat()}
        self._write_index(index)

    def label_backup(self, filename: str, label: str, note: str = ""):
        """Publicly relabel an existing backup checkpoint."""
        self._index_backup(filename, label, note)
        self.project_log.info(f"LABEL: {filename} → '{label}'")

    def get_index(self) -> dict:
        return self._read_index()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def has_permission(self) -> bool:
        ok = (self.project_root / self.spine_gate).exists()
        if not ok:
            self.framework_log.error(
                f"PERMISSION DENIED: {self.spine_gate} not found in {self.project_root}"
            )
        return ok

    def create_snapshot(self, target_file: str, label: str = None, note: str = None) -> bool:
        target_path = self.project_root / target_file
        if not target_path.exists():
            self.framework_log.error(f"SNAPSHOT FAILED: '{target_file}' does not exist.")
            return False
        timestamp   = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"{target_path.stem}_{timestamp}{target_path.suffix}.bak"
        dest_path   = self.backup_dir / backup_name
        try:
            shutil.copy2(target_path, dest_path)
            self.project_log.info(f"SNAPSHOT: {dest_path.name}")
            self._index_backup(backup_name, label or "snapshot", note or "")
            return True
        except Exception as e:
            self.framework_log.error(f"SNAPSHOT FAILED: {e}")
            return False

    def rollback(self, target_file: str) -> bool:
        target_path = self.project_root / target_file
        try:
            backups = sorted(
                self.backup_dir.glob(f"{target_path.stem}_*{target_path.suffix}.bak")
            )
            if not backups:
                self.framework_log.error(f"ROLLBACK FAILED: No backups for '{target_file}'")
                return False
            shutil.copy2(backups[-1], target_path)
            self.project_log.warning(
                f"ROLLBACK: Restored '{target_file}' from {backups[-1].name}"
            )
            return True
        except Exception as e:
            self.framework_log.error(f"ROLLBACK FAILED: {e}")
            return False

    def log_mutation(self, file_path, rationale, success=True, error_summary=None):
        entry = {
            "ts":        datetime.now().isoformat(),
            "file":      str(file_path),
            "status":    "SUCCESS" if success else "FAILED",
            "rationale": rationale,
            "error":     str(error_summary) if error_summary else None,
        }
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


sentinel = Tracker()
