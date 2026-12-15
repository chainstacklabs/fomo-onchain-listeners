# scripts/geyser/

The Yellowstone gRPC (Geyser) protobuf definitions and the Python stubs generated from them.
`03_listen_solana_grpc.py` and `06_listen_relay_payouts_grpc.py` import the stubs; nothing else
here is run.

## Where the protos come from

`proto/geyser.proto` and `proto/solana-storage.proto` are vendored from
[`yellowstone-grpc-proto/proto/`](https://github.com/rpcpool/yellowstone-grpc/tree/master/yellowstone-grpc-proto/proto)
in [rpcpool/yellowstone-grpc](https://github.com/rpcpool/yellowstone-grpc).

That subpackage is licensed **Apache-2.0** — its `LICENSE_APACHE2`, copied here as `LICENSE`. The
repository root carries AGPL-3.0, which covers the Geyser plugin itself rather than these
interface definitions; the `yellowstone-grpc-proto` crate declares `license = "Apache-2.0"`.

The copy is pinned to the release tag `v18.0.0+solana.4.5.0`, the version Chainstack's Geyser
endpoint reported from `GetVersion` on 2026-12-15 (proto 15.0.0). That release carries the
version-1 transaction's `config`, `cost_units` on a transaction's metadata and the Alpenglow
messages, none of which the listeners read: they use `Subscribe` and nothing else, and a field
the stubs do not know is skipped rather than refused. A newer server therefore keeps working with
this copy; updating it means regenerating the stubs and re-reading both listeners against any
renamed field.

## Regenerating the stubs

`generated/` was produced with grpcio-tools 1.86.0, which emits protobuf 7.35.1 code; the stubs
refuse an older grpcio or protobuf at import, which is why `pyproject.toml` floors both there:

```bash
uv run --with grpcio-tools==1.86.0 python -m grpc_tools.protoc \
  -Iscripts/geyser/proto \
  --python_out=scripts/geyser/generated \
  --grpc_python_out=scripts/geyser/generated \
  scripts/geyser/proto/geyser.proto scripts/geyser/proto/solana-storage.proto
```

Three imports then have to be package-qualified by hand, because protoc emits them flat and the
stubs are imported as `geyser.generated.*`:

| File | protoc emits | it must read |
|---|---|---|
| `generated/geyser_pb2_grpc.py` | `import geyser_pb2 as geyser__pb2` | `import geyser.generated.geyser_pb2 as geyser__pb2` |
| `generated/geyser_pb2.py` | `import solana_storage_pb2 as solana__storage__pb2` | `import geyser.generated.solana_storage_pb2 as solana__storage__pb2` |
| `generated/geyser_pb2.py` | `from solana_storage_pb2 import *` | `from geyser.generated.solana_storage_pb2 import *` |

A newer grpcio-tools also rewrites the version guard and the descriptor bytes, so a regeneration
is never a small diff. Ruff skips `generated/` — `extend-exclude` in `pyproject.toml`.
