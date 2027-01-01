# Database Schema & ORM Entities

Pulsarity uses **Tortoise ORM** with models defined in
`backend/pulsarity/_core/database/` (partitioned into `system/` and `event/`
subpackages) and re-exported from `pulsarity._core.database`. Models are
registered under two Tortoise ORM apps:

-   **`system`**: Authentication, users, roles, permissions, persistent global
    system settings, and persistent timer configurations/baseline settings
    (`user`, `role`, `permission`, `system_setting`, `timer_instance`,
    `timer_field`). None of the `system` models map to `database.proto` messages.
-   **`event`**: Race structure, participants, timing data, and extensible
    key-value attributes. Entities with Protobuf serialization implement
    `to_message()` (and `iterable_to_message()` on `PulsarityRaceBase`
    subclasses) to map to `pulsarity.db` messages defined in
    `protobuf/database.proto` (`pulsarity._core._protobuf.database_pb2`).

Default system records (`Permission`, `Role`, and the default admin `User`) are
initialized at startup via `pulsarity._core.database.setup_default_objects()`.

## Base Classes & Custom Fields

| Symbol | Source | Purpose |
| :--- | :--- | :--- |
| `PulsarityBase` | `_base.py` | Root `Model` with `id` (`IntField`, primary key) and `get_by_id(id_)`. |
| `PulsarityMessageBase` | `_base.py` | Abstract `PulsarityBase` subclass requiring `to_message() -> Message` for Protobuf serialization. |
| `PulsarityRaceBase[T, U]` | `_base.py` | Abstract `PulsarityMessageBase` subclass with `attributes` reverse relation, `get_by_id_with_attributes(id_)`, and `iterable_to_message(iterable)`. |
| `AttributeScalar` | `_base.py` | Type alias: `bool \| int \| float \| str \| date \| time \| datetime \| None`. |
| `TypedValueModel` | `_base.py` | Abstract `PulsarityBase` subclass storing scalar/temporal values in typed nullable columns (`value_type`, `val_bool`, `val_int`, `val_float`, `val_str`, `val_date`, `val_time`, `val_datetime`) for SQL querying and indexing. |
| `EntityAttributeBase` | `_base.py` | Abstract `TypedValueModel` subclass adding `namespace`, `name`, and `unique_key` for plugin-extensible entity attributes. |
| `ProtobufField[T]` | `_base.py` | Custom Tortoise `Field` storing serialized Protobuf messages (`BLOB` / `BYTEA` / `LONGBLOB` / `VARBINARY(MAX)`). Filter and queryset-update operations are not supported. |

> **Note:** Tortoise's metaclass shadows `__class_getitem__`, so subclasses of
> `PulsarityRaceBase` cannot specify concrete generic type arguments in the
> class header.

---


## `system` App (Auth & RBAC)

### Entity-Relationship Diagram

```mermaid
erDiagram
    User ||--o{ user_role : "has"
    Role ||--o{ user_role : "assigned to"
    Role ||--o{ role_permission : "grants"
    Permission ||--o{ role_permission : "granted to"

    User {
        int id PK
        uuid auth_id "indexed, default uuid4"
        string username UK "max 32"
        string first_name "nullable, max 32"
        string last_name "nullable, max 32"
        string _password_hash "nullable, Argon2, max 255"
        datetime last_login "nullable"
        bool reset_required "default True"
        bool persistent "default False"
    }

    Role {
        int id PK
        string name UK "max 64"
        bool persistent "default False"
    }

    Permission {
        int id PK
        string value UK "max 64"
        bool persistent "default False"
    }

    TimerInstance {
        int id PK
        uuid uuid UK
        string uid "max 128"
        int index "track order"
    }

    TimerField {
        int id PK
        int timer_id FK
        string scope "config | timer | node"
        int node_index "-1 for config/timer"
        string name "max 80"
        string value_type "TypedValueModel"
    }

    TimerInstance ||--o{ TimerField : "fields (CASCADE)"
```

### `system` Models

