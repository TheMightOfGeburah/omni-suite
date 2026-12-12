"""Optional cross-platform dark-themed PySide6 GUI Control Center (``omni-gui``).

PySide6 is strictly optional (``pip install "omni-suite[gui]"``).
Importing this module never crashes when PySide6 is absent; running ``main()``
without PySide6 prints installation guidance and exits with code 1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__, collaboration, mcp_profiles, token_reducer, token_telemetry

PYSIDE6_INSTALL_HINT = 'Install optional GUI support with: pip install "omni-suite[gui]"'

TAB_TITLES = (
    "1. MCP Profiles & Gateway",
    "2. BM25 Tool Finder & Live Prober",
    "3. Token Telemetry & Compressor",
    "4. Providers, Skills, Catalog & Guard",
)

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f141c;
    color: #e6edf3;
    font-family: "Segoe UI", "Inter", "SF Pro Text", sans-serif;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #263244;
    background-color: #131a24;
    border-radius: 6px;
}
QTabBar::tab {
    background-color: #161f2c;
    color: #9fb0c3;
    padding: 8px 14px;
    margin-right: 3px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    border: 1px solid #243041;
}
QTabBar::tab:selected {
    background-color: #1f2b3d;
    color: #ffffff;
    border-bottom-color: #1f2b3d;
    font-weight: 600;
}
QGroupBox {
    border: 1px solid #263244;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #7cc4fa;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QPushButton {
    background-color: #213248;
    color: #e6edf3;
    border: 1px solid #355070;
    border-radius: 5px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #2b4260;
}
QPushButton:pressed {
    background-color: #192638;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox {
    background-color: #0d1219;
    color: #e6edf3;
    border: 1px solid #2b3a4e;
    border-radius: 4px;
    padding: 5px 8px;
}
QTableWidget {
    background-color: #0d1219;
    alternate-background-color: #121a24;
    color: #e6edf3;
    gridline-color: #202c3d;
    border: 1px solid #263244;
    border-radius: 4px;
}
QHeaderView::section {
    background-color: #182230;
    color: #b7c7d9;
    padding: 5px 8px;
    border: none;
    border-bottom: 1px solid #2a394d;
    font-weight: 600;
}
QLabel#HeaderTitle {
    font-size: 16px;
    font-weight: 700;
    color: #f0f6fc;
}
QLabel#HeaderSub {
    font-size: 12px;
    color: #8b9db2;
}
"""


def _safe_list_starter_skills() -> List[Dict[str, Any]]:
    try:
        from . import starter_skills

        data = starter_skills.list_starter_skills()
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict) and isinstance(data.get("skills"), list):
            return [x for x in data["skills"] if isinstance(x, dict)]
    except Exception:
        return []
    return []


def _safe_verify_starter_skills() -> Dict[str, Any]:
    try:
        from . import starter_skills

        res = starter_skills.verify_skills_dir()
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "starter_skills unavailable"}


def _safe_load_guard_rules() -> List[Dict[str, Any]]:
    try:
        from . import guard

        rules = guard.load_rules()
        if isinstance(rules, list):
            return [r for r in rules if isinstance(r, dict)]
        if isinstance(rules, dict) and isinstance(rules.get("rules"), list):
            return [r for r in rules["rules"] if isinstance(r, dict)]
    except Exception:
        return []
    return []


def _safe_eval_guard_command(command: str) -> Dict[str, Any]:
    try:
        from . import guard

        res = guard.evaluate_command(command)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"allowed": True, "action": "unavailable", "matches": [], "error": str(exc)}
    return {"allowed": True, "action": "unavailable", "matches": []}


def _safe_list_catalog(query: str = "") -> List[Dict[str, Any]]:
    try:
        from . import catalog

        if query.strip():
            data = catalog.search_catalog(query.strip(), limit=30)
        else:
            data = catalog.list_catalog()
        if isinstance(data, list):
            return [e for e in data if isinstance(e, dict)]
        if isinstance(data, dict):
            for key in ("results", "entries", "items", "catalog"):
                if isinstance(data.get(key), list):
                    return [e for e in data[key] if isinstance(e, dict)]
    except Exception:
        return []
    return []


