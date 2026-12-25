"""报告 PDF 导出的文件名/目录卫生测试（#1718）。"""

import sys
import types
from pathlib import Path

import pytest

from backend import utils as backend_utils


def _install_fake_md2pdf(monkeypatch, fake_md2pdf):
    """把 md2pdf / md2pdf.core 换成假模块，退出测试时由 monkeypatch 还原。"""
    mono = types.ModuleType("md2pdf")
    core = types.ModuleType("md2pdf.core")
    core.md2pdf = fake_md2pdf
    mono.core = core
    monkeypatch.setitem(sys.modules, "md2pdf", mono)
    monkeypatch.setitem(sys.modules, "md2pdf.core", core)


@pytest.mark.asyncio
async def test_empty_filename_does_not_write_dot_pdf(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def fake_md2pdf(file_path, raw=None, css=None, base_url=None):
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_text("pdf-bytes", encoding="utf-8")

    _install_fake_md2pdf(monkeypatch, fake_md2pdf)
    path = await backend_utils.write_md_to_pdf("# hi", filename="")

    assert path
    decoded = path.replace("%2F", "/")
    assert not decoded.endswith("/.pdf")
    assert decoded.startswith("outputs/")
    assert Path(tmp_path / decoded).exists()


@pytest.mark.asyncio
async def test_explicit_filename_preserved(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def fake_md2pdf(file_path, raw=None, css=None, base_url=None):
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_text("pdf", encoding="utf-8")

    _install_fake_md2pdf(monkeypatch, fake_md2pdf)
    path = await backend_utils.write_md_to_pdf("# hi", filename="my-report")
    assert "my-report.pdf" in path
    assert (tmp_path / "outputs" / "my-report.pdf").exists()
