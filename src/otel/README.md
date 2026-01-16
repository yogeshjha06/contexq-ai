# OpenTelemetry Integration for ContexQ

Minimal, fail-safe OpenTelemetry setup with SigNoz support.

## Configuration

### Local Development (.env)
```bash
OTEL_ENABLED=false  # Set to true to enable
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
OTEL_SERVICE_NAME=contexq-api
```

### Docker (docker/.env)
```bash
OTEL_ENABLED=false  # Set to true to enable
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
OTEL_SERVICE_NAME=contexq-api
```

### SigNoz Cloud
```bash
OTEL_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=https://ingest.<region>.signoz.cloud:443
OTEL_EXPORTER_OTLP_HEADERS=signoz-ingestion-key=<your-key>
OTEL_SERVICE_NAME=contexq-api
```

## Features

- **Fail-Safe**: Never blocks application if telemetry fails
- **Traces**: Automatic span creation for key functions
- **Metrics**: Performance counters (future)
- **Logs**: Correlated with traces automatically
- **Custom Spans**: Use `@trace_function()` decorator

## Usage

### Automatic Tracing
```python
from src.otel import trace_function

@trace_function("my_function")
def my_function():
    # Your code here
    pass
```

### Manual Spans
```python
from src.otel import get_tracer

tracer = get_tracer()

with tracer.start_as_current_span("custom_operation") as span:
    span.set_attribute("key", "value")
    # Your code here
```

## Traced Functions

- `quinn_chat` - Quinn AI chat endpoint
- `enrichment_trigger` - Entity enrichment
- `web_search` - Tavily web search
- `fetch_truth_table` - Truth table data fetch

## Logs

- ✅ Success: "OpenTelemetry initialized | Endpoint: ... | Service: ..."
- 📊 Span sent: "Span sent: function_name"
- ⚠️ Warning: "OpenTelemetry init failed (non-blocking): ..."
- 🔕 Disabled: "OpenTelemetry disabled (OTEL_ENABLED=false)"
