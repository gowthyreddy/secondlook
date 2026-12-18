"""OpenTelemetry spans. Off unless SECONDLOOK_TRACES names a file to write them to, one JSON object per line."""

import os

from opentelemetry import trace

tracer = trace.get_tracer("secondlook")


def setup() -> None:
    path = os.environ.get("SECONDLOOK_TRACES")
    if not path:
        return
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

    # ponytail: a local file. Swap in an OTLP exporter when there is a collector to send to.
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter(
        out=open(path, "a", encoding="utf-8"), formatter=lambda span: span.to_json(indent=None) + "\n")))
    trace.set_tracer_provider(provider)
