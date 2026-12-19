from contextvars import ContextVar
from typing import Final, Optional

BULK_JOB_ID: Final[ContextVar[Optional[str]]] = ContextVar("bulk_job_id", default=None)
