from threadline.instrumentations import HttpxInstrumentation
from threadline.instrumentations.base import InstrumentationBase

def install_instrumentations(instrumentations: list[str])->dict[str, InstrumentationBase]:
    installed_instrumentations: dict[str, InstrumentationBase] = {}
    for instrumentation in instrumentations:
        if instrumentation == "httpx":
            instrumentation_instance = HttpxInstrumentation()
            instrumentation_instance.install()
            installed_instrumentations[instrumentation] = instrumentation_instance
        else:
            raise ValueError(f"Unsupported instrumentation: {instrumentation}")
    return installed_instrumentations