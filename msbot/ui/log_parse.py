"""One log line -> (time, level, source, message). Plain Python (no Qt, no msbot.ui.modern, no QFluentWidgets): the
customer interface (CommandBridge, PageData, StatusService) and the developer window's Logs page
(msbot.ui.modern.logs_page) read log lines with this one rule."""
import re

LINE = re.compile(r"^(\d\d:\d\d:\d\d)\s+(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+([\w.]+):\s?(.*)$")


def parse(line):
    """(time, level, source, message) - unknown formats keep the whole text as the message."""
    m = LINE.match(line.rstrip())
    return m.groups() if m else ("", "INFO", "", line.rstrip())
