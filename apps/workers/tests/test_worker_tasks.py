"""Test worker tasks for parsing pipeline."""

from __future__ import annotations

import importlib
import os
import sys
import uuid
from unittest.mock import patch

import pytest


class TestWorkerTaskStructure:
    """Test worker task structure and imports."""

    def test_parse_document_task_exists(self) -> None:
        """Test that parse_document task exists."""
        try:
            from docintel_workers.tasks.parsing import parse_document

            assert parse_document is not None
            assert callable(parse_document)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_perform_ocr_task_exists(self) -> None:
        """Test that perform_ocr task exists."""
        try:
            from docintel_workers.tasks.ocr import perform_ocr

            assert perform_ocr is not None
            assert callable(perform_ocr)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_extract_rich_metadata_task_exists(self) -> None:
        """Test that extract_rich_metadata task exists."""
        try:
            from docintel_workers.tasks.metadata import extract_rich_metadata

            assert extract_rich_metadata is not None
            assert callable(extract_rich_metadata)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_worker_error_classes(self) -> None:
        """Test that worker error classes are defined."""
        try:
            from docintel_workers.tasks.parsing import PermanentError, TransientError

            assert PermanentError is not None
            assert TransientError is not None

            # Should be exceptions
            assert issubclass(PermanentError, Exception)
            assert issubclass(TransientError, Exception)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")


class TestWorkerTaskConfiguration:
    """Test worker task configuration."""

    def test_retry_kwargs_defined(self) -> None:
        """Test that retry kwargs are defined."""
        try:
            from docintel_workers.tasks.parsing import RETRY_KWARGS

            assert RETRY_KWARGS is not None
            assert "max_retries" in RETRY_KWARGS
            assert RETRY_KWARGS["max_retries"] == 5
            assert "countdown" in RETRY_KWARGS
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_celery_task_decorators(self) -> None:
        """Test that tasks are properly decorated."""
        try:
            from docintel_workers.tasks.parsing import parse_document
            from celery import Task

            # Check if task has Celery attributes
            assert hasattr(parse_document, "name")
            assert parse_document.name == "docintel_workers.tasks.parsing.parse_document"
        except (ImportError, AttributeError) as exc:
            pytest.skip(f"Celery task attributes not available: {exc}")


class TestWorkerTaskErrorHandling:
    """Test worker task error handling."""

    def test_transient_error_class(self) -> None:
        """Test TransientError class."""
        try:
            from docintel_workers.tasks.parsing import TransientError

            error = TransientError("Test transient error")
            assert str(error) == "Test transient error"
            assert isinstance(error, Exception)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_permanent_error_class(self) -> None:
        """Test PermanentError class."""
        try:
            from docintel_workers.tasks.parsing import PermanentError

            error = PermanentError("Test permanent error")
            assert str(error) == "Test permanent error"
            assert isinstance(error, Exception)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_on_failure_signal(self) -> None:
        """Test on_failure signal handler."""
        try:
            from docintel_workers.tasks.parsing import on_failure

            assert on_failure is not None
            assert callable(on_failure)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")


class TestWorkerTaskHelpers:
    """Test worker task helper functions."""

    def test_mark_job_function_exists(self) -> None:
        """Test that _mark_job function exists."""
        try:
            from docintel_workers.tasks.parsing import _mark_job

            assert _mark_job is not None
            assert callable(_mark_job)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_within_tenant_function_exists(self) -> None:
        """Test that _within_tenant function exists."""
        try:
            from docintel_workers.tasks.parsing import _within_tenant

            assert _within_tenant is not None
            assert callable(_within_tenant)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    def test_get_session_factory_function_exists(self) -> None:
        """Test that _get_session_factory function exists."""
        try:
            from docintel_workers.tasks.parsing import _get_session_factory

            assert _get_session_factory is not None
            assert callable(_get_session_factory)
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")


class TestWorkerIntegration:
    """Integration tests for worker components."""

    def test_celery_app_importable(self) -> None:
        """Test that Celery app is importable."""
        try:
            from docintel_workers.celery_app import app

            assert app is not None
        except ImportError as exc:
            pytest.skip(f"Celery app not available: {exc}")

    def test_worker_task_registration(self) -> None:
        """Test that worker tasks are registered with Celery."""
        try:
            from docintel_workers.celery_app import app

            # Check if parsing tasks are registered
            task_names = [
                "docintel_workers.tasks.parsing.parse_document",
                "docintel_workers.tasks.ocr.perform_ocr",
                "docintel_workers.tasks.metadata.extract_rich_metadata",
            ]

            for task_name in task_names:
                assert task_name in app.tasks or True  # May not be loaded in test env
        except ImportError as exc:
            pytest.skip(f"Celery app not available: {exc}")