| Model | Table | Base | Key Behavior & Constraints | Source |
| :--- | :--- | :--- | :--- | :--- |
| `User` | `user` | `PulsarityBase` | Argon2 password hashing via executor; `set_roles()` blocks `UNAUTHENTICATED` assignment and last-admin removal while syncing `ctx.auth_cache`; `verify_persistent()` ensures default admin user with `SYSTEM_ADMIN` role. | `user.py` |
| `Role` | `role` | `PulsarityBase` | M2M to `User` (through `user_role`) and `Permission` (through `role_permission`). `set_permissions()`, `rename()`, and `delete()` protect `SYSTEM_ADMIN` and `UNAUTHENTICATED` invariants; `verify_persistent()` ensures default roles. | `role.py` |
| `Permission` | `permission` | `PulsarityBase` | Populated in `verify_persistent()` from `ctx.permission_registry` (`PermissionRegistry` holding `SystemPerms` and plugin `PermissionSpec` entries with `domain`, localization keys, `implies`, and `allow_unauthenticated`). | `permission.py` |
| `SystemSetting` | `system_setting` | `TypedValueModel` | Stores persistent global plugin/subsystem settings keyed by `(namespace, name)`. | `system_setting.py` |
| `TimerInstance` | `timer_instance` | `PulsarityBase` | Stores persistent timer instances (`uuid`, registered `uid`, and track `index`) restored at startup. | `timer.py` |
| `TimerField` | `timer_field` | `TypedValueModel` | Stores typed `TimerConfig`, `TimerSettings`, and baseline per-node `NodeSettings` keyed by `(timer, scope, node_index, name)`. | `timer.py` |

---

## `event` App (Race Domain & Telemetry)

### Entity-Relationship Diagram

```mermaid
erDiagram
    RaceEvent ||--o{ RaceClass : "raceclasses"
    RaceFormat ||--o{ RaceClass : "governs"
    RaceFormat ||--o{ RulesetField : "ruleset_fields"
    RaceClass ||--o{ Round : "rounds"
    Round ||--o{ Heat : "heats"
    Heat ||--o{ Slot : "slots"
    Pilot ||--o{ Slot : "assigned to"
    Slot ||--o{ Lap : "laps"
    Slot ||--o{ SignalHistory : "history"

    RaceEvent {
        int id PK
        string name_ "nullable, max 120"
        datetime date "auto_now_add"
    }

    RaceFormat {
        int id PK
        string name "max 80"
        int stage_time_sec "default 3"
        int random_stage_delay "default 2 (ms)"
        bool unlimited_time "default False"
        int race_time_sec "default 60"
        int overtime_sec "default 0 (-1 unlimited)"
        string ruleset_id "max 32"
    }

    RulesetField {
        int id PK
        int raceformat_id FK
        string name "max 80"
        string value_type "TypedValueModel"
    }

    RaceClass {
        int id PK
        int event_id FK
        int raceformat_id FK
        string name_ "max 120"
        int raceclass_num "UK with event"
    }

    Round {
        int id PK
        int raceclass_id FK
        int round_num "UK with raceclass"
    }

    Heat {
        int id PK
        int round_id FK
        int heat_num "UK with round"
        bool completed "default False"
    }

    Pilot {
        int id PK
        string callsign "max 80"
        string phonetic "nullable, max 80"
        string name "nullable, max 120"
        string used_frequencies "nullable, max 80"
    }

    Slot {
        int id PK
        int heat_id FK
        int pilot_id FK
        int index "UK with heat"
    }

    Lap {
        int id PK
        int slot_id FK
        int millis "time delta from start"
        int timer_index "UK with slot+millis"
    }

    SignalHistory {
        int id PK
        int slot_id FK
        string timer_uid "max 128"
        int timer_index "UK with slot"
        blob history "ProtobufField(SignalHistory)"
    }

    PilotTimerOverride {
        int id PK
        int pilot_id FK
        string timer_uid "max 128"
        string timer_uuid "max 32, '' sentinel"
        int node_index "default -1 sentinel"
        string name "max 80"
        string value_type "TypedValueModel"
    }

    SlotTimerOverride {
        int id PK
        int slot_id FK
        string timer_uid "max 128"
        string timer_uuid "max 32, '' sentinel"
        string name "max 80"
        string value_type "TypedValueModel"
    }
```

### `event` Core Models

