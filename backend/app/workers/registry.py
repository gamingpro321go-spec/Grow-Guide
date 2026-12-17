"""Task registry: the mapping from a job's ``task`` name to the code that runs it.

Handlers are registered by name rather than imported by path, so a job row can
name work that a given worker build may not know about. An unknown task fails
the job with ``retryable=False`` instead of retrying forever against code that
does not exist.

A handler receives a :class:`JobContext` and returns a JSON-serialisable dict
that becomes the job's result. It should:

* call ``ctx.progress(...)`` periodically -- this both reports progress and
  renews the lease, and its return value tells the handler whether it still
  owns the job;
* call ``ctx.check_cancelled()`` between units of work, so an operator can
  stop a long crawl without killing the process;
* raise :class:`PermanentTaskError` for anything a retry cannot fix.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.database.models import BackgroundJob
from app.workers import queue as q


class PermanentTaskError(Exception):
    """A failure that retrying cannot fix.

    Use for a permission refusal, a malformed payload, or a missing record.
    Retrying these wastes attempts and, worse, repeatedly hits a source that
    has already said no.
    """


class JobCancelled(Exception):
    """Raised inside a handler when cancellation has been requested."""


class LeaseLost(Exception):
    """Raised when another worker has taken over this job.

    The handler must stop immediately: continuing would mean two workers
    writing the same results.
    """


@dataclass
class JobContext:
    """What a handler is given."""

    db: Session
    job: BackgroundJob
    worker: str
    payload: dict = field(default_factory=dict)

    def progress(self, percent: float | None = None, message: str | None = None) -> None:
        """Report progress and renew the lease.

        Raises:
            LeaseLost: if this worker no longer owns the job.
        """
        ok = q.heartbeat(
            self.db, job=self.job, worker=self.worker, percent=percent, message=message
        )
        if not ok:
            raise LeaseLost(
                f"Worker {self.worker} no longer holds job {self.job.id}; "
                "another worker has taken it over."
            )
        self.db.commit()

    def check_cancelled(self) -> None:
        """Stop cleanly if an operator has requested cancellation."""
        if q.should_cancel(self.db, self.job):
            raise JobCancelled(self.job.cancel_reason or "Cancelled by an operator.")


Handler = Callable[[JobContext], dict[str, Any] | None]

_HANDLERS: dict[str, Handler] = {}


def register(task: str) -> Callable[[Handler], Handler]:
    """Decorator registering a handler under a task name."""

    def decorator(func: Handler) -> Handler:
        if task in _HANDLERS and _HANDLERS[task] is not func:
            raise RuntimeError(f"Task {task!r} is already registered.")
        _HANDLERS[task] = func
        return func

    return decorator


def get_handler(task: str) -> Handler | None:
    return _HANDLERS.get(task)


def registered_tasks() -> list[str]:
    return sorted(_HANDLERS)


def load_builtin_tasks() -> None:
    """Import the modules that register handlers.

    Called by the worker and by the API's task listing. Imported lazily so a
    circular import between the queue and the services it runs cannot occur at
    module load.
    """
    from app.workers import tasks_builtin  # noqa: F401