def _build_control_center_class() -> type:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMainWindow,
        QPlainTextEdit,
        QPushButton,
        QSplitter,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )

    class OmniSuiteControlCenter(QMainWindow):
        """Cross-platform 4-tab PySide6 control center for Omni Suite."""

        def __init__(
            self,
            *,
            config_path: Optional[str] = None,
            env_path: Optional[str] = None,
        ) -> None:
            super().__init__()
            self.config_path = config_path
            self.env_path = env_path
            self._last_state: Dict[str, Any] = {}

            self.setWindowTitle(f"Omni Suite Control Center v{__version__}")
            self.resize(1120, 760)
            self.setStyleSheet(DARK_STYLESHEET)

            central = QWidget(self)
            root_layout = QVBoxLayout(central)
            root_layout.setContentsMargins(12, 10, 12, 10)
            root_layout.setSpacing(8)

            # Header bar
            header = QHBoxLayout()
            title_box = QVBoxLayout()
            title_lbl = QLabel(f"Omni Suite Control Center  v{__version__}")
            title_lbl.setObjectName("HeaderTitle")
            self.subtitle_lbl = QLabel("Portable MCP Gateway, Token Optimizer, 10-Provider Router & Safety Guard")
            self.subtitle_lbl.setObjectName("HeaderSub")
            title_box.addWidget(title_lbl)
            title_box.addWidget(self.subtitle_lbl)
            header.addLayout(title_box, 1)

            self.refresh_all_btn = QPushButton("Refresh All")
            self.refresh_all_btn.clicked.connect(self.refresh_all)
            header.addWidget(self.refresh_all_btn)
            root_layout.addLayout(header)

            self.tabs = QTabWidget()
            self.tabs.addTab(self._build_tab_profiles(), TAB_TITLES[0])
            self.tabs.addTab(self._build_tab_finder_prober(), TAB_TITLES[1])
            self.tabs.addTab(self._build_tab_telemetry(), TAB_TITLES[2])
            self.tabs.addTab(self._build_tab_ecosystem(), TAB_TITLES[3])
            root_layout.addWidget(self.tabs, 1)

            self.setCentralWidget(central)

        # ------------------------------------------------------------------
        # Tab 1: MCP Profiles & Gateway
        # ------------------------------------------------------------------
        def _build_tab_profiles(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            status_group = QGroupBox("Active MCP Profile & Gateway")
            status_layout = QVBoxLayout(status_group)
            self.profile_status_lbl = QLabel("Loading profile status...")
            self.profile_status_lbl.setWordWrap(True)
            status_layout.addWidget(self.profile_status_lbl)

            controls = QHBoxLayout()
            controls.addWidget(QLabel("Base Profile:"))
            self.profile_combo = QComboBox()
            for key in mcp_profiles.BASE_PROFILES:
                self.profile_combo.addItem(key)
            controls.addWidget(self.profile_combo)

            self.compact_chk = QCheckBox("Compact 5-Tool Gateway")
            self.compact_chk.setChecked(True)
            controls.addWidget(self.compact_chk)

            est_btn = QPushButton("Estimate")
            est_btn.clicked.connect(self._on_estimate_profile)
            controls.addWidget(est_btn)

            dry_btn = QPushButton("Apply (Dry-Run)")
            dry_btn.clicked.connect(lambda: self._on_apply_profile(dry_run=True))
            controls.addWidget(dry_btn)

            apply_btn = QPushButton("Apply Profile")
            apply_btn.clicked.connect(lambda: self._on_apply_profile(dry_run=False))
            controls.addWidget(apply_btn)
            controls.addStretch(1)
            status_layout.addLayout(controls)

            packs_row = QHBoxLayout()
            packs_row.addWidget(QLabel("Domain Packs:"))
            self.pack_checks: Dict[str, QCheckBox] = {}
            for pkey in mcp_profiles.DEFAULT_DOMAIN_PACKS:
                cb = QCheckBox(pkey)
                self.pack_checks[pkey] = cb
                packs_row.addWidget(cb)
            packs_row.addStretch(1)
            status_layout.addLayout(packs_row)
            layout.addWidget(status_group)

            audit_group = QGroupBox("Cross-Client MCP Audit & Estimate Output")
            audit_layout = QVBoxLayout(audit_group)
            self.clients_table = QTableWidget(0, 4)
            self.clients_table.setHorizontalHeaderLabels(["Client", "Detected", "Enabled / Total", "Config Path"])
            self.clients_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.clients_table.setAlternatingRowColors(True)
            audit_layout.addWidget(self.clients_table, 2)

            self.profile_output = QPlainTextEdit()
            self.profile_output.setReadOnly(True)
            self.profile_output.setMaximumHeight(160)
            audit_layout.addWidget(self.profile_output, 1)
            layout.addWidget(audit_group, 1)
            return widget

        def _selected_packs(self) -> List[str]:
            return [k for k, cb in self.pack_checks.items() if cb.isChecked()]

        def _on_estimate_profile(self) -> None:
            prof = self.profile_combo.currentText()
            est = mcp_profiles.estimate_profile(
                prof,
                packs=self._selected_packs(),
                compact_gateway=self.compact_chk.isChecked(),
                config_path=self.config_path,
            )
            self.profile_output.setPlainText(json.dumps(est, indent=2, ensure_ascii=False))

        def _on_apply_profile(self, *, dry_run: bool) -> None:
            prof = self.profile_combo.currentText()
            res = mcp_profiles.apply_profile(
                prof,
                packs=self._selected_packs(),
                compact_gateway=self.compact_chk.isChecked(),
                dry_run=dry_run,
                config_path=self.config_path,
            )
            self.profile_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if not dry_run:
                self.refresh_tab_profiles()

        def refresh_tab_profiles(self) -> None:
            status = mcp_profiles.get_profile_status(config_path=self.config_path)
            self._last_state["active_profile"] = status.get("active_profile")
            self.profile_status_lbl.setText(
                f"Profile: {status.get('active_profile')}  |  "
                f"Enabled: {status.get('enabled_count', 0)}/{status.get('total_count', 0)}  |  "
                f"Compact Gateway: {status.get('compact_gateway', False)}  |  "
                f"Est. Tokens: ~{status.get('estimated_tokens', 0)}  |  "
                f"Config: {status.get('config_path')}"
            )
            active = str(status.get("active_profile") or "core-coding")
            idx = self.profile_combo.findText(active)
            if idx >= 0:
                self.profile_combo.setCurrentIndex(idx)
            self.compact_chk.setChecked(bool(status.get("compact_gateway", True)))

            audit = mcp_profiles.cross_client_mcp_audit()
            clients = audit.get("clients", {})
            self.clients_table.setRowCount(len(clients))
            for row, (cname, info) in enumerate(sorted(clients.items())):
                self.clients_table.setItem(row, 0, QTableWidgetItem(cname))
                self.clients_table.setItem(row, 1, QTableWidgetItem("Yes" if info.get("detected") else "No"))
                self.clients_table.setItem(
                    row,
                    2,
                    QTableWidgetItem(f"{info.get('enabled_servers', 0)} / {info.get('total_servers', 0)}"),
                )
                self.clients_table.setItem(row, 3, QTableWidgetItem(str(info.get("config_path", ""))))

        # ------------------------------------------------------------------
        # Tab 2: BM25 Tool Finder & Live Prober
        # ------------------------------------------------------------------
        def _build_tab_finder_prober(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            search_group = QGroupBox("Zero-Spawn BM25 Cached MCP Tool Finder")
            search_layout = QVBoxLayout(search_group)
            search_bar = QHBoxLayout()
            self.tool_search_input = QLineEdit()
            self.tool_search_input.setPlaceholderText("Search cached MCP tool schemas (e.g. filesystem, git, browser)...")
            self.tool_search_input.returnPressed.connect(self.refresh_tab_finder)
            search_bar.addWidget(self.tool_search_input, 1)

            search_btn = QPushButton("Search Tools")
            search_btn.clicked.connect(self.refresh_tab_finder)
            search_bar.addWidget(search_btn)
            search_layout.addLayout(search_bar)

            self.tool_search_lbl = QLabel("Ready")
            search_layout.addWidget(self.tool_search_lbl)

            self.tools_table = QTableWidget(0, 4)
            self.tools_table.setHorizontalHeaderLabels(["Server", "Tool", "Score", "Description"])
            self.tools_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.tools_table.setAlternatingRowColors(True)
            search_layout.addWidget(self.tools_table, 1)
            layout.addWidget(search_group, 3)

            probe_group = QGroupBox("Live Stdio MCP Prober")
            probe_layout = QVBoxLayout(probe_group)
            probe_bar = QHBoxLayout()
            probe_btn = QPushButton("Probe Enabled MCPs")
            probe_btn.clicked.connect(self._on_probe_mcps)
            probe_bar.addWidget(probe_btn)
            self.probe_summary_lbl = QLabel("Click 'Probe Enabled MCPs' to run live JSON-RPC initialize + tools/list checks.")
            probe_bar.addWidget(self.probe_summary_lbl, 1)
            probe_layout.addLayout(probe_bar)

            self.probe_table = QTableWidget(0, 5)
            self.probe_table.setHorizontalHeaderLabels(["Server", "Status", "Tools", "Est. Tokens", "Latency (ms)"])
            self.probe_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.probe_table.setAlternatingRowColors(True)
            probe_layout.addWidget(self.probe_table, 1)
            layout.addWidget(probe_group, 2)
            return widget

        def refresh_tab_finder(self) -> None:
            query = self.tool_search_input.text().strip()
            res = mcp_profiles.search_cached_tools(query, limit=25)
            matches = res.get("results", [])
            self.tool_search_lbl.setText(
                f"Matches: {res.get('total_matches', len(matches))} | Cache: {res.get('cache_dir', '')}"
            )
            self.tools_table.setRowCount(len(matches))
            for row, item in enumerate(matches):
                self.tools_table.setItem(row, 0, QTableWidgetItem(str(item.get("server", ""))))
                self.tools_table.setItem(row, 1, QTableWidgetItem(str(item.get("tool", ""))))
                self.tools_table.setItem(row, 2, QTableWidgetItem(str(item.get("score", 0))))
                self.tools_table.setItem(row, 3, QTableWidgetItem(str(item.get("description", ""))[:160]))

        def _on_probe_mcps(self) -> None:
            res = mcp_profiles.probe_mcp_fleet(enabled_only=True, timeout_s=8.0, config_path=self.config_path)
            self.probe_summary_lbl.setText(
                f"Healthy: {res.get('healthy_count', 0)}/{res.get('probed_count', 0)} | "
                f"Failed: {res.get('failed_count', 0)} | Skipped: {res.get('skipped_count', 0)} | "
                f"Tools: {res.get('total_tools', 0)} (~{res.get('total_estimated_tokens', 0)} tok)"
            )
            servers = res.get("servers", {})
            self.probe_table.setRowCount(len(servers))
            for row, (sname, info) in enumerate(sorted(servers.items())):
                status_txt = "OK" if info.get("ok") else str(info.get("status", "failed")).upper()
                self.probe_table.setItem(row, 0, QTableWidgetItem(sname))
                self.probe_table.setItem(row, 1, QTableWidgetItem(status_txt))
                self.probe_table.setItem(row, 2, QTableWidgetItem(str(info.get("tool_count", 0))))
                self.probe_table.setItem(row, 3, QTableWidgetItem(str(info.get("estimated_tokens", 0))))
                self.probe_table.setItem(row, 4, QTableWidgetItem(str(info.get("latency_ms", 0))))

        # ------------------------------------------------------------------
        # Tab 3: Token Telemetry & Compressor
        # ------------------------------------------------------------------
        def _build_tab_telemetry(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            tel_group = QGroupBox("Token Savings Telemetry Ledger")
            tel_layout = QVBoxLayout(tel_group)
            self.telemetry_summary_lbl = QLabel("Loading token telemetry...")
            self.telemetry_summary_lbl.setWordWrap(True)
            tel_layout.addWidget(self.telemetry_summary_lbl)

            self.mode_table = QTableWidget(0, 5)
            self.mode_table.setHorizontalHeaderLabels(["Mode", "Events", "Raw Tokens", "Saved Tokens", "Savings %"])
            self.mode_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.mode_table.setAlternatingRowColors(True)
            tel_layout.addWidget(self.mode_table, 1)
            layout.addWidget(tel_group, 2)

            comp_group = QGroupBox("Interactive Token Compressor Preview")
            comp_layout = QVBoxLayout(comp_group)
            bar = QHBoxLayout()
            bar.addWidget(QLabel("Mode:"))
            self.comp_mode_combo = QComboBox()
            for mode in ("compress_cli_output", "compress_code_ast", "caveman_terse", "ponytail_audit"):
                self.comp_mode_combo.addItem(mode)
            bar.addWidget(self.comp_mode_combo)

            run_comp_btn = QPushButton("Compress Preview")
            run_comp_btn.clicked.connect(self._on_compress_preview)
            bar.addWidget(run_comp_btn)
            self.comp_stats_lbl = QLabel("Paste CLI output, code, or prose below to preview token reduction.")
            bar.addWidget(self.comp_stats_lbl, 1)
            comp_layout.addLayout(bar)

            splitter = QSplitter(Qt.Orientation.Horizontal)
            self.comp_input = QPlainTextEdit()
            self.comp_input.setPlaceholderText("Paste raw text here...")
            self.comp_output = QPlainTextEdit()
            self.comp_output.setReadOnly(True)
            self.comp_output.setPlaceholderText("Compressed output will appear here...")
            splitter.addWidget(self.comp_input)
            splitter.addWidget(self.comp_output)
            comp_layout.addWidget(splitter, 1)
            layout.addWidget(comp_group, 3)
            return widget

        def refresh_tab_telemetry(self) -> None:
            summary = token_telemetry.get_summary(recent_limit=10, include_mcp_profile=False)
            self._last_state["telemetry_events"] = int(summary.get("total_events", 0))
            self.telemetry_summary_lbl.setText(
                f"Events: {summary.get('total_events', 0)}  |  "
                f"Saved Tokens: {summary.get('total_saved_tokens', 0)}  |  "
                f"Overall Savings: {summary.get('overall_savings_pct', 0.0)}%  |  "
                f"DB: {summary.get('db_path', '')}"
            )
            by_mode = summary.get("by_mode", {})
            self.mode_table.setRowCount(len(by_mode))
            for row, (mname, stats) in enumerate(sorted(by_mode.items())):
                self.mode_table.setItem(row, 0, QTableWidgetItem(mname))
                self.mode_table.setItem(row, 1, QTableWidgetItem(str(stats.get("events", 0))))
                self.mode_table.setItem(row, 2, QTableWidgetItem(str(stats.get("raw_tokens", 0))))
                self.mode_table.setItem(row, 3, QTableWidgetItem(str(stats.get("saved_tokens", 0))))
                self.mode_table.setItem(row, 4, QTableWidgetItem(f"{stats.get('savings_pct', 0.0)}%"))

        def _on_compress_preview(self) -> None:
            text = self.comp_input.toPlainText()
            mode = self.comp_mode_combo.currentText()
            if not text.strip():
                self.comp_output.setPlainText("")
                self.comp_stats_lbl.setText("Enter text to compress.")
                return
            res = token_reducer.run_token_optimizer(mode, text=text, record_telemetry=False)
            if "compressed" in res:
                self.comp_output.setPlainText(str(res["compressed"]))
            else:
                self.comp_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            saved = res.get("saved_tokens", 0)
            pct = res.get("savings_pct", 0.0)
            self.comp_stats_lbl.setText(f"Mode={mode} | Saved ~{saved} tokens ({pct}%)")

        # ------------------------------------------------------------------
        # Tab 4: Providers, Skills, Catalog & Guard
        # ------------------------------------------------------------------
        def _build_tab_ecosystem(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            # Providers section
            prov_group = QGroupBox("10-Provider API Key Router (Masked Status Only)")
            prov_layout = QVBoxLayout(prov_group)
            self.providers_lbl = QLabel("Loading providers...")
            prov_layout.addWidget(self.providers_lbl)

            self.providers_table = QTableWidget(0, 6)
            self.providers_table.setHorizontalHeaderLabels(
                ["Provider", "Status", "Dialect", "Masked Key", "Source", "Default Model"]
            )
            self.providers_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.providers_table.setAlternatingRowColors(True)
            prov_layout.addWidget(self.providers_table, 1)

            key_row = QHBoxLayout()
            key_row.addWidget(QLabel("Key Env:"))
            self.key_name_combo = QComboBox()
            for pname in collaboration.PROVIDER_PRIORITY:
                ek = collaboration.PROVIDER_PRESETS[pname]["env_key"]
                if self.key_name_combo.findText(ek) < 0:
                    self.key_name_combo.addItem(ek)
            key_row.addWidget(self.key_name_combo)

            self.key_value_input = QLineEdit()
            self.key_value_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.key_value_input.setPlaceholderText("Paste API key to store in $OMNI_HOME/.env (never echoed)")
            key_row.addWidget(self.key_value_input, 1)

            save_key_btn = QPushButton("Save Key")
            save_key_btn.clicked.connect(self._on_save_key)
            key_row.addWidget(save_key_btn)

            unset_key_btn = QPushButton("Unset Key")
            unset_key_btn.clicked.connect(self._on_unset_key)
            key_row.addWidget(unset_key_btn)
            prov_layout.addLayout(key_row)
            layout.addWidget(prov_group, 3)

            # Bottom row: Skills + Catalog + Guard
            lower = QSplitter(Qt.Orientation.Horizontal)

            # Skills pane
            skills_group = QGroupBox("Starter Skills (omni-skills)")
            skills_layout = QVBoxLayout(skills_group)
            self.skills_lbl = QLabel("Skills: 0")
            skills_layout.addWidget(self.skills_lbl)
            self.skills_table = QTableWidget(0, 2)
            self.skills_table.setHorizontalHeaderLabels(["Skill", "Description"])
            self.skills_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.skills_table.setAlternatingRowColors(True)
            skills_layout.addWidget(self.skills_table, 1)
            verify_btn = QPushButton("Verify Bundled Skills")
            verify_btn.clicked.connect(self._on_verify_skills)
            skills_layout.addWidget(verify_btn)
            lower.addWidget(skills_group)

            # Catalog pane
            cat_group = QGroupBox("Upstream Catalog (omni-catalog)")
            cat_layout = QVBoxLayout(cat_group)
            cat_bar = QHBoxLayout()
            self.catalog_search_input = QLineEdit()
            self.catalog_search_input.setPlaceholderText("Filter catalog...")
            self.catalog_search_input.returnPressed.connect(self._refresh_catalog)
            cat_bar.addWidget(self.catalog_search_input, 1)
            cat_btn = QPushButton("Search")
            cat_btn.clicked.connect(self._refresh_catalog)
            cat_bar.addWidget(cat_btn)
            cat_layout.addLayout(cat_bar)

            self.catalog_lbl = QLabel("Entries: 0")
            cat_layout.addWidget(self.catalog_lbl)
            self.catalog_table = QTableWidget(0, 3)
            self.catalog_table.setHorizontalHeaderLabels(["ID", "Category", "Name"])
            self.catalog_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.catalog_table.setAlternatingRowColors(True)
            cat_layout.addWidget(self.catalog_table, 1)
            lower.addWidget(cat_group)

            # Guard pane
            guard_group = QGroupBox("Safety Guard (omni-guard)")
            guard_layout = QVBoxLayout(guard_group)
            self.guard_lbl = QLabel("Rules: 0")
            guard_layout.addWidget(self.guard_lbl)
            guard_bar = QHBoxLayout()
            self.guard_cmd_input = QLineEdit()
            self.guard_cmd_input.setPlaceholderText("Test shell command (e.g. git status)")
            self.guard_cmd_input.returnPressed.connect(self._on_test_guard)
            guard_bar.addWidget(self.guard_cmd_input, 1)
            guard_btn = QPushButton("Test")
            guard_btn.clicked.connect(self._on_test_guard)
            guard_bar.addWidget(guard_btn)
            guard_layout.addLayout(guard_bar)
            self.guard_result_box = QPlainTextEdit()
            self.guard_result_box.setReadOnly(True)
            guard_layout.addWidget(self.guard_result_box, 1)
            lower.addWidget(guard_group)

            layout.addWidget(lower, 3)
            return widget

        def _on_save_key(self) -> None:
            name = self.key_name_combo.currentText().strip()
            val = self.key_value_input.text().strip()
            self.key_value_input.clear()
            if not val:
                return
            collaboration.set_local_key(name, val, env_path=self.env_path)
            self.refresh_tab_ecosystem()

        def _on_unset_key(self) -> None:
            name = self.key_name_combo.currentText().strip()
            self.key_value_input.clear()
            collaboration.unset_local_key(name, env_path=self.env_path)
            self.refresh_tab_ecosystem()

        def _on_verify_skills(self) -> None:
            res = _safe_verify_starter_skills()
            self.skills_lbl.setText(
                f"Verify: ok={res.get('ok', False)} | checked={res.get('checked', 0)}"
            )

        def _on_test_guard(self) -> None:
            cmd = self.guard_cmd_input.text().strip()
            if not cmd:
                return
            res = _safe_eval_guard_command(cmd)
            self.guard_result_box.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _refresh_catalog(self) -> None:
            entries = _safe_list_catalog(self.catalog_search_input.text())
            self._last_state["catalog_entries_count"] = len(entries)
            self.catalog_lbl.setText(f"Catalog entries: {len(entries)}")
            self.catalog_table.setRowCount(len(entries))
            for row, item in enumerate(entries):
                self.catalog_table.setItem(row, 0, QTableWidgetItem(str(item.get("id", item.get("name", "")))))
                self.catalog_table.setItem(row, 1, QTableWidgetItem(str(item.get("category", ""))))
                self.catalog_table.setItem(row, 2, QTableWidgetItem(str(item.get("name", item.get("title", "")))))

        def refresh_tab_ecosystem(self) -> None:
            # 1) Providers (masked ONLY)
            prov = collaboration.list_providers(env_path=self.env_path)
            providers_map = prov.get("providers", {})
            self._last_state["providers_total"] = int(prov.get("provider_count", len(providers_map)))
            self._last_state["providers_configured"] = int(prov.get("configured_count", 0))
            self._last_state["active_provider"] = prov.get("active_provider")
            self.providers_lbl.setText(
                f"Active auto-provider: {prov.get('active_provider')}  |  "
                f"Configured: {prov.get('configured_count', 0)}/{prov.get('provider_count', 0)}  |  "
                f"Env file: {prov.get('env_file', '')}"
            )
            self.providers_table.setRowCount(len(collaboration.PROVIDER_PRIORITY))
            for row, pname in enumerate(collaboration.PROVIDER_PRIORITY):
                info = providers_map.get(pname, {})
                state = "CONFIGURED" if info.get("configured") else ("LOCAL" if info.get("ready") else "unset")
                self.providers_table.setItem(row, 0, QTableWidgetItem(pname))
                self.providers_table.setItem(row, 1, QTableWidgetItem(state))
                self.providers_table.setItem(row, 2, QTableWidgetItem(str(info.get("dialect", ""))))
                self.providers_table.setItem(row, 3, QTableWidgetItem(str(info.get("masked_key", "(unset)"))))
                self.providers_table.setItem(row, 4, QTableWidgetItem(str(info.get("key_source", "unset"))))
                self.providers_table.setItem(row, 5, QTableWidgetItem(str(info.get("default_model", ""))))

            # 2) Starter Skills (lazy)
            skills = _safe_list_starter_skills()
            self._last_state["starter_skills_count"] = len(skills)
            self.skills_lbl.setText(f"Bundled starter skills: {len(skills)}")
            self.skills_table.setRowCount(len(skills))
            for row, sk in enumerate(skills):
                self.skills_table.setItem(row, 0, QTableWidgetItem(str(sk.get("name", ""))))
                self.skills_table.setItem(row, 1, QTableWidgetItem(str(sk.get("description", ""))[:120]))

            # 3) Catalog (lazy)
            self._refresh_catalog()

            # 4) Guard rules (lazy)
            rules = _safe_load_guard_rules()
            self._last_state["guard_rules_count"] = len(rules)
            self.guard_lbl.setText(f"Active safety guard rules: {len(rules)}")

        # ------------------------------------------------------------------
        # Unified Refresh & Smoke Summary
        # ------------------------------------------------------------------
        def refresh_all(self) -> List[str]:
            errors: List[str] = []
            for label, fn in (
                ("tab1_profiles", self.refresh_tab_profiles),
                ("tab2_finder", self.refresh_tab_finder),
                ("tab3_telemetry", self.refresh_tab_telemetry),
                ("tab4_ecosystem", self.refresh_tab_ecosystem),
            ):
                try:
                    fn()
                except Exception as exc:
                    errors.append(f"{label}: {exc}")
            return errors

        def build_smoke_summary(self, errors: Sequence[str]) -> Dict[str, Any]:
            err_list = list(errors)
            return {
                "ok": len(err_list) == 0 and self.tabs.count() == 4,
                "version": __version__,
                "tabs": self.tabs.count(),
                "tab_titles": [self.tabs.tabText(i) for i in range(self.tabs.count())],
                "active_profile": self._last_state.get("active_profile"),
                "providers_total": self._last_state.get("providers_total", 0),
                "providers_configured": self._last_state.get("providers_configured", 0),
                "active_provider": self._last_state.get("active_provider"),
                "starter_skills_count": self._last_state.get("starter_skills_count", 0),
                "guard_rules_count": self._last_state.get("guard_rules_count", 0),
                "catalog_entries_count": self._last_state.get("catalog_entries_count", 0),
                "telemetry_events": self._last_state.get("telemetry_events", 0),
                "errors": err_list,
            }

    return OmniSuiteControlCenter


_CONTROL_CENTER_CLS: Optional[type] = None


def _get_control_center_class() -> type:
    global _CONTROL_CENTER_CLS
    if _CONTROL_CENTER_CLS is None:
        _CONTROL_CENTER_CLS = _build_control_center_class()
    return _CONTROL_CENTER_CLS


def __getattr__(name: str) -> Any:
    if name == "OmniSuiteControlCenter":
        return _get_control_center_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def create_control_center(
    *,
    config_path: Optional[str] = None,
    env_path: Optional[str] = None,
) -> Any:
    """Instantiate ``OmniSuiteControlCenter`` (requires optional PySide6 dependency)."""
    cls = _get_control_center_class()
    return cls(config_path=config_path, env_path=env_path)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omni-gui",
        description="Optional dark-themed PySide6 Control Center for Omni Suite",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Build and refresh all 4 tabs offscreen, emit compact JSON summary, and exit 0",
    )
    parser.add_argument("--config", default=None, help="Optional explicit MCP JSON config path")
    parser.add_argument("--env-file", default=None, help="Optional explicit .env file path")
    args = parser.parse_args(argv)

    if args.smoke_test and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        sys.stderr.write(f"PySide6 is not available. {PYSIDE6_INSTALL_HINT}\n")
        return 1

    app = QApplication.instance()
    created_app = False
    if app is None:
        app = QApplication([sys.argv[0] if sys.argv else "omni-gui"])
        created_app = True

    window = create_control_center(config_path=args.config, env_path=args.env_file)
    errors = window.refresh_all()

    if args.smoke_test:
        app.processEvents()
        summary = window.build_smoke_summary(errors)
        window.close()
        app.processEvents()
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0 if summary["ok"] else 1

    window.show()
    if created_app:
        return int(app.exec())
    return 0


__all__ = [
    "PYSIDE6_INSTALL_HINT",
    "TAB_TITLES",
    "create_control_center",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
