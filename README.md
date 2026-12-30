# Threadline Python SDK

Send application events and FastAPI request telemetry to Threadline.

## Installation

Use Python 3.10 or later. In an active virtual environment, install from the
repository checkout.

~~~bash
python -m pip install .
~~~

For the FastAPI integration, install with `python -m pip install '.[fastapi]'`.

## Configuration

Create a project in Threadline and use its ingestion key. Keep the key in your
environment. Set `THREADLINE_SIDECAR_URL` to the backend origin. The SDK adds
`/api/v1/ingest/` to that URL.

~~~bash
export THREADLINE_SERVICE_NAME=orders
export THREADLINE_ENVIRONMENT=local
export THREADLINE_SIDECAR_URL=http://localhost:8000
export THREADLINE_PROJECT_KEY=replace-with-your-project-ingestion-key
~~~

## Instrumentation

Create a client and record an application step. Close the client at shutdown
to flush queued telemetry.

~~~python
import os

from threadline.client import Threadline

def create_client() -> Threadline:
    return Threadline(
        service_name=os.environ["THREADLINE_SERVICE_NAME"],
        environment=os.environ["THREADLINE_ENVIRONMENT"],
        sidecar_url=os.environ["THREADLINE_SIDECAR_URL"],
        project_key=os.environ["THREADLINE_PROJECT_KEY"],
    )


threadline = create_client()
try:
    threadline.step("order.validated")
finally:
    threadline.close()
~~~

For FastAPI request telemetry, reuse `create_client()` in the application
module and register the middleware with a lifespan handler.

~~~python
from contextlib import asynccontextmanager

from fastapi import FastAPI
from threadline.integrations.fastapi import ThreadlineMiddleware

threadline = create_client()


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        threadline.close()


app = FastAPI(lifespan=lifespan)
app.add_middleware(ThreadlineMiddleware, threadline=threadline)
~~~

## Threadline repositories

- [Backend](https://github.com/Marx0xD/threadline-backend)
- [Python SDK](https://github.com/Marx0xD/threadline-python-sdk)
- [Client](https://github.com/Marx0xD/threadline-client)
- [Source CLI](https://github.com/Marx0xD/threadline-source)
- [Demo application](https://github.com/Marx0xD/threadline-demo-test-app)
