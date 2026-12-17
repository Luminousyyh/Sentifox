"""Background runs must survive reruns without duplicate execution."""
from __future__ import annotations

import importlib.util
import threading
import time
from pathlib import Path

from sentifox.core.contracts import RunConfig, RunEvent
from sentifox.core.errors import RunCancelled


def controller_type():
    assert importlib.util.find_spec('sentifox.services.task_controller') is not None, 'background task controller is missing'
    from sentifox.services.task_controller import TaskController
    return TaskController


def wait_idle(controller):
    deadline = time.monotonic() + 10
    while controller.running and time.monotonic() < deadline:
        time.sleep(.01)
    assert not controller.running


def test_single_active_guard_and_frozen_config(tmp_path):
    entered, release = threading.Event(), threading.Event()
    configs = []
    def runner(config, *, cancel, on_event):
        configs.append(config)
        on_event(RunEvent('stage_started', stage='ingest'))
        entered.set()
        assert release.wait(5)
        return {'status': 'completed', 'run_id': 'persisted-run'}
    cls = controller_type()
    first, other = cls(runner=runner), cls(runner=runner)
    config = RunConfig(data_dir=str(tmp_path), metadata={'beta': .3})
    try:
        assert first.start(config)
        assert entered.wait(5)
        identity = first.task_id
        config.metadata['beta'] = .9
        assert not first.start(config)
        assert not other.start(config)
        assert first.task_id == identity
        assert first.config.metadata['beta'] == .3
        first.config.metadata['beta'] = .8
        assert configs[0].metadata['beta'] == .3
    finally:
        release.set()
        wait_idle(first)
    assert first.result['run_id'] == 'persisted-run'
    assert first.status == 'completed'
    events = first.poll()
    assert any(e.stage == 'ingest' for e in events)
    assert first.poll() == []
    assert first.result['run_id'] == 'persisted-run'
    assert other.start(config)
    wait_idle(other)


def test_cancellation_and_failure_release_guard(tmp_path):
    started = threading.Event()
    def cancellable(config, *, cancel, on_event):
        started.set()
        cancel.wait(5)
        cancel.raise_if_cancelled()
    controller = controller_type()(runner=cancellable)
    assert controller.start(RunConfig(data_dir=str(tmp_path)))
    assert started.wait(5)
    controller.cancel()
    wait_idle(controller)
    assert controller.status == 'cancelled'
    assert controller.result is None
    assert isinstance(controller.error, RunCancelled)
    def broken(config, *, cancel, on_event):
        raise ValueError('specific pipeline failure')
    failing = controller_type()(runner=broken)
    assert failing.start(RunConfig(data_dir=str(tmp_path)))
    wait_idle(failing)
    assert failing.status == 'failed'
    assert 'specific pipeline failure' in str(failing.error)
    assert any(e.event_type == 'task_failed' for e in failing.poll())


def test_real_offline_pipeline_through_controller(tmp_path):
    controller = controller_type()()
    assert controller.start(RunConfig(data_dir=str(tmp_path), count=8, steps=2))
    wait_idle(controller)
    assert controller.status == 'completed', str(controller.error)
    assert controller.result.completed
    assert controller.result.simulation.snapshots
    assert Path(controller.result.reports['html']).is_file()


def test_executor_submission_failure_is_terminal(tmp_path, monkeypatch):
    import pytest
    from sentifox.services import task_controller as module

    class UnavailableExecutor:
        def submit(self, *args):
            raise RuntimeError('executor unavailable')

    original = module._EXECUTOR
    monkeypatch.setattr(module, '_EXECUTOR', UnavailableExecutor())
    controller = module.TaskController()
    with pytest.raises(RuntimeError, match='executor unavailable'):
        controller.start(RunConfig(data_dir=str(tmp_path)))
    assert not controller.running
    assert controller.status == 'failed'
    assert str(controller.error) == 'executor unavailable'
    assert any(event.event_type == 'task_failed' for event in controller.poll())
    monkeypatch.setattr(module, '_EXECUTOR', original)
    recovery = module.TaskController(runner=lambda config, **kwargs: {'status': 'completed'})
    assert recovery.start(RunConfig(data_dir=str(tmp_path)))
    wait_idle(recovery)
