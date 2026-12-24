"""JSON logs with the order code on each line. Never log names, phones, or ID numbers."""
import contextvars
import json
import logging
import sys

order_code: contextvars.ContextVar[str | None] = contextvars.ContextVar("order_code", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {"t": self.formatTime(record), "level": record.levelname, "logger": record.name,
                "msg": record.getMessage()}
        if code := order_code.get():
            line["order"] = code
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line)


def setup() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
