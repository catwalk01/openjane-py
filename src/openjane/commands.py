"""外部コマンド・URL実行・検索エンジン。

- command.dat 相当: 名前<TAB>コマンド（$URL $TITLE 等を置換）
- URLExec.dat 相当: URLパターン（正規表現）<TAB>コマンド
- SearchEngineList.ini 相当: 名前=URL（%s に検索語）
"""

from __future__ import annotations

import configparser
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote


@dataclass
class ExternalCommand:
    name: str
    command: str

    def run(self, url: str = "", title: str = "") -> None:
        cmd = (self.command.replace("$URL", url)
               .replace("$TITLE", title))
        # 相対パス指定は作業フォルダではなく exe直下基準
        from .paths import default_app_dir
        subprocess.Popen(shlex.split(cmd), shell=False,
                         cwd=default_app_dir())


@dataclass
class URLExecRule:
    pattern: str
    command: str

    def match(self, url: str) -> bool:
        try:
            return re.search(self.pattern, url) is not None
        except re.error:
            return False


@dataclass
class CommandSet:
    commands: list[ExternalCommand] = field(default_factory=list)
    url_exec: list[URLExecRule] = field(default_factory=list)
    search_engines: dict[str, str] = field(default_factory=dict)

    def run_url_exec(self, url: str) -> bool:
        """URLExec に当たれば外部コマンドを実行して True。"""
        for rule in self.url_exec:
            if rule.match(url):
                cmd = rule.command.replace("$URL", url)
                from .paths import default_app_dir
                subprocess.Popen(shlex.split(cmd), shell=False,
                                 cwd=default_app_dir())
                return True
        return False

    def search_url(self, engine: str, query: str) -> str | None:
        template = self.search_engines.get(engine)
        if not template:
            return None
        return template.replace("%s", quote(query))

    @classmethod
    def load(cls, folder: str | Path) -> "CommandSet":
        folder = Path(folder)
        result = cls()
        cmd_file = folder / "command.dat"
        if cmd_file.exists():
            for line in cmd_file.read_text(
                    encoding="utf-8", errors="replace").splitlines():
                parts = line.split("\t")
                if len(parts) >= 2 and not line.startswith("//"):
                    result.commands.append(
                        ExternalCommand(parts[0], parts[1]))
        url_file = folder / "URLExec.dat"
        if url_file.exists():
            for line in url_file.read_text(
                    encoding="utf-8", errors="replace").splitlines():
                parts = line.split("\t")
                if len(parts) >= 2 and not line.startswith("//"):
                    result.url_exec.append(URLExecRule(parts[0], parts[1]))
        engine_file = folder / "SearchEngineList.ini"
        if engine_file.exists():
            parser = configparser.ConfigParser()
            try:
                parser.read(engine_file, encoding="utf-8")
                for section in parser.sections():
                    for name, url in parser.items(section):
                        result.search_engines[name] = url
            except configparser.Error:
                pass
        if not result.search_engines:
            result.search_engines = {
                "Google": "https://www.google.com/search?q=%s",
                "5ch検索": "https://find.5ch.io/search?q=%s",
            }
        return result
