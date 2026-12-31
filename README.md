# Simple Python logger

A simple logger for console/file logging with duplicate logs filter support

## Release new version

### requirements

- Export GitHub token

```bash
export GITHUB_TOKEN=<your_github_token>
```

- [release-it](https://github.com/release-it/release-it)

Run the following once (execute outside repository dir for example `~/`):

```bash
sudo npm install --global release-it
npm install --save-dev @release-it/bumper
```

### usage

- Create a release

```bash
git pull
release-it # Follow the instructions
```

## Usage

```python
from simple_logger.logger import get_logger
logger = get_logger(name=__name__, level=logging.DEBUG, filename="my-log.log")
logger.info("This is INFO log")
logger.success("This is SUCCESS log")

TOKEN = "1234"
PASS = "pass123"
logger.hash(f"This is my password: {PASS} and this is my token {TOKEN}", hash=[PASS, TOKEN])
>>> This is INFO log
>>> This is SUCCESS log
>>> This is my password: ***** and this is my token *****


# mask sensitive data default words are ["password", "token", "apikey", "secret"]
# Pass mask_sensitive_patterns = ["custom_pattern", "another_pattern"] to change the default patterns to match
hashed_logger = get_logger(name=__name__, mask_sensitive=True)
hashed_logger.info(er = get"This is my password: pass123")
hashed_logger.info(er = get"This is my token tok456!")
hashed_logger.info(er = get"This is my apikey - api#$789")
hashed_logger.info(er = get"This is my secret -> sec1234abc")
>>> This is my password *****
>>> This is my token *****
>>> This is my apikey *****
>>> This is my secret *****

# Force colored output in non-TTY environments (Docker, CI/CD)
# Option 1: Use FORCE_COLOR environment variable
import os
os.environ["FORCE_COLOR"] = "1"  # or set in Dockerfile/docker-compose.yml
logger = get_logger(name=__name__)

# Option 2: Use force_color parameter
logger = get_logger(name=__name__, force_color=True)
```

### Daily JSON logs

Attach `JsonLogHandler` once to add structured output alongside console or text logs.
It also works with standard library loggers. The optional `context` callback is read
for each record. A `ContextVar` can supply fields for the current request.

```python
import logging
from contextvars import ContextVar

from simple_logger.handlers import JsonLogHandler
from simple_logger.logger import get_logger

request = ContextVar("request", default=None)
logger = get_logger(name="api", filename="api.log", duplicate_filter=False)
logger.addHandler(JsonLogHandler(log_dir="logs", level=logging.INFO, context=request.get))

token = request.set({"request_id": "req-42"})
try:
    logger.info("Processed %d items", 3)
finally:
    request.reset(token)
```

The handler creates the directory on the first write. Each UTF-8 line in
`logs/app_YYYY-MM-DD.json` is a JSON object. The timestamp and filename both use the
record's UTC creation time, including when a record arrives late.

```json
{"timestamp":"2026-03-15T10:30:00+00:00","level":"INFO","logger_name":"api","message":"Processed 3 items","request_id":"req-42"}
```

Messages have ANSI formatting removed. Exceptions add an `exc_info` string with the
traceback. Return a mapping of JSON-compatible fields or `None` from the callback.
Log fields take precedence on key collisions. Context values are written as supplied,
so include only data appropriate for the log. The example disables duplicate filtering
to keep repeated messages from different requests.

Writers take an exclusive file lock for each append where `fcntl.flock` is supported.
Without it, use a single writer per file for reliable ordering and complete lines.
Formatting, context and I/O errors go to the handler's standard `handleError` method.
