---
name: protobuf-contracts
description: >-
  Design, evolve, regenerate, and verify Pulsarity's Protocol Buffer contracts
  (`protobuf/*.proto`) across Python (`backend/pulsarity/_core/_protobuf/`) and
  TypeScript (`frontend/src/protobuf/` and `frontend/src/api/`). Use whenever
  modifying `.proto` schemas or HTTP/WebSocket protobuf payloads.
---

# Protocol Buffer Contracts & Cross-Stack Workflow

All REST (`application/x-protobuf`) and WebSocket binary payloads in Pulsarity
are defined under `protobuf/` (`database.proto`, `http.proto`, `ui.proto`,
`websocket.proto`). Follow [Protobuf Best Practices][pb-best] and the
end-to-end contract workflow below.

## 1. Wire-Safe Proto3 Schema Evolution

-   **Never reuse or renumber field tags:** Keep existing field numbers and
    wire types stable. When retiring a field or enum value, add `reserved` for
    both its tag number and name so future edits cannot silently break wire
    compatibility.
-   **Zero-valued enum sentinels:** Every proto3 `enum` must start with a `0`
    sentinel (`*_UNKNOWN = 0x00` or `*_UNSPECIFIED = 0x00`). Handle unknown
    values explicitly in both Python and TypeScript (proto3 enums are open).
-   **Preserve domain ranges:** In `websocket.proto`, keep `EventID` values
    grouped by domain (System `0x01`–`0x06`, Race `0x20`–`0x26`, Database
    `0x40`–`0x42`) and respect reserved low field tags on `WebsocketEvent`.
-   **Understand presence semantics:**
    -   Proto3 scalars always default (`0`, `""`, `false`) when omitted; avoid
        redundant scalar existence checks after `FromString()` / `fromBinary()`.
    -   Nested messages (including `google.protobuf.Timestamp`) and `oneof`
        fields have explicit presence: check `HasField()` / `WhichOneof()` in
        Python and `!== undefined` / `payload.case` in Protobuf-ES.

## 2. Dual Codegen & Mandatory Python Import Fix

Whenever any file in `protobuf/` changes, regenerate **both** language targets
from the repository root (see `protobuf/README.md` for compiler version notes):

1.  **Regenerate and commit Python modules + `.pyi` stubs:**

    ```bash
    protoc --proto_path=protobuf \
        --python_out=backend/pulsarity/_core/_protobuf \
        --pyi_out=backend/pulsarity/_core/_protobuf \
        protobuf/*.proto
    ```

2.  **Apply the Python cross-file import fix:** When a `.proto` imports another
    custom `.proto` (e.g., `websocket.proto` importing `ui.proto`), `protoc`
    emits a bare import (`import ui_pb2 as ui__pb2`). Update only that import
    in `backend/pulsarity/_core/_protobuf/*_pb2.py` to the full package path:

    ```python
    import pulsarity._core._protobuf.ui_pb2 as ui__pb2
    ```

    Make **no other manual edits** to generated files.
3.  **Regenerate gitignored frontend TypeScript bindings**
    (`frontend/buf.gen.json` runs `protoc-gen-es` with
    `target=ts,erasable_syntax=true`):

    ```bash
    bun run proto:gen
    ```

## 3. Frontend Boundary Mapping (`frontend/src/api/`)

-   **Default: normalize at the transport edge:** In `frontend/src/api/http/`
    and `frontend/src/api/ws/`, convert decoded Protobuf-ES messages into clean
    `readonly` domain models once—narrowing optional submessages, `UnknownEnum`
    / `0` sentinels, `google.protobuf.Timestamp` (`bigint` `seconds`), wire
    typos (e.g., `dispayName` → `displayName`), and `oneof` `case` unions.
-   **Bulk / hot-path exception:** Passing decoded Protobuf-ES messages
    directly into stores/UI (as in `frontend/src/api/http/ui.ts` and
    `frontend/src/stores/ui_elements.ts`) is allowed when (1) `.proto` schemas
    stay co-located and synced in this repo, (2) per-item copying on large or
    high-frequency payloads is measurable overhead, and (3) consumers treat
    messages as immutable (`readonly` props, `shallowRef` /
    `shallowReactive(new Map())`) and normalize non-JS-native fields such as
    `Timestamp` where rendered.
-   **WebSocket worker boundary:** `worker.ts` forwards raw `Uint8Array` frames
    across `MessagePort` and `client.ts` decodes once with `fromBinary()` to
    preserve Protobuf-ES message structure.

## 4. Cross-Stack Verification

Whenever modifying `.proto` definitions, HTTP status codes, or omitted
submessages, audit affected handlers in `backend/pulsarity/_core/webserver/`
and consumers in `frontend/src/api/` and `frontend/src/stores/`, then run:

```bash
uv run ty check
uv run pytest
bun run proto:gen
bun run type-check
bun run lint
bun run test
bun run build
```

[pb-best]: https://protobuf.dev/best-practices/
