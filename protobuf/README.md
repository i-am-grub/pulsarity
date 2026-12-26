# Pulsarity Protocol Buffers

This folder contains the definition files for the protocol buffers used by the
Pulsarity application and any companion software that integrates with it over
its various communication interfaces (HTTP, WebSocket, etc.). The definition
files can be used to generate the implementation files for any programming
language that supports protobufs.

## Compiling Python Protocol Buffers

Follow the official guide on
[compiling Python protocol buffers](https://protobuf.dev/getting-started/pythontutorial/#compiling-protocol-buffers).
Note that the protocol buffer compiler version in the `apt` package manager is
out of date; it is recommended to use the compiler binaries from GitHub instead.
`v36.2` (Protobuf Python `7.36.2`) was used to generate the currently checked-in
protocol buffer Python files, while the Python runtime dependency in
`pyproject.toml` is `protobuf==7.37.0`.

With the protocol buffer compiler installed on your system, the command
typically used to generate the Python files from the definition files is:

```bash
protoc --proto_path=protobuf --python_out=backend/pulsarity/_core/_protobuf --pyi_out=backend/pulsarity/_core/_protobuf protobuf/*.proto
```

> [!NOTE]
> This also generates the associated `.pyi` files used for static type
> checking.

### Post-Generation Import Fix & Verification

When a `.proto` file imports another custom `.proto` file (for example,
`websocket.proto` importing `ui.proto`), `protoc` generates a bare import that
must be manually updated in `backend/pulsarity/_core/_protobuf/*_pb2.py` to use
the full package path (for example,
`import pulsarity._core._protobuf.ui_pb2 as ui__pb2`). Do not make any other
manual edits to generated files.

After regenerating and fixing any import paths, verify the changes from the
repository root:

```bash
uv run ty check
uv run pytest
```

## Compiling TypeScript Protocol Buffers

Frontend TypeScript modules under `frontend/src/protobuf/` (`*_pb.ts`) are
generated using [Buf](https://buf.build/) and
[Protobuf-ES](https://github.com/bufbuild/protobuf-es) (`frontend/buf.gen.json`).
These generated files are gitignored and generated automatically during
`bun install` (via the `prepare` script).

Whenever `.proto` definitions change, regenerate the frontend TypeScript modules
from the repository root:

```bash
bun run proto:gen
```

After regenerating, verify the changes from the repository root:

```bash
bun run type-check
bun run build
bun run test
```