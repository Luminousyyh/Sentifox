"""One background pipeline at a time, independent of any UI framework."""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from queue import Empty, Queue
import threading
from typing import Any, Callable
from uuid import uuid4

from sentifox.core.contracts import RunConfig, RunEvent
from sentifox.core.errors import RunCancelled
from sentifox.core.protocols import CancellationToken

# Shared by all controller instances, including separate browser sessions.
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix='sentifox-run')
_ACTIVE_LOCK = threading.Lock()
_ACTIVE: str | None = None


class TaskController:
    """Hold a submitted run across Streamlit reruns; never call Streamlit here."""

    def __init__(self, runner: Callable[..., Any] | None = None):
        self._runner = runner
        self._lock = threading.RLock()
        self._queue: Queue[RunEvent] = Queue()
        self._events: deque[RunEvent] = deque(maxlen=500)
        self._running = False
        self._result: Any = None
        self._error: Exception | None = None
        self._status = 'idle'
        self._task_id = ''
        self._config: RunConfig | None = None
        self._cancel = CancellationToken()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    @property
    def task_id(self) -> str:
        with self._lock:
            return self._task_id

    @property
    def config(self) -> RunConfig | None:
        with self._lock:
            return deepcopy(self._config)

    @property
    def result(self) -> Any:
        with self._lock:
            return self._result

    @property
    def error(self) -> Exception | None:
        with self._lock:
            return self._error

    @property
    def events(self) -> list[RunEvent]:
        with self._lock:
            return list(self._events)

    def _emit(self, event: RunEvent) -> None:
        with self._lock:
            self._events.append(event)
        self._queue.put(event)

    def start(self, config: RunConfig) -> bool:
        global _ACTIVE
        frozen = deepcopy(config)
        with _ACTIVE_LOCK:
            if _ACTIVE is not None:
                return False
            with self._lock:
                self._task_id = uuid4().hex
                _ACTIVE = self._task_id
                self._config = frozen
                self._cancel = CancellationToken()
                self._result, self._error = None, None
                self._status, self._running = 'running', True
                self._events.clear()
                self.poll()
            try:
                _EXECUTOR.submit(self._execute, frozen)
            except Exception as exc:
                _ACTIVE = None
                with self._lock:
                    self._running = False
                    self._status, self._error = 'failed', exc
                self._emit(RunEvent('task_failed', message=str(exc), level='error'))
                raise
        return True

    def _execute(self, config: RunConfig) -> None:
        global _ACTIVE
        self._emit(RunEvent('task_started', message='任务已启动', data={'task_id': self.task_id}))
        try:
            runner = self._runner
            if runner is None:
                from sentifox.services.pipeline_service import PipelineService
                runner = PipelineService().run
            result = runner(config, cancel=self._cancel, on_event=self._emit)
            status = result.get('status', 'completed') if isinstance(result, dict) else result.status
            with self._lock:
                self._result = result
                self._status = str(status)
            self._emit(RunEvent(f'task_{status}', message=f'任务 {status}'))
        except Exception as exc:
            status = 'cancelled' if isinstance(exc, RunCancelled) else 'failed'
            with self._lock:
                self._error, self._status = exc, status
            self._emit(RunEvent(f'task_{status}', message=str(exc), level='warning' if status == 'cancelled' else 'error'))
        finally:
            # Publish the result and release the process guard before advertising idle.
            with _ACTIVE_LOCK:
                if _ACTIVE == self.task_id:
                    _ACTIVE = None
                with self._lock:
                    self._running = False

    def cancel(self) -> None:
        with self._lock:
            if self._running:
                self._cancel.cancel()
                self._emit(RunEvent('cancel_requested', message='取消请求已发送，等待安全边界', level='warning'))

    def poll(self) -> list[RunEvent]:
        events = []
        while True:
            try:
                events.append(self._queue.get_nowait())
            except Empty:
                return events