| Model | Table | Base | Protobuf Mapping (`database_pb2`) | `unique_together` | Notes | Source |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `RaceEvent` | `raceevent` | `PulsarityRaceBase` | `RaceEvent` / `RaceEvents` | — | `name` property falls back to `RaceEvent {id}`; sortable by `date`. | `raceevent.py` |
| `RaceFormat` | `raceformat` | `PulsarityBase` | — | — | Defines timing parameters (`stage_time_sec`, `race_time_sec`, `overtime_sec`, etc.) and `ruleset_id`. | `raceformat.py` |
| `RulesetField` | `ruleset_field` | `TypedValueModel`, `PulsarityMessageBase` | `Attribute` | `(raceformat, name)` | Stores ruleset-specific settings for a `RaceFormat` via typed nullable columns. | `raceformat.py` |
| `RaceClass` | `raceclass` | `PulsarityRaceBase` | `RaceClass` / `RaceClasses` | `(event, raceclass_num)` | Class-level `asyncio.Lock()` for claiming `raceclass_num`. | `raceclass.py` |
| `Round` | `round` | `PulsarityRaceBase` | `Round` / `Rounds` | `(raceclass, round_num)` | Class-level `asyncio.Lock()` for claiming `round_num`. | `round.py` |
| `Heat` | `heat` | `PulsarityRaceBase` | `Heat` / `Heats` | `(round, heat_num)` | Class-level `asyncio.Lock()` for claiming `heat_num`. | `heat.py` |
| `Pilot` | `pilot` | `PulsarityRaceBase` | `Pilot` / `Pilots` | — | Provides `display_callsign`, `display_name`, and `spoken_callsign` fallback properties. | `pilot.py` |
| `Slot` | `slot` | `PulsarityBase` | — | `(heat, index)`, `(heat, pilot)` | Binds a `Pilot` to a `Heat` at a slot `index`. | `slot.py` |
| `Lap` | `lap` | `PulsarityBase` | — | `(slot, millis, timer_index)` | Records lap timestamps (`millis`) per `Slot` and `timer_index`. | `lap.py` |
| `SignalHistory` | `slot_history` | `PulsarityBase` | `SignalHistory` (stored in `history` `ProtobufField`) | `(slot, timer_index)` | Stores `database_pb2.SignalHistory` keyed by `timer_uid` via `ProtobufField`; sortable by `timer_index`. | `signal.py` |
| `PilotTimerOverride` | `pilot_timer_override` | `TypedValueModel` | — | `(pilot, timer_uid, timer_uuid, node_index, name)` | Stores per-pilot `NodeSettings` overlays (`""` `timer_uuid` and `-1` `node_index` sentinels). | `timer_overlay.py` |
| `SlotTimerOverride` | `slot_timer_override` | `TypedValueModel` | — | `(slot, timer_uid, timer_uuid, name)` | Stores per-slot `NodeSettings` overlays (`""` `timer_uuid` sentinel). | `timer_overlay.py` |

---

## Extensible Attribute Tables & Plugin Registry

Most `event` entities support arbitrary per-record typed metadata via a paired
`*_attr` table inheriting `EntityAttributeBase`, while global persistent
settings live in `SystemSetting` (`system` app). Every entity attribute model
has:

-   `namespace`: `CharField(max_length=64)` (plugin or subsystem namespace)
-   `name`: `CharField(max_length=80)`
-   `unique_key`: `CharField(max_length=512, null=True)` (populated only when
    `unique=True` and the value is non-`None`)
-   Typed nullable columns from `TypedValueModel` (`value_type`, `val_bool`,
    `val_int`, `val_float`, `val_str`, `val_date`, `val_time`, `val_datetime`)
-   A `ForeignKeyField` to its parent entity with `related_name="attributes"`
-   `unique_together = ((parent_fk, "namespace", "name"), ("namespace", "name", "unique_key"))`
-   Composite indexes on `("namespace", "name", "val_int")` and
    `("namespace", "name", "val_str")` on `RaceEventAttribute`,
    `RaceClassAttribute`, and `PilotAttribute` for SQL lookups

Runtime schemas, validation rules, visibility (`FieldVisibility`), and RBAC
permissions are managed in memory by `ctx.field_registry`
(`FieldStoreRegistry` in `backend/pulsarity/_core/database/field_stores.py`),
exposed to plugins through `pulsarity.api.database` (asynchronous
`EntityFieldStore` / `SystemSettingsStore` with reactive `subscribe()` pub-sub).

| Attribute Model | Table | Parent Model | FK Field | Base Class | Protobuf Mapping (`database_pb2`) | Source |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `RaceEventAttribute` | `raceevent_attr` | `RaceEvent` | `event` | `EntityAttributeBase`, `PulsarityMessageBase` | `Attribute` | `raceevent.py` |
| `RaceClassAttribute` | `raceclass_attr` | `RaceClass` | `raceclass` | `EntityAttributeBase`, `PulsarityMessageBase` | `Attribute` | `raceclass.py` |
| `RoundAttribute` | `round_attr` | `Round` | `round` | `EntityAttributeBase`, `PulsarityMessageBase` | `Attribute` | `round.py` |
| `HeatAttribute` | `heat_attr` | `Heat` | `heat` | `EntityAttributeBase`, `PulsarityMessageBase` | `Attribute` | `heat.py` |
| `PilotAttribute` | `pilot_attr` | `Pilot` | `pilot` | `EntityAttributeBase`, `PulsarityMessageBase` | `Attribute` | `pilot.py` |
| `SlotAttribute` | `slot_attr` | `Slot` | `slot` | `EntityAttributeBase` | — | `slot.py` |
| `LapAttribute` | `lap_attr` | `Lap` | `lap` | `EntityAttributeBase` | — | `lap.py` |
| `SystemSetting` | `system_setting` | — (`system` DB) | — | `TypedValueModel` | — | `system_setting.py` |