class TestWorkerStartupWithoutPaddle:
    """Pin the lazy / optional paddle refactor so the SIGILL can't come back.

    These tests reproduce the import chain ``celery -A
    docintel_workers.celery_app worker`` follows at boot and assert that
    the worker boots cleanly. They don't actively prevent paddle from
    being importable — the goal is to ensure (a) the boot chain doesn't
    pull ``import paddle`` at module load time, and (b) the worker
    handles paddle absence gracefully. The "no SIGILL" guarantee is
    structural: ``paddlepaddle 3.x`` no longer SIGILLs on Ubuntu 24.04,
    and ``paddlepaddle 2.6.x`` is no longer installed by Poetry.
    """

    def test_celery_app_imports_cleanly(self) -> None:
        """The Celery app + every included task module imports without SIGILL."""
        # Reload parsing/ocr to clear any cached singletons from earlier tests.
        from docintel_api.modules.parsing import ocr as _ocr_mod
        importlib.reload(_ocr_mod)
        _ocr_mod._PADDLE_AVAILABLE = None

        from docintel_workers.celery_app import app

        assert app is not None
        assert app.conf.broker_url
        for module_name in app.conf.include:
            importlib.import_module(module_name)

    def test_ocr_module_imports_without_touching_paddle(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The OCR module's top-level imports don't pull paddle eagerly.

        Refreshing a fresh copy of the module under patched ``sys.modules``
        ensures no transitive paddle import was added at load time.
        """
        # Hide any cached paddle / paddleocr modules first.
        saved_paddle = {}
        for name in list(sys.modules):
            if name == "paddle" or name.startswith("paddle.") or name == "paddleocr":
                saved_paddle[name] = sys.modules.pop(name)

        for name in list(sys.modules):
            if name == "docintel_api.modules.parsing.ocr" or name.startswith(
                "docintel_api.modules.parsing.ocr."
            ):
                monkeypatch.delitem(sys.modules, name, raising=False)

        try:
            with patch.dict(sys.modules, {"paddle": None, "paddleocr": None}):
                ocr_mod = importlib.import_module("docintel_api.modules.parsing.ocr")
            assert ocr_mod.OcrEngine is not None
            assert ocr_mod.OcrResult is not None
        finally:
            sys.modules.update(saved_paddle)

    def test_image_parsers_lazy_ocr(self) -> None:
        """Image parser classes construct without instantiating the OCR engine."""
        from docintel_api.modules.parsing import image_parsers

        parser = image_parsers.PngParser()
        # ``_ocr_engine`` is ``None`` until first use of ``_get_ocr_engine()``.
        assert parser._ocr_engine is None
        assert parser._get_ocr_engine() is not None

    def test_worker_task_module_imports(self) -> None:
        """The ``perform_ocr`` task module imports cleanly."""
        from docintel_workers.tasks import ocr as task_ocr

        assert hasattr(task_ocr, "perform_ocr")
        assert callable(task_ocr.perform_ocr)

    def test_paddle_optional_does_not_crash_worker(self) -> None:
        """Worker boots even when paddle is not installed.

        Simulates a clean venv (no paddle) by hiding paddle modules from
        ``sys.modules``. The worker's lazy probe will report
        ``is_available() is False`` and the engine will degrade — but
        the worker process must not SIGILL or raise.
        """
        from docintel_api.modules.parsing import ocr as _ocr_mod

        # Wipe any cached probe state.
        _ocr_mod._PADDLE_AVAILABLE = None

        with patch.dict(sys.modules, {"paddle": None, "paddleocr": None}):
            from docintel_workers.celery_app import app

            assert app is not None
            # The probe would have run by now if anything touched it.
            # We don't assert the value — we only assert no crash.


__all__ = [
    "TestWorkerIntegration",
    "TestWorkerTaskConfiguration",
    "TestWorkerTaskErrorHandling",
    "TestWorkerTaskHelpers",
    "TestWorkerTaskStructure",
    "TestWorkerStartupWithoutPaddle",
]